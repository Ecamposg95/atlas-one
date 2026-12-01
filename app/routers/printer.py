from fastapi import APIRouter, Depends, HTTPException, Request, Body
from fastapi.responses import StreamingResponse, RedirectResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session, joinedload
from typing import Optional, Tuple
from app.core.database import get_db
from app.models import SalesDocument, User, SalesLineItem, ProductVariant, SaleReturn, SaleReturnItem, Product
from app.models.sales import DocumentStatus
from app.models.print_job import PrintJob, PrintJobStatus
from app.models.cash_audit import CashAuditEvent
from app.core.security import get_current_user
from app.core.tenant_context import get_current_active_organization

# Repositorio del agente de impresión (fuente única desde 2026-09-22).
PRINT_AGENT_REPO_URL = "https://github.com/Ecamposg95/Atlas-Print-Agent"
PRINT_AGENT_DOWNLOAD_URL = PRINT_AGENT_REPO_URL + "/archive/refs/heads/main.zip"
# Instaladores publicados (dejan el agente arrancando solo con la PC).
PRINT_AGENT_VERSION = "3.1.0"
PRINT_AGENT_INSTALADORES = {
    "windows": "atlas-print-agent-setup-{v}.exe",
    "linux": "atlas-print-agent_{v}_amd64.deb",
    "mac": "atlas-print-agent-{v}-arm64.pkg",        # Apple M1 o posterior
    "mac-intel": "atlas-print-agent-{v}-x86_64.pkg",
}
from app.pos_printer import PosPrinter
from app.routers.sales import _assert_sale_branch_access
import base64
import io
import logging
import traceback
import zipfile
from pathlib import Path

router = APIRouter()

# Renglones con su variante, su producto y la marca del producto: es lo que
# necesita el ticket detallado (`pos_printer._datos_de_renglon`). Sin esto,
# imprimir una venta de diez prendas dispara veintitantas consultas.
_LINEAS_CON_PRODUCTO = (
    joinedload(SalesDocument.lines)
    .joinedload(SalesLineItem.variant)
    .joinedload(ProductVariant.product)
    .joinedload(Product.brand)
)

logger = logging.getLogger(__name__)


class ReprintRequest(BaseModel):
    """Cuerpo opcional de la reimpresion. Un usuario con rol gerencial no manda
    nada; un cajero manda el `pin` (la contrasena) de un supervisor para que lo
    autorice en el momento."""
    pin: Optional[str] = None


def _cambio_del_ticket(sale: SalesDocument, total_paid: float) -> float:
    """Cambio entregado al cliente, para el renglon CAM del ticket.

    Se prefiere SIEMPRE `sales_documents.change_given`: es el numero que
    `create_sale` le dijo al cajero y el que ya cuadro contra el cajon. La
    resta `sum(pagos) - total_amount` NO sirve cuando hay comision de tarjeta,
    porque `total_amount` excluye la comision mientras que el `Payment` de CARD
    la incluye: una venta 100% tarjeta imprimia la comision entera como si
    fuera cambio entregado.

    El fallback (ventas viejas sin `change_given`) hace la misma resta pero
    descontando la comision congelada, que es la formula correcta.
    """
    guardado = getattr(sale, "change_given", None)
    if guardado is not None:
        return max(0.0, float(guardado))
    comision = float(getattr(sale, "card_surcharge_amount", 0) or 0)
    return max(0.0, total_paid - float(sale.total_amount) - comision)


def _assert_reimprimible(sale: SalesDocument) -> None:
    """C-18: una venta CANCELLED ya no representa un cobro. Servir su ticket
    limpio es exactamente el insumo del fraude por reciclaje de comprobantes:
    cancelar la venta borraba el cargo, pero no el papel."""
    estado = sale.status.value if hasattr(sale.status, "value") else str(sale.status)
    if estado == DocumentStatus.CANCELLED.value:
        raise HTTPException(
            status_code=409,
            detail="Esta venta esta cancelada: su ticket ya no se puede reimprimir.",
        )


