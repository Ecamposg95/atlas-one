"""Corte por adeudo (megaplan cobro, fase 3, 2026-12-21).

Con la fecha de corte de cada suscripción, una revisión diaria:

1. genera el cargo de cada periodo que ya empezó (idempotente; quien debe dos
   meses tiene dos cargos; a una suspendida no se le acumulan más);
2. mide el atraso de cada tienda (días desde el vencimiento más viejo sin pagar);
3. pasada la gracia, la tienda queda «por suspender». Solo se suspende sola si
   `ATLAS_SUSPENSION_AUTOMATICA=1`; por omisión la decisión es de plataforma
   (un toque en `/platform/suscripciones`).

Al registrar el pago que la deja sin atraso mayor a la gracia, una tienda suspendida POR ADEUDO
(`organization.suspension_origen == "adeudo"`) se reactiva sola. Una suspendida
a mano por otro motivo, o por un incidente, no.

Nunca se suspende: cortesía, precio pactado 0, sin suscripción, archivadas.

Fase 4 (2026-12-22), cobranza a la vista:
- prórroga (`suscripciones.prorroga_hasta`): hasta ese día la tienda no pasa a
  «por suspender» aunque se le acabe la gracia; se suelta sola al ponerse al corriente;
- `resumen()`: cuánto vence esta semana, cuánto está vencido, cuánto deben las
  suspendidas y cuánto se cobró en el mes;
- la víspera del día en que procede suspender, la revisión deja una alerta en
  `/platform/alerts` (`kind = corte_adeudo`), que se resuelve sola al pagar.
Nada de aquí hace commit: lo confirma quien llama.
"""
from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Dict, List, Optional

from sqlalchemy.orm import Session

from app.models.organization import Organization
from app.models.platform import PlatformAlert, PlatformAuditLog
from app.modules.suscripciones import services
from app.modules.suscripciones.models import (
    CORTESIA, PENDIENTE, SUSPENDIDA as SUS_SUSPENDIDA, CargoSuscripcion, PagoSuscripcion, Suscripcion,
)
from app.services import suspension

logger = logging.getLogger(__name__)

DIAS_DE_GRACIA_POR_OMISION = 5

# Situación de una tienda frente al corte.
AL_CORRIENTE = "al_corriente"
EN_GRACIA = "en_gracia"          # ya venció, aún dentro de la gracia
EN_PRORROGA = "en_prorroga"      # ya venció y plataforma le dio hasta una fecha
POR_SUSPENDER = "por_suspender"  # pasó la gracia y sigue activa
SUSPENDIDA = "suspendida"        # ya está suspendida (por lo que sea)
EXENTA = "exenta"                # cortesía, precio 0 o archivada
CON_ADEUDO_ACTIVO = (EN_GRACIA, EN_PRORROGA, POR_SUSPENDER)  # deben y siguen entrando

MAX_DIAS_PRORROGA = 60
MAX_PERIODOS_ATRASADOS = 12       # tope de cargos que una corrida pone al día por tienda
DIAS_PROXIMOS = 7                # «vence esta semana»
ALERTA_CORTE = "corte_adeudo"    # platform_alert.kind


def dias_de_gracia() -> int:
    try:
        return max(0, int(os.getenv("ATLAS_DIAS_GRACIA", DIAS_DE_GRACIA_POR_OMISION)))
    except ValueError:
        return DIAS_DE_GRACIA_POR_OMISION


def suspension_automatica() -> bool:
    return os.getenv("ATLAS_SUSPENSION_AUTOMATICA", "").strip().lower() in ("1", "true", "si", "sí", "on")


def vencido_desde(sus: Suscripcion, pendientes: List[CargoSuscripcion], hoy: date) -> Optional[date]:
    """Fecha del vencimiento más viejo sin pagar, o None si no debe nada vencido.

    Con cargos pendientes mandan sus vencimientos; sin ellos, la próxima
    renovación (ya pasó y nadie ha cobrado ese periodo). Misma lectura que
    `services.calcular_estado`. Exentas → None."""
    if sus.estado == CORTESIA or services._dinero(sus.precio_mxn) <= 0:
        return None
    vencimientos = [c.vence_el for c in pendientes if c.estado == PENDIENTE]
    if vencimientos:
        primero = min(vencimientos)
        return primero if primero < hoy else None
    return sus.proxima_renovacion if sus.proxima_renovacion < hoy else None


