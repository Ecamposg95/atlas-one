# app/routers/sales.py
"""
MOONSHOT_ENGINE: Transaction Engine
DOMAIN: Sales / POS
STATUS: Active (MVP Critical)
"""
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse, HTMLResponse
from fastapi.templating import Jinja2Templates
import csv
import io
from sqlalchemy.orm import Session, joinedload
from sqlalchemy import func, case, or_, false as sql_false
from datetime import date, datetime, timezone, timedelta
from decimal import Decimal
from typing import Dict, Any, List, Optional

# Asegúrate de que estas importaciones coincidan con la estructura de tu proyecto
from app.core.database import get_db
import logging
from app.models import (
    ProductVariant, StockOnHand, InventoryMovement, Product, Branch,
    SalesDocument, SalesLineItem, Payment,
    User, DocumentType, DocumentStatus, MovementType,
    Customer, CustomerLedgerEntry, PaymentMethod,
    CashSession, CashSessionStatus,
    ParkedTicket,
)

logger = logging.getLogger(__name__)


def _safe_sale_items(doc) -> "List[Dict[str, Any]]":
    """Build the SalesDocumentCreated payload without ever raising.

    Previously this was an inline comprehension using ``l.variant.sku``; a single
    line whose variant relationship was null threw AttributeError, the publish was
    swallowed by ``except: pass``, and NEITHER ingredient consumption NOR the
    table-free ran — silently. Defensive access removes that landmine.
    """
    items: "List[Dict[str, Any]]" = []
    for l in (getattr(doc, "lines", None) or []):
        variant = getattr(l, "variant", None)
        vid = getattr(l, "variant_id", None)
        qty = getattr(l, "quantity", None)
        items.append({
            "variant_id": str(vid) if vid else None,
            "quantity": float(qty) if qty is not None else 0.0,
            "sku": getattr(variant, "sku", None),
        })
    return items


from app.models.returns import SaleReturn, SaleReturnItem
from app.schemas.sales import SaleCreate, SaleRead
from app.core.security import get_current_user
from app.core.security import require_rol_de_caja
# --- NUEVA IMPORTACIÓN PARA FOLIOS ---
from app.utils.folios import get_next_folio
from app.core.events import EventBus, SalesDocumentCreated # [NEW] Event Bus Integration
from app.core.tenant_context import get_current_active_organization
from app.models.organization import Organization
from app.services.tax import compute_line_tax, quantize_amount, quantize_totals, resolve_org_tax_mode
from app.services.desglose_fiscal import iva_efectivo_de_variante
from app.services.card_surcharge import calcular_comision, pct_de_organizacion
from app.models.users import Role
from app.services import metricas_ventas as mv
from app.services.ventas_cajero import es_cajero, rango_hoy_mx, rango_visible_cajero, venta_visible_para_cajero
from app.crud.products import get_variant_if_visible
try:
    from zoneinfo import ZoneInfo
except ImportError:
    from backports.zoneinfo import ZoneInfo

MX_TZ = ZoneInfo("America/Mexico_City")

from app.core.permissions import require_module, tiene_capacidad

# Máximo descuento permitido por línea para roles no-admin (CAJERO/GERENTE/etc.)
# Rechazamos ventas donde unit_price < reference_price * (1 - MAX_DISCOUNT_PCT).
# Futuro: mover a Organization settings.
MAX_DISCOUNT_PCT = Decimal("0.50")
# Cambio en efectivo a partir del cual un pago de mas de 10x se toma por dedazo.
SOBREPAGO_EFECTIVO_MINIMO = Decimal("1000")


def _is_hq_role(current_user: User) -> bool:
    """HQ roles see all branches in the org. Branch users (GERENTE, CAJERO, …)
    only their own. SUPERADMIN platform-role bypasses everything."""
    user_role_str = (
        str(current_user.role.value) if hasattr(current_user.role, 'value')
        else str(current_user.role)
    )
    if hasattr(current_user, 'platform_role'):
        p_role = (
            str(current_user.platform_role.value)
            if hasattr(current_user.platform_role, 'value')
            else str(current_user.platform_role)
        )
        if p_role == "SUPERADMIN":
            return True
    return user_role_str in ("ADMINISTRADOR", "DUEÑO")


def _assert_sale_branch_access(sale: SalesDocument, current_user: User) -> None:
    """Raise 404 if `current_user` cannot access this sale's branch.

    Returns 404 (not 403) so we don't leak existence of sales in branches the
    user has no business knowing about — a CAJERO enumerating folios should
    not be able to distinguish "exists but I'm not allowed" from "does not exist".

    Legacy compat: sales created before sale.branch_id was reliably populated
    (e.g. during 2026-Q1 migrations) may have NULL branch_id. We treat NULL as
    org-wide and let any user of the same org print/reprint — the org_id check
    in the caller already prevents cross-tenant access. This keeps reprints
    working for old folios while the new RBAC gate still blocks the cross-
    branch leak that this guard was added to fix (audit C-4).
    """
    if _is_hq_role(current_user):
        return
    if current_user.branch_id is None:
        logger.warning(
            "BRANCH_GATE_DENY: user_id=%s username=%s role=%s reason=user_branch_null sale_id=%s sale_branch_id=%s",
            getattr(current_user, "id", None),
            getattr(current_user, "username", None),
            getattr(current_user, "role", None),
            getattr(sale, "id", None),
            getattr(sale, "branch_id", None),
        )
        raise HTTPException(status_code=404, detail="Venta no encontrada")
    if sale.branch_id is None:
        logger.info(
            "BRANCH_GATE_LEGACY_PASS: sale_id=%s has NULL branch_id, allowing user_id=%s branch_id=%s",
            getattr(sale, "id", None),
            getattr(current_user, "id", None),
            current_user.branch_id,
        )
        return
    if sale.branch_id != current_user.branch_id:
        logger.warning(
            "BRANCH_GATE_DENY: user_id=%s username=%s role=%s user_branch_id=%s sale_id=%s sale_branch_id=%s reason=branch_mismatch",
            getattr(current_user, "id", None),
            getattr(current_user, "username", None),
            getattr(current_user, "role", None),
            current_user.branch_id,
            getattr(sale, "id", None),
            sale.branch_id,
        )
        raise HTTPException(status_code=404, detail="Venta no encontrada")


router = APIRouter(dependencies=[Depends(require_module("pos"))])
templates = Jinja2Templates(directory="app/templates")

@router.get("/stats")
def get_sales_stats(
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
    branch_id: Optional[int] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: int = Depends(get_current_active_organization)
):
    """KPIs del listado de ventas: total neto, tickets, ticket promedio, métodos,
    devoluciones y hora pico. Criterio único en `app/services/metricas_ventas.py`
    (antes aquí sumaban pendientes y borradores). ADMINISTRADOR/DUEÑO sin
    `branch_id` ven toda la organización; GERENTE siempre su sucursal."""
    if es_cajero(current_user):   # la cajera solo ve sus tickets de hoy, sin totales del día
        raise HTTPException(403, "Los totales del día no están disponibles para la cajera.")
    periodo = mv.periodo_de_query(start_date, end_date)      # una sola fecha = ese día; invertido = 422
    # GERENTE y demás: su sucursal (como read_sales); la elegida, de la organización.
    ambito = mv.ambito_con_eleccion(db, current_user, org_id, branch_id)
    r = mv.resumen(db, ambito, periodo)
    horas = mv.por_hora(db, ambito, periodo)
    pico = max(horas, key=lambda h: (h.tickets, -h.hora))
    return {
        "total_sales": r.neta,
        "gross_sales": r.bruta,
        "total_transactions": r.tickets,
        "average_ticket": r.ticket_promedio,
        "payment_methods": {k: m.total for k, m in mv.por_metodo(db, ambito, periodo).items()},
        "refund_count": r.devoluciones,
        "refund_total": r.devuelto,
        "peak_hour": f"{pico.hora:02d}:00" if pico.tickets > 0 else None,
    }

