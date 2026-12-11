"""Reglas del centro de impresión.

* Cualquier usuario configura **su** computadora (la del `X-Device-ID` con el
  que llega): es lo que hoy hace la cajera al elegir su impresora.
* Ver y editar las de otras computadoras es de oficina: administrador y dueño
  en toda la organización, gerente solo en su sucursal.
* El JSON guardado se valida al leer: una impresora corrupta se descarta (y se
  registra) en lugar de tumbar la pantalla de la caja.
"""
from __future__ import annotations

import logging
from typing import List, Optional

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.models import Branch, User
from app.modules.impresion.models import EstacionImpresion
from app.modules.impresion.schemas import (
    DEVICE_ID_VALIDO,
    EstacionIn,
    EstacionOut,
    ImpresoraEstacion,
)
from app.services.labels.papel import EspecPapel

log = logging.getLogger(__name__)

ROLES_TODA_LA_ORG = {"ADMINISTRADOR", "DUEÑO"}
ROL_GERENTE = "GERENTE"


def _rol(user: User) -> str:
    return str(getattr(user.role, "value", user.role) or "")


def device_id_valido(device_id: Optional[str]) -> str:
    """El `X-Device-ID` o 422: sin identificador no hay estación que guardar."""
    d = (device_id or "").strip()
    if not DEVICE_ID_VALIDO.match(d):
        raise HTTPException(
            status_code=422,
            detail="Este navegador no tiene identificador de dispositivo; recarga la página e inténtalo otra vez.",
        )
    return d


def impresoras_validas(crudas) -> List[ImpresoraEstacion]:
    salida: List[ImpresoraEstacion] = []
    for cruda in crudas or []:
        try:
            salida.append(ImpresoraEstacion.model_validate(cruda))
        except ValidationError as exc:
            log.warning("estacion_impresion: impresora descartada por inválida: %s", exc.errors()[:1])
    return salida


def a_salida(db: Session, est: EstacionImpresion, device_id: Optional[str] = None) -> EstacionOut:
    sucursal = db.get(Branch, est.branch_id) if est.branch_id else None
    autor = db.get(User, est.updated_by_user_id) if est.updated_by_user_id else None
    return EstacionOut(
        id=est.id,
        device_id=est.device_id,
        branch_id=est.branch_id,
        branch_name=getattr(sucursal, "name", None),
        nombre=est.nombre or "",
        impresoras=impresoras_validas(est.impresoras),
        es_esta_computadora=bool(device_id and device_id == est.device_id),
        updated_at=est.updated_at,
        updated_by=(autor.full_name or autor.username) if autor else None,
    )


def de_dispositivo(db: Session, org_id: int, device_id: str) -> Optional[EstacionImpresion]:
    return (
        db.query(EstacionImpresion)
        .filter(EstacionImpresion.organization_id == org_id, EstacionImpresion.device_id == device_id)
        .first()
    )


def guardar_propia(db: Session, user: User, org_id: int, device_id: str, datos: EstacionIn) -> EstacionImpresion:
    est = de_dispositivo(db, org_id, device_id)
    if est is None:
        est = EstacionImpresion(organization_id=org_id, device_id=device_id)
        db.add(est)
    # La computadora es de la sucursal de quien la configura. Un admin sin
    # tienda propia no le cambia la sucursal que ya tenía.
    if user.branch_id and (_rol(user) not in ROLES_TODA_LA_ORG or est.branch_id is None):
        est.branch_id = user.branch_id
    _aplicar(est, user, datos)
    db.commit()
    db.refresh(est)
    return est


def _aplicar(est: EstacionImpresion, user: User, datos: EstacionIn) -> None:
    est.nombre = datos.nombre
    est.impresoras = [i.model_dump(mode="json") for i in datos.impresoras]
    est.updated_by_user_id = user.id


def puede_administrar(user: User) -> bool:
    return _rol(user) in ROLES_TODA_LA_ORG or _rol(user) == ROL_GERENTE


def listar(db: Session, user: User, org_id: int) -> List[EstacionImpresion]:
    if not puede_administrar(user):
        raise HTTPException(status_code=403, detail="Solo la oficina ve las computadoras de las tiendas.")
    q = db.query(EstacionImpresion).filter(EstacionImpresion.organization_id == org_id)
    if _rol(user) == ROL_GERENTE:
        q = q.filter(EstacionImpresion.branch_id == user.branch_id)
    return q.order_by(EstacionImpresion.branch_id, EstacionImpresion.nombre).all()


def ajena(db: Session, user: User, org_id: int, estacion_id: str) -> EstacionImpresion:
    """Una estación de la organización que este usuario puede administrar, o 404/403."""
    if not puede_administrar(user):
        raise HTTPException(status_code=403, detail="Solo la oficina configura otras computadoras.")
    est = (
        db.query(EstacionImpresion)
        .filter(EstacionImpresion.id == estacion_id, EstacionImpresion.organization_id == org_id)
        .first()
    )
    # Un gerente no distingue "no existe" de "es de otra sucursal".
    if est is None or (_rol(user) == ROL_GERENTE and est.branch_id != user.branch_id):
        raise HTTPException(status_code=404, detail="Computadora no encontrada.")
    return est


def guardar_ajena(db: Session, user: User, est: EstacionImpresion, datos: EstacionIn) -> EstacionImpresion:
    _aplicar(est, user, datos)
    db.commit()
    db.refresh(est)
    return est


def papel_etiquetas_de(db: Session, org_id: int, device_id: Optional[str]) -> Optional[EspecPapel]:
    """El papel de la impresora de etiquetas de esta computadora, si lo configuró."""
    d = (device_id or "").strip()
    if not DEVICE_ID_VALIDO.match(d):
        return None
    est = de_dispositivo(db, org_id, d)
    if est is None:
        return None
    for imp in impresoras_validas(est.impresoras):
        if imp.rol == "etiquetas" and imp.papel_etiqueta is not None:
            try:
                return imp.papel_etiqueta.espec()
            except ValueError:  # pragma: no cover — el esquema ya acota igual
                return None
    return None