@dataclass
class FilaCorte:
    organizacion: Organization
    suscripcion: Suscripcion
    situacion: str
    dias_atraso: int
    vencido_desde: Optional[date]
    suspende_el: Optional[date]     # primer día en que ya procede suspender
    saldo_vencido: Decimal
    prorroga_hasta: Optional[date] = None
    proximo_vencimiento: Optional[date] = None  # lo siguiente que vence (hoy o después)
    importe_proximo: Decimal = services.CERO


def _fila(org: Organization, sus: Suscripcion, pendientes: List[CargoSuscripcion], hoy: date, gracia: int) -> FilaCorte:
    desde = vencido_desde(sus, pendientes, hoy)
    dias = (hoy - desde).days if desde else 0
    saldo = sum((services.saldo_de(c) for c in pendientes if c.vence_el < hoy), services.CERO)
    if desde and saldo <= 0:
        # Venció la renovación y aún no hay cargo: se debe el periodo completo.
        saldo = services._dinero(sus.precio_mxn)
    prorroga = getattr(sus, "prorroga_hasta", None)
    suspende_el = None
    por_prorroga = False
    if desde:
        suspende_el = desde + timedelta(days=gracia + 1)
        if prorroga and prorroga + timedelta(days=1) > suspende_el:
            suspende_el = prorroga + timedelta(days=1)
            por_prorroga = True
    exenta = not org.is_active or sus.estado == CORTESIA or services._dinero(sus.precio_mxn) <= 0
    if org.status == suspension.SUSPENDIDA:
        situacion = SUSPENDIDA
    elif exenta:
        situacion = EXENTA
    elif not desde:
        situacion = AL_CORRIENTE
    elif hoy >= suspende_el:
        situacion = POR_SUSPENDER
    elif por_prorroga and dias > gracia:
        situacion = EN_PRORROGA
    else:
        situacion = EN_GRACIA

    # Lo siguiente por vencer: el cargo pendiente más próximo o, sin cargo, la renovación.
    proximo, importe = None, services.CERO
    if not exenta:
        futuros = [c for c in pendientes if c.estado == PENDIENTE and c.vence_el >= hoy]
        if futuros:
            proximo = min(c.vence_el for c in futuros)
            importe = sum((services.saldo_de(c) for c in futuros if c.vence_el == proximo), services.CERO)
        elif sus.proxima_renovacion >= hoy:
            proximo, importe = sus.proxima_renovacion, services._dinero(sus.precio_mxn)
    return FilaCorte(org, sus, situacion, dias, desde, suspende_el, saldo, prorroga, proximo, importe)


def _pendientes_por_org(db: Session) -> Dict[int, List[CargoSuscripcion]]:
    mapa: Dict[int, List[CargoSuscripcion]] = {}
    for c in db.query(CargoSuscripcion).filter(CargoSuscripcion.estado == PENDIENTE).all():
        mapa.setdefault(c.organization_id, []).append(c)
    return mapa


def tablero(db: Session, hoy: Optional[date] = None) -> List[FilaCorte]:
    """Todas las suscripciones con su situación frente al corte, las más atrasadas primero."""
    hoy = hoy or services.hoy_mx()
    gracia = dias_de_gracia()
    pendientes = _pendientes_por_org(db)
    pares = (
        db.query(Suscripcion, Organization)
        .join(Organization, Organization.id == Suscripcion.organization_id)
        .all()
    )
    filas = [_fila(org, sus, pendientes.get(org.id, []), hoy, gracia) for sus, org in pares]
    filas.sort(key=lambda f: (-f.dias_atraso, f.organizacion.name or ""))
    return filas


def fila_de(db: Session, org: Organization, hoy: Optional[date] = None) -> Optional[FilaCorte]:
    sus = services.obtener(db, org.id)
    if sus is None:
        return None
    hoy = hoy or services.hoy_mx()
    pendientes = [c for c in services.cargos_de(db, org.id) if c.estado == PENDIENTE]
    return _fila(org, sus, pendientes, hoy, dias_de_gracia())


def _bitacora_org(db: Session, actor_id: Optional[int], accion: str, org: Organization, detalle: dict) -> None:
    db.add(PlatformAuditLog(
        actor_user_id=actor_id, action=accion, entity_type="ORGANIZATION", entity_id=str(org.id),
        payload=json.dumps({"name": org.name, **detalle}, default=str, ensure_ascii=False),
    ))


