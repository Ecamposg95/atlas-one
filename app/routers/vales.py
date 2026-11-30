"""Vales de tienda: consulta en el mostrador, lista para la gerencia y
cancelación (solo administrador/dueño). La emisión vive en la devolución
(`app/crud/returns.py`) y el cobro en `create_sale` (`app/services/vales.py`)."""
from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import false, or_
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import get_current_user
from app.core.security.guards import require_admin_or_owner
from app.core.tenant_context import get_current_active_organization
from app.models.organization import Branch
from app.models.users import User
from app.models.vales import StoreVoucher, StoreVoucherMovement
from app.services import vales as svc

router = APIRouter()

ROLES_LISTA = frozenset({"ADMINISTRADOR", "DUEÑO", "GERENTE"})


def _rol(user: User) -> str:
    r = getattr(user, "role", None)
    return str(getattr(r, "value", r))


def _es_superadmin(user: User) -> bool:
    p = getattr(user, "platform_role", None)
    return str(getattr(p, "value", p)) == "SUPERADMIN"


@router.get("/")
def listar_vales(
    estado: Optional[str] = Query(None),          # ACTIVO | AGOTADO | CANCELADO
    customer_id: Optional[int] = Query(None),
    q: Optional[str] = Query(None, max_length=100),   # código o nombre del cliente
    branch_id: Optional[int] = Query(None),        # sucursal que lo emitió
    start_date: Optional[date] = None,             # día de México de la emisión
    end_date: Optional[date] = None,
    skip: int = Query(0, ge=0),
    limit: int = Query(50, le=200),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: int = Depends(get_current_active_organization),
):
    """Lista de vales. La caja no la ve: consulta un vale por su código.
    El vale se cobra en cualquier sucursal de la organización, así que la lista
    es de toda la organización; `branch_id` solo filtra por quién lo emitió."""
    from app.services import metricas_ventas as mv

    # Lista blanca (no lista negra): con solo frenar a la caja, el portal del
    # cliente (CLIENTE) y soporte veían los vales de toda la organización.
    if not (_rol(current_user) in ROLES_LISTA or _es_superadmin(current_user)):
        raise HTTPException(status_code=403, detail="La lista de vales es de la gerencia. Consulta el vale por su código.")
    q_ = db.query(StoreVoucher).filter(StoreVoucher.organization_id == org_id)
    if estado:
        q_ = q_.filter(StoreVoucher.status == estado.upper())
    if customer_id is not None:
        q_ = q_.filter(StoreVoucher.customer_id == customer_id)
    if branch_id is not None:
        q_ = q_.filter(StoreVoucher.branch_id == branch_id)
    texto = (q or "").strip()
    if texto:
        codigo = svc.normalizar_codigo(texto)
        q_ = q_.filter(or_(
            StoreVoucher.code.ilike(f"%{codigo}%") if codigo else false(),
            StoreVoucher.customer_name.ilike(f"%{texto}%"),
        ))
    if start_date or end_date:
        periodo = mv.periodo_de_query(start_date, end_date)
        q_ = q_.filter(mv.dia_mx(StoreVoucher.created_at) >= periodo.inicio,
                       mv.dia_mx(StoreVoucher.created_at) <= periodo.fin)
    total = q_.count()
    filas = q_.order_by(StoreVoucher.created_at.desc()).offset(skip).limit(limit).all()
    ids = {v.branch_id for v in filas if v.branch_id is not None}
    nombres = dict(
        db.query(Branch.id, Branch.name).filter(Branch.organization_id == org_id, Branch.id.in_(ids)).all()
    ) if ids else {}
    items = []
    for v in filas:
        d = svc.a_dict(v)
        d["branch_name"] = nombres.get(v.branch_id)
        items.append(d)
    return {"items": items, "total": total}


@router.get("/{codigo}")
def consultar_vale(
    codigo: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: int = Depends(get_current_active_organization),
):
    """Saldo de un vale por su código (lo teclea o escanea la caja)."""
    vale = svc.buscar_vale(db, org_id, codigo)
    if vale is None:
        raise HTTPException(status_code=404, detail="No hay un vale con ese código.")
    datos = svc.a_dict(vale)
    movs = db.query(StoreVoucherMovement).filter(
        StoreVoucherMovement.voucher_id == vale.id,
        StoreVoucherMovement.organization_id == org_id,
    ).order_by(StoreVoucherMovement.created_at).all()
    datos["movimientos"] = [
        {"kind": m.kind, "amount": m.amount, "created_at": m.created_at,
         "sales_document_id": m.sales_document_id}
        for m in movs
    ]
    return datos


@router.post("/{vale_id}/cancelar")
def cancelar_vale(
    vale_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin_or_owner),
    org_id: int = Depends(get_current_active_organization),
):
    """Anula el saldo que le quede a un vale (extraviado, emitido por error)."""
    vale = db.query(StoreVoucher).filter(
        StoreVoucher.id == vale_id, StoreVoucher.organization_id == org_id,
    ).with_for_update().first()
    if vale is None:
        raise HTTPException(status_code=404, detail="Vale no encontrado.")
    svc.cancelar_vale(db, vale, current_user.id)
    db.commit()
    db.refresh(vale)
    return svc.a_dict(vale)
