"""API del agente: administración de una organización por llave de servidor.

Prefijo ``/api/agente/v1``. La organización es siempre la de la llave; ninguna
ruta acepta un ``organization_id``. Las escrituras piden ``Idempotency-Key`` y
dejan rastro en la auditoría. Detalle: docs/API_REFERENCE.md.
"""
import hashlib
import json
from typing import List, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security.channel_keys import ChannelContext, require_api_key
from app.models.organization import Branch, BranchType
from app.models.platform import ApiKey
from app.models.products import ProductVariant
from app.models.users import User, UserOrganization
from app.modules.agente_api.models import AgenteIdempotencia
from app.modules.agente_api.schemas import (
    AgenteSucursal, AgenteSucursalCreada, AgenteSucursalNueva, AgenteUsuario,
)
from app.schemas.branches import BranchCreate
from app.services.audit_service import write_audit
from app.services.sucursales import crear_sucursal, validar_alta_sucursal

router = APIRouter()

_lee = require_api_key("admin:read")
_crea_sucursal = require_api_key("branches:write")

CLAVE_MAX = 200


def _sucursal(b) -> AgenteSucursal:
    return AgenteSucursal(
        id=getattr(b, "id", None), nombre=b.name, tipo=b.branch_type,
        vende=bool(b.can_sell), activa=bool(b.is_active), es_matriz=bool(b.is_headquarters),
    )


@router.get("/sucursales", response_model=List[AgenteSucursal])
def listar_sucursales(ctx: ChannelContext = Depends(_lee), db: Session = Depends(get_db)):
    filas = (
        db.query(Branch)
        .filter(Branch.organization_id == ctx.organization_id)
        .order_by(Branch.id)
        .all()
    )
    return [_sucursal(b) for b in filas]


@router.get("/usuarios", response_model=List[AgenteUsuario])
def listar_usuarios(ctx: ChannelContext = Depends(_lee), db: Session = Depends(get_db)):
    filas = (
        db.query(User, UserOrganization.is_active)
        .join(UserOrganization, UserOrganization.user_id == User.id)
        .filter(UserOrganization.organization_id == ctx.organization_id)
        .order_by(User.id)
        .all()
    )
    return [
        AgenteUsuario(
            id=u.id, usuario=u.username, nombre=u.full_name,
            rol=getattr(u.role, "value", u.role), sucursal_id=u.branch_id,
            activo=bool(u.is_active) and bool(membresia_activa),
        )
        for u, membresia_activa in filas
    ]


def _huella(cuerpo: AgenteSucursalNueva) -> str:
    datos = cuerpo.model_dump(mode="json", exclude={"simular"})
    return hashlib.sha256(json.dumps(datos, sort_keys=True).encode()).hexdigest()


def _guardada(db: Session, ctx: ChannelContext, clave: str, huella: str) -> Optional[dict]:
    fila = (
        db.query(AgenteIdempotencia)
        .filter(AgenteIdempotencia.api_key_id == ctx.key_id, AgenteIdempotencia.clave == clave)
        .first()
    )
    if fila is None:
        return None
    if fila.huella != huella:
        raise HTTPException(409, "Esa Idempotency-Key ya se usó con otros datos")
    return json.loads(fila.respuesta)


@router.post("/sucursales", response_model=AgenteSucursalCreada)
def crear(
    cuerpo: AgenteSucursalNueva,
    request: Request,
    ctx: ChannelContext = Depends(_crea_sucursal),
    db: Session = Depends(get_db),
    idempotency_key: Optional[str] = Header(None),
):
    datos = {"name": cuerpo.nombre, "branch_type": cuerpo.tipo, "inherit_catalog": cuerpo.heredar_catalogo}
    if cuerpo.vende is not None:
        datos["can_sell"] = cuerpo.vende
    elif cuerpo.tipo != BranchType.STORE:
        # Una matriz creada por el agente no vende salvo que se pida: igual que en el panel.
        datos["can_sell"] = False
    alta = BranchCreate(**datos)

    variantes = 0
    if cuerpo.heredar_catalogo:
        variantes = (
            db.query(ProductVariant)
            .filter(ProductVariant.organization_id == ctx.organization_id,
                    ProductVariant.deleted_at.is_(None))
            .count()
        )

    if cuerpo.simular:
        validar_alta_sucursal(db, ctx.organization_id, alta)
        return AgenteSucursalCreada(simulacion=True, sucursal=_sucursal(alta),
                                    hereda_catalogo=cuerpo.heredar_catalogo, variantes=variantes)

    clave = (idempotency_key or "").strip()
    if not clave or len(clave) > CLAVE_MAX:
        raise HTTPException(400, f"Falta el encabezado Idempotency-Key (máximo {CLAVE_MAX} caracteres)")
    huella = _huella(cuerpo)
    previa = _guardada(db, ctx, clave, huella)
    if previa is not None:
        return previa

    nueva = crear_sucursal(db, ctx.organization_id, alta, commit=False)
    respuesta = AgenteSucursalCreada(simulacion=False, sucursal=_sucursal(nueva),
                                     hereda_catalogo=cuerpo.heredar_catalogo, variantes=variantes)
    cuerpo_respuesta = respuesta.model_dump(mode="json")
    llave = db.query(ApiKey).filter(ApiKey.id == ctx.key_id).first()
    write_audit(
        db, actor_user_id=None, action="AGENTE_CREATE_BRANCH",
        entity_type="BRANCH", entity_id=str(nueva.id),
        organization_id=ctx.organization_id,
        ip=request.client.host if request.client else None,
        meta={"api_key_id": ctx.key_id, "api_key_prefix": llave.prefix if llave else None,
              "nombre": nueva.name, "tipo": cuerpo.tipo.value, "vende": bool(nueva.can_sell),
              "hereda_catalogo": cuerpo.heredar_catalogo},
    )
    db.add(AgenteIdempotencia(
        api_key_id=ctx.key_id, organization_id=ctx.organization_id, clave=clave,
        huella=huella, respuesta=json.dumps(cuerpo_respuesta),
    ))
    try:
        db.commit()
    except IntegrityError:
        # Dos peticiones con la misma clave a la vez: gana la primera y ésta devuelve su resultado.
        db.rollback()
        previa = _guardada(db, ctx, clave, huella)
        if previa is None:
            raise HTTPException(409, "No se pudo crear la sucursal; inténtalo de nuevo")
        return previa
    return cuerpo_respuesta