def motivo_por_adeudo(fila: FilaCorte) -> str:
    desde = fila.vencido_desde.strftime("%d/%m/%Y") if fila.vencido_desde else ""
    return (
        f"Tu mensualidad de Atlas ONE venció el {desde} y no hemos recibido tu pago. "
        "Regulariza tu pago para reactivar la cuenta."
    )


def suspender_por_adeudo(db: Session, fila: FilaCorte, actor_id: Optional[int], *, automatico: bool) -> None:
    org = fila.organizacion
    fila.suscripcion.prorroga_hasta = None  # suspender a mano termina la prórroga
    suspension.suspender(org, motivo_por_adeudo(fila), origen=suspension.ORIGEN_ADEUDO)
    _bitacora_org(db, actor_id, "SUSPEND_ORGANIZATION", org, {
        "motivo": org.suspension_motivo, "origen": suspension.ORIGEN_ADEUDO,
        "automatico": automatico, "dias_atraso": fila.dias_atraso, "saldo_vencido": str(fila.saldo_vencido),
    })


def reactivar_si_ya_pago(
    db: Session, org: Organization, actor_id: Optional[int], hoy: Optional[date] = None, *, causa: str = "por_pago",
) -> bool:
    """Tras un pago (o cancelar un cargo, o dar prórroga): si la tienda estaba
    suspendida POR ADEUDO y ya no procede tenerla fuera (lo vencido no pasa de
    la gracia, o tiene prórroga vigente), se reactiva.
    (Quien paga noviembre el 21 de diciembre ya debe diciembre por un día: eso
    es gracia, no motivo para seguir fuera.) Devuelve si la reactivó.

    De paso suelta la prórroga de quien quedó sin nada vencido: era para ESE
    adeudo, no un escudo para el mes siguiente."""
    db.flush()
    hoy = hoy or services.hoy_mx()
    fila = fila_de(db, org, hoy)
    if fila is not None and fila.vencido_desde is None and fila.prorroga_hasta is not None:
        fila.suscripcion.prorroga_hasta = None
    if org.status != suspension.SUSPENDIDA or not org.is_active:
        return False
    if getattr(org, "suspension_origen", None) != suspension.ORIGEN_ADEUDO:
        return False
    if fila is None or (fila.vencido_desde is not None and hoy >= fila.suspende_el):
        return False
    suspension.reactivar(org)
    _bitacora_org(db, actor_id, "ACTIVATE_ORGANIZATION", org, {causa: True})
    return True


def dar_prorroga(
    db: Session, org: Organization, hasta: Optional[date], actor_id: Optional[int], hoy: Optional[date] = None,
) -> FilaCorte:
    """Plataforma le da a la tienda hasta `hasta` (inclusive) para pagar; None la quita.

    Solo tiene sentido con adeudo vencido. Si la tienda estaba suspendida por
    adeudo, la prórroga la reactiva."""
    hoy = hoy or services.hoy_mx()
    fila = fila_de(db, org, hoy)
    if fila is None:
        raise services.ErrorSuscripcion("Esta organización no tiene suscripción.", 404)
    if hasta is not None:
        if fila.situacion == EXENTA:
            raise services.ErrorSuscripcion("La organización está archivada o exenta de cobro.", 409)
        if fila.vencido_desde is None:
            raise services.ErrorSuscripcion("Esta organización no tiene adeudo vencido: no hay nada que prorrogar.", 409)
        if hasta < hoy:
            raise services.ErrorSuscripcion("La prórroga no puede terminar en una fecha que ya pasó.")
        if hasta > hoy + timedelta(days=MAX_DIAS_PRORROGA):
            raise services.ErrorSuscripcion(f"La prórroga no puede pasar de {MAX_DIAS_PRORROGA} días.")
    antes = fila.prorroga_hasta
    fila.suscripcion.prorroga_hasta = hasta
    _bitacora_org(db, actor_id, "SUSCRIPCION_PRORROGA", org, {
        "hasta": hasta, "antes": antes, "dias_atraso": fila.dias_atraso, "saldo_vencido": str(fila.saldo_vencido),
    })
    if hasta is not None:
        reactivar_si_ya_pago(db, org, actor_id, hoy, causa="por_prorroga")
    db.flush()
    return fila_de(db, org, hoy)


@dataclass
class ResultadoRevision:
    cargos_generados: int = 0
    suspendidas: int = 0
    por_suspender: int = 0
    en_gracia: int = 0
    en_prorroga: int = 0
    avisos: int = 0  # alertas de víspera creadas en esta corrida