def _auditar_impresion(
    db: Session, *, evento: str, sale: SalesDocument, current_user: User,
    org_id: int, via: str, supervisor: Optional[User], confirmar: bool = False,
) -> None:
    """Deja el rastro de quien emitio (o intento emitir) un ticket.

    El PrintJob guarda los bytes y la impresora, no quien lo pidio ni quien lo
    autorizo, asi que sin esto el control del PIN no se puede investigar
    despues. FAILSAFE como el resto de `audit_cash_event`: un fallo de
    auditoria nunca tumba la impresion.

    `confirmar=True` hace commit: el intento fallido termina en un 403 y sin
    commit propio la fila se iria con el rollback de la transaccion.
    """
    from app.services.cash_audit import audit_cash_event

    try:
        audit_cash_event(
            db,
            event_type=evento,
            organization_id=org_id,
            branch_id=sale.branch_id,
            user_id=current_user.id,
            amount=sale.total_amount,
            related_table="sales_documents",
            related_id=str(sale.id),
            payload={
                "via": via,
                "authorized_by_user_id": supervisor.id if supervisor else None,
                "authorized_by_username": supervisor.username if supervisor else None,
                "folio": f"{sale.series}-{sale.folio}" if sale.folio else None,
            },
        )
        if confirmar:
            db.commit()
    except Exception:
        logger.exception("REPRINT_AUDIT_FAILED sale=%s", getattr(sale, "id", None))


def _autorizar_impresion(
    db: Session, current_user: User, org_id: int, req: Optional[ReprintRequest],
    sale: SalesDocument,
) -> Optional[User]:
    """Gate compartido por los tres endpoints que emiten un ticket de venta
    (hallazgo §6 de la auditoria Rmazh). Devuelve el supervisor que autorizo, o
    None si no hizo falta PIN. Nunca deja pasar a alguien sin autoridad ni PIN.

    Va en los TRES y no solo en las reimpresiones: `print-ticket` acepta un
    `order_id` cualquiera, asi que gatear unicamente `reprint-ticket` dejaria el
    mismo ticket a un POST de distancia."""
    from app.services.reprint_auth import (
        bloqueo_restante,
        es_rol_gerencial,
        es_venta_propia_reciente,
        limpiar_intentos,
        registrar_intento_fallido,
        verificar_pin_supervisor,
    )

    # La venta propia reciente se evalua PRIMERO, antes que el rol: un gerente o
    # un dueno tambien cobran en caja, y con el orden invertido cada venta suya
    # dejaba una fila TICKET_REPRINTED. Eso no es auditoria, es una copia del
    # libro de ventas. La impresion normal del POS tras cobrar no se audita; el
    # PrintJob ya deja el rastro de ese caso.
    if es_venta_propia_reciente(sale, current_user):
        return None

    if es_rol_gerencial(current_user):
        _auditar_impresion(
            db, evento=CashAuditEvent.TICKET_REPRINTED, sale=sale,
            current_user=current_user, org_id=org_id, via="rol_gerencial",
            supervisor=None,
        )
        logger.info(
            "TICKET_REPRINTED: org_id=%s user_id=%s sale_id=%s via=rol_gerencial",
            org_id, current_user.id, sale.id,
        )
        return None

    restante = bloqueo_restante(org_id, current_user.id)
    if restante is not None:
        raise HTTPException(
            status_code=423,
            detail=f"Demasiados intentos fallidos. Intenta de nuevo en {restante} segundos.",
        )

    pin = req.pin if req else None
    if not pin:
        # 428 (Precondition Required) y no 401: el cajero SI esta autenticado,
        # lo que falta es una autorizacion puntual. Un 401 dispararia el cierre
        # de sesion global del interceptor de axios, que es justo el mecanismo
        # de seguridad que no queremos debilitar con excepciones por ruta.
        raise HTTPException(status_code=428, detail="Se requiere el PIN de un supervisor")

    supervisor = verificar_pin_supervisor(db, org_id, pin, branch_id=sale.branch_id)
    if not supervisor:
        registrar_intento_fallido(org_id, current_user.id)
        _auditar_impresion(
            db, evento=CashAuditEvent.REPRINT_PIN_FAILED, sale=sale,
            current_user=current_user, org_id=org_id, via="pin",
            supervisor=None, confirmar=True,
        )
        logger.warning(
            "REPRINT_PIN_FAILED: org_id=%s user_id=%s username=%s sale_id=%s",
            org_id, current_user.id, current_user.username, sale.id,
        )
        # `detail` estructurado: el 403 de "Sin acceso a esta venta" y el del
        # PIN son indistinguibles por codigo, y el front necesita saber cual es
        # para decidir si deja reintentar en el modal o cierra con aviso.
        raise HTTPException(
            status_code=403,
            detail={"code": "PIN_INCORRECTO", "message": "PIN incorrecto"},
        )

    limpiar_intentos(org_id, current_user.id)
    _auditar_impresion(
        db, evento=CashAuditEvent.TICKET_REPRINTED, sale=sale,
        current_user=current_user, org_id=org_id, via="pin", supervisor=supervisor,
    )
    logger.info(
        "TICKET_REPRINTED: org_id=%s user_id=%s sale_id=%s via=pin autorizo_user_id=%s",
        org_id, current_user.id, sale.id, supervisor.id,
    )
    return supervisor


