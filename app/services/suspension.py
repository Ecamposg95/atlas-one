"""Suspensión de una tienda completa (2026-12-21).

Una organización con `status == "SUSPENDED"` no opera: cualquier petición
autenticada de su gente responde 403 con la cabecera `X-Atlas-Bloqueo:
cuenta-suspendida`, y el frontend la lleva a la pantalla «Cuenta suspendida».
El personal de plataforma (SUPERADMIN, SUPPORT) nunca queda bloqueado: tiene
que poder entrar a la tienda para revisarla y reactivarla.

Archivar (`is_active = False`) es otra cosa y aquí no se toca: solo oculta la
organización en la plataforma.

La cola de ventas sin conexión del POS reconoce la cabecera y NO descarta lo
encolado (`frontend/src/utils/offlineQueue.ts`): esas ventas ya se cobraron y
se suben solas cuando la tienda se reactiva.
"""
from datetime import datetime, timezone
from typing import Optional

from fastapi import HTTPException, Request
from sqlalchemy.orm import Session

SUSPENDIDA = "SUSPENDED"
ACTIVA = "ACTIVE"

# Por qué se suspendió. Solo la de adeudo se reactiva sola al registrar el
# pago (app/modules/suscripciones/corte.py).
ORIGEN_ADEUDO = "adeudo"
ORIGEN_MANUAL = "manual"

CABECERA_BLOQUEO = "X-Atlas-Bloqueo"
VALOR_BLOQUEO = "cuenta-suspendida"

MOTIVO_POR_OMISION = "Tu cuenta está suspendida. Comunícate con Atlas para reactivarla."

# Rutas que una tienda suspendida sí puede llamar: la pantalla «Cuenta
# suspendida» pregunta aquí si ya la reactivaron. (El logout no pide sesión.)
RUTAS_LIBRES = frozenset({"/api/auth/estado-cuenta"})


def _es_plataforma(user) -> bool:
    from app.models.users import PlatformRole
    return user.platform_role in (PlatformRole.SUPERADMIN, PlatformRole.SUPPORT)


def organizacion_del_pedido(db: Session, user, request: Optional[Request]) -> Optional[tuple]:
    """(id, status) de la organización a la que va la petición: la de la
    cabecera `X-Organization-ID` si el usuario es miembro activo de ella; si
    no, su membresía principal (la misma regla que `tenant_context`). None si
    el usuario no tiene membresías.

    Solo lee `id` y `status`, columnas que existen desde siempre: esto corre
    en CADA petición y no debe depender de una migración reciente."""
    from app.models.organization import Organization
    from app.models.users import UserOrganization

    filas = (
        db.query(Organization.id, Organization.status)
        .join(UserOrganization, UserOrganization.organization_id == Organization.id)
        .filter(
            UserOrganization.user_id == user.id,
            UserOrganization.is_active == True,  # noqa: E712
        )
        .order_by(Organization.id.asc())
        .all()
    )
    if not filas:
        return None
    pedida = request.headers.get("X-Organization-ID") if request is not None else None
    if pedida:
        try:
            pedida_id = int(pedida)
        except (TypeError, ValueError):
            pedida_id = None
        for fila in filas:
            if fila[0] == pedida_id:
                return fila[0], fila[1]
    return filas[0][0], filas[0][1]


def exigir_cuenta_activa(db: Session, user, request: Request) -> None:
    """403 si la tienda del usuario está suspendida. Lo llama
    `get_current_user`, así que cubre todos los routers."""
    if _es_plataforma(user):
        return
    if request.url.path in RUTAS_LIBRES:
        return
    org = organizacion_del_pedido(db, user, request)
    if org is None or org[1] != SUSPENDIDA:
        return
    raise HTTPException(
        status_code=403,
        detail="Cuenta suspendida. Comunícate con Atlas para reactivarla.",
        headers={CABECERA_BLOQUEO: VALOR_BLOQUEO},
    )


def estado_de_cuenta(db: Session, user, request: Request) -> dict:
    """Lo que pinta la pantalla «Cuenta suspendida»."""
    from app.models.organization import Organization

    libre = {"suspendida": False, "organizacion": None, "motivo": None, "desde": None}
    if _es_plataforma(user):
        return libre
    fila = organizacion_del_pedido(db, user, request)
    if fila is None:
        return libre
    org = db.query(Organization).filter(Organization.id == fila[0]).first()
    if org is None or org.status != SUSPENDIDA:
        return {**libre, "organizacion": org.name if org else None}
    return {
        "suspendida": True,
        "organizacion": org.name,
        "motivo": org.suspension_motivo or MOTIVO_POR_OMISION,
        "desde": org.suspendida_en.isoformat() if org.suspendida_en else None,
    }


def suspender(org, motivo: Optional[str] = None, origen: str = ORIGEN_MANUAL) -> None:
    """Suspende la organización. No hace commit ni audita: eso es del router."""
    org.status = SUSPENDIDA
    org.suspension_motivo = (motivo or "").strip()[:300] or None
    org.suspension_origen = origen
    org.suspendida_en = datetime.now(timezone.utc)


def reactivar(org) -> None:
    org.status = ACTIVA
    org.suspension_motivo = None
    org.suspension_origen = None
    org.suspendida_en = None
