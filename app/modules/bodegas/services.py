"""Reglas de bodega: quién opera qué ubicación, borradores, entradas y salidas.

El router solo traduce HTTP; aquí vive todo lo demás. Dos invariantes:

* La existencia SOLO se mueve en `aplicar_entrada`, `aprobar` y, en un
  traspaso, en `enviar`, `recibir` y `resolver`; siempre bajo candado
  (documento → filas de `stock_on_hand` por id, el orden global de CLAUDE.md §6)
  y con renglón de kardex (`reference = folio`). Las transiciones se deciden
  por el estado leído bajo el candado: repetir la operación no mueve piezas
  dos veces.
* Un traspaso enviado está EN TRÁNSITO: ya salió del origen y todavía no es
  existencia del destino. Lo que el destino no contó queda sin dueño hasta
  que oficina lo resuelve.
* Una salida `PENDIENTE` aparta sus piezas frente a otros documentos de bodega.
  La caja no consulta este módulo: si vende lo apartado, `aprobar` lo detecta.

Diseño: docs/superpowers/specs/2026-12-03-bodegas-design.md §4 y §5.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Dict, Iterable, List, Optional, Tuple

from fastapi import HTTPException
from sqlalchemy import and_, func, or_
from sqlalchemy.orm import Session, joinedload

from app.models import User
from app.models.inventory import InventoryMovement, MovementType, StockOnHand
from app.models.organization import Branch, Organization
from app.modules.bodegas.models import (
    APLICADA, APROBADA, BORRADOR, CANCELADA, CON_DIFERENCIA, DEVOLUCION_PROVEEDOR, EN_TRANSITO,
    ENTRADA_PROVEEDOR, MERMA, PENDIENTE, RECHAZADA, RECIBIDO, RES_ERROR_CONTEO, RES_MERMA,
    RES_RECHAZO, RES_REGRESO, RESOLUCIONES_FALTANTE, RESOLUCIONES_SOBRANTE, TIPOS, TIPOS_ACTIVOS,
    TIPOS_SALIDA, TRASPASO, USO_INTERNO, MovimientoBodega, MovimientoBodegaLinea,
)
from app.modules.bodegas.schemas import (
    Bitacora, ExistenciaRead, ExistenciasPagina, LineaIn, LineaRead, MovimientoDetalle,
    MovimientoIn, MovimientoPatch, MovimientoRead, MovimientosPagina, Pendientes, RecepcionIn,
    RenglonBitacora, ResolverIn, TarjetaBitacora, UbicacionRead,
)
from app.modules.products.models import Product, ProductVariant
from app.modules.products.sale_name import variant_sale_name
from app.routers.inventory import aplicar_ajuste   # mismo kardex que /inventory/adjust
from app.services.metricas_ventas import MX, dia_mx, hoy_mx

CERO = Decimal("0")

ROLES_TODO = ("ADMINISTRADOR", "DUEÑO")            # eligen ubicación y aprueban lo propio
ROLES_OFICINA = (*ROLES_TODO, "GERENTE")           # aprueban y rechazan
ROLES_BODEGA = (*ROLES_OFICINA, "BODEGUERO")       # entran al módulo

ETIQUETA_TIPO = {
    ENTRADA_PROVEEDOR: "Entrada de proveedor",
    MERMA: "Merma",
    DEVOLUCION_PROVEEDOR: "Devolución a proveedor",
    USO_INTERNO: "Uso interno",
    TRASPASO: "Traspaso",
}


# ── Roles y ubicaciones ──────────────────────────────────────────────────────
def rol(user: User) -> str:
    r = getattr(user, "role", None)
    return getattr(r, "value", r) or ""


def exigir_acceso(user: User) -> None:
    if rol(user) not in ROLES_BODEGA:
        raise HTTPException(403, "Tu usuario no tiene acceso a Bodega.")


def es_oficina(user: User) -> bool:
    return rol(user) in ROLES_OFICINA


def ve_todo(user: User) -> bool:
    return rol(user) in ROLES_TODO


def ubicaciones_del_usuario(db: Session, user: User, org_id: int) -> List[Branch]:
    """Admin y dueño: todas las sucursales activas. Los demás: solo la suya."""
    q = db.query(Branch).filter(Branch.organization_id == org_id, Branch.is_active.is_(True))
    if not ve_todo(user):
        if not user.branch_id:
            return []
        q = q.filter(Branch.id == user.branch_id)
    return q.order_by(Branch.name).all()


def exigir_ubicacion(db: Session, user: User, org_id: int, branch_id: Optional[int]) -> Branch:
    """La sucursal pedida (o la del usuario), si es de la organización y el
    usuario la puede operar. 422 sin sucursal, 404 ajena a la org, 403 ajena al usuario."""
    branch_id = branch_id or user.branch_id
    if not branch_id:
        raise HTTPException(422, "Elige la ubicación.")
    b = db.query(Branch).filter(Branch.id == branch_id, Branch.organization_id == org_id).first()
    if b is None:
        raise HTTPException(404, "Ubicación no encontrada")
    if not ve_todo(user) and b.id != user.branch_id:
        raise HTTPException(403, "Solo puedes operar tu propia ubicación.")
    return b


def opera(user: User, branch_id: Optional[int]) -> bool:
    """¿Puede mover existencia de esa sucursal? Admin y dueño, cualquiera; el resto, la suya."""
    return bool(branch_id) and (ve_todo(user) or user.branch_id == branch_id)


def destinos(db: Session, org_id: int) -> List[Branch]:
    """A dónde se puede mandar un traspaso: cualquier sucursal activa de la organización."""
    return (
        db.query(Branch).filter(Branch.organization_id == org_id, Branch.is_active.is_(True))
        .order_by(Branch.name).all()
    )


def _exigir_destino(db: Session, org_id: int, origen_id: int, destino_id: Optional[int]) -> Branch:
    if not destino_id:
        raise HTTPException(422, "Elige a dónde va el traspaso.")
    if destino_id == origen_id:
        raise HTTPException(422, "El destino debe ser otra ubicación.")
    b = db.query(Branch).filter(Branch.id == destino_id, Branch.organization_id == org_id).first()
    if b is None:
        raise HTTPException(404, "Ubicación de destino no encontrada")
    if not b.is_active:
        raise HTTPException(422, f"«{b.name}» está inactiva; elige otro destino.")
    return b


def a_ubicacion(b: Branch) -> UbicacionRead:
    tipo = getattr(b.branch_type, "value", b.branch_type) or "STORE"
    return UbicacionRead(id=b.id, nombre=b.name, tipo=tipo, vende=bool(b.can_sell))


# ── Existencia, apartado y disponible ────────────────────────────────────────
def apartado(db: Session, org_id: int, branch_id: int, variant_ids: Optional[Iterable[str]] = None,
             excluir_movimiento_id: Optional[int] = None) -> Dict[str, Decimal]:
    """Piezas comprometidas en salidas PENDIENTES de esa ubicación, por variante."""
    q = (
        db.query(MovimientoBodegaLinea.variant_id, func.sum(MovimientoBodegaLinea.cantidad))
        .join(MovimientoBodega, MovimientoBodega.id == MovimientoBodegaLinea.movimiento_id)
        .filter(
            MovimientoBodega.organization_id == org_id,
            MovimientoBodega.branch_id == branch_id,
            MovimientoBodega.estado == PENDIENTE,
        )
    )
    if variant_ids is not None:
        ids = list(variant_ids)
        if not ids:
            return {}
        q = q.filter(MovimientoBodegaLinea.variant_id.in_(ids))
    if excluir_movimiento_id is not None:
        q = q.filter(MovimientoBodega.id != excluir_movimiento_id)
    return {vid: Decimal(total or 0) for vid, total in q.group_by(MovimientoBodegaLinea.variant_id).all()}


def _existencia(db: Session, branch_id: int, variant_ids: Iterable[str], candado: bool = False) -> Dict[str, Decimal]:
    """Existencia por variante en la ubicación. Con `candado`, toma las filas
    con `FOR UPDATE` ordenadas por id y fuerza la relectura (pudieron cargarse
    antes sin candado)."""
    ids = list(variant_ids)
    if not ids:
        return {}
    q = db.query(StockOnHand).filter(StockOnHand.branch_id == branch_id, StockOnHand.variant_id.in_(ids))
    if candado:
        q = q.order_by(StockOnHand.id).with_for_update().populate_existing()
    total: Dict[str, Decimal] = {}
    for s in q.all():
        total[s.variant_id] = total.get(s.variant_id, CERO) + Decimal(s.qty_on_hand or 0)
    return total


def _candado_existencias(db: Session, branch_ids: Iterable[int], variant_ids: Iterable[str]) -> None:
    """Toma con `FOR UPDATE`, en orden de id, las existencias de esas variantes
    en TODAS las sucursales que el documento va a tocar (origen y destino): un
    solo orden global evita interbloqueos entre dos traspasos cruzados."""
    ids, sucursales = list(variant_ids), [b for b in branch_ids if b]
    if not ids or not sucursales:
        return
    (db.query(StockOnHand)
     .filter(StockOnHand.branch_id.in_(sucursales), StockOnHand.variant_id.in_(ids))
     .order_by(StockOnHand.id).with_for_update().populate_existing().all())


def _mover(db: Session, mov: MovimientoBodega, branch_id: int, variant_id: str, user_id: Optional[int],
           cantidad: Decimal, nota: str) -> None:
    """Suma (+) o resta (−) piezas de un traspaso con su renglón de kardex
    `TRANSFER_IN/OUT`. El llamador ya tomó los candados y cierra la transacción."""
    if not cantidad:
        return
    fila = (
        db.query(StockOnHand)
        .filter_by(branch_id=branch_id, variant_id=variant_id, organization_id=mov.organization_id)
        .with_for_update().first()
    )
    antes = Decimal(fila.qty_on_hand or 0) if fila else CERO
    if antes + cantidad < 0:
        raise HTTPException(409, "La existencia cambió mientras se guardaba; vuelve a intentarlo.")
    if fila is None:
        fila = StockOnHand(branch_id=branch_id, variant_id=variant_id, qty_on_hand=0,
                           organization_id=mov.organization_id)
        db.add(fila)
    fila.qty_on_hand = antes + cantidad
    db.add(InventoryMovement(
        branch_id=branch_id, variant_id=variant_id, user_id=user_id,
        movement_type=MovementType.TRANSFER_IN if cantidad > 0 else MovementType.TRANSFER_OUT,
        qty_change=cantidad, qty_before=antes, qty_after=fila.qty_on_hand,
        reference=mov.folio, notes=nota, organization_id=mov.organization_id,
    ))
    db.flush()


def _nombre(v: ProductVariant) -> str:
    p = v.product
    marca = p.brand.name if getattr(p, "brand", None) else None
    return variant_sale_name(marca, p.name, p.model, v.color, v.size, v.variant_name)


def existencias(db: Session, org_id: int, branch_id: int, q: Optional[str] = None,
                todas: bool = False, limit: int = 50, offset: int = 0) -> ExistenciasPagina:
    """Lo que hay en la ubicación. `todas=True` busca en todo el catálogo de la
    organización (para capturar una entrada de algo que ahí nunca ha existido)."""
    consulta = (
        db.query(ProductVariant, StockOnHand.qty_on_hand)
        .join(Product, Product.id == ProductVariant.product_id)
        .filter(Product.organization_id == org_id, Product.is_active.is_(True),
                ProductVariant.deleted_at.is_(None))
    )
    cruce = (StockOnHand.variant_id == ProductVariant.id) & (StockOnHand.branch_id == branch_id)
    consulta = consulta.outerjoin(StockOnHand, cruce) if todas else consulta.join(StockOnHand, cruce)
    texto = (q or "").strip()
    if texto:
        patron = f"%{texto}%"
        consulta = consulta.filter(or_(
            Product.name.ilike(patron), ProductVariant.sku.ilike(patron),
            ProductVariant.barcode == texto, ProductVariant.variant_name.ilike(patron),
        ))
    total = consulta.count()
    filas = (
        consulta.options(joinedload(ProductVariant.product).joinedload(Product.brand))
        .order_by(Product.name, ProductVariant.sku, ProductVariant.id)
        .offset(offset).limit(limit).all()
    )
    ap = apartado(db, org_id, branch_id, [v.id for v, _ in filas])
    items = []
    for v, qty in filas:
        hay = Decimal(qty or 0)
        a = ap.get(v.id, CERO)
        items.append(ExistenciaRead(
            variant_id=v.id, nombre=_nombre(v), sku=v.sku, barcode=v.barcode, talla=v.size, color=v.color,
            existencia=hay, apartado=a, disponible=hay - a,
        ))
    return ExistenciasPagina(total=total, items=items)


# ── Folio ────────────────────────────────────────────────────────────────────
def siguiente_folio(db: Session, org_id: int) -> str:
    """`BOD-000001`, consecutivo por organización. El candado sobre la fila de
    la organización serializa a dos capturas simultáneas; el índice único
    (org, folio) es el respaldo."""
    db.query(Organization.id).filter(Organization.id == org_id).with_for_update().first()
    ultimo = (
        db.query(MovimientoBodega.folio)
        .filter(MovimientoBodega.organization_id == org_id)
        .order_by(MovimientoBodega.id.desc()).first()
    )
    n = 0
    if ultimo and ultimo[0]:
        try:
            n = int(ultimo[0].split("-")[-1])
        except ValueError:
            n = db.query(MovimientoBodega).filter(MovimientoBodega.organization_id == org_id).count()
    return f"BOD-{n + 1:06d}"


# ── Borradores ───────────────────────────────────────────────────────────────
def _limpio(texto: Optional[str]) -> Optional[str]:
    texto = (texto or "").strip()
    return texto or None


def _renglones(db: Session, org_id: int, lineas: List[LineaIn], con_costo: bool) -> List[MovimientoBodegaLinea]:
    """Valida que cada variante sea de la organización y suma las repetidas."""
    juntas: Dict[str, Tuple[Decimal, Optional[Decimal]]] = {}
    for l in lineas:
        cant, costo = juntas.get(l.variant_id, (CERO, None))
        juntas[l.variant_id] = (cant + l.cantidad, l.costo_unitario if l.costo_unitario is not None else costo)
    if not juntas:
        return []
    validas = {
        vid for (vid,) in db.query(ProductVariant.id)
        .join(Product, Product.id == ProductVariant.product_id)
        .filter(Product.organization_id == org_id, ProductVariant.id.in_(list(juntas)),
                ProductVariant.deleted_at.is_(None)).all()
    }
    if len(validas) != len(juntas):
        raise HTTPException(422, "Hay un producto que no existe en tu catálogo. Quítalo y vuelve a buscarlo.")
    return [
        MovimientoBodegaLinea(organization_id=org_id, variant_id=vid, cantidad=cant,
                              costo_unitario=costo if con_costo else None)
        for vid, (cant, costo) in juntas.items()
    ]


def crear_borrador(db: Session, user: User, org_id: int, body: MovimientoIn) -> MovimientoBodega:
    if body.tipo not in TIPOS:
        raise HTTPException(422, "Tipo de movimiento desconocido.")
    if body.tipo not in TIPOS_ACTIVOS:
        raise HTTPException(422, "Ese tipo de movimiento estará disponible en la siguiente versión.")
    ubicacion = exigir_ubicacion(db, user, org_id, body.branch_id)
    destino_id = None
    if body.tipo == TRASPASO and body.destino_branch_id:
        destino_id = _exigir_destino(db, org_id, ubicacion.id, body.destino_branch_id).id
    mov = MovimientoBodega(
        organization_id=org_id, folio=siguiente_folio(db, org_id), tipo=body.tipo, estado=BORRADOR,
        branch_id=ubicacion.id, destino_branch_id=destino_id, motivo=_limpio(body.motivo), proveedor=_limpio(body.proveedor),
        notas=_limpio(body.notas), creado_por_user_id=user.id,
    )
    # El costo lo captura oficina; el bodeguero no ve ni escribe costos.
    mov.lineas = _renglones(db, org_id, body.lineas, con_costo=body.tipo == ENTRADA_PROVEEDOR and es_oficina(user))
    db.add(mov)
    db.commit()
    db.refresh(mov)
    return mov


def _exigir_borrador(mov: MovimientoBodega) -> None:
    if mov.estado != BORRADOR:
        raise HTTPException(409, f"El documento {mov.folio} ya no es un borrador y no se puede cambiar.")


def editar_borrador(db: Session, mov: MovimientoBodega, user: User, body: MovimientoPatch) -> MovimientoBodega:
    _exigir_borrador(mov)
    datos = body.model_dump(exclude_unset=True)
    if mov.tipo == TRASPASO and datos.get("destino_branch_id"):
        mov.destino_branch_id = _exigir_destino(
            db, mov.organization_id, mov.branch_id, datos["destino_branch_id"]).id
    for campo in ("motivo", "proveedor", "notas"):
        if campo in datos:
            setattr(mov, campo, _limpio(datos[campo]))
    if body.lineas is not None:
        nuevas = _renglones(db, mov.organization_id, body.lineas,
                            con_costo=mov.tipo == ENTRADA_PROVEEDOR and es_oficina(user))
        if mov.tipo == ENTRADA_PROVEEDOR and not es_oficina(user):
            # El bodeguero no ve costos: al guardar no debe borrar los que capturó oficina.
            previos = {l.variant_id: l.costo_unitario for l in mov.lineas}
            for l in nuevas:
                l.costo_unitario = previos.get(l.variant_id)
        mov.lineas = nuevas
    db.commit()
    db.refresh(mov)
    return mov


def cancelar_borrador(db: Session, mov: MovimientoBodega, user: User) -> MovimientoBodega:
    _exigir_borrador(mov)
    mov.estado = CANCELADA
    mov.resuelto_at = datetime.now(timezone.utc)
    mov.resuelto_por_user_id = user.id
    db.commit()
    db.refresh(mov)
    return mov


# ── Transiciones que mueven o apartan existencia ─────────────────────────────
def _con_candado(db: Session, mov: MovimientoBodega) -> MovimientoBodega:
    """Relee el documento con `FOR UPDATE` (no-op en SQLite): el segundo que
    llega espera y ve el estado que dejó el primero."""
    return (
        db.query(MovimientoBodega).filter(MovimientoBodega.id == mov.id)
        .with_for_update().populate_existing().one()
    )


def _exigir_renglones(mov: MovimientoBodega) -> None:
    if not mov.lineas:
        raise HTTPException(422, "Agrega al menos un producto al documento.")


def _nombres(db: Session, mov: MovimientoBodega) -> Dict[str, str]:
    return {l.variant_id: _nombre(l.variant) for l in mov.lineas if l.variant is not None}


def _nota_kardex(mov: MovimientoBodega) -> str:
    if mov.tipo == TRASPASO:
        origen = mov.branch.name if mov.branch else "origen"
        destino = mov.destino.name if mov.destino else "destino"
        return f"Traspaso {origen} → {destino}"
    detalle = mov.proveedor if mov.tipo == ENTRADA_PROVEEDOR else mov.motivo
    etiqueta = ETIQUETA_TIPO.get(mov.tipo, mov.tipo)
    return f"{etiqueta} · {detalle}" if detalle else etiqueta


def aplicar_entrada(db: Session, mov: MovimientoBodega, user: User) -> MovimientoBodega:
    """Entrada de proveedor: suma a la existencia de la ubicación."""
    mov = _con_candado(db, mov)
    if mov.tipo != ENTRADA_PROVEEDOR:
        raise HTTPException(409, "Solo una entrada de proveedor se aplica directo; las salidas piden autorización.")
    _exigir_borrador(mov)
    _exigir_renglones(mov)
    _existencia(db, mov.branch_id, [l.variant_id for l in mov.lineas], candado=True)
    for l in sorted(mov.lineas, key=lambda x: x.variant_id):
        aplicar_ajuste(db, org_id=mov.organization_id, branch_id=mov.branch_id, variant_id=l.variant_id,
                       user_id=user.id, quantity=Decimal(l.cantidad), reason=mov.folio,
                       notes=_nota_kardex(mov), commit=False)
    ahora = datetime.now(timezone.utc)
    mov.estado = APLICADA
    mov.enviado_at = mov.resuelto_at = ahora
    mov.enviado_por_user_id = mov.resuelto_por_user_id = user.id
    db.commit()
    db.refresh(mov)
    return mov


def solicitar(db: Session, mov: MovimientoBodega, user: User) -> MovimientoBodega:
    """Salida: pide autorización y aparta las piezas. No descuenta."""
    mov = _con_candado(db, mov)
    if mov.tipo not in TIPOS_SALIDA:
        raise HTTPException(409, "Solo las salidas (merma, devolución a proveedor, uso interno) piden autorización.")
    _exigir_borrador(mov)
    _exigir_renglones(mov)
    if not mov.motivo:
        raise HTTPException(422, "Escribe el motivo de la salida.")
    ids = [l.variant_id for l in mov.lineas]
    # El candado sobre las existencias serializa a dos solicitudes por las mismas piezas.
    hay = _existencia(db, mov.branch_id, ids, candado=True)
    ya = apartado(db, mov.organization_id, mov.branch_id, ids, excluir_movimiento_id=mov.id)
    nombres = _nombres(db, mov)
    for l in mov.lineas:
        libre = hay.get(l.variant_id, CERO) - ya.get(l.variant_id, CERO)
        if Decimal(l.cantidad) > libre:
            raise HTTPException(422, (
                f"No hay suficientes piezas de «{nombres.get(l.variant_id, 'el producto')}»: "
                f"pides {_fmt(l.cantidad)} y hay {_fmt(max(libre, CERO))} disponibles."
            ))
    mov.estado = PENDIENTE
    mov.enviado_at = datetime.now(timezone.utc)
    mov.enviado_por_user_id = user.id
    db.commit()
    db.refresh(mov)
    return mov


def _exigir_autoriza(mov: MovimientoBodega, user: User) -> None:
    if not es_oficina(user):
        raise HTTPException(403, "Solo administración, dueño o gerente autorizan salidas.")
    if mov.creado_por_user_id == user.id and not ve_todo(user):
        raise HTTPException(403, "No puedes autorizar una salida que tú capturaste; pídeselo a otro responsable.")


def aprobar(db: Session, mov: MovimientoBodega, user: User, nota: Optional[str] = None) -> MovimientoBodega:
    """Autoriza la salida: aquí, y solo aquí, se descuenta la existencia."""
    _exigir_autoriza(mov, user)
    mov = _con_candado(db, mov)
    if mov.estado != PENDIENTE:
        raise HTTPException(409, f"El documento {mov.folio} no está pendiente de autorización.")
    hay = _existencia(db, mov.branch_id, [l.variant_id for l in mov.lineas], candado=True)
    nombres = _nombres(db, mov)
    for l in mov.lineas:
        if Decimal(l.cantidad) > hay.get(l.variant_id, CERO):
            raise HTTPException(409, (
                f"Ya no hay suficientes piezas de «{nombres.get(l.variant_id, 'el producto')}»: "
                f"quedan {_fmt(hay.get(l.variant_id, CERO))} y el documento pide {_fmt(l.cantidad)}. "
                "Recházalo o pide que lo capturen de nuevo."
            ))
    for l in sorted(mov.lineas, key=lambda x: x.variant_id):
        aplicar_ajuste(db, org_id=mov.organization_id, branch_id=mov.branch_id, variant_id=l.variant_id,
                       user_id=user.id, quantity=-Decimal(l.cantidad), reason=mov.folio,
                       notes=_nota_kardex(mov), commit=False)
    mov.estado = APROBADA
    mov.resuelto_at = datetime.now(timezone.utc)
    mov.resuelto_por_user_id = user.id
    mov.nota_resolucion = _limpio(nota)
    db.commit()
    db.refresh(mov)
    return mov


def rechazar(db: Session, mov: MovimientoBodega, user: User, nota: Optional[str]) -> MovimientoBodega:
    """No se descuenta nada y las piezas dejan de estar apartadas."""
    if not es_oficina(user):
        raise HTTPException(403, "Solo administración, dueño o gerente rechazan salidas.")
    nota = _limpio(nota)
    if not nota:
        raise HTTPException(422, "Escribe por qué se rechaza.")
    mov = _con_candado(db, mov)
    if mov.estado != PENDIENTE:
        raise HTTPException(409, f"El documento {mov.folio} no está pendiente de autorización.")
    mov.estado = RECHAZADA
    mov.resuelto_at = datetime.now(timezone.utc)
    mov.resuelto_por_user_id = user.id
    mov.nota_resolucion = nota
    db.commit()
    db.refresh(mov)
    return mov


# ── Traspaso: enviar, recibir y resolver diferencias ─────────────────────────
def enviar(db: Session, mov: MovimientoBodega, user: User) -> MovimientoBodega:
    """Sale del origen y queda en tránsito: ya no es existencia de nadie."""
    mov = _con_candado(db, mov)
    if mov.tipo != TRASPASO:
        raise HTTPException(409, "Solo un traspaso se envía.")
    _exigir_borrador(mov)
    if not opera(user, mov.branch_id):
        raise HTTPException(403, "Solo quien opera la ubicación de origen envía el traspaso.")
    _exigir_renglones(mov)
    _exigir_destino(db, mov.organization_id, mov.branch_id, mov.destino_branch_id)
    ids = [l.variant_id for l in mov.lineas]
    hay = _existencia(db, mov.branch_id, ids, candado=True)
    ya = apartado(db, mov.organization_id, mov.branch_id, ids)
    nombres = _nombres(db, mov)
    for l in mov.lineas:
        libre = hay.get(l.variant_id, CERO) - ya.get(l.variant_id, CERO)
        if Decimal(l.cantidad) > libre:
            raise HTTPException(422, (
                f"No hay suficientes piezas de «{nombres.get(l.variant_id, 'el producto')}»: "
                f"quieres enviar {_fmt(l.cantidad)} y hay {_fmt(max(libre, CERO))} disponibles."
            ))
    nota = _nota_kardex(mov)
    for l in sorted(mov.lineas, key=lambda x: x.variant_id):
        _mover(db, mov, mov.branch_id, l.variant_id, user.id, -Decimal(l.cantidad), nota)
    mov.estado = EN_TRANSITO
    mov.enviado_at = datetime.now(timezone.utc)
    mov.enviado_por_user_id = user.id
    db.commit()
    db.refresh(mov)
    return mov


def recibir(db: Session, mov: MovimientoBodega, user: User, body: Optional[RecepcionIn] = None) -> MovimientoBodega:
    """El destino cuenta lo que llegó. Entra lo contado (sin pasar de lo
    enviado); si algo no cuadra, el documento queda con diferencia y lo que
    falta o sobra no entra a ningún lado hasta que oficina lo resuelva."""
    mov = _con_candado(db, mov)
    if mov.tipo != TRASPASO or mov.estado != EN_TRANSITO:
        raise HTTPException(409, f"El documento {mov.folio} no está en tránsito.")
    if not opera(user, mov.destino_branch_id):
        raise HTTPException(403, "Solo quien opera la ubicación de destino recibe el traspaso.")
    contado = {r.linea_id: r.cantidad_recibida for r in (body.lineas if body else [])}
    if set(contado) - {l.id for l in mov.lineas}:
        raise HTTPException(422, "Hay un renglón que no es de este traspaso. Recarga el documento.")
    _existencia(db, mov.destino_branch_id, [l.variant_id for l in mov.lineas], candado=True)
    nota = _nota_kardex(mov)
    cuadra = True
    for l in sorted(mov.lineas, key=lambda x: x.variant_id):
        enviada = Decimal(l.cantidad)
        recibida = Decimal(contado.get(l.id, enviada))
        l.cantidad_recibida = recibida
        cuadra = cuadra and recibida == enviada
        _mover(db, mov, mov.destino_branch_id, l.variant_id, user.id, min(recibida, enviada), nota)
    ahora = datetime.now(timezone.utc)
    mov.recibido_at = ahora
    mov.recibido_por_user_id = user.id
    if cuadra:
        mov.estado = RECIBIDO
        mov.resuelto_at = ahora
        mov.resuelto_por_user_id = user.id
    else:
        mov.estado = CON_DIFERENCIA
    db.commit()
    db.refresh(mov)
    return mov


def resolver(db: Session, mov: MovimientoBodega, user: User, body: ResolverIn) -> MovimientoBodega:
    """Oficina aclara cada renglón que no cuadró. Faltante: merma (se da de
    baja), regreso (vuelve al origen) o error de conteo (sí llegó: entra al
    destino). Sobrante: error de conteo (sí salió de más: se descuenta del
    origen y entra al destino) o rechazo (no se reconoce: no entra)."""
    if not es_oficina(user):
        raise HTTPException(403, "Solo administración, dueño o gerente resuelven diferencias.")
    mov = _con_candado(db, mov)
    if mov.tipo != TRASPASO or mov.estado != CON_DIFERENCIA:
        raise HTTPException(409, f"El documento {mov.folio} no tiene diferencias por resolver.")
    elegida = {r.linea_id: r.resolucion for r in body.lineas}
    con_dif = [l for l in mov.lineas if Decimal(l.cantidad_recibida or 0) != Decimal(l.cantidad)]
    nombres = _nombres(db, mov)
    for l in con_dif:
        falta = Decimal(l.cantidad) - Decimal(l.cantidad_recibida or 0)
        validas = RESOLUCIONES_FALTANTE if falta > 0 else RESOLUCIONES_SOBRANTE
        if elegida.get(l.id) not in validas:
            raise HTTPException(422, f"Elige cómo se aclara «{nombres.get(l.variant_id, 'el producto')}».")
    ids = [l.variant_id for l in con_dif]
    _candado_existencias(db, [mov.branch_id, mov.destino_branch_id], ids)
    hay_origen = _existencia(db, mov.branch_id, ids)
    nota = f"{_nota_kardex(mov)} · aclaración"
    for l in sorted(con_dif, key=lambda x: x.variant_id):
        falta = Decimal(l.cantidad) - Decimal(l.cantidad_recibida or 0)
        como = elegida[l.id]
        if falta > 0 and como == RES_REGRESO:
            _mover(db, mov, mov.branch_id, l.variant_id, user.id, falta, nota)
        elif falta > 0 and como == RES_ERROR_CONTEO:
            _mover(db, mov, mov.destino_branch_id, l.variant_id, user.id, falta, nota)
        elif falta < 0 and como == RES_ERROR_CONTEO:
            sobra = -falta
            if sobra > hay_origen.get(l.variant_id, CERO):
                raise HTTPException(409, (
                    f"El origen ya no tiene {_fmt(sobra)} de «{nombres.get(l.variant_id, 'el producto')}» "
                    "para reconocer el sobrante. Recházalo o ajusta la existencia del origen."
                ))
            _mover(db, mov, mov.branch_id, l.variant_id, user.id, -sobra, nota)
            _mover(db, mov, mov.destino_branch_id, l.variant_id, user.id, sobra, nota)
        l.resolucion = como   # MERMA y RECHAZO no mueven piezas: quedan anotadas
    mov.estado = RECIBIDO
    mov.resuelto_at = datetime.now(timezone.utc)
    mov.resuelto_por_user_id = user.id
    mov.nota_resolucion = _limpio(body.nota)
    db.commit()
    db.refresh(mov)
    return mov


# ── Lecturas ─────────────────────────────────────────────────────────────────
def _fmt(valor) -> str:
    return format(Decimal(valor).normalize(), "f")


def movimiento_o_404(db: Session, user: User, org_id: int, mov_id: int) -> MovimientoBodega:
    mov = (
        db.query(MovimientoBodega)
        .filter(MovimientoBodega.id == mov_id, MovimientoBodega.organization_id == org_id)
        .first()
    )
    if mov is None or not _lo_ve(mov, user):
        raise HTTPException(404, "Documento no encontrado")
    return mov


def _lo_ve(mov: MovimientoBodega, user: User) -> bool:
    """El documento es de su ubicación, o es un traspaso ya enviado hacia ella
    (el borrador de otro no le incumbe al destino)."""
    if ve_todo(user) or (user.branch_id and mov.branch_id == user.branch_id):
        return True
    return bool(user.branch_id) and mov.tipo == TRASPASO and mov.destino_branch_id == user.branch_id \
        and mov.estado not in (BORRADOR, CANCELADA)


def _de_la_ubicacion(branch_id: int):
    """Documentos que tocan esa ubicación: los suyos y los traspasos enviados hacia ella."""
    return or_(
        MovimientoBodega.branch_id == branch_id,
        and_(MovimientoBodega.tipo == TRASPASO, MovimientoBodega.destino_branch_id == branch_id,
             MovimientoBodega.estado.notin_((BORRADOR, CANCELADA))),
    )


def _ambito(db: Session, user: User, org_id: int, branch_id: Optional[int]):
    """Filtro de sucursal de una lista: la pedida si el usuario la puede ver;
    sin pedir, todas (admin/dueño) o la propia."""
    q = db.query(MovimientoBodega).filter(MovimientoBodega.organization_id == org_id)
    if branch_id or not ve_todo(user):
        q = q.filter(_de_la_ubicacion(exigir_ubicacion(db, user, org_id, branch_id).id))
    return q


def listar(db: Session, user: User, org_id: int, *, branch_id: Optional[int] = None,
           tipo: Optional[str] = None, estado: Optional[str] = None, desde: Optional[date] = None,
           hasta: Optional[date] = None, por_recibir: bool = False, por_autorizar: bool = False,
           limit: int = 50, offset: int = 0) -> MovimientosPagina:
    """`por_recibir`: traspasos en tránsito hacia la ubicación. `por_autorizar`:
    lo que espera a oficina (salidas pendientes y traspasos con diferencia)."""
    q = _ambito(db, user, org_id, branch_id)
    if por_recibir:
        q = _por_recibir(db, user, org_id, branch_id)
    if por_autorizar:
        q = q.filter(MovimientoBodega.estado.in_((PENDIENTE, CON_DIFERENCIA)))
    if tipo:
        q = q.filter(MovimientoBodega.tipo == tipo)
    if estado:
        q = q.filter(MovimientoBodega.estado == estado)
    if desde:
        q = q.filter(dia_mx(MovimientoBodega.created_at) >= desde)
    if hasta:
        q = q.filter(dia_mx(MovimientoBodega.created_at) <= hasta)
    total = q.count()
    filas = (
        q.options(joinedload(MovimientoBodega.lineas), joinedload(MovimientoBodega.branch),
                  joinedload(MovimientoBodega.destino), joinedload(MovimientoBodega.recibido_por),
                  joinedload(MovimientoBodega.creado_por), joinedload(MovimientoBodega.resuelto_por))
        .order_by(MovimientoBodega.id.desc()).offset(offset).limit(limit).all()
    )
    return MovimientosPagina(total=total, items=[a_read(m) for m in filas])


def _por_recibir(db: Session, user: User, org_id: int, branch_id: Optional[int]):
    """Traspasos en tránsito HACIA la ubicación (o hacia cualquiera, para admin y dueño sin elegir)."""
    q = db.query(MovimientoBodega).filter(
        MovimientoBodega.organization_id == org_id, MovimientoBodega.tipo == TRASPASO,
        MovimientoBodega.estado == EN_TRANSITO,
    )
    if branch_id or not ve_todo(user):
        q = q.filter(MovimientoBodega.destino_branch_id == exigir_ubicacion(db, user, org_id, branch_id).id)
    return q


def pendientes(db: Session, user: User, org_id: int) -> Pendientes:
    """Lo que espera a alguien: traspasos por recibir (todos los roles) y, para
    oficina, salidas por autorizar y diferencias por resolver. El gerente y el
    bodeguero solo cuentan lo de su sucursal."""
    if not ve_todo(user) and not user.branch_id:
        return Pendientes(salidas_por_aprobar=0)
    por_recibir = _por_recibir(db, user, org_id, None).count()
    if not es_oficina(user):
        return Pendientes(salidas_por_aprobar=0, por_recibir=por_recibir)
    ambito = _ambito(db, user, org_id, None)
    return Pendientes(
        salidas_por_aprobar=ambito.filter(MovimientoBodega.estado == PENDIENTE).count(),
        diferencias_por_resolver=ambito.filter(MovimientoBodega.estado == CON_DIFERENCIA).count(),
        por_recibir=por_recibir,
    )


def _persona(u: Optional[User]) -> Optional[str]:
    return (u.full_name or u.username) if u else None


def _campos(m: MovimientoBodega) -> dict:
    return dict(
        id=m.id, folio=m.folio, tipo=m.tipo, estado=m.estado, branch_id=m.branch_id,
        ubicacion=m.branch.name if m.branch else "",
        destino_branch_id=m.destino_branch_id, destino=m.destino.name if m.destino else None, motivo=m.motivo, proveedor=m.proveedor, notas=m.notas,
        piezas=sum((Decimal(l.cantidad) for l in m.lineas), CERO), renglones=len(m.lineas),
        creado_por=_persona(m.creado_por), creado_por_user_id=m.creado_por_user_id,
        created_at=m.created_at, enviado_at=m.enviado_at,
        recibido_por=_persona(m.recibido_por), recibido_at=m.recibido_at,
        resuelto_por=_persona(m.resuelto_por),
        resuelto_at=m.resuelto_at, nota_resolucion=m.nota_resolucion,
    )


def a_read(m: MovimientoBodega) -> MovimientoRead:
    return MovimientoRead(**_campos(m))


def a_detalle(db: Session, m: MovimientoBodega, con_costos: bool) -> MovimientoDetalle:
    vivo = m.estado in (BORRADOR, PENDIENTE)
    hay = _existencia(db, m.branch_id, [l.variant_id for l in m.lineas]) if vivo else {}
    lineas = [
        LineaRead(
            id=l.id, variant_id=l.variant_id, nombre=_nombre(l.variant) if l.variant else "Producto eliminado",
            sku=l.variant.sku if l.variant else None, barcode=l.variant.barcode if l.variant else None,
            cantidad=l.cantidad, costo_unitario=l.costo_unitario if con_costos else None,
            existencia=hay.get(l.variant_id, CERO) if vivo else None,
            cantidad_recibida=l.cantidad_recibida, resolucion=l.resolucion,
        )
        for l in m.lineas
    ]
    return MovimientoDetalle(**_campos(m), lineas=lineas)


# ── Bitácora del día (la tarjeta de papel) ───────────────────────────────────
def bitacora(db: Session, org_id: int, ubicacion: Branch, fecha: Optional[date] = None) -> Bitacora:
    """Lo que entró y salió de la ubicación ese día (hora de México), en
    tarjetas: una por tienda con la que hubo traspaso y una por persona de
    bodega que recibió de proveedor o sacó mercancía. Solo cuenta lo que ya
    movió existencia: un borrador o una salida sin autorizar no aparecen."""
    fecha = fecha or hoy_mx()
    x = ubicacion.id
    M = MovimientoBodega
    docs = (
        db.query(M)
        .filter(M.organization_id == org_id, or_(
            # Entradas de proveedor aplicadas y salidas aprobadas aquí.
            and_(M.branch_id == x, M.estado.in_((APLICADA, APROBADA)), dia_mx(M.resuelto_at) == fecha),
            # Traspasos que salieron de aquí.
            and_(M.branch_id == x, M.tipo == TRASPASO, dia_mx(M.enviado_at) == fecha),
            # Traspasos que se recibieron aquí.
            and_(M.destino_branch_id == x, M.tipo == TRASPASO, dia_mx(M.recibido_at) == fecha),
            # Diferencias aclaradas ese día (regresos y errores de conteo mueven piezas).
            and_(M.tipo == TRASPASO, M.estado == RECIBIDO, or_(M.branch_id == x, M.destino_branch_id == x),
                 dia_mx(M.resuelto_at) == fecha),
        ))
        .options(joinedload(M.lineas).joinedload(MovimientoBodegaLinea.variant)
                 .joinedload(ProductVariant.product).joinedload(Product.brand),
                 joinedload(M.branch), joinedload(M.destino), joinedload(M.creado_por),
                 joinedload(M.resuelto_por))
        .order_by(M.id).all()
    )
    tarjetas: Dict[str, dict] = {}

    def tarjeta(clave: str, titulo: str, subtitulo: str) -> dict:
        return tarjetas.setdefault(clave, dict(clave=clave, titulo=titulo, subtitulo=subtitulo,
                                               entradas=[], salidas=[]))

    def anotar(t: dict, lado: str, m: MovimientoBodega, l: MovimientoBodegaLinea, cantidad, concepto: str) -> None:
        cantidad = Decimal(cantidad or 0)
        if cantidad > 0:
            t[lado].append(RenglonBitacora(
                movimiento_id=m.id, folio=m.folio, concepto=concepto,
                nombre=_nombre(l.variant) if l.variant else "Producto eliminado",
                sku=l.variant.sku if l.variant else None, cantidad=cantidad,
            ))

    def de_persona(u: Optional[User]) -> dict:
        return tarjeta(f"persona:{u.id if u else 0}", _persona(u) or "Sin nombre", "Personal de bodega")

    def de_sucursal(b: Optional[Branch]) -> dict:
        vende = bool(b.can_sell) if b else True
        return tarjeta(f"sucursal:{b.id if b else 0}", b.name if b else "Ubicación", "Tienda" if vende else "Bodega")

    def el_dia(momento) -> bool:
        return momento is not None and _dia_local(momento) == fecha

    for m in docs:
        if m.tipo != TRASPASO:
            if m.tipo == ENTRADA_PROVEEDOR:
                for l in m.lineas:
                    anotar(de_persona(m.resuelto_por), "entradas", m, l, l.cantidad, _nota_kardex(m))
            else:
                for l in m.lineas:
                    anotar(de_persona(m.creado_por), "salidas", m, l, l.cantidad, _nota_kardex(m))
            continue
        soy_origen = m.branch_id == x
        otra = de_sucursal(m.destino if soy_origen else m.branch)
        for l in m.lineas:
            enviada, recibida = Decimal(l.cantidad), Decimal(l.cantidad_recibida or 0)
            if soy_origen and el_dia(m.enviado_at):
                anotar(otra, "salidas", m, l, enviada, "Traspaso")
            if not soy_origen and el_dia(m.recibido_at):
                anotar(otra, "entradas", m, l, min(recibida, enviada), "Traspaso")
            if l.resolucion and m.estado == RECIBIDO and el_dia(m.resuelto_at):
                falta = enviada - recibida
                if soy_origen and l.resolucion == RES_REGRESO:
                    anotar(otra, "entradas", m, l, falta, "Regreso de traspaso")
                elif soy_origen and l.resolucion == RES_ERROR_CONTEO and falta < 0:
                    anotar(otra, "salidas", m, l, -falta, "Sobrante reconocido")
                elif not soy_origen and l.resolucion == RES_ERROR_CONTEO:
                    anotar(otra, "entradas", m, l, abs(falta), "Aclaración de traspaso")

    armadas = []
    for t in tarjetas.values():
        if not t["entradas"] and not t["salidas"]:
            continue
        armadas.append(TarjetaBitacora(
            **t, total_entradas=sum((r.cantidad for r in t["entradas"]), CERO),
            total_salidas=sum((r.cantidad for r in t["salidas"]), CERO),
        ))
    armadas.sort(key=lambda t: (t.subtitulo == "Personal de bodega", t.titulo.lower()))
    return Bitacora(
        fecha=fecha, branch_id=x, ubicacion=ubicacion.name, tarjetas=armadas,
        total_entradas=sum((t.total_entradas for t in armadas), CERO),
        total_salidas=sum((t.total_salidas for t in armadas), CERO),
    )


def _dia_local(momento: datetime) -> date:
    """Día de México de un instante (los `DateTime(timezone=True)` llegan en UTC;
    SQLite los devuelve sin zona)."""
    if momento.tzinfo is None:
        momento = momento.replace(tzinfo=timezone.utc)
    return momento.astimezone(MX).date()