def _ancho_del_dispositivo(request: Optional[Request]) -> Optional[int]:
    """Ancho de papel que pide el dispositivo (`X-Paper-Width`); None si no pide o no es 58/80."""
    crudo = request.headers.get("X-Paper-Width") if request is not None else None
    return int(crudo) if crudo in ("58", "80") else None


def _resolve_printer(
    current_user: User,
    organization,
    *,
    override_printer_name: Optional[str] = None,
    override_width: Optional[int] = None,
    request: Optional[Request] = None,
) -> Tuple[PosPrinter, Optional[str]]:
    """Resolve printer config para construir bytes ESC/POS.

    Track 4 (POS bug-fix): el printer.printer_name solo se usa como **hint**
    para `paper_width_mm`. La impresión real ocurre 100% en el agente local
    de cada PC (cada cajero puede tener N PCs con N impresoras distintas);
    el server-side print mode quedó deprecado.

    Los overrides permiten que "Probar impresora" refleje la selección que el
    cajero tiene en pantalla aunque todavía no la haya guardado en la sucursal.

    El ancho de papel es del dispositivo que imprime antes que de la sucursal:
    una tablet con impresora portátil de 58 mm convive con la PC de 80 mm de la
    misma tienda. El navegador lo manda en la cabecera `X-Paper-Width` (solo
    cuando ese dispositivo eligió un ancho propio); sin ella manda la sucursal.

    Returns (PosPrinter instance, raw target name preserved for response only).
    """
    target = None
    if override_printer_name:
        target = override_printer_name
    elif current_user.branch and current_user.branch.printer_name:
        target = current_user.branch.printer_name
    elif organization and organization.printer_name:
        target = organization.printer_name
    p_name = target or "POS-80"
    if override_width in (58, 80):
        width = override_width
    elif _ancho_del_dispositivo(request):
        width = _ancho_del_dispositivo(request)
    else:
        branch_width = getattr(current_user.branch, 'paper_width_mm', None) if current_user.branch else None
        width = branch_width if branch_width in (58, 80) else (58 if "58" in p_name else 80)
    return PosPrinter(printer_name=p_name, paper_width_mm=width), target


def _device_info(request: Request) -> dict:
    """Extrae device_id / fingerprint / client_ip de headers (Track 4)."""
    return {
        "device_id": request.headers.get("X-Device-ID"),
        "device_fingerprint": request.headers.get("X-Device-Fingerprint"),
        "client_ip": request.client.host if request.client else None,
    }