@router.get("", response_model=Dict[str, Any], include_in_schema=False)
@router.get("/", response_model=Dict[str, Any])
def read_sales(
    skip: int = 0,
    limit: int = 100,
    start_date: Optional[datetime] = None,
    end_date: Optional[datetime] = None,
    status: Optional[DocumentStatus] = None,
    customer_id: Optional[int] = None,
    branch_id: Optional[int] = None, # [NEW] HQ Filter
    doc_type: Optional[List[DocumentType]] = Query(None),
    folio_search: Optional[str] = Query(
        None,
        description="Busca por folio exacto, tolerante al formato: '540', 'a-540', 'A-0540'.",
    ),
    search: Optional[str] = Query(
        None, max_length=80,
        description="Texto libre: nombre del cliente, o descripción / SKU de un producto del ticket.",
    ),
    product_id: Optional[str] = Query(
        None, max_length=36,
        description="Solo tickets que llevan este producto (cualquier variante).",
    ),
    variant_id: Optional[str] = Query(
        None, max_length=36,
        description="Solo tickets que llevan esta variante (talla/color).",
    ),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: int = Depends(get_current_active_organization)
):
    # ATS-6: branch scoping — normalizar rol a string una sola vez
    user_role_str = str(current_user.role.value) if hasattr(current_user.role, 'value') else str(current_user.role)

    is_superadmin = False
    if hasattr(current_user, 'platform_role'):
        p_role = str(current_user.platform_role.value) if hasattr(current_user.platform_role, 'value') else str(current_user.platform_role)
        if p_role == "SUPERADMIN":
            is_superadmin = True

    # Roles HQ: visibilidad global (pueden filtrar por sucursal específica con branch_id)
    # GERENTE es BRANCH-scoped — solo ve su propia sucursal
    is_hq_role = is_superadmin or user_role_str in ["ADMINISTRADOR", "DUEÑO"]

    query = db.query(SalesDocument).filter(SalesDocument.organization_id == org_id)

    if is_hq_role:
        # HQ: global por defecto, o filtrado por sucursal si se especifica
        if branch_id is not None and branch_id > 0:
            query = query.filter(SalesDocument.branch_id == branch_id)
        # branch_id=None → vista global
    else:
        # Usuarios branch-scoped (GERENTE, CAJERO, VENDEDOR, etc.): siempre su sucursal
        query = query.filter(SalesDocument.branch_id == current_user.branch_id)

    if doc_type:
        query = query.filter(SalesDocument.doc_type.in_(doc_type))

    if es_cajero(current_user):
        # La cajera ve las ventas de su sucursal dentro del plazo de la tienda
        # (`organization.dias_ventas_caja`; 0 = solo hoy). Sus fechas del query
        # filtran DENTRO de ese plazo, nunca lo amplían. Los límites van en UTC
        # para que también comparen bien en SQLite.
        ini, fin = rango_visible_cajero(db, current_user)
        query = query.filter(SalesDocument.created_at >= ini.astimezone(timezone.utc),
                             SalesDocument.created_at <= fin.astimezone(timezone.utc))
    if start_date:
        if start_date.tzinfo is None:
            start_date = start_date.replace(tzinfo=MX_TZ)
        query = query.filter(SalesDocument.created_at >= start_date)
    if end_date:
        if end_date.tzinfo is None:
            end_date = end_date.replace(tzinfo=MX_TZ)
        end_date = end_date.replace(hour=23, minute=59, second=59, microsecond=999999)
        query = query.filter(SalesDocument.created_at <= end_date)
    if status is not None:
        query = query.filter(SalesDocument.status == status)
    if customer_id is not None:
        query = query.filter(SalesDocument.customer_id == customer_id)

    # Texto libre: cliente del ticket o un producto que lleve (descripción
    # congelada de la línea o SKU de la variante).
    if search is not None and search.strip():
        patron = f"%{search.strip()}%"
        from app.models.products import ProductVariant as _PV
        en_lineas = (
            db.query(SalesLineItem.id)
            .outerjoin(_PV, _PV.id == SalesLineItem.variant_id)
            .filter(
                SalesLineItem.document_id == SalesDocument.id,
                or_(SalesLineItem.description.ilike(patron), _PV.sku.ilike(patron)),
            )
            .exists()
        )
        query = query.filter(or_(SalesDocument.customer_name.ilike(patron), en_lineas))

    # Producto vendido: tickets con al menos un renglón de ese producto (o de
    # esa variante). Se combina con fechas, sucursal y estado.
    lineas_del_producto = None
    if (product_id and product_id.strip()) or (variant_id and variant_id.strip()):
        from app.models.products import ProductVariant as _PV
        lineas_del_producto = db.query(SalesLineItem).join(_PV, _PV.id == SalesLineItem.variant_id)
        if variant_id and variant_id.strip():
            lineas_del_producto = lineas_del_producto.filter(SalesLineItem.variant_id == variant_id.strip())
        if product_id and product_id.strip():
            lineas_del_producto = lineas_del_producto.filter(_PV.product_id == product_id.strip())
        query = query.filter(
            lineas_del_producto.filter(SalesLineItem.document_id == SalesDocument.id).exists()
        )

    # Devoluciones buscan un ticket exacto por folio. El POS lo muestra como
    # "A-0540" (saleLabel hace padStart(4)), y muchas veces se teclea sólo el
    # número o sin los ceros a la izquierda ("540" o "a-540"). Se extraen los
    # dígitos (los ceros a la izquierda mueren solos al convertir a int) y, si
    # además escribió serie, se filtra también por ella. Sin dígitos no hay
    # folio que buscar: se fuerza vacío en vez de ignorar el filtro y devolver
    # TODA la lista (que sería engañoso para quien está buscando un ticket).
    if folio_search is not None and folio_search.strip():
        raw = folio_search.strip()
        digits = "".join(ch for ch in raw if ch.isdigit())
        if not digits:
            query = query.filter(sql_false())
        else:
            query = query.filter(SalesDocument.folio == int(digits))
            letters = "".join(ch for ch in raw if ch.isalpha())
            if letters:
                query = query.filter(func.upper(SalesDocument.series) == letters.upper())

    # Count before adding eager-load options (joinedload inflates count)
    total = query.count()

    # Optimización: Cargar relaciones para evitar N+1 y completar el esquema
    from sqlalchemy.orm import selectinload
    query = query.options(
        joinedload(SalesDocument.lines).joinedload(SalesLineItem.variant),
        joinedload(SalesDocument.payments),
        selectinload(SalesDocument.returns).selectinload(SaleReturn.items).joinedload(SaleReturnItem.variant)
    )

    # Order by newest first
    sales = query.order_by(SalesDocument.created_at.desc()).offset(skip).limit(limit).all()

    pages = max(1, -(-total // limit)) if limit else 1
    items = [SaleRead.model_validate(s) for s in sales]
    respuesta = {"items": items, "total": total, "page": skip // limit if limit else 0, "pages": pages}
    if lineas_del_producto is not None and not es_cajero(current_user):
        respuesta["resumen_producto"] = _resumen_del_producto(db, query, lineas_del_producto)
    return respuesta


def _resumen_del_producto(db: Session, query, lineas) -> Dict[str, Any]:
    """Cuánto se vendió del producto filtrado en los tickets de `query`.

    Solo cuentan los tickets que son venta (`filtro_venta_reconocida`: sin
    canceladas, cotizaciones ni borradores) y solo los renglones del producto,
    no el ticket completo. Las piezas devueltas salen de devoluciones aprobadas
    de esos mismos renglones. La caja no lo recibe (no ve importes)."""
    from app.services.cash_reconciliation import filtro_venta_reconocida

    ids = query.filter(filtro_venta_reconocida()).with_entities(SalesDocument.id).order_by(None).subquery()
    base = lineas.filter(SalesLineItem.document_id.in_(db.query(ids.c.id)))
    piezas, importe, tickets = base.with_entities(
        func.coalesce(func.sum(SalesLineItem.quantity), 0),
        func.coalesce(func.sum(SalesLineItem.total_line), 0),
        func.count(func.distinct(SalesLineItem.document_id)),
    ).one()
    variantes = base.with_entities(SalesLineItem.variant_id).distinct().subquery()
    devueltas = (
        db.query(func.coalesce(func.sum(SaleReturnItem.quantity), 0))
        .join(SaleReturn, SaleReturn.id == SaleReturnItem.return_id)
        .filter(
            SaleReturn.status == "APPROVED",
            SaleReturn.sale_id.in_(db.query(ids.c.id)),
            SaleReturnItem.variant_id.in_(db.query(variantes.c.variant_id)),
        )
        .scalar()
    )
    dos = Decimal("0.01")
    return {
        "piezas": float(Decimal(str(piezas or 0))),
        "piezas_devueltas": float(Decimal(str(devueltas or 0))),
        "importe": float(Decimal(str(importe or 0)).quantize(dos)),
        "tickets": int(tickets or 0),
    }

def _line_description(variant, detallado: bool = False) -> str:
    """Descripcion que se CONGELA en `sales_lines.description`.

    `detallado` (la organizacion tiene `ticket_line_style = "detailed"`): el
    nombre de venta de la boutique, "Louis Vuitton · Chamarra mezclilla ·
    Talla M" (la marca primero, que es como se pide la prenda en el mostrador).

    Compacto (todas las demas tiendas): el texto de siempre -- "Playera (Rojo
    / M)", "Refresco (600ml)" o "Playera" a secas -- aunque el producto tenga
    marca o modelo. Novedades Kaory tiene sus 305 productos con la marca
    "Kaory": anteponerla en un renglon compacto de 32 letras recortaba el
    nombre real. La regla del texto vive en `variant_sale_name`.
    """
    from app.modules.products.sale_name import variant_sale_name

    producto = variant.product
    if not detallado:
        return variant_sale_name(
            None, producto.name or "", None, variant.color, variant.size, variant.variant_name,
        )
    # `brand_id` primero: sin marca no se dispara la consulta perezosa de
    # `producto.brand` por cada renglon del ticket.
    marca = producto.brand.name if (getattr(producto, "brand_id", None) and producto.brand) else None
    return variant_sale_name(
        marca, producto.name or "", getattr(producto, "model", None),
        variant.color, variant.size, variant.variant_name,
    )


def _respuesta_de_venta_existente(db: Session, sale: SalesDocument) -> Dict[str, Any]:
    """Respuesta del checkout para una venta que ya existía (reenvío idempotente).

    Misma forma que el alta normal, para que el POS no tenga que distinguir
    entre "se registró ahora" y "ya estaba registrada".
    """
    pagado = db.query(
        func.coalesce(func.sum(Payment.amount), Decimal("0"))
    ).filter(Payment.sales_document_id == sale.id).scalar() or Decimal("0")
    total = Decimal(str(sale.total_amount or 0)).quantize(Decimal("0.01"))
    return {
        "status": "success",
        "sale_id": sale.id,
        "folio": f"{sale.series}-{sale.folio}",
        "total": float(total),
        "paid": float(Decimal(str(pagado)).quantize(Decimal("0.01"))),
        "change": float(Decimal(str(sale.change_given or 0)).quantize(Decimal("0.01"))),
        "credit_debt": 0.0,
        # Comision congelada en el documento: se LEE, nunca se recalcula. Un
        # reintento del POS no puede volver a cobrarsela al cliente.
        "card_surcharge_amount": float(Decimal(str(sale.card_surcharge_amount or 0)).quantize(Decimal("0.01"))),
        "card_surcharge_pct": float(sale.card_surcharge_pct) if sale.card_surcharge_pct is not None else None,
        # Misma forma que el alta normal: el POS no distingue.
        "usd_rate": float(sale.usd_rate) if sale.usd_rate is not None else None,
        "duplicate_ignored": True,
    }


def _deuda_cargada_por_documento(
    db: Session, *, org_id: int, documento: SalesDocument, customer_id: int
) -> Decimal:
    """Cuánto de la cuenta del cliente cargó ESTE documento y sigue vivo.

    La regla vive en `app.modules.customers.services.deuda_cargada_por_documento`
    desde la auditoría del crédito (2026-10-28), porque el CRM, la cancelación
    y las devoluciones la necesitan igual; este nombre se conserva para los
    tests y lectores que ya lo conocían.
    """
    from app.modules.customers.services import deuda_cargada_por_documento
    return deuda_cargada_por_documento(
        db, org_id=org_id, documento=documento, customer_id=customer_id)


@router.get("/productos-vendidos", response_model=List[Dict[str, Any]])
def buscar_productos_vendidos(
    q: str = Query(..., min_length=2, max_length=80),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: int = Depends(get_current_active_organization),
):
    """Buscador del filtro «Producto» de Ventas: productos que aparecen en algún
    ticket, aunque hoy estén inactivos, sin habilitar en la sucursal o con la
    talla retirada (el buscador del POS los esconde, y son justo los que más se
    buscan en ventas viejas). Mismo ámbito por sucursal que `GET /sales/`:
    dueño, administrador y superadmin ven la organización; los demás, su sucursal.
    Solo lectura: no toca el cobro."""
    from sqlalchemy import select as _select
    from app.models import Brand
    from app.modules.products.sale_name import sale_name, variant_sale_name
    from app.services.metricas_ventas import ve_costos

    docs = _select(SalesDocument.id).where(SalesDocument.organization_id == org_id)
    if not ve_costos(current_user):   # misma frontera HQ que read_sales
        docs = docs.where(SalesDocument.branch_id == current_user.branch_id)
    vendidas = _select(SalesLineItem.variant_id).where(SalesLineItem.document_id.in_(docs))
    patron = f"%{q.strip()}%"
    filas = (
        db.query(Product, ProductVariant)
        .join(ProductVariant, ProductVariant.product_id == Product.id)
        .filter(
            Product.organization_id == org_id,
            ProductVariant.id.in_(vendidas),
            or_(
                Product.name.ilike(patron),
                Product.model.ilike(patron),
                ProductVariant.sku.ilike(patron),
                ProductVariant.barcode.ilike(patron),
                Product.brand_id.in_(
                    _select(Brand.id).where(Brand.organization_id == org_id, Brand.name.ilike(patron))
                ),
            ),
        )
        .order_by(Product.name, ProductVariant.created_at, ProductVariant.id)
        .limit(200)
        .all()
    )
    por_producto: Dict[str, Dict[str, Any]] = {}
    for p, v in filas:
        marca = p.brand.name if (p.brand_id and p.brand) else None
        item = por_producto.get(p.id)
        if item is None:
            if len(por_producto) >= 20:
                continue
            item = por_producto[p.id] = {
                "id": p.id, "name": p.name, "sale_name": sale_name(marca, p.name or "", p.model),
                "sku": v.sku, "is_active": bool(p.is_active), "variants": [],
            }
        item["variants"].append({
            "id": v.id, "sku": v.sku, "color": v.color, "size": v.size, "variant_name": v.variant_name,
            "sale_name": variant_sale_name(marca, p.name or "", p.model, v.color, v.size, v.variant_name),
            "retirada": v.deleted_at is not None,
        })
    return list(por_producto.values())


@router.post("", response_model=Dict[str, Any], include_in_schema=False, dependencies=[Depends(require_rol_de_caja)])
@router.post("/", response_model=Dict[str, Any], dependencies=[Depends(require_rol_de_caja)])
def create_sale(
    sale_in: SaleCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: int = Depends(get_current_active_organization)
):
    """
    Registra una nueva venta o actualiza una existente (PENDING).
    Maneja descuento de stock, créditos y pagos.
    """
    if not sale_in.items:
        raise HTTPException(status_code=400, detail="El ticket está vacío")

    # Idempotencia del checkout. El POS guarda las ventas que no pudo confirmar
    # y las reenvía con el MISMO client_uuid; si la venta sí entró y solo se
    # perdió la respuesta, aquí se devuelve la original en vez de cobrar y
    # descontar inventario por segunda vez.
    if sale_in.client_uuid:
        previa = db.query(SalesDocument).filter(
            SalesDocument.organization_id == org_id,
            SalesDocument.client_uuid == sale_in.client_uuid,
        ).first()
        if previa is not None:
            return _respuesta_de_venta_existente(db, previa)

    # --- Guard 2: Branch required for sales with payments ---
    if sale_in.payments and not current_user.branch_id:
        raise HTTPException(
            status_code=400,
            detail="Los usuarios de oficina central no pueden procesar cobros directamente. Use el módulo de ventas."
        )

    # Precio libre en caja (`branches.precio_libre_pos`): la sucursal decidio
    # que la caja pone el precio y el descuento que quiera. Ahi manda el precio
    # del carrito aunque el producto tenga precio fijo, y no aplican ni el tope
    # de descuento por renglon ni el del descuento general. Se lee una vez;
    # apagado (lo normal) todo sigue con sus topes. El mismo permiso puede
    # darse a UNA persona (`users.precio_libre_pos`, 2026-12-08) sin abrirlo a
    # toda la sucursal.
    _precio_libre = bool(getattr(current_user, "precio_libre_pos", False)) or bool(
        db.query(Branch.precio_libre_pos).filter(
            Branch.id == current_user.branch_id, Branch.organization_id == org_id,
        ).scalar()
    )

    # --- H-2 guard: rango del descuento global (0..50). >50 requiere supervisor. ---
    global_disc_pct = Decimal(str(sale_in.global_discount_pct or 0))
    _tope_global = Decimal("100") if _precio_libre else Decimal("50")
    if global_disc_pct < Decimal("0") or global_disc_pct > _tope_global:
        raise HTTPException(
            status_code=422,
            detail="Descuento global fuera de rango (0–50%). Excedentes requieren autorización."
        )

    # --- Candados de capacidad: la tienda solo cobra lo que contrató ---
    # Antes la propina se aceptaba de cualquier tienda y lo único que se miraba
    # era el signo, así que una boutique podía cobrar propina que ni siquiera
    # sale en su ticket. Se valida aquí arriba, antes de tocar inventario o
    # pagos, para que la venta se rechace sin dejar rastro a medias.
    # `requires_invoice` además entra en el cálculo de IVA de cada renglón.
    tip_amount = Decimal(str(sale_in.tip_amount or 0))
    if tip_amount < 0:
        raise HTTPException(status_code=400, detail="La propina no puede ser negativa")
    if tip_amount > 0 and not tiene_capacidad(db, org_id, "propina"):
        raise HTTPException(
            status_code=403,
            detail="Esta tienda no tiene propina habilitada.",
        )
    if sale_in.requires_invoice and not tiene_capacidad(db, org_id, "factura"):
        raise HTTPException(
            status_code=403,
            detail="Esta tienda no tiene facturación habilitada.",
        )

    # --- 0b. Cash session gate (H-5) ---
    # El efectivo es fisico y no admite excepciones de rol: si esta venta mete
    # billetes en un cajon de sucursal, tiene que haber una caja abierta que
    # responda por ellos. La exencion historica para roles HQ se conserva solo
    # para lo que NO toca el cajon (tarjeta, transferencia, credito), que es el
    # caso de back-office/migracion para el que se escribio.
    cobra_efectivo = any(
        str(getattr(p.method, "value", p.method)).upper() == "CASH"
        for p in (sale_in.payments or [])
    )
    requiere_caja = bool(current_user.branch_id) and (
        cobra_efectivo or not _is_hq_role(current_user)
    )
    if requiere_caja:
        active_session = db.query(CashSession).filter(
            CashSession.user_id == current_user.id,
            CashSession.branch_id == current_user.branch_id,
            CashSession.status == CashSessionStatus.OPEN,
        ).first()
        if not active_session:
            logger.warning(
                "BLOCKED_CHECKOUT: user_id=%s branch_id=%s pending_sale_id=%s reason=%s",
                current_user.id, current_user.branch_id, sale_in.id,
                "no_open_cash_session_cash_payment" if cobra_efectivo else "no_open_cash_session",
            )
            raise HTTPException(
                status_code=409,
                detail=(
                    "Debes abrir caja antes de cobrar en efectivo"
                    if cobra_efectivo
                    else "Debes abrir caja antes de registrar ventas"
                ),
            )

    # --- 0a. El cliente tiene que ser de ESTA organización ---
    # `customers.id` es un entero global: un id de otra org es un entero
    # válido. La única validación de pertenencia vivía en la rama de crédito,
    # así que una venta pagada de contado dejaba `sales_documents.customer_id`
    # apuntando a un cliente ajeno (fuga multi-tenant en historial y reportes
    # por cliente). Se resuelve UNA vez, arriba, para las dos ramas. A-2.
    if sale_in.customer_id:
        _cliente_valido = db.query(Customer.id).filter(
            Customer.id == sale_in.customer_id,
            Customer.organization_id == org_id,
        ).first()
        if _cliente_valido is None:
            raise HTTPException(status_code=404, detail="Cliente no encontrado en esta organización")

    # --- 0. Verificar si es una actualización de una venta existente ---
    existing_sale = None
    # Dinero ya cobrado sobre este documento antes de esta llamada (rama
    # `existing_sale`). Ver el bloque "Limpiar líneas" más abajo.
    pagos_previos = Decimal("0.00")
    deuda_previa = Decimal("0.00")
    if sale_in.id:
        # Candado al documento (A1): dos cobros simultaneos del mismo PENDING
        # leian ambos "PENDING" y revertian el stock dos veces. El segundo
        # espera aqui y relee el estatus ya confirmado por el primero. No-op
        # en SQLite. Orden global de candados: documento -> existencias (por
        # id) -> cliente.
        existing_sale = db.query(SalesDocument).filter(
            SalesDocument.id == sale_in.id,
            SalesDocument.organization_id == org_id
        ).with_for_update(of=SalesDocument).first()
        
        if existing_sale:
            # El id de una venta PENDING no es una credencial: sin este guard
            # cualquier usuario que lo conociera la "actualizaba" con su
            # carrito —cobrando en SU caja y descontando el stock de SU
            # sucursal— mientras el documento seguia diciendo que era de la
            # sucursal original. Mismo criterio (404, no 403) que el resto de
            # las rutas de venta. Auditoria C-3.
            _assert_sale_branch_access(existing_sale, current_user)
            if existing_sale.status != DocumentStatus.PENDING:
                raise HTTPException(status_code=400, detail="Solo se pueden modificar ventas con estatus PENDING")
            
            # --- REVERTIR STOCK EXISTENTE ---
            # Las filas se bloquean juntas y en orden de id antes de tocarlas
            # (A1); el `.first()` de abajo devuelve esas mismas filas ya
            # bloqueadas desde el mapa de identidad de la sesion.
            db.query(StockOnHand).filter(
                StockOnHand.variant_id.in_([l.variant_id for l in existing_sale.lines]),
                StockOnHand.branch_id == existing_sale.branch_id,
                StockOnHand.organization_id == org_id,
            ).order_by(StockOnHand.id).with_for_update().all()
            for old_line in existing_sale.lines:
                stock_old = db.query(StockOnHand).filter(
                    StockOnHand.variant_id == old_line.variant_id,
                    StockOnHand.branch_id == existing_sale.branch_id,
                    StockOnHand.organization_id == org_id
                ).first()
                if stock_old:
                    stock_old.qty_on_hand += Decimal(str(old_line.quantity))
                    # Omitimos movimiento de reversión para no ensuciar el kardex si es un update inmediato
            
            # Limpiar líneas anteriores (se recrean abajo desde `items`).
            db.query(SalesLineItem).filter(SalesLineItem.document_id == existing_sale.id).delete()

            # Los `Payment` NO se borran. Antes se borraban y se recreaban con
            # la sesión de quien cobra hoy: eso movía el efectivo de un abono
            # ya cobrado —dinero que entró físicamente a otro cajón, en un
            # turno que ya cerró y cuadró— al corte de hoy. El turno viejo
            # quedaba con sobrante fantasma y el de hoy con faltante. Un pago
            # ya cobrado no se reprocesa: se conserva tal cual, con su
            # atribución, y `sale_in.payments` son los pagos NUEVOS que se
            # suman a lo que ya llevaba el documento.
            pagos_previos = sum(
                (Decimal(str(p.amount)) for p in existing_sale.payments),
                Decimal("0.00"),
            )
            # Deuda que este documento ya le cargó al cliente: sirve para
            # ajustar el saldo por la DIFERENCIA y no volver a cargarle la
            # venta entera. Se lee del LEDGER, no de `total_amount - pagos`.
            #
            # Esa fórmula (la que usa la cancelación de venta) da por hecho que
            # todo documento PENDING ya cargó su saldo al cliente, y es falsa:
            # `app/routers/quotes.py` crea pedidos PENDING con `customer_id`
            # sin tocar `current_balance` ni el ledger. Cobrar uno de esos
            # pedidos calculaba `ajuste = 0 - deuda_previa` y le regalaba al
            # cliente un saldo a favor por el importe completo. El ledger es la
            # única bitácora de lo que un documento cargó de verdad.
            if sale_in.customer_id:
                deuda_previa = _deuda_cargada_por_documento(
                    db,
                    org_id=org_id,
                    documento=existing_sale,
                    customer_id=sale_in.customer_id,
                )

    # --- 1. Cálculos de Stock y Precios ---
    total_sale = Decimal("0.00")
    accumulated_subtotal = Decimal("0.00")
    accumulated_tax = Decimal("0.00")
    db_lines = []
    # (renglón, variante, importe cobrado con IVA sin redondear) para el
    # desglose fiscal de abajo (`aplicar_desglose`).
    lineas_fiscales = []

    # Modo de precio de la organización (neto vs. precio con IVA incluido). Se
    # resuelve una sola vez y lo consume compute_line_tax por renglón.
    # La organización se conserva en una variable porque más abajo también se
    # le lee `card_surcharge_pct`: una sola consulta, no dos.
    _org_venta = db.query(Organization).filter(Organization.id == org_id).first()
    price_includes_tax = resolve_org_tax_mode(_org_venta)

    # --- BATCH RESOLVE (perf 2026-05-07) ---
    # Antes: 4 queries × N items (variant lookup + eager re-fetch + stock + PBS).
    # Ahora: 3 queries totales (variants con eager-load + visibilidad, stock bulk, PBS bulk).
    # Para ventas de 10 items: ~40 queries → ~3-5 queries. Submit baja de 1-2s a <300ms.
    from sqlalchemy import or_, and_
    from app.models.products import ProductBranchStatus

    requested_variant_ids = [getattr(i, "variant_id", None) for i in sale_in.items if getattr(i, "variant_id", None)]
    requested_skus = [i.sku for i in sale_in.items if not getattr(i, "variant_id", None)]

    _role_str = str(current_user.role.value) if hasattr(current_user.role, "value") else str(current_user.role)
    # Paridad 1:1 con app/crud/products.py:_is_admin (audit 2026-05-07).
    # SUPERADMIN no se trata como admin aquí; si el SUPERADMIN cajea, debe
    # seguir respetando la visibilidad PBS de su sucursal igual que antes.
    _is_admin_role = _role_str in ("ADMINISTRADOR", "DUEÑO")

    vq = (
        db.query(ProductVariant)
        .options(joinedload(ProductVariant.prices), joinedload(ProductVariant.product))
        .join(Product, Product.id == ProductVariant.product_id)
        .filter(Product.organization_id == org_id)
    )
    match_filters = []
    if requested_variant_ids:
        match_filters.append(ProductVariant.id.in_(requested_variant_ids))
    if requested_skus:
        match_filters.append(ProductVariant.sku.in_(requested_skus))
    if match_filters:
        vq = vq.filter(or_(*match_filters))

    # Cashier visibility (anti-ATS-11): mismo gate que `get_variant_if_visible`,
    # pero aplicado bulk con join a PBS.
    if not _is_admin_role:
        _branch_check = db.query(Branch).filter(Branch.id == current_user.branch_id).first()
        if _branch_check is None or not _branch_check.can_sell:
            raise HTTPException(status_code=404, detail="Sucursal no autorizada para vender")
        vq = vq.filter(Product.is_active.is_(True)).join(
            ProductBranchStatus,
            and_(
                ProductBranchStatus.variant_id == ProductVariant.id,
                ProductBranchStatus.branch_id == current_user.branch_id,
                ProductBranchStatus.is_active_pos.is_(True),
            ),
        )

    variants_list = vq.all()
    variants_by_id = {v.id: v for v in variants_list}
    variants_by_sku = {v.sku: v for v in variants_list}

    # Validar resolución de cada item (preserva 404 por SKU)
    for item in sale_in.items:
        _vid = getattr(item, "variant_id", None)
        _v = variants_by_id.get(_vid) if _vid else variants_by_sku.get(item.sku)
        if not _v:
            raise HTTPException(status_code=404, detail=f"SKU '{item.sku}' no encontrado")

    _all_vids = [v.id for v in variants_list]
    # Candado de existencias (A1). Sin `FOR UPDATE`, dos cajas leian la misma
    # ultima pieza, las dos pasaban el guard de "Stock insuficiente" y la
    # existencia quedaba en negativo. Con el candado la segunda espera a que la
    # primera confirme y lee la existencia ya descontada. Siempre en orden de
    # id: dos ventas con los mismos productos en distinto orden no se
    # interbloquean. No-op en SQLite (regla de oro #7); la prueba real es
    # `scripts/prueba_concurrencia_ventas.py` contra Postgres.
    # Ojo: el candado solo garantiza dato fresco en filas que esta sesion no
    # haya leido antes SIN candado (una fila ya cargada no se refresca).
    _stocks = db.query(StockOnHand).filter(
        StockOnHand.variant_id.in_(_all_vids),
        StockOnHand.branch_id == current_user.branch_id,
        or_(StockOnHand.organization_id == org_id, StockOnHand.organization_id == None),
    ).order_by(StockOnHand.id).with_for_update().all()
    stock_by_variant = {s.variant_id: s for s in _stocks}

    _pbs_rows = db.query(ProductBranchStatus).filter(
        ProductBranchStatus.variant_id.in_(_all_vids),
        ProductBranchStatus.branch_id == current_user.branch_id,
    ).all()
    pbs_by_variant = {p.variant_id: p for p in _pbs_rows}

    for item in sale_in.items:
        # Resolver desde mapas pre-cargados (sin queries dentro del loop).
        variant_id_attr = getattr(item, "variant_id", None)
        variant = variants_by_id.get(variant_id_attr) if variant_id_attr else variants_by_sku.get(item.sku)

        # Stock pre-cargado.
        stock_record = stock_by_variant.get(variant.id)

        qty_dec = Decimal(str(item.quantity))
        # Cinturon y tirantes con `SaleItemCreate.quantity` (gt=0): una linea
        # con cantidad <= 0 nunca llega aqui desde el schema, pero este loop
        # tambien decide stock y totales y no puede confiar en que el unico
        # guard viva en Pydantic. Con un negativo, `current_stock < qty_dec`
        # es falso y `qty_on_hand -= qty_dec` SUMA inventario. Auditoria C-2.
        if qty_dec <= 0:
            raise HTTPException(
                status_code=400,
                detail=f"Cantidad invalida para '{variant.sku}': debe ser mayor a 0.",
            )
        current_stock = stock_record.qty_on_hand if stock_record else Decimal(0.0)

        if current_stock < qty_dec:
             raise HTTPException(status_code=400, detail=f"Stock insuficiente para: {variant.sku}.")

        # Precios y Escalas — branch override pre-cargado.
        branch_status = pbs_by_variant.get(variant.id)
        branch_price_override = branch_status.price_override if branch_status else None

        precio_fijo_cedido = (
            branch_price_override is not None and _precio_libre
            and item.unit_price is not None and item.unit_price > 0
        )
        if precio_fijo_cedido:
            # Sucursal con precio libre: manda el precio del carrito. El precio
            # fijo pasa a ser la referencia del tope de descuento de mas abajo.
            unit_price = item.unit_price
        elif branch_price_override is not None:
            # Precio fijo de sucursal: manda sobre el carrito y sobre los
            # escalones. Si la caja mando OTRO precio (precio libre, descuento
            # general, escalon viejo) el cobro se rechaza diciendolo: cambiarlo
            # en silencio dejaba la venta en un importe y el pago en otro
            # (A-60027: total 2400 con transferencia de 2500), o la diferencia
            # a deuda del cliente.
            if (
                item.unit_price is not None and item.unit_price > 0
                and (Decimal(str(item.unit_price)) - Decimal(str(branch_price_override))).copy_abs() > Decimal("0.01")
            ):
                _nombre_fijo = variant.product.name if (variant.product and variant.product.name) else variant.sku
                raise HTTPException(
                    status_code=422,
                    detail=(
                        f"'{_nombre_fijo}' tiene precio fijo en esta sucursal: "
                        f"${float(branch_price_override):,.2f}, y la caja mandó "
                        f"${float(item.unit_price):,.2f}. Quita el precio libre o el "
                        "descuento general, o pide al administrador activar "
                        "«Precio libre en caja» en la sucursal."
                    ),
                )
            unit_price = branch_price_override
        else:
            unit_price = variant.price
            if item.unit_price is not None and item.unit_price > 0:
                unit_price = item.unit_price
            else:
                if variant.prices:
                    applicable = sorted([p for p in variant.prices if p.min_quantity <= qty_dec], key=lambda x: x.unit_price)
                    if applicable: unit_price = applicable[0].unit_price

        unit_price = Decimal(str(unit_price))

        # --- Guard: Discount ceiling (server-side margin protection) ---
        # ADMINISTRADOR y DUEÑO pueden autorizar descuentos mayores; los demás roles
        # no pueden vender por debajo del (precio mínimo de referencia) * (1 - MAX_DISCOUNT_PCT).
        # Con precio fijo de sucursal la referencia es ESE precio (el vigente
        # ahi), mande el carrito o no: antes el guard se saltaba entero y un
        # `discount: 99` de linea sobre un precio fijo pasaba sin tope.
        # El guard mide el precio EFECTIVO (`unit_price` ya con el descuento de
        # linea aplicado), no el de catalogo: antes solo comparaba `unit_price`
        # y `item.discount` —0..100% segun el schema— se aplicaba DESPUES sin
        # mirar el rol, asi que un CAJERO regalaba el producto mandando
        # `discount: 100` con el precio de lista intacto. Auditoria C-1.
        discount_factor = Decimal(1) - Decimal(str(item.discount or 0)) / Decimal(100)
        effective_price = unit_price * discount_factor
        _role_str_discount = str(current_user.role.value) if hasattr(current_user.role, 'value') else str(current_user.role)
        if _role_str_discount not in ("ADMINISTRADOR", "DUEÑO") and not _precio_libre:
            tier_prices = [Decimal(str(p.unit_price)) for p in (variant.prices or []) if p.unit_price is not None]
            if branch_price_override is not None:
                reference_price = Decimal(str(branch_price_override))
            else:
                reference_price = min([Decimal(str(variant.price))] + tier_prices) if variant.price is not None else (min(tier_prices) if tier_prices else None)
            if reference_price is not None and effective_price < reference_price:
                min_allowed = reference_price * (Decimal(1) - MAX_DISCOUNT_PCT)
                if effective_price < min_allowed:
                    _variant_label = variant.product.name if (variant.product and variant.product.name) else variant.sku
                    raise HTTPException(
                        status_code=403,
                        detail=f"Descuento excede el límite permitido ({int(MAX_DISCOUNT_PCT*100)}%) en '{_variant_label}'. Precio mínimo permitido: ${float(min_allowed):.2f}"
                    )

        line_total = unit_price * qty_dec * discount_factor
        
        # IVA: fuente única (app/services/tax.py). Antes la fórmula vivía aquí
        # en línea y repetida en el ticket reemitido y en la devolución, cada
        # copia con su propio redondeo (auditoría Rmazh §3).
        #
        # `quantize=False` a propósito: se acumula sin redondear y se redondea
        # una sola vez al final (ver `quantize_totals` más abajo). Redondear
        # renglón por renglón corre el total unos centavos respecto del que
        # calcula el carrito del POS —`frontend/src/store/posStore.ts` suma sin
        # redondeos intermedios— y la validación de pagos de esta misma función
        # solo tolera un centavo: un carrito de cuatro renglones con descuento
        # rebotaba con 422 al cobrar con tarjeta.
        #
        # La tasa sale de `iva_efectivo_de_variante`, la misma que usa el
        # desglose fiscal: la clasificación fiscal del producto si la tiene
        # (y entonces coincide con `has_iva`/`tax_rate`, el alta lo valida),
        # si no las banderas de la variante, como siempre.
        iva = iva_efectivo_de_variante(variant)
        desglose = compute_line_tax(
            line_gross=line_total,
            tax_rate=iva.tasa_pct,
            has_iva=iva.cobra_iva,
            price_includes_tax=price_includes_tax,
            requires_invoice=bool(sale_in.requires_invoice),
            quantize=False,
        )
        accumulated_subtotal += desglose.subtotal
        accumulated_tax += desglose.tax
        total_sale += desglose.total
        line_total_gross = desglose.total

        new_line = SalesLineItem(
            variant_id=variant.id,
            # `variant_name` puede venir NULL en catalogos cargados fuera de la
            # aplicacion: sin el `or ''` la condicion era verdadera y se
            # intentaba concatenar None, tumbando el cobro con un 500.
            description=_line_description(variant, detallado=getattr(_org_venta, "ticket_line_style", "compact") == "detailed"),
            quantity=item.quantity,
            unit_price=unit_price,
            unit_cost=variant.cost,
            discount_percent=Decimal(str(item.discount or 0)),
            total_line=line_total_gross,
            organization_id=org_id
        )
        db_lines.append(new_line)
        lineas_fiscales.append((new_line, variant, line_total_gross))

        # Resta de Stock y Kardex
        if stock_record:
            qty_before = stock_record.qty_on_hand
            stock_record.qty_on_hand -= qty_dec
            db.add(InventoryMovement(
                branch_id=current_user.branch_id,
                variant_id=variant.id,
                user_id=current_user.id,
                movement_type=MovementType.SALE_OUT,
                qty_change=-qty_dec,
                qty_before=qty_before,
                qty_after=qty_before - qty_dec,
                reference=f"Venta POS ({'Update' if existing_sale else 'Nueva'})",
                organization_id=org_id
            ))

    # --- Gastro: propina ---
    # La propina se suma al total a cobrar (los pagos deben cubrir bienes + propina).
    # Se persiste por separado en tip_amount para el reporte de propinas por mesero.
    # `tip_amount` se resolvió y validó arriba, con los candados de capacidad.
    total_sale += tip_amount

    # --- 2. Análisis Financiero ---
    # Guard 0: Montos negativos en pagos nunca son válidos. Devoluciones van por /api/returns.
    if any(Decimal(str(p.amount)) < 0 for p in sale_in.payments):
        raise HTTPException(
            status_code=400,
            detail="Los montos de pago no pueden ser negativos"
        )

    # Hallazgo preexistente (revisión final): `sum()` sin valor inicial
    # devuelve `int 0` (no `Decimal`) cuando `sale_in.payments` está vacío
    # (venta a crédito puro). Eso dejaba pasar folio, descuento de stock y
    # cargo de deuda al cliente, y solo reventaba después, al commitear,
    # cuando `total_paid.quantize(...)` truena con `AttributeError` porque
    # `int` no tiene `.quantize()` — 500 después de mutar todo. `Decimal("0")`
    # como valor inicial evita el `int 0`.
    total_nuevo_paid = sum((Decimal(str(p.amount)) for p in sale_in.payments), Decimal("0"))
    # `pagos_previos` es 0 salvo en la rama `existing_sale`, donde representa
    # abonos ya cobrados que siguen vivos: cubren parte del total y no hay que
    # volver a pedirlos.
    total_paid = pagos_previos + total_nuevo_paid

    # --- Comision por pago con tarjeta (2026-09-17) ---
    # Solo existe si la organizacion la configuro Y hay al menos un pago CARD;
    # en un mixto se cobra unicamente sobre la parte que pasa por la terminal.
    # En cualquier otro caso `comision.monto` es Decimal("0.00") y
    # `total_a_cobrar` ES `total_sale`: el resto del checkout no puede
    # distinguir esta venta de una anterior a la funcion.
    #
    # La comision NO se suma a `total_amount`: se persiste aparte para no
    # inflar el reporte de ingresos ni el histórico (diseño §2, decision 6).
    comision = calcular_comision(total_sale, sale_in.payments, pct_de_organizacion(_org_venta))
    total_a_cobrar = (total_sale + comision.monto) if comision.monto > 0 else total_sale

    # Fase 1.3: cambio entregado al cliente. Se calcula al crear la venta y se
    # persiste para que el cuadre de turno NO recompute (evita drift si la
    # lógica retrospectiva cambia). Fórmula: excedente de pagos en efectivo
    # sobre lo que el efectivo realmente tenía que cubrir (descontando
    # métodos no-cash en pagos mixtos).
    cash_paid = sum(
        (Decimal(str(p.amount)) for p in sale_in.payments if p.method == PaymentMethod.CASH),
        Decimal(0),
    )
    non_cash_paid = sum(
        (Decimal(str(p.amount)) for p in sale_in.payments if p.method != PaymentMethod.CASH),
        Decimal(0),
    )
    # Lo que el efectivo de ESTA llamada tiene que cubrir: el total A COBRAR
    # (`total_a_cobrar`, no `total_sale`: si la comision de tarjeta no entrara
    # aqui, en un pago mixto el sistema le devolveria al cliente de cambio
    # exactamente el importe de la comision que le acaba de cobrar), menos lo
    # ya cobrado antes sobre este mismo documento (`pagos_previos`, > 0 solo
    # al liquidar un pedido o una venta a credito), menos los metodos no-cash
    # de este mismo cobro.
    cash_needed = max(Decimal(0), total_a_cobrar - pagos_previos - non_cash_paid)
    change_given = max(Decimal(0), cash_paid - cash_needed) if cash_paid > 0 else Decimal(0)

    # --- H-1: Server-side recompute + payment validation ---
    # `total_sale` ya está computado autoritativamente arriba (server). El monto
    # recibido del cliente NO se confía; lo recomputamos desde sale_in.payments y
    # validamos contra `total_sale` con tolerancia de centavo para absorber
    # redondeo. Un cajero malicioso/confundido no puede registrar `amount=9999`
    # para una venta de $100.
    if sale_in.payments:
        expected_total = total_a_cobrar
        tolerance = Decimal("0.01")
        # Pago insuficiente → 422, salvo que la venta tenga cliente: entonces
        # lo que falta queda a su cuenta (enganche + saldo fiado, el bloque de
        # "Crédito Cliente" de más abajo lo asienta). Hasta la auditoría del
        # crédito (2026-10-28) la única forma de fiar era `payments: []`:
        # "se lleva $3,000 y deja $500" devolvía 422.
        if total_paid < (expected_total - tolerance) and not sale_in.customer_id:
            # Con comision aplicada el total a cobrar es mayor que el del
            # carrito: el mensaje dice de donde sale la diferencia para que el
            # cajero no crea que el sistema le inventa dinero a la venta. Sin
            # comision el texto queda byte a byte como siempre.
            detalle_comision = (
                f" (incluye comisión tarjeta {float(comision.monto):.2f})"
                if comision.monto > 0 else ""
            )
            raise HTTPException(
                status_code=422,
                detail=(
                    f"Pagos insuficientes: recibido {float(total_paid):.2f} "
                    f"vs total {float(expected_total):.2f}{detalle_comision}"
                )
            )
        # Sobrepago anómalo (>10x) → 422 (subsume L-1 parcialmente). En
        # efectivo solo cuenta si ademas sobran mas de $1,000 (el billete mas
        # grande): pagar $18 con uno de $200 es normal y antes rebotaba.
        _excedente = total_paid - expected_total
        if (
            expected_total > Decimal("0") and total_paid > expected_total * Decimal("10")
            and (cash_paid == 0 or _excedente > SOBREPAGO_EFECTIVO_MINIMO)
        ):
            raise HTTPException(
                status_code=422,
                detail="Sobrepago anómalo, revisa el monto"
            )
        # Lo que NO es efectivo no da cambio: tarjeta, transferencia y vale
        # tienen que caber en lo que se debe. Antes solo se anotaba en el log
        # y la venta quedaba con un pago mayor a su total, descuadrando el
        # corte por metodo contra las ventas.
        _tope_no_efectivo = max(Decimal(0), expected_total - pagos_previos)
        # Excepcion temporal: con «Factura (IVA)» el POS todavia suma 16% a
        # todo el carrito y el servidor solo a lo que lleva IVA; rechazar ahi
        # bloquearia cobros que hoy pasan. Esas ventas siguen solo con el aviso
        # del log hasta que la pantalla calcule el IVA por renglon.
        if non_cash_paid > _tope_no_efectivo + tolerance and not sale_in.requires_invoice:
            _hay_tarjeta = any(p.method == PaymentMethod.CARD for p in sale_in.payments)
            # Con tarjeta el mensaje nombra la comision aunque sea 0: es la
            # señal con la que el POS recarga un porcentaje que quedo viejo.
            _nota_comision = (
                f" (incluye comisión tarjeta {float(comision.monto):.2f})" if _hay_tarjeta else ""
            )
            raise HTTPException(
                status_code=422,
                detail=(
                    f"El pago con tarjeta, transferencia o vale ({float(non_cash_paid):,.2f}) "
                    f"es mayor al total por cobrar ({float(_tope_no_efectivo):,.2f}){_nota_comision}. "
                    "Solo el efectivo da cambio: corrige el importe."
                ),
            )
        # Discrepancia: solo es señal cuando NO hay efectivo en el mix.
        # En México es BAU pagar con billete grande (250 → 500, 18 → 20) y el
        # cajero devuelve el cambio; eso satura logs sin aportar info. Si el
        # mix es 100% no-cash (TARJETA, TRANSFER, OTHER), el monto recibido
        # debe coincidir con el total — ahí sí es señal de fat-finger.
        has_cash = any(
            (p.method.value if hasattr(p.method, 'value') else str(p.method)).upper() == "CASH"
            for p in sale_in.payments
        )
        if not has_cash and (total_paid - expected_total).copy_abs() > tolerance:
            logger.warning(
                "PAYMENT_DISCREPANCY (no-cash): user=%s branch_id=%s sale_id=%s expected=%s received=%s methods=%s",
                current_user.username, current_user.branch_id, sale_in.id,
                expected_total, total_paid,
                [str(p.method) for p in sale_in.payments],
            )

    balance_diff = total_sale - total_paid
    remaining_debt = Decimal("0.00")
    doc_status = DocumentStatus.PAID

    if balance_diff > Decimal("0.05"):
        remaining_debt = balance_diff
        doc_status = DocumentStatus.PENDING

    # --- 2b. Nombre del cliente ---
    # El POS manda `customer_id` y no el nombre: sin esto la venta quedaba con
    # `customer_name = NULL` y el historial y el ticket decían "Público general"
    # aunque el cliente estuviera en CRM. Un nombre explícito (libre o el que
    # eligió la cajera) gana; solo se rellena cuando viene vacío.
    nombre_cliente = (sale_in.customer_name or "").strip() or None
    if nombre_cliente is None and sale_in.customer_id:
        _cli = db.query(Customer.name).filter(
            Customer.id == sale_in.customer_id,
            Customer.organization_id == org_id,
        ).first()
        if _cli and _cli[0]:
            nombre_cliente = _cli[0].strip() or None
    # `sales_documents.customer_name` es String(255): un nombre más largo
    # (libre o de CRM) reventaría el INSERT en Postgres sin este tope.
    if nombre_cliente is not None:
        nombre_cliente = nombre_cliente[:255]

    # --- 3. Guardar / Actualizar Cabecera ---
    # Redondeo a centavos UNA sola vez, ya pasada la validación de pagos, para
    # que el total que se compara contra lo que cobró el cajero sea exactamente
    # el que suma el carrito (ver `quantize=False` arriba). Antes esto lo hacía
    # de forma implícita la columna NUMERIC(10,2) al guardar.
    _totales_doc = quantize_totals(accumulated_subtotal, accumulated_tax)
    accumulated_subtotal = _totales_doc.subtotal
    accumulated_tax = _totales_doc.tax
    total_sale = quantize_amount(total_sale)  # incluye la propina

    if existing_sale:
        sales_doc = existing_sale
        sales_doc.status = doc_status
        sales_doc.customer_id = sale_in.customer_id
        sales_doc.customer_name = nombre_cliente
        sales_doc.total_amount = total_sale
        sales_doc.subtotal = accumulated_subtotal
        sales_doc.tax_amount = accumulated_tax
        sales_doc.requires_invoice = sale_in.requires_invoice
        sales_doc.change_given = change_given
        sales_doc.tip_amount = tip_amount

        # El dinero entra al cajon de HOY, no al del dia en que se abrio la
        # venta a credito. Si el turno que la abrio ya cerro, ese efectivo
        # quedaria fuera de todo corte (ver CASH_INCLUDED_STATUSES arriba: sin
        # esta reasignacion, el Payment recien creado seguiria colgado del
        # cash_session_id viejo, que puede pertenecer a una sesion ya cerrada
        # cuyo `expected` ya quedo fijo en el cierre).
        #
        # `cash_session_id_value` se resuelve SIEMPRE aqui (no solo cuando
        # doc_status == PAID): es la sesion OPEN de quien esta cobrando ahora
        # mismo, y los `Payment` que se recrean abajo (Task 3) deben llevarla
        # sin importar si esta liquidacion deja la venta en PAID o si, con un
        # abono parcial, se queda en PENDING. La reasignacion del documento
        # completo (`sales_doc.cash_session_id`) sigue condicionada a PAID,
        # sin cambios de comportamiento respecto a antes de esta tarea.
        active_cash = db.query(CashSession.id).filter(
            CashSession.user_id == current_user.id,
            CashSession.branch_id == current_user.branch_id,
            CashSession.status == CashSessionStatus.OPEN,
        ).first()
        cash_session_id_value = active_cash[0] if active_cash else None
        if doc_status == DocumentStatus.PAID and cash_session_id_value:
            sales_doc.cash_session_id = cash_session_id_value
    else:
        current_series = "A"
        next_folio = get_next_folio(db, branch_id=current_user.branch_id, series=current_series)
        # Track 1: vincular venta a sesión OPEN del cajero (si existe).
        # N PCs del mismo cajero comparten la misma sesión.
        from app.models.cash import CashSession as _CashSession, CashSessionStatus as _CSStatus
        active_cash = db.query(_CashSession.id).filter(
            _CashSession.user_id == current_user.id,
            _CashSession.branch_id == current_user.branch_id,
            _CashSession.status == _CSStatus.OPEN,
        ).first()
        cash_session_id_value = active_cash[0] if active_cash else None
        sales_doc = SalesDocument(
            id=sale_in.id, doc_type=DocumentType.INVOICE, status=doc_status,
            branch_id=current_user.branch_id, seller_id=current_user.id,
            customer_id=sale_in.customer_id, customer_name=nombre_cliente,
            total_amount=total_sale, subtotal=accumulated_subtotal,
            tax_amount=accumulated_tax, requires_invoice=sale_in.requires_invoice,
            series=current_series, folio=next_folio, organization_id=org_id,
            cash_session_id=cash_session_id_value,
            change_given=change_given,
            tip_amount=tip_amount,
            client_uuid=sale_in.client_uuid,
        )
        db.add(sales_doc)

    # Comision por pago con tarjeta: se CONGELA en el documento. La
    # reimpresion y el reenvio idempotente la leen de aqui, jamas la
    # recalculan. El porcentaje solo se guarda si la comision se aplico de
    # verdad; si no, NULL -- asi una venta en efectivo de una organizacion con
    # 3.5% configurado no arrastra un porcentaje que nunca se cobro.
    sales_doc.card_surcharge_amount = comision.monto
    sales_doc.card_surcharge_pct = comision.pct if comision.monto > 0 else None

    # Equivalente en dolares (informativo). Se congela el tipo de cambio
    # efectivo del momento para que el ticket y su reimpresion muestren el
    # mismo numero. Si Banxico, la tabla o el servicio fallan la venta se
    # cobra igual y el tipo queda en NULL (ver el try/except de abajo). NO
    # participa de ningun calculo de totales, pagos, stock ni caja.
    if getattr(sales_doc, "usd_rate", None) is None:
        from app.services.exchange_rate import tipo_vigente_o_error
        # SAVEPOINT + try/except AFUERA del `with` (a proposito, no es un
        # descuido): si Banxico esta vivo pero la tabla/consulta revienta a
        # nivel SQL (no solo un bug de Python), Postgres aborta la
        # transaccion completa. El SAVEPOINT aisla esas consultas para que
        # el fallo no contamine el resto del cobro — pero SOLO si la
        # excepcion cruza la frontera del `with`: por eso aqui se usa
        # `tipo_vigente_o_error` (que SI lanza) y NO `snapshot_usd_rate`
        # (que se traga su propio error). Si el try/except estuviera DENTRO
        # del `with`, SQLAlchemy no veria ninguna excepcion al salir y
        # emitiria RELEASE SAVEPOINT sobre una conexion ya abortada, que
        # revienta con InFailedSqlTransaction igual que sin el SAVEPOINT.
        try:
            with db.begin_nested():
                sales_doc.usd_rate = tipo_vigente_o_error(db, org_id)
        except Exception:  # noqa: BLE001 — jamas impedir un cobro
            logger.warning("USD_SNAPSHOT_FAILED org=%s", org_id, exc_info=True)
            sales_doc.usd_rate = None

    db.flush()

    # Crédito Cliente. Se mueve el saldo por la DIFERENCIA entre la deuda que
    # este documento deja ahora y la que ya le tenía cargada (0 en una venta
    # nueva y en un pedido de cotizaciones, que nunca cargó nada). Antes se
    # sumaba `remaining_debt` completo cada vez, así que reprocesar la venta
    # volvía a cargarle la deuda; y liquidarla por aquí no le abonaba nada,
    # dejándole un saldo que ya había pagado.
    #
    # Va DESPUÉS del flush —antes se calculaba junto con `remaining_debt`—
    # porque el asiento necesita `sales_doc.id`: en una venta nueva el
    # documento aún no existía y el cargo nacía con `sales_document_id=None`,
    # así que la deuda por documento no era reconstruible desde el ledger, que
    # es de donde `_deuda_cargada_por_documento` la lee.
    #
    # Quién tiene crédito lo decide la cajera en el mostrador (auditoría del
    # crédito, 2026-10-28): cualquier cliente registrado puede llevarse
    # mercancía dejando saldo. Antes esto exigía `customer.has_credit`, y un
    # cliente sin la casilla se llevaba la mercancía con la venta PENDING pero
    # SIN cargo en su cuenta: la deuda no existía en ningún lado. Hoy el cargo
    # se asienta siempre y la casilla se enciende sola, para que el CRM
    # refleje que ese cliente ya fió.
    ajuste_deuda = remaining_debt - deuda_previa
    if sale_in.customer_id and ajuste_deuda != Decimal("0.00"):
        # Fila del cliente bloqueada (M12): el cargo de una venta fiada y un
        # abono simultaneo leian el mismo saldo y uno pisaba al otro.
        from app.modules.customers.services import cliente_con_candado
        customer = cliente_con_candado(db, org_id=org_id, customer_id=sale_in.customer_id)
        if customer:
            if ajuste_deuda > 0 and not customer.has_credit:
                customer.has_credit = True
            customer.current_balance += ajuste_deuda
            db.add(CustomerLedgerEntry(
                customer_id=customer.id,
                sales_document_id=sales_doc.id,
                amount=ajuste_deuda,
                description=(
                    "Crédito por Venta" if ajuste_deuda > 0
                    else "Liquidación de venta a crédito"
                ),
                organization_id=org_id
            ))

    # --- H-2: Persist global_discount_pct (defensive write) ---
    # La columna se agrega via migrator runtime (scripts/railway_init.py); el
    # modelo ORM aún NO la declara para mantener este cambio chico. setattr la
    # ignora silenciosamente si el atributo no existe (deploy ordering safety).
    if global_disc_pct > 0:
        try:
            setattr(sales_doc, 'global_discount_pct', global_disc_pct)
        except Exception:
            pass

    # --- Gastro: atribuir la venta al mesero de la mesa (ventas por mesero) ---
    # Al cobrar una mesa, la venta viene de un parked ticket; la mesa que apunta
    # a ese ticket guarda el mesero asignado. Lo copiamos a la venta.
    if sale_in.parked_ticket_id:
        try:
            from app.modules.tables.models import DiningTable
            row = db.query(DiningTable.server_user_id).filter(
                DiningTable.current_ticket_id == sale_in.parked_ticket_id,
                DiningTable.organization_id == org_id,
            ).first()
            if row and row[0]:
                sales_doc.server_user_id = row[0]
        except Exception:
            pass

    for line in db_lines:
        line.document_id = sales_doc.id
        db.add(line)

    # Desglose fiscal de TODA venta (pida factura o no): base e IVA por
    # renglón, totales por tasa y lugar de expedición, congelados al cobrar.
    # No cambia nada de lo cobrado (app/services/desglose_fiscal.py). Es
    # aritmética pura más una lectura de la sucursal: si el cálculo fallara,
    # la venta se cobra igual y queda sin desglose (NULL), como una venta
    # anterior a la función.
    try:
        from app.services.desglose_fiscal import aplicar_desglose
        _sucursal_fiscal = db.query(Branch).filter(Branch.id == sales_doc.branch_id).first()
        aplicar_desglose(sales_doc, lineas_fiscales, branch=_sucursal_fiscal, organization=_org_venta)
    except Exception:  # noqa: BLE001 — jamás impedir un cobro
        logger.exception("DESGLOSE_FISCAL_FAILED sale=%s", sales_doc.id)

    for p in sale_in.payments:
        # ATS-9: rechazar montos negativos o cero explícito
        if p.amount < 0:
            raise HTTPException(status_code=400, detail=f"Monto de pago inválido: {p.amount}")
        if p.amount > 0:
            # Task 3: el pago nace atribuido a la caja de quien cobra
            # (`cash_session_id_value`, resuelta arriba en ambas ramas —
            # venta nueva y `existing_sale`). Si no hay sesion OPEN (venta
            # sin cajero, rol HQ exento, etc.) queda en None y el pago cae al
            # respaldo por documento (`session_sales_filter`, Task 2) —
            # retrocompatible con el comportamiento de hoy.
            db.add(Payment(
                sales_document_id=sales_doc.id, amount=p.amount, method=p.method,
                created_by_id=current_user.id, reference=p.reference, organization_id=org_id,
                cash_session_id=cash_session_id_value,
            ))

    # Vale de tienda (2026-11-24): un pago OTHER con referencia `VALE:<código>`
    # baja el saldo del vale dentro de esta misma transacción. Sin pagos con
    # vale no hace nada; si al vale no le alcanza, 400 y no se cobra.
    from app.services.vales import aplicar_vales_en_venta
    aplicar_vales_en_venta(
        db, org_id=org_id, sales_document_id=sales_doc.id,
        payments=sale_in.payments, user_id=current_user.id,
    )

    # --- M-3: Mark parked ticket as CONVERTED (atómico con la venta) ---
    # Si la venta proviene de un ticket pausado, marcamos el parked CONVERTED y
    # guardamos el FK al sale para trazabilidad. Esto evita que un doble-click o
    # back-button convierta el mismo parked en dos ventas. Se elige UPDATE en vez
    # de DELETE para preservar el audit trail (cart_json, who/when parked).
    if sale_in.parked_ticket_id and not existing_sale:
        pt = db.query(ParkedTicket).filter(
            ParkedTicket.id == sale_in.parked_ticket_id,
            ParkedTicket.organization_id == org_id,
            ParkedTicket.branch_id == current_user.branch_id,
            ParkedTicket.deleted_at == None,
        ).first()
        if pt is None:
            raise HTTPException(
                status_code=404,
                detail="Ticket pausado no encontrado o ya consumido."
            )
        # Reject if already converted (column may not exist en deploys legados →
        # getattr defensivo; ausencia se trata como 'ACTIVE').
        pt_status = getattr(pt, 'status', None) or 'ACTIVE'
        if pt_status != 'ACTIVE':
            raise HTTPException(
                status_code=410,
                detail=f"Ticket pausado en estado {pt_status}; no se puede reanudar."
            )
        try:
            setattr(pt, 'status', 'CONVERTED')
            setattr(pt, 'converted_to_sale_id', sales_doc.id)
        except Exception:
            # Si las columnas aún no existen, fallback a soft-delete.
            pt.deleted_at = datetime.now(timezone.utc)

    # Outbox transaccional: encolamos el evento DENTRO de la misma transacción que
    # la venta, así los efectos (consumo de insumos, liberar mesa, reorden de abasto)
    # nunca se pierden en silencio. Si el enqueue falla, la venta NO se bloquea.
    outbox_id = None
    try:
        outbox_id = EventBus.enqueue(db, SalesDocumentCreated(
            sales_document_id=str(sales_doc.id),
            items=_safe_sale_items(sales_doc),
        ))
    except Exception:
        logger.exception("OUTBOX_ENQUEUE_FAILED sale=%s", getattr(sales_doc, "id", None))

    # ATS-4: commit atómico — si falla, revertir todo (stock, pagos, documento, evento)
    try:
        db.commit()
        db.refresh(sales_doc)
    except Exception as exc:
        db.rollback()
        logger.error(
            "CHECKOUT_COMMIT_FAILED: user_id=%s branch_id=%s error=%s",
            current_user.id, current_user.branch_id, str(exc)
        )
        raise HTTPException(
            status_code=500,
            detail="Error al guardar la venta. No se realizó ningún cargo. Intente de nuevo."
        )

    # --- 4. Eventos y Respuesta ---
    # Entrega inmediata (baja latencia) del evento recién commiteado; el worker del
    # outbox reintenta cualquier cosa que quede pendiente. No lanza al request.
    if outbox_id:
        try:
            from app.core.outbox import drain_now
            drain_now([outbox_id])
        except Exception:
            logger.exception("OUTBOX_DRAIN_FAILED sale=%s", sales_doc.id)

    # Fase 1.4: redondeo explícito a 2 decimales antes de serializar a float.
    # Antes `float(max(0, total_paid - total_sale))` podía devolver 0.009999...
    # por imprecisión binaria; ahora `change_given` ya es Decimal cuantizado.
    change_response = change_given.quantize(Decimal("0.01"))
    return {
        "status": "success",
        "sale_id": sales_doc.id,
        "folio": f"{sales_doc.series}-{sales_doc.folio}",
        "total": float(sales_doc.total_amount.quantize(Decimal("0.01")) if sales_doc.total_amount is not None else Decimal("0.00")),
        "paid": float(total_paid.quantize(Decimal("0.01"))),
        "change": float(change_response),
        "credit_debt": float(remaining_debt.quantize(Decimal("0.01"))),
        # Comision por pago con tarjeta. 0.00 / None = no aplico. `total` de
        # arriba es SOLO mercancia; lo que el cliente pago es la suma.
        "card_surcharge_amount": float(comision.monto),
        "card_surcharge_pct": float(comision.pct) if comision.monto > 0 else None,
        # Tipo de cambio congelado en la venta. None = la organizacion no tiene
        # equivalente en dolares configurado.
        "usd_rate": float(sales_doc.usd_rate) if sales_doc.usd_rate is not None else None,
    }

# --------------------------------------------------------------------------
# 6. OBTENER DETALLE DE VENTA
# --------------------------------------------------------------------------
@router.get("/by-folio/{series}/{folio}", response_model=SaleRead)
def get_sale_by_folio(
    series: str,
    folio: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: int = Depends(get_current_active_organization)
):
    sale = db.query(SalesDocument).filter(
        SalesDocument.organization_id == org_id,
        SalesDocument.series == series,
        SalesDocument.folio == folio
    ).first()
    if not sale:
        raise HTTPException(status_code=404, detail=f"Ticket {series}-{folio} no encontrado")
    _assert_sale_branch_access(sale, current_user)
    if es_cajero(current_user) and not venta_visible_para_cajero(sale, current_user):
        raise HTTPException(status_code=404, detail="Venta no encontrada")   # la cajera solo encuentra tickets de hoy
    return sale


@router.get("/my-last", response_model=SaleRead)
def get_my_last_sale(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: int = Depends(get_current_active_organization),
):
    """Returns the most recent PAID INVOICE sale of the current user in their branch."""
    q = (
        db.query(SalesDocument)
        .options(
            joinedload(SalesDocument.lines),
            joinedload(SalesDocument.payments),
        )
        .filter(
            SalesDocument.organization_id == org_id,
            SalesDocument.seller_id == current_user.id,
            SalesDocument.status == DocumentStatus.PAID,
            SalesDocument.doc_type == DocumentType.INVOICE,
        )
    )
    if current_user.branch_id is not None:
        q = q.filter(SalesDocument.branch_id == current_user.branch_id)
    if es_cajero(current_user):   # la cajera solo reimprime tickets de hoy
        inicio, fin = rango_hoy_mx()   # en UTC para que también compare bien en SQLite
        q = q.filter(SalesDocument.created_at >= inicio.astimezone(timezone.utc),
                     SalesDocument.created_at <= fin.astimezone(timezone.utc))
    sale = q.order_by(SalesDocument.created_at.desc()).first()
    if sale is None or (es_cajero(current_user) and not venta_visible_para_cajero(sale, current_user)):
        raise HTTPException(status_code=404, detail="No tienes ventas recientes.")
    return SaleRead.model_validate(sale)


# ─────────────────────────────────────────────────────────────────────────────
# Track 2 (POS bug-fix): tickets pausados — tabla aparte, no son ventas.
# NO consumen folio. NO descuentan inventario. NO aparecen en historial.
# Hand-off entre PCs de la misma sucursal: cualquier cajero puede reanudar.
# Routes deben ir ANTES de "/{sale_id}" para que /parked no sea capturado.
# ─────────────────────────────────────────────────────────────────────────────
from app.schemas.sales import ParkedTicketCreate, ParkedTicketRead, ParkedTicketUpdate


def _parked_to_read(p: ParkedTicket) -> ParkedTicketRead:
    return ParkedTicketRead(
        id=p.id,
        branch_id=p.branch_id,
        user_id=p.user_id,
        customer_id=p.customer_id,
        cart_json=p.cart_json,
        notes=p.notes,
        parked_at=p.created_at,
        expires_at=p.expires_at,
    )


@router.post("/parked", response_model=ParkedTicketRead)
def park_ticket(
    payload: ParkedTicketCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: int = Depends(get_current_active_organization),
):
    if not current_user.branch_id:
        raise HTTPException(status_code=400, detail="Tu usuario no tiene sucursal asignada.")
    if not payload.cart_json:
        raise HTTPException(status_code=422, detail="cart_json no puede estar vacío.")

    hours = payload.expires_in_hours or 24
    expires = datetime.now(timezone.utc) + timedelta(hours=hours)
    # Hueco 6: el cliente de la cuenta pausada debe ser de esta organización.
    if payload.customer_id and db.query(Customer.id).filter(
        Customer.id == payload.customer_id, Customer.organization_id == org_id,
    ).first() is None:
        raise HTTPException(status_code=404, detail="Cliente no encontrado en esta organización")

    pt = ParkedTicket(
        organization_id=org_id,
        branch_id=current_user.branch_id,
        user_id=current_user.id,
        customer_id=payload.customer_id,
        cart_json=payload.cart_json,
        notes=payload.notes,
        expires_at=expires,
    )
    db.add(pt)
    db.commit()
    db.refresh(pt)
    return _parked_to_read(pt)


@router.get("/parked", response_model=List[ParkedTicketRead])
def list_parked_tickets(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: int = Depends(get_current_active_organization),
):
    """Lista tickets pausados de la sucursal del cajero, no expirados."""
    if not current_user.branch_id:
        return []
    now = datetime.now(timezone.utc)
    rows = db.query(ParkedTicket).filter(
        ParkedTicket.organization_id == org_id,
        ParkedTicket.branch_id == current_user.branch_id,
        ParkedTicket.deleted_at == None,
        # expires_at NULL o futuro
        ((ParkedTicket.expires_at == None) | (ParkedTicket.expires_at > now)),
    ).order_by(ParkedTicket.created_at.desc()).all()
    return [_parked_to_read(p) for p in rows]


@router.get("/parked/{parked_id}", response_model=ParkedTicketRead)
def get_parked_ticket(
    parked_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: int = Depends(get_current_active_organization),
):
    pt = db.query(ParkedTicket).filter(
        ParkedTicket.id == parked_id,
        ParkedTicket.organization_id == org_id,
        ParkedTicket.branch_id == current_user.branch_id,
        ParkedTicket.deleted_at == None,
    ).first()
    if not pt:
        raise HTTPException(status_code=404, detail="Ticket pausado no encontrado.")
    return _parked_to_read(pt)


@router.post("/parked/{parked_id}/resume", response_model=ParkedTicketRead)
def resume_parked_ticket(
    parked_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: int = Depends(get_current_active_organization),
):
    """Devuelve el cart_json para que el frontend lo cargue. NO borra el
    ticket — el cliente decide si lo descarta tras cobrar."""
    pt = db.query(ParkedTicket).filter(
        ParkedTicket.id == parked_id,
        ParkedTicket.organization_id == org_id,
        ParkedTicket.branch_id == current_user.branch_id,
        ParkedTicket.deleted_at == None,
    ).first()
    if not pt:
        raise HTTPException(status_code=404, detail="Ticket pausado no encontrado.")
    # M-3: rechazar reanudar si el ticket ya se materializó en una venta.
    pt_status = getattr(pt, 'status', None) or 'ACTIVE'
    if pt_status != 'ACTIVE':
        raise HTTPException(
            status_code=410,
            detail=f"Ticket pausado en estado {pt_status}; no se puede reanudar."
        )
    return _parked_to_read(pt)


@router.patch("/parked/{parked_id}", response_model=ParkedTicketRead)
def update_parked_ticket(
    parked_id: str,
    payload: ParkedTicketUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: int = Depends(get_current_active_organization),
):
    """Actualiza el carrito de una cuenta abierta (usado por la comanda para
    acumular platillos enviados a cocina). No consume folio ni descuenta stock.

    Contrato: last-write-wins sobre las llaves que trae `payload.cart_json`
    (típicamente `items`, que el cliente manda ya mergeado = existentes + nuevos).
    Se hace un shallow-merge de nivel superior para NO perder llaves hermanas que
    el POS guarda junto a `items` (p.ej. `requires_invoice`, `global_discount`).
    Con `cart_json.items` gana el último PATCH. La comanda manda en cambio
    `append_items`: se agregan con la fila bloqueada (`with_for_update`), así
    dos meseros sobre la misma mesa no se borran platillos."""
    if not payload.cart_json and not payload.append_items:
        raise HTTPException(status_code=422, detail="Manda cart_json o append_items.")
    pt = db.query(ParkedTicket).filter(
        ParkedTicket.id == parked_id,
        ParkedTicket.organization_id == org_id,
        ParkedTicket.branch_id == current_user.branch_id,
        ParkedTicket.deleted_at == None,
    ).with_for_update().populate_existing().first()
    if not pt:
        raise HTTPException(status_code=404, detail="Ticket pausado no encontrado.")
    pt_status = getattr(pt, 'status', None) or 'ACTIVE'
    if pt_status != 'ACTIVE':
        raise HTTPException(
            status_code=410,
            detail=f"Ticket pausado en estado {pt_status}; no se puede modificar."
        )
    # Shallow-merge: conserva llaves top-level existentes (requires_invoice,
    # global_discount…) y sobrescribe solo las que el payload trae.
    base = dict(pt.cart_json) if isinstance(pt.cart_json, dict) else {}
    base.update(payload.cart_json or {})
    if payload.append_items:
        # Con la fila bloqueada: lo que otro mesero agregó entre que esta
        # pantalla leyó la cuenta y ahora se conserva.
        actuales = base.get("items") if isinstance(base.get("items"), list) else []
        base["items"] = list(actuales) + list(payload.append_items)
    pt.cart_json = base
    if payload.notes is not None:
        pt.notes = payload.notes
    db.commit()
    db.refresh(pt)
    return _parked_to_read(pt)


@router.delete("/parked/{parked_id}")
def delete_parked_ticket(
    parked_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: int = Depends(get_current_active_organization),
):
    pt = db.query(ParkedTicket).filter(
        ParkedTicket.id == parked_id,
        ParkedTicket.organization_id == org_id,
        ParkedTicket.branch_id == current_user.branch_id,
        ParkedTicket.deleted_at == None,
    ).first()
    if not pt:
        raise HTTPException(status_code=404, detail="Ticket pausado no encontrado.")
    pt.deleted_at = datetime.now(timezone.utc)
    db.commit()
    return {"status": "deleted", "id": parked_id}


@router.get("/{sale_id}", response_model=SaleRead)
def get_sale_detail(
    sale_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: int = Depends(get_current_active_organization)
):
    sale = db.query(SalesDocument).filter(
        SalesDocument.id == sale_id,
        SalesDocument.organization_id == org_id
    ).first()
    if not sale:
        raise HTTPException(status_code=404, detail="Venta no encontrada")
    _assert_sale_branch_access(sale, current_user)
    if es_cajero(current_user) and not venta_visible_para_cajero(sale, current_user):
        raise HTTPException(status_code=404, detail="Venta no encontrada")
    return sale

@router.get("/{sale_id}/print-view", response_class=HTMLResponse)
def get_sale_print_view(
    request: Request,
    sale_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: int = Depends(get_current_active_organization)
):
    """
    Returns a print-friendly HTML view of the sale ticket.
    """
    sale = db.query(SalesDocument).filter(
        SalesDocument.id == sale_id,
        SalesDocument.organization_id == org_id
    ).options(
        joinedload(SalesDocument.lines).joinedload(SalesLineItem.variant),
        joinedload(SalesDocument.payments),
        joinedload(SalesDocument.seller)
    ).first()
    
    if not sale:
        raise HTTPException(status_code=404, detail="Venta no encontrada")
    _assert_sale_branch_access(sale, current_user)
    if es_cajero(current_user) and not venta_visible_para_cajero(sale, current_user):
        raise HTTPException(status_code=404, detail="Venta no encontrada")

    organization = db.query(Organization).filter(Organization.id == org_id).first()
    branch = db.query(Branch).filter(Branch.id == sale.branch_id).first()

    from app.models.returns import SaleReturn
    returns = db.query(SaleReturn).filter(
        SaleReturn.sale_id == sale_id,
        SaleReturn.status == "APPROVED"
    ).options(joinedload(SaleReturn.items)).all()

    # Cliente a mostrar: mismo criterio que el ticket térmico
    # (app/pos_printer.py::_build_compact_header) — "Público General" (con o sin
    # acento) no es un cliente, no se imprime. La comparación vive una sola
    # vez en `_es_publico_general`; el template solo decide si hay línea.
    from app.pos_printer import _es_publico_general
    _nombre_cliente = (sale.customer_name or "").strip()
    cliente_display = _nombre_cliente if _nombre_cliente and not _es_publico_general(_nombre_cliente) else None

    # `sales_lines.quantity` es Float y `unit_price` Numeric: multiplicarlos en
    # el template (`remaining_qty * line_price`) reventaba con TypeError y el
    # endpoint devolvía 500 para CUALQUIER venta con partidas. El casteo se
    # hace aquí, en el contexto, y no sobre el objeto ORM —asignarle un
    # Decimal a una columna Float lo dejaría sucio y el siguiente autoflush lo
    # escribiría en la base. El template itera `lineas`. Auditoría M-6.
    lineas = [
        {
            "variant_id": l.variant_id,
            "description": l.description,
            "quantity": Decimal(str(l.quantity or 0)),
            "unit_price": Decimal(str(l.unit_price or 0)),
            "total_line": Decimal(str(l.total_line or 0)),
        }
        for l in sale.lines
    ]

    # Sprint 4 (tech-debt): template movido a app/templates/print/ — KEEP-SSR
    # justificado para impresión térmica (HTML estático sin React).
    # `TemplateResponse(request, name, context)` es la firma moderna de
    # Starlette. La pineada (0.50) acepta ambas (la vieja con
    # DeprecationWarning); Starlette >= 1.0 solo esta. Se cambió para no
    # depender de la firma deprecada.
    return templates.TemplateResponse(request, "print/ticket.html", {
        "sale": sale,
        "lineas": lineas,
        "organization": organization,
        "branch": branch,
        "seller": sale.seller,
        "payments": sale.payments,
        "approved_returns": returns,
        "cliente_display": cliente_display,
    })

# --------------------------------------------------------------------------
# 7. CANCELAR VENTA (ANULACIÓN)
# --------------------------------------------------------------------------
@router.delete("/{sale_id}", dependencies=[Depends(require_rol_de_caja)])
def cancel_sale(
    sale_id: str,
    reason: str = "Cancelación directa",
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: int = Depends(get_current_active_organization)
):
    """
    Anula una venta completa. 
    1. Marca estatus como CANCELLED.
    2. Revertir Stock (Entrada por Cancelación).
    3. Si hubo crédito, revertir deuda del cliente.
    """
    # Candado al documento (A1): dos cancelaciones simultaneas leian ambas un
    # estatus distinto de CANCELLED y reponian el stock (y revertian la deuda)
    # dos veces. La segunda espera aqui y al releer ya ve CANCELLED -> 400.
    sale = db.query(SalesDocument).filter(
        SalesDocument.id == sale_id,
        SalesDocument.organization_id == org_id
    ).with_for_update(of=SalesDocument).first()
    if not sale:
        raise HTTPException(status_code=404, detail="Venta no encontrada")
    # Cancelar repone stock y revierte deuda: pesa mas que leer el detalle, que
    # ya estaba protegido. Sin esto, un cajero cancelaba ventas de cualquier
    # sucursal de la organizacion. Auditoria C-4.
    _assert_sale_branch_access(sale, current_user)

    if sale.status == DocumentStatus.CANCELLED:
        raise HTTPException(status_code=400, detail="Esta venta ya está cancelada")

    # Una venta con devolución APROBADA ya no se cancela: la devolución ya
    # reingresó esas piezas, ya sacó el dinero (salida de caja o baja de la
    # deuda) y ya neteó `total_amount`. Cancelar encima reponía TODAS las
    # líneas otra vez (existencias dobles), sacaba la venta de la venta bruta
    # mientras la devolución seguía restando (neta negativa) y dejaba la salida
    # de efectivo sin el cobro que la respaldaba. Es el espejo del R-0 de
    # `approve_return` (una venta cancelada no admite devolución): cancelación
    # y devolución son vías excluyentes. Lo que falte se devuelve por
    # Devoluciones, que sí lleva la cuenta de lo ya devuelto.
    tiene_devolucion_aprobada = db.query(SaleReturn.id).filter(
        SaleReturn.sale_id == sale.id,
        SaleReturn.status == "APPROVED",
    ).first()
    if tiene_devolucion_aprobada:
        raise HTTPException(
            status_code=409,
            detail=(
                "Esta venta ya tiene una devolución aprobada y no se puede cancelar. "
                "Para regresar el resto de los productos registra otra devolución "
                "desde Devoluciones."
            ),
        )

    # 1. Revertir Stock
    # Existencias bloqueadas juntas y en orden de id (mismo orden que el cobro)
    # para que la reposicion no pise un descuento simultaneo; el `.first()` de
    # abajo devuelve esas mismas filas ya bloqueadas.
    db.query(StockOnHand).filter(
        StockOnHand.variant_id.in_([l.variant_id for l in sale.lines]),
        StockOnHand.branch_id == sale.branch_id,
        StockOnHand.organization_id == org_id,
    ).order_by(StockOnHand.id).with_for_update().all()
    for line in sale.lines:
        variant = db.query(ProductVariant).filter(
            ProductVariant.id == line.variant_id,
            ProductVariant.organization_id == org_id
        ).first()
        if variant:
            stock_record = db.query(StockOnHand).filter(
                StockOnHand.variant_id == variant.id, 
                StockOnHand.branch_id == sale.branch_id,
                StockOnHand.organization_id == org_id
            ).first()

            if stock_record:
                qty_to_restore = Decimal(str(line.quantity)) # Asumiendo unidad base
                qty_before = stock_record.qty_on_hand
                
                # Restaurar stock
                stock_record.qty_on_hand += qty_to_restore
                
                # Registrar movimiento
                move = InventoryMovement(
                    branch_id=sale.branch_id,
                    variant_id=variant.id,
                    user_id=current_user.id,
                    movement_type=MovementType.SALE_RETURN, # O un tipo específico CANCELLATION
                    qty_change=qty_to_restore,
                    qty_before=qty_before,
                    qty_after=qty_before + qty_to_restore,
                    reference=f"Cancelación Venta #{sale.folio}",
                    notes=f"Motivo: {reason}",
                    organization_id=org_id
                )
                db.add(move)

    # 2. Revertir Deuda (si aplicó)
    # Lo que ESTE documento le carga al cliente lo dice el ledger, no
    # `total − pagos` (un pedido de cotizaciones nace PENDING sin haber
    # cargado nada). Hasta la auditoría del crédito (2026-10-28) este bloque
    # además construía el asiento con un campo que el modelo no tiene
    # (`entry_type`), así que cancelar una venta fiada tronaba con 500 y la
    # venta no se podía cancelar.
    from app.modules.customers.services import revertir_cargo_de_documento
    revertir_cargo_de_documento(
        db, org_id=org_id, documento=sale,
        descripcion=f"Cancelación Venta #{sale.folio}",
    )

    # Lo que esta venta se cobró con vale de tienda regresa al vale.
    from app.services.vales import restituir_vales_de_venta
    restituir_vales_de_venta(db, org_id=org_id, sales_document_id=sale.id, user_id=current_user.id)

    # 3. Marcar Cancelado
    prev_status = sale.status.value if hasattr(sale.status, "value") else str(sale.status)
    sale.status = DocumentStatus.CANCELLED

    # Rastro append-only de la cancelación: es la ÚNICA fuente del pivote de
    # cancelaciones (`/api/platform/reports/cancellations`). `updated_at` no
    # sirve —cualquier UPDATE masivo lo pisa— y el estatus CANCELLED solo
    # dice que pasó, no cuándo ni quién. `audit_cash_event` escribe dentro de
    # un SAVEPOINT y no propaga: si el insert falla, se deshace solo él y el
    # `db.commit()` de abajo confirma igual la cancelación.
    from app.services.cash_audit import audit_cash_event
    from app.models.cash_audit import CashAuditEvent
    audit_cash_event(
        db,
        event_type=CashAuditEvent.SALE_CANCELLED,
        organization_id=org_id,
        session_id=sale.cash_session_id,
        branch_id=sale.branch_id,
        user_id=current_user.id,
        amount=sale.total_amount,
        related_table="sales_documents",
        related_id=sale.id,
        payload={
            "reason": reason,
            "prev_status": prev_status,
            "folio": sale.folio,
        },
    )

    db.commit()
    return {"message": "Venta cancelada exitosamente", "sale_id": sale.id}

# --------------------------------------------------------------------------
# 8. REEMBOLSO / DEVOLUCIÓN (NUEVO)
# --------------------------------------------------------------------------
@router.post("/{sale_id}/refund")
def refund_sale(
    # Los ids de venta son UUID (String(36)): con `int` FastAPI rechazaba
    # cualquier id real con 422 antes de entrar al handler. Auditoria B-1.
    sale_id: str,
    amount: Decimal = None, # Opcional: Monto parcial. Si es nulo, total.
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: int = Depends(get_current_active_organization)
):
    """
    Genera una devolución monetaria o nota de crédito.
    Por ahora, lo implementaremos como una 'Nota de Reembolso' simple.
    """
    sale = db.query(SalesDocument).filter(
        SalesDocument.id == sale_id,
        SalesDocument.organization_id == org_id
    ).first()
    if not sale:
        raise HTTPException(status_code=404, detail="Venta no encontrada")
    
    # Lógica simplificada: Solo marcar reembolso si está pagada
    # Implementación completa requiere modelo de "Devoluciones" (Returns) separado.
    # Por ahora solo modificamos estado o notas.
    return {"message": "Funcionalidad de reembolso parcial en construcción"}


@router.get("/export/csv")
def export_sales_csv(
    start_date: Optional[datetime] = None,
    end_date: Optional[datetime] = None,
    status: Optional[DocumentStatus] = None,
    doc_type: Optional[List[DocumentType]] = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: int = Depends(get_current_active_organization)
):
    # La cajera no exporta: el CSV trae el historial y los totales del día.
    if es_cajero(current_user):
        raise HTTPException(status_code=403, detail="La exportación de ventas no está disponible para la cajera.")
    # 0. Debug Check
    print(f"DEBUG_CSV_EXPORT: org_id={org_id}, user={current_user.username}")
    """
    Exporta el reporte de ventas a CSV compatible con Excel.
    """
    # 1. Construir Query (Misma lógica que read_sales pero sin paginación)
    query = db.query(SalesDocument).filter(
        SalesDocument.organization_id == org_id
    )

    # Branch scoping — HQ ve todo, branch users solo su sucursal.
    if not _is_hq_role(current_user):
        if current_user.branch_id is None:
            raise HTTPException(status_code=403, detail="Sin acceso a exportación de ventas.")
        query = query.filter(SalesDocument.branch_id == current_user.branch_id)

    if doc_type:
        query = query.filter(SalesDocument.doc_type.in_(doc_type))
    
    # Optimización: Cargar relaciones necesarias
    query = query.options(
        joinedload(SalesDocument.payments),
        joinedload(SalesDocument.seller)
    )

    if start_date:
        query = query.filter(SalesDocument.created_at >= start_date)
    if end_date:
        if end_date.tzinfo is None:
            end_date = end_date.replace(tzinfo=MX_TZ)
        end_date = end_date.replace(hour=23, minute=59, second=59, microsecond=999999)
        query = query.filter(SalesDocument.created_at <= end_date)
    if status is not None:
        query = query.filter(SalesDocument.status == status)

    sales = query.order_by(SalesDocument.created_at.desc()).all()

    # 2. Generar CSV en memoria
    output = io.StringIO()
    writer = csv.writer(output)
    
    # Encabezados (BOM para que Excel reconozca UTF-8 correctamente)
    output.write(u'\ufeff') 
    writer.writerow([
        "Folio", "Fecha", "Hora", "Cliente", "Total",
        # `Total` es SOLO mercancia (ver el diseño §2): sin estas dos columnas
        # el CSV no explicaria por que el corte del dia suma mas.
        "Comisión tarjeta", "Total cobrado",
        "Estatus", "Método Pago", "Vendedor", "Notas",
    ])

    # Mapa de traducción
    METHOD_MAP = {
        "CASH": "Efectivo",
        "CARD": "Tarjeta",
        "TRANSFER": "Transferencia",
        "CHECK": "Cheque",
        "STORE_CREDIT": "Crédito Tienda",
        "OTHER": "Otro"
    }

    # Timezone handling
    try:
        from zoneinfo import ZoneInfo
    except ImportError:
        from backports.zoneinfo import ZoneInfo
    MX_TZ = ZoneInfo("America/Mexico_City")

    for sale in sales:
        # Timezone Conversion
        dt = sale.created_at
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        local_dt = dt.astimezone(MX_TZ)

        # Formatear datos
        folio = f"{sale.series or ''}-{sale.folio}"
        fecha = local_dt.strftime("%Y-%m-%d")
        hora = local_dt.strftime("%H:%M:%S")
        cliente = sale.customer_name or "Público General"
        total = f"{sale.total_amount:.2f}"
        comision_dec = Decimal(str(sale.card_surcharge_amount or 0))
        comision = f"{comision_dec:.2f}"
        total_cobrado = f"{Decimal(str(sale.total_amount or 0)) + comision_dec:.2f}"
        estatus = sale.status.value
        
        # Método de pago (Concatenar si hay múltiples)
        methods = []
        references = []
        
        for p in sale.payments:
            # Traducir método
            m_str = p.method.value if hasattr(p.method, 'value') else str(p.method)
            methods.append(METHOD_MAP.get(m_str, m_str))
            
            # Recopilar referencias (autorizaciones)
            if p.reference:
                references.append(f"{METHOD_MAP.get(m_str, m_str)[:3]}:{p.reference}")

        metodo_pago = ", ".join(set(methods)) if methods else "N/A"
        
        vendedor = sale.seller.username if sale.seller else "N/A"
        
        # Notas incluye las referencias de pago
        notas = " / ".join(references)
        
        writer.writerow([folio, fecha, hora, cliente, total, comision, total_cobrado,
                         estatus, metodo_pago, vendedor, notas])

    output.seek(0)
    
    # 3. Retornar StreamingResponse
    filename = f"Ventas_Corte_{datetime.now().strftime('%Y%m%d_%H%M')}.csv"
    
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename={filename}"}
    )


# Parked-ticket routes were moved above /{sale_id} (around line 551) so
# /api/sales/parked is not captured by the sale-id parameter route.
# See block immediately above @router.get("/{sale_id}", ...).
