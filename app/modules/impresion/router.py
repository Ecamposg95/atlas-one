"""``/api/impresion/*`` — estaciones de impresión (una por computadora)."""
from __future__ import annotations

from typing import List, Optional

from fastapi import APIRouter, Depends, Header, Response
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import get_current_user
from app.core.tenant_context import get_current_active_organization
from app.models import User
from app.modules.impresion import services
from app.modules.impresion.schemas import EstacionActual, EstacionIn, EstacionOut

router = APIRouter()


@router.get("/estacion", response_model=EstacionActual)
def mi_estacion(
    x_device_id: Optional[str] = Header(None, alias="X-Device-ID"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: int = Depends(get_current_active_organization),
):
    """La configuración de ESTA computadora (o `null` si nunca se configuró)."""
    device_id = services.device_id_valido(x_device_id)
    est = services.de_dispositivo(db, org_id, device_id)
    return {"estacion": services.a_salida(db, est, device_id) if est else None}


@router.put("/estacion", response_model=EstacionOut)
def guardar_mi_estacion(
    body: EstacionIn,
    x_device_id: Optional[str] = Header(None, alias="X-Device-ID"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: int = Depends(get_current_active_organization),
):
    device_id = services.device_id_valido(x_device_id)
    est = services.guardar_propia(db, current_user, org_id, device_id, body)
    return services.a_salida(db, est, device_id)


@router.get("/estaciones", response_model=List[EstacionOut])
def listar_estaciones(
    x_device_id: Optional[str] = Header(None, alias="X-Device-ID"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: int = Depends(get_current_active_organization),
):
    """Las computadoras configuradas (oficina: toda la org; gerente: su sucursal)."""
    return [services.a_salida(db, e, x_device_id) for e in services.listar(db, current_user, org_id)]


@router.put("/estaciones/{estacion_id}", response_model=EstacionOut)
def guardar_estacion(
    estacion_id: str,
    body: EstacionIn,
    x_device_id: Optional[str] = Header(None, alias="X-Device-ID"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: int = Depends(get_current_active_organization),
):
    est = services.ajena(db, current_user, org_id, estacion_id)
    return services.a_salida(db, services.guardar_ajena(db, current_user, est, body), x_device_id)


@router.delete("/estaciones/{estacion_id}", status_code=204)
def borrar_estacion(
    estacion_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: int = Depends(get_current_active_organization),
):
    est = services.ajena(db, current_user, org_id, estacion_id)
    db.delete(est)
    db.commit()
    return Response(status_code=204)