def _record_print_job(db: Session, *, raw_bytes: bytes, printer_name: Optional[str],
                      org_id: int, request: Request) -> PrintJob:
    """Crea un PrintJob con device tracking. Track 4: estado siempre PRINTED
    porque el server no imprime — solo registra que entregó los bytes al
    agente local. Si el agente local falla, el frontend reporta separado."""
    info = _device_info(request)
    job = PrintJob(
        printer_name=printer_name,
        content=base64.b64encode(raw_bytes).decode('utf-8'),
        status=PrintJobStatus.PRINTED,
        organization_id=org_id,
        device_id=info["device_id"],
        device_fingerprint=info["device_fingerprint"],
        client_ip=info["client_ip"],
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    return job


class TestPrintRequest(BaseModel):
    """Override opcional desde la UI: el cajero prueba con la impresora/ancho
    que tiene seleccionado en pantalla, sin necesidad de guardar primero."""
    printer_name: Optional[str] = None
    paper_width_mm: Optional[int] = None


@router.post("/test-print")
def test_print_endpoint(
    request: Request,
    payload: Optional[TestPrintRequest] = Body(default=None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: int = Depends(get_current_active_organization)
):
    """Track 4: siempre retorna base64. El agente local de cada PC imprime."""
    from app.models.organization import Organization
    organization = db.query(Organization).filter(Organization.id == org_id).first()
    printer, target_printer_name = _resolve_printer(
        current_user,
        organization,
        override_printer_name=payload.printer_name if payload else None,
        override_width=payload.paper_width_mm if payload else None,
        request=request,
    )
    try:
        raw_bytes = printer.build_test_ticket_bytes(organization, branch=current_user.branch)
    except Exception as e:
        raise HTTPException(500, f"Error building test ticket: {str(e)}")
    job = _record_print_job(db, raw_bytes=raw_bytes, printer_name=printer.printer_name,
                            org_id=org_id, request=request)
    return {
        "status": "ready_to_print",
        "job_id": job.id,
        "content_base64": base64.b64encode(raw_bytes).decode('utf-8'),
        "printer_target": target_printer_name,
    }


class PrintRequest(BaseModel):
    order_id: str
    # `mode` ignored — Track 4 deprecó server-side print. Mantenido en el
    # schema para backward-compat con clientes viejos.
    mode: str = "return_base64"
    # Si la venta no es propia-y-reciente, este endpoint cae al mismo gate de
    # PIN que la reimpresión. Opcional para no romper al llamador legítimo
    # (POS.tsx tras cobrar), que nunca lo necesita.
    pin: Optional[str] = None


@router.get("/download-agent")
def download_print_agent(platform: str = "windows", formato: str = "instalador"):
    """Descarga del Agente Local de Impresión.

    El agente vive en https://github.com/Ecamposg95/Atlas-Print-Agent (unificado
    para todos los productos de Atlas); aquí solo redirigimos. Por omisión baja el
    instalador de la versión publicada (`PRINT_AGENT_VERSION`), que deja el agente
    arrancando solo; `formato=zip` baja el código para el modo manual (.bat/.sh).
    `ATLAS_PRINT_AGENT_URL` manda sobre todo; si contiene `{platform}`, se rellena.
    """
    import os
    plat = platform.lower()
    if plat not in PRINT_AGENT_INSTALADORES:
        raise HTTPException(status_code=400, detail="platform debe ser 'windows', 'linux', 'mac' o 'mac-intel'")
    if formato not in ("instalador", "zip"):
        raise HTTPException(status_code=400, detail="formato debe ser 'instalador' o 'zip'")
    propia = os.environ.get("ATLAS_PRINT_AGENT_URL")
    if propia:
        return RedirectResponse(propia.replace("{platform}", plat), status_code=302)
    if formato == "zip":
        return RedirectResponse(PRINT_AGENT_DOWNLOAD_URL, status_code=302)
    archivo = PRINT_AGENT_INSTALADORES[plat].format(v=PRINT_AGENT_VERSION)
    url = f"{PRINT_AGENT_REPO_URL}/releases/download/v{PRINT_AGENT_VERSION}/{archivo}"
    return RedirectResponse(url, status_code=302)

@router.get("/printers")
def get_printers(
    current_user: User = Depends(get_current_user),
    org_id: int = Depends(get_current_active_organization),
):
    """List available printers (Virtual/Cloud). Requires authentication."""
    return PosPrinter.get_available_printers()


@router.post("/print-ticket")
def print_ticket_endpoint(
    req: PrintRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: int = Depends(get_current_active_organization),
):
    """Track 4: genera bytes ESC/POS y los retorna en base64. El agente
    local de la PC del cajero los envía a su impresora física."""
    sale = db.query(SalesDocument).options(_LINEAS_CON_PRODUCTO).filter(
        SalesDocument.id == req.order_id
    ).first()
    if not sale:
        raise HTTPException(status_code=404, detail="Venta no encontrada")
    if sale.organization_id != org_id:
        raise HTTPException(status_code=403, detail="Sin acceso a esta venta")
    _assert_sale_branch_access(sale, current_user)
    _assert_reimprimible(sale)
    _autorizar_impresion(db, current_user, org_id, ReprintRequest(pin=req.pin), sale)

    from app.models.organization import Organization
    organization = db.query(Organization).filter(Organization.id == org_id).first()
    printer, target_printer_name = _resolve_printer(current_user, organization, request=request)

    try:
        payments_detail = [{"method": p.method, "amount": float(p.amount), "reference": p.reference or ""} for p in sale.payments]
        has_cash = any((p.method or "").upper() in {"CASH", "EFECTIVO"} for p in sale.payments)
        branch_opens_drawer = bool(getattr(sale.branch, "open_drawer_on_print", False))
        total_paid = sum(float(p.amount) for p in sale.payments)
        raw_bytes = printer.build_ticket_bytes(
            sale=sale,
            cashier=current_user.username,
            organization=organization,
            branch=sale.branch,
            paid=total_paid,
            change=_cambio_del_ticket(sale, total_paid),
            method=sale.payments[0].method if sale.payments else "PENDING",
            is_reprint=False,
            returns=[r for r in sale.returns if r.status == 'APPROVED'],
            payments_detail=payments_detail,
            open_drawer=branch_opens_drawer and has_cash,
        )
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))

    job = _record_print_job(db, raw_bytes=raw_bytes, printer_name=printer.printer_name,
                            org_id=org_id, request=request)
    return {
        "status": "ready_to_print",
        "job_id": job.id,
        "content_base64": base64.b64encode(raw_bytes).decode('utf-8'),
        "printer_target": target_printer_name,
    }