def revision_diaria(db: Session, hoy: Optional[date] = None, actor_id: Optional[int] = None) -> ResultadoRevision:
    """Lo que corre cada día (y el botón «Revisar ahora»). Idempotente."""
    hoy = hoy or services.hoy_mx()
    res = ResultadoRevision()

    # 1. Cargo del periodo cuando llega la renovación.
    for sus in db.query(Suscripcion).all():
        if sus.estado in (CORTESIA, SUS_SUSPENDIDA) or services._dinero(sus.precio_mxn) <= 0:
            continue
        if sus.proxima_renovacion > hoy:
            continue
        org = db.query(Organization).filter(Organization.id == sus.organization_id).first()
        if org is None or not org.is_active:
            continue
        # Un cargo por cada periodo ya transcurrido (la renovación solo avanza
        # al pagar: sin esto, quien debe dos meses aparecería debiendo uno).
        # A una suspendida solo se le carga el periodo en que se quedó: no
        # acumula meses de un servicio que no tuvo.
        periodo = sus.proxima_renovacion
        tope = 1 if org.status == suspension.SUSPENDIDA else MAX_PERIODOS_ATRASADOS
        for _ in range(tope):
            if periodo > hoy:
                break
            # Si el periodo ya tiene cargo (aunque esté cancelado) no se toca:
            # `generar_cargo` reabriría uno cancelado a mano.
            ya_hay = db.query(CargoSuscripcion.id).filter(
                CargoSuscripcion.organization_id == sus.organization_id,
                CargoSuscripcion.periodo_desde == periodo,
            ).first()
            if not ya_hay:
                try:
                    _, creado = services.generar_cargo(db, sus, actor_id, periodo_desde=periodo, hoy=hoy)
                except services.ErrorSuscripcion as e:
                    logger.warning("CORTE: no se pudo generar el cargo de la org %s: %s", sus.organization_id, e)
                    break
                if creado:
                    res.cargos_generados += 1
            periodo = services.siguiente_corte(periodo, sus.periodicidad, sus.dia_corte)
    db.flush()

    # 2. Situación y, si está encendida, suspensión automática.
    auto = suspension_automatica()
    filas = tablero(db, hoy)
    res.avisos = _alertas_de_vispera(db, filas, hoy, auto)
    for fila in filas:
        if fila.situacion == EN_GRACIA:
            res.en_gracia += 1
        elif fila.situacion == EN_PRORROGA:
            res.en_prorroga += 1
        elif fila.situacion == POR_SUSPENDER:
            if auto:
                suspender_por_adeudo(db, fila, actor_id, automatico=True)
                res.suspendidas += 1
            else:
                res.por_suspender += 1
    return res


def _alertas_de_vispera(db: Session, filas: List[FilaCorte], hoy: date, automatica: bool) -> int:
    """Un día antes de que proceda suspender, deja una alerta en la bandeja de
    plataforma. Una por tienda y fecha; al pagar (o al suspenderla) se resuelve."""
    manana = hoy + timedelta(days=1)
    ahora = datetime.now(timezone.utc)
    abiertas: Dict[int, PlatformAlert] = {
        a.organization_id: a
        for a in db.query(PlatformAlert).filter(
            PlatformAlert.kind == ALERTA_CORTE, PlatformAlert.resolved_at.is_(None),
        ).all()
    }
    creadas = 0
    for f in filas:
        abierta = abiertas.get(f.organizacion.id)
        if f.situacion not in CON_ADEUDO_ACTIVO:
            if abierta is not None:
                abierta.resolved_at = ahora
            continue
        if f.suspende_el != manana:
            continue
        fecha = f.suspende_el.isoformat()
        if abierta is not None:
            try:
                misma = json.loads(abierta.detail or "{}").get("suspende_el") == fecha
            except ValueError:
                misma = False
            if misma:
                continue
            abierta.resolved_at = ahora  # era de otra fecha (p. ej. antes de una prórroga)
        nombre = f.organizacion.name
        db.add(PlatformAlert(
            organization_id=f.organizacion.id, severity="warning", kind=ALERTA_CORTE,
            first_seen=ahora,  # explícito: el now() de Postgres es el de la transacción
            title=(f"Mañana se suspende sola «{nombre}» por adeudo" if automatica
                   else f"Mañana procede suspender «{nombre}» por adeudo"),
            detail=json.dumps({
                "suspende_el": fecha, "vencido_desde": f.vencido_desde, "dias_atraso": f.dias_atraso,
                "saldo_vencido": str(f.saldo_vencido), "automatica": automatica,
            }, default=str),
        ))
        creadas += 1
    db.flush()  # la sesión puede no tener autoflush: que la siguiente lectura ya las vea
    return creadas


