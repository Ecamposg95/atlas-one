# app/modules/bodegas/router.py
"""`/api/bodegas` — entradas, salidas con autorización y traspasos entre ubicaciones.

Entran ADMINISTRADOR, DUEÑO, GERENTE y BODEGUERO con el módulo `logistics`
(o la clave vieja `warehouse`). El router valida acceso y traduce; el
confinamiento por sucursal y las reglas viven en `services`.
Diseño: docs/superpowers/specs/2026-12-03-bodegas-design.md §6.
"""
from __future__ import annotations

from datetime import date
from typing import List, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.permissions import require_module
from app.core.security import get_current_user
from app.core.tenant_context import get_current_active_organization
from app.models import User
from app.modules.bodegas import services
from app.modules.bodegas.schemas import (
    Bitacora, ExistenciasPagina, MovimientoDetalle, MovimientoIn, MovimientoPatch,
    MovimientosPagina, Pendientes, RecepcionIn, ResolucionIn, ResolverIn, UbicacionRead,
)

router = APIRouter(dependencies=[Depends(require_module("logistics", "warehouse"))])


def _usuario(current_user: User = Depends(get_current_user)) -> User:
    services.exigir_acceso(current_user)
    return current_user


def _detalle(db: Session, user: User, mov) -> MovimientoDetalle:
    return services.a_detalle(db, mov, con_costos=services.es_oficina(user))


@router.get("/ubicaciones", response_model=List[UbicacionRead])
def ubicaciones(
    db: Session = Depends(get_db),
    user: User = Depends(_usuario),
    org_id: int = Depends(get_current_active_organization),
):
    return [services.a_ubicacion(b) for b in services.ubicaciones_del_usuario(db, user, org_id)]


@router.get("/destinos", response_model=List[UbicacionRead])
def destinos(
    db: Session = Depends(get_db),
    user: User = Depends(_usuario),
    org_id: int = Depends(get_current_active_organization),
):
    """A dónde se puede mandar un traspaso (todas las sucursales activas)."""
    return [services.a_ubicacion(b) for b in services.destinos(db, org_id)]


@router.get("/bitacora", response_model=Bitacora)
def bitacora(
    branch_id: Optional[int] = None,
    fecha: Optional[date] = None,
    db: Session = Depends(get_db),
    user: User = Depends(_usuario),
    org_id: int = Depends(get_current_active_organization),
):
    """Entradas y salidas del día en tarjetas (por tienda y por persona de bodega)."""
    ubicacion = services.exigir_ubicacion(db, user, org_id, branch_id)
    return services.bitacora(db, org_id, ubicacion, fecha)


@router.get("/existencias", response_model=ExistenciasPagina)
def existencias(
    branch_id: Optional[int] = None,
    q: Optional[str] = None,
    todas: bool = False,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    user: User = Depends(_usuario),
    org_id: int = Depends(get_current_active_organization),
):
    ubicacion = services.exigir_ubicacion(db, user, org_id, branch_id)
    return services.existencias(db, org_id, ubicacion.id, q=q, todas=todas, limit=limit, offset=offset)


@router.get("/pendientes", response_model=Pendientes)
def pendientes(
    db: Session = Depends(get_db),
    user: User = Depends(_usuario),
    org_id: int = Depends(get_current_active_organization),
):
    return services.pendientes(db, user, org_id)


@router.get("/movimientos", response_model=MovimientosPagina)
def listar_movimientos(
    branch_id: Optional[int] = None,
    tipo: Optional[str] = None,
    estado: Optional[str] = None,
    desde: Optional[date] = None,
    hasta: Optional[date] = None,
    por_recibir: bool = False,
    por_autorizar: bool = False,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    user: User = Depends(_usuario),
    org_id: int = Depends(get_current_active_organization),
):
    return services.listar(db, user, org_id, branch_id=branch_id, tipo=tipo, estado=estado,
                           desde=desde, hasta=hasta, por_recibir=por_recibir,
                           por_autorizar=por_autorizar, limit=limit, offset=offset)