@router.post("/reprint-ticket/{order_id}")
def reprint_ticket_endpoint(
    order_id: str,
    request: Request,
    req: Optional[ReprintRequest] = Body(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: int = Depends(get_current_active_organization),
):
    """Reimpresión de un ticket. Exige rol gerencial o PIN de supervisor."""
    from sqlalchemy.orm import joinedload, selectinload
    sale = db.query(SalesDocument).options(
        _LINEAS_CON_PRODUCTO,
        joinedload(SalesDocument.payments),
        selectinload(SalesDocument.returns).selectinload(SaleReturn.items).joinedload(SaleReturnItem.variant).joinedload(ProductVariant.product),
        joinedload(SalesDocument.branch)
    ).filter(SalesDocument.id == order_id).first()
    if not sale:
        raise HTTPException(status_code=404, detail="Venta no encontrada")
    if sale.organization_id != org_id:
        raise HTTPException(status_code=403, detail="Sin acceso a esta venta")
    _assert_sale_branch_access(sale, current_user)
    _assert_reimprimible(sale)
    autorizado_por = _autorizar_impresion(db, current_user, org_id, req, sale)

    if hasattr(sale, 'reprint_count'):
        sale.reprint_count += 1
        db.commit()

    from app.models.organization import Organization
    organization = db.query(Organization).filter(Organization.id == org_id).first()
    printer, target_printer_name = _resolve_printer(current_user, organization, request=request)

    total_paid = sum(float(p.amount) for p in sale.payments)
    change = _cambio_del_ticket(sale, total_paid)
    method = sale.payments[0].method if sale.payments else "MIXTO"

    try:
        reprint_payments_detail = [{"method": p.method, "amount": float(p.amount), "reference": p.reference or ""} for p in sale.payments]
        raw_bytes = printer.build_ticket_bytes(
            sale=sale, paid=total_paid, change=change, method=method,
            cashier=current_user.username, is_reprint=True,
            organization=organization, branch=sale.branch,
            returns=[r for r in sale.returns if r.status == 'APPROVED'],
            payments_detail=reprint_payments_detail,
        )
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Error de reimpresión: {str(e)}")

    job = _record_print_job(db, raw_bytes=raw_bytes, printer_name=printer.printer_name,
                            org_id=org_id, request=request)
    return {
        "status": "ready_to_print",
        "job_id": job.id,
        "content_base64": base64.b64encode(raw_bytes).decode('utf-8'),
        "printer_target": target_printer_name,
        "reprint_count": getattr(sale, 'reprint_count', 'N/A'),
        "authorized_by": autorizado_por.username if autorizado_por else None,
    }


@router.post("/reprint-refunded/{order_id}")
def reprint_refunded_endpoint(
    order_id: str,
    request: Request,
    req: Optional[ReprintRequest] = Body(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: int = Depends(get_current_active_organization),
):
    """Ticket actualizado tras devoluciones. Mismo gate que reprint-ticket."""
    from sqlalchemy.orm import joinedload, selectinload
    sale = db.query(SalesDocument).options(
        _LINEAS_CON_PRODUCTO,
        joinedload(SalesDocument.branch),
        selectinload(SalesDocument.returns).selectinload(SaleReturn.items).joinedload(SaleReturnItem.variant).joinedload(ProductVariant.product)
    ).filter(SalesDocument.id == order_id).first()
    if not sale:
        raise HTTPException(status_code=404, detail="Venta no encontrada")
    if sale.organization_id != org_id:
        raise HTTPException(status_code=403, detail="Sin acceso a esta venta")
    _assert_sale_branch_access(sale, current_user)
    _assert_reimprimible(sale)
    _autorizar_impresion(db, current_user, org_id, req, sale)

    from app.models.organization import Organization
    organization = db.query(Organization).filter(Organization.id == org_id).first()
    printer, target_printer_name = _resolve_printer(current_user, organization, request=request)

    try:
        raw_bytes = printer.build_reissued_ticket_bytes(
            sale=sale,
            cashier=current_user.username,
            organization=organization,
            branch=sale.branch,
            returns=[r for r in sale.returns if r.status == 'APPROVED']
        )
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Error: {str(e)}")

    job = _record_print_job(db, raw_bytes=raw_bytes, printer_name=printer.printer_name,
                            org_id=org_id, request=request)
    return {
        "status": "ready_to_print",
        "job_id": job.id,
        "content_base64": base64.b64encode(raw_bytes).decode('utf-8'),
        "printer_target": target_printer_name,
    }


@router.post("/print-abono/{payment_id}")
def print_abono_endpoint(
    payment_id: str,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: int = Depends(get_current_active_organization),
):
    """Recibo de un abono a cuenta (spec 2026-10-29 §4.3). Mismo contrato que
    el ticket: bytes ESC/POS en base64 que el agente local manda a la
    impresora. Reimprimir es volver a llamar; no pide PIN. Lo imprime quien
    cobró el abono o un rol de oficina. El recibo reproduce el original: saldos
    reconstruidos (`detalle_del_abono`), cajera = quien registró el abono y
    sucursal = la de la caja que lo recibió; solo si faltan esos datos cae al
    usuario/sucursal de quien imprime."""
    from app.models.sales import Payment
    from app.modules.customers.services import detalle_del_abono
    from app.services.metricas_ventas import HQ_ROLES

    pago = db.query(Payment).filter(Payment.id == payment_id, Payment.organization_id == org_id).first()
    if not pago or pago.customer_id is None:
        raise HTTPException(status_code=404, detail="Abono no encontrado")
    rol = str(getattr(current_user.role, "value", current_user.role))
    if rol not in HQ_ROLES and pago.created_by_id != current_user.id:
        raise HTTPException(status_code=403, detail="Solo quien cobró el abono o un rol de oficina puede imprimir este recibo")

    detalle = detalle_del_abono(db, org_id=org_id, pago=pago)
    from app.models.organization import Organization
    organization = db.query(Organization).filter(Organization.id == org_id).first()
    printer, target_printer_name = _resolve_printer(current_user, organization, request=request)
    from app.models.cash import CashSession
    cobro_por = db.query(User).filter(User.id == pago.created_by_id).first() if pago.created_by_id else None
    caja = db.query(CashSession).filter(CashSession.id == pago.cash_session_id).first() if pago.cash_session_id else None
    sucursal = (caja.branch if caja is not None else None) or current_user.branch
    cajera = cobro_por.username if cobro_por is not None else current_user.username
    try:
        raw_bytes = printer.build_abono_bytes(
            organization=organization, branch=sucursal, cashier=cajera,
            customer_name=detalle["customer"].name, amount=float(pago.amount),
            method=str(getattr(pago.method, "value", pago.method)), reference=pago.reference,
            applied=detalle["applied"], unapplied=float(detalle["unapplied"]),
            deuda_anterior=float(detalle["deuda_anterior"]),
            balance_before=float(detalle["balance_before"]), balance_after=float(detalle["balance_after"]),
            received_at=pago.created_at, folio=f"AB-{pago.id[:8].upper()}",
        )
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))
    job = _record_print_job(db, raw_bytes=raw_bytes, printer_name=printer.printer_name,
                            org_id=org_id, request=request)
    return {
        "status": "ready_to_print",
        "job_id": job.id,
        "content_base64": base64.b64encode(raw_bytes).decode("utf-8"),
        "printer_target": target_printer_name,
    }