def resumen(db: Session, filas: List[FilaCorte], hoy: Optional[date] = None) -> dict:
    """Los números de cobranza de un vistazo. `filas` es lo que devuelve `tablero`."""
    hoy = hoy or services.hoy_mx()
    limite = hoy + timedelta(days=DIAS_PROXIMOS)
    proximas = [f for f in filas if f.situacion == AL_CORRIENTE and f.proximo_vencimiento and f.proximo_vencimiento <= limite]
    vencidas = [f for f in filas if f.situacion in CON_ADEUDO_ACTIVO]
    suspendidas = [f for f in filas if f.situacion == SUSPENDIDA]
    cobrado = sum(
        (services._dinero(p.importe) for p in db.query(PagoSuscripcion).filter(
            PagoSuscripcion.fecha_pago >= hoy.replace(day=1), PagoSuscripcion.fecha_pago <= hoy,
        ).all()),
        services.CERO,
    )

    def grupo(fs: List[FilaCorte], campo: str) -> dict:
        return {"tiendas": len(fs), "monto": str(sum((getattr(f, campo) for f in fs), services.CERO))}

    manana = hoy + timedelta(days=1)
    return {
        "vence_esta_semana": grupo(proximas, "importe_proximo"),
        "vencido": grupo(vencidas, "saldo_vencido"),
        "suspendidas": grupo(suspendidas, "saldo_vencido"),
        "cobrado_este_mes": str(cobrado),
        "por_suspender": sum(1 for f in filas if f.situacion == POR_SUSPENDER),
        "proceden_manana": sum(1 for f in vencidas if f.suspende_el == manana),
    }


def proximas_a_vencer(filas: List[FilaCorte], hoy: Optional[date] = None) -> List[FilaCorte]:
    hoy = hoy or services.hoy_mx()
    limite = hoy + timedelta(days=DIAS_PROXIMOS)
    fs = [f for f in filas if f.situacion == AL_CORRIENTE and f.proximo_vencimiento and f.proximo_vencimiento <= limite]
    fs.sort(key=lambda f: (f.proximo_vencimiento, f.organizacion.name or ""))
    return fs


def aviso_para_tienda(db: Session, org: Organization, es_admin: bool, hoy: Optional[date] = None) -> dict:
    """Aviso de cobro que pinta la tienda arriba de la pantalla.

    - `por_vencer`: solo a administradores y dueños (se puede cerrar por hoy).
    - `vencida`: a todos, fijo: la caja debe saber que el servicio se va a cortar.
    """
    nada = {"nivel": None, "mensaje": None, "vence_el": None, "suspende_el": None, "dias_atraso": 0}
    fila = fila_de(db, org, hoy)
    if fila is None or fila.situacion in (EXENTA, SUSPENDIDA):
        return nada
    hoy = hoy or services.hoy_mx()
    if fila.vencido_desde is not None:
        venc = fila.vencido_desde.strftime("%d/%m/%Y")
        if fila.situacion == POR_SUSPENDER:
            cola = "El servicio puede suspenderse en cualquier momento."
        elif fila.situacion == EN_PRORROGA:
            cola = (f"Tienes prórroga hasta el {fila.prorroga_hasta.strftime('%d/%m/%Y')}; "
                    "después de ese día el servicio se suspende.")
        else:
            cola = f"Si no se regulariza, el servicio se suspende el {fila.suspende_el.strftime('%d/%m/%Y')}."
        return {
            "nivel": "vencida",
            "mensaje": f"Tu mensualidad de Atlas ONE venció el {venc}. {cola}",
            "vence_el": fila.vencido_desde.isoformat(),
            "suspende_el": fila.suspende_el.isoformat(),
            "dias_atraso": fila.dias_atraso,
        }
    if not es_admin:
        return nada
    pendientes = [c for c in services.cargos_de(db, org.id) if c.estado == PENDIENTE]
    if services.estado_de(fila.suscripcion, pendientes, hoy) != services.POR_VENCER:
        return nada
    proximo = min([c.vence_el for c in pendientes] or [fila.suscripcion.proxima_renovacion])
    return {
        "nivel": "por_vencer",
        "mensaje": f"Tu mensualidad de Atlas ONE vence el {proximo.strftime('%d/%m/%Y')}.",
        "vence_el": proximo.isoformat(), "suspende_el": None, "dias_atraso": 0,
    }