@router.post("/movimientos", response_model=MovimientoDetalle, status_code=201)
def crear_movimiento(
    body: MovimientoIn,
    db: Session = Depends(get_db),
    user: User = Depends(_usuario),
    org_id: int = Depends(get_current_active_organization),
):
    return _detalle(db, user, services.crear_borrador(db, user, org_id, body))


@router.get("/movimientos/{mov_id}", response_model=MovimientoDetalle)
def ver_movimiento(
    mov_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(_usuario),
    org_id: int = Depends(get_current_active_organization),
):
    return _detalle(db, user, services.movimiento_o_404(db, user, org_id, mov_id))


@router.put("/movimientos/{mov_id}", response_model=MovimientoDetalle)
def editar_movimiento(
    mov_id: int,
    body: MovimientoPatch,
    db: Session = Depends(get_db),
    user: User = Depends(_usuario),
    org_id: int = Depends(get_current_active_organization),
):
    mov = services.movimiento_o_404(db, user, org_id, mov_id)
    return _detalle(db, user, services.editar_borrador(db, mov, user, body))


@router.delete("/movimientos/{mov_id}", response_model=MovimientoDetalle)
def cancelar_movimiento(
    mov_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(_usuario),
    org_id: int = Depends(get_current_active_organization),
):
    mov = services.movimiento_o_404(db, user, org_id, mov_id)
    return _detalle(db, user, services.cancelar_borrador(db, mov, user))


@router.post("/movimientos/{mov_id}/aplicar", response_model=MovimientoDetalle)
def aplicar_movimiento(
    mov_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(_usuario),
    org_id: int = Depends(get_current_active_organization),
):
    mov = services.movimiento_o_404(db, user, org_id, mov_id)
    return _detalle(db, user, services.aplicar_entrada(db, mov, user))


@router.post("/movimientos/{mov_id}/solicitar", response_model=MovimientoDetalle)
def solicitar_movimiento(
    mov_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(_usuario),
    org_id: int = Depends(get_current_active_organization),
):
    mov = services.movimiento_o_404(db, user, org_id, mov_id)
    return _detalle(db, user, services.solicitar(db, mov, user))


@router.post("/movimientos/{mov_id}/aprobar", response_model=MovimientoDetalle)
def aprobar_movimiento(
    mov_id: int,
    body: Optional[ResolucionIn] = None,
    db: Session = Depends(get_db),
    user: User = Depends(_usuario),
    org_id: int = Depends(get_current_active_organization),
):
    mov = services.movimiento_o_404(db, user, org_id, mov_id)
    return _detalle(db, user, services.aprobar(db, mov, user, body.nota if body else None))


@router.post("/movimientos/{mov_id}/rechazar", response_model=MovimientoDetalle)
def rechazar_movimiento(
    mov_id: int,
    body: ResolucionIn,
    db: Session = Depends(get_db),
    user: User = Depends(_usuario),
    org_id: int = Depends(get_current_active_organization),
):
    mov = services.movimiento_o_404(db, user, org_id, mov_id)
    return _detalle(db, user, services.rechazar(db, mov, user, body.nota))


@router.post("/movimientos/{mov_id}/enviar", response_model=MovimientoDetalle)
def enviar_movimiento(
    mov_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(_usuario),
    org_id: int = Depends(get_current_active_organization),
):
    mov = services.movimiento_o_404(db, user, org_id, mov_id)
    return _detalle(db, user, services.enviar(db, mov, user))


@router.post("/movimientos/{mov_id}/recibir", response_model=MovimientoDetalle)
def recibir_movimiento(
    mov_id: int,
    body: Optional[RecepcionIn] = None,
    db: Session = Depends(get_db),
    user: User = Depends(_usuario),
    org_id: int = Depends(get_current_active_organization),
):
    mov = services.movimiento_o_404(db, user, org_id, mov_id)
    return _detalle(db, user, services.recibir(db, mov, user, body))


@router.post("/movimientos/{mov_id}/resolver", response_model=MovimientoDetalle)
def resolver_movimiento(
    mov_id: int,
    body: ResolverIn,
    db: Session = Depends(get_db),
    user: User = Depends(_usuario),
    org_id: int = Depends(get_current_active_organization),
):
    mov = services.movimiento_o_404(db, user, org_id, mov_id)
    return _detalle(db, user, services.resolver(db, mov, user, body))