@router.post("/print-return/{return_id}")
def print_return_endpoint(
    return_id: str,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: int = Depends(get_current_active_organization),
):
    """Comprobante de una devolución. Mismo contrato que el ticket (bytes
    ESC/POS en base64 para el agente local). No pide PIN: lo imprime quien la
    registró, quien la autorizó, un rol de oficina o alguien de la misma
    sucursal; no es un ticket de venta que sirva de comprobante de compra."""
    from sqlalchemy.orm import joinedload, selectinload
    from app.services.metricas_ventas import HQ_ROLES

    dev = db.query(SaleReturn).options(
        joinedload(SaleReturn.sale), joinedload(SaleReturn.user), joinedload(SaleReturn.supervisor),
        joinedload(SaleReturn.branch),
        selectinload(SaleReturn.items).joinedload(SaleReturnItem.variant).joinedload(ProductVariant.product),
    ).filter(SaleReturn.id == return_id, SaleReturn.organization_id == org_id).first()
    if not dev:
        raise HTTPException(status_code=404, detail="Devolución no encontrada")
    rol = str(getattr(current_user.role, "value", current_user.role))
    if rol not in HQ_ROLES and dev.branch_id != current_user.branch_id:
        raise HTTPException(status_code=404, detail="Devolución no encontrada")
    if dev.status == "REJECTED":
        raise HTTPException(status_code=400, detail="La devolución fue rechazada: no hay comprobante que imprimir.")

    from app.models.organization import Organization
    organization = db.query(Organization).filter(Organization.id == org_id).first()
    printer, target_printer_name = _resolve_printer(current_user, organization, request=request)

    # La descripción congelada del ticket, no el nombre vivo del producto.
    descripciones = {}
    if dev.sale is not None:
        for l in dev.sale.lines:
            descripciones.setdefault(l.variant_id, l.description)
    piezas = [{
        "qty": i.quantity,
        "descripcion": descripciones.get(i.variant_id) or (
            i.variant.product.name if i.variant is not None and i.variant.product is not None else ""),
        "importe": i.refund_amount,
        "a_stock": bool(i.is_inventory_reentry),
    } for i in dev.items]
    autorizo = None
    if dev.status == "APPROVED" and dev.supervisor is not None and dev.supervisor_id != dev.user_id:
        autorizo = dev.supervisor.username
    venta = dev.sale
    try:
        raw_bytes = printer.build_devolucion_bytes(
            organization=organization, branch=dev.branch,
            cashier=dev.user.username if dev.user is not None else current_user.username,
            folio_venta=f"{venta.series}-{venta.folio}" if venta is not None else "",
            folio_devolucion=f"DEV-{dev.id[-6:].upper()}", fecha=dev.created_at,
            motivo=dev.reason or "", metodo=str(getattr(dev.refund_method, "value", dev.refund_method)),
            piezas=piezas, total=float(dev.total_refunded or 0), autorizo=autorizo,
            vale=({"code": dev.vale.code, "balance": dev.vale.balance} if dev.vale is not None else None),
            estado=dev.status, customer_name=venta.customer_name if venta is not None else None,
        )
    except Exception as e:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))
    job = _record_print_job(db, raw_bytes=raw_bytes, printer_name=printer.printer_name,
                            org_id=org_id, request=request)
    return {
        "status": "ready_to_print",
        "job_id": job.id,
        "content_base64": base64.b64encode(raw_bytes).decode("utf-8"),
        "printer_target": target_printer_name,
    }


class DrawerOpenedRequest(BaseModel):
    printer_name: Optional[str] = None


@router.post("/drawer-opened", status_code=204)
def drawer_opened_endpoint(
    req: DrawerOpenedRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: int = Depends(get_current_active_organization)
):
    """Registra una apertura manual del cajon. La hace el agente local de la PC;
    FAILSAFE como el resto de `audit_cash_event`: nunca frena a la cajera."""
    from app.models.cash import CashSession
    from app.services.cash_audit import audit_cash_event

    sesion = db.query(CashSession).filter(
        CashSession.user_id == current_user.id,
        CashSession.organization_id == org_id,
        CashSession.status == "OPEN",
    ).first()
    audit_cash_event(
        db,
        event_type=CashAuditEvent.DRAWER_OPENED_MANUAL,
        organization_id=org_id,
        session_id=sesion.id if sesion else None,
        branch_id=sesion.branch_id if sesion else current_user.branch_id,
        user_id=current_user.id,
        payload={"printer_name": req.printer_name},
    )
    db.commit()


class PrintCashCutRequest(BaseModel):
    session_id: int
    # Track 4: `mode` ignorado (deprecated). Siempre return_base64.
    mode: str = "return_base64"
    # Solo el cierre de turno lo manda; reimprimir un corte viejo no abre el cajon.
    open_drawer: bool = False


@router.post("/print-cash-cut")
def print_cash_cut_endpoint(
    req: PrintCashCutRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: int = Depends(get_current_active_organization)
):
    """Track 4: corte de caja siempre en base64."""
    from app.routers.cash import get_session_audit_data, _verify_session_access, _corte_impreso_solo_al_cerrar
    session = _verify_session_access(db, req.session_id, current_user)
    _corte_impreso_solo_al_cerrar(db, session, current_user)
    audit_data = get_session_audit_data(db, req.session_id)
    if not audit_data:
        raise HTTPException(404, "Sesión no encontrada")

    from app.models.organization import Organization
    organization = db.query(Organization).filter(Organization.id == org_id).first()
    printer, target_printer_name = _resolve_printer(current_user, organization, request=request)

    try:
        raw_bytes = printer.build_cash_cut_bytes(
            audit_data,
            open_drawer=req.open_drawer and bool(getattr(session.branch, "open_drawer_on_print", False)),
        )
    except Exception as e:
        raise HTTPException(500, f"Error impresión: {str(e)}")

    job = _record_print_job(db, raw_bytes=raw_bytes, printer_name=printer.printer_name,
                            org_id=org_id, request=request)
    return {
        "status": "ready_to_print",
        "job_id": job.id,
        "content_base64": base64.b64encode(raw_bytes).decode('utf-8'),
        "printer_target": target_printer_name,
        "session_id": req.session_id,
    }
