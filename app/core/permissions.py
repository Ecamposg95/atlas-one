"""Atlas BOS core/permissions — cross-cutting permission gates.

Owns `require_module` (feature-flag gate per organization). The legacy
role-template matrix lives in `app.core.role_permissions` and is re-exported
here as `role_permissions` for forward compatibility — eventual cleanup
moves the dual RBAC into a coherent module in a later phase.
"""
from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security.auth import get_current_user
from app.core.tenant_context import get_current_active_organization
from app.models.modules import OrganizationModule
from app.models.users import PlatformRole, User, UserOrganization
from app.core import role_permissions  # noqa: F401  (legacy DAXPOS_ROLE_VIEWS lives here)


# Módulo que toda organización tiene encendido aunque no haya fila: la misma
# regla que `/api/users/me/context` (`enabled_modules = {"core", …encendidos}`).
MODULOS_SIEMPRE_ENCENDIDOS = frozenset({"core"})


def modulo_encendido(db: Session, org_id: int, *claves: str) -> bool:
    """¿Alguna de `claves` está encendida para la organización?

    Misma regla que ve la interfaz (`/me/context.enabled_modules`): `core`
    siempre, el resto según `organization_modules.is_enabled`. No consulta el
    plan ni el preset: eso dice qué *se puede* encender, no qué está encendido.
    """
    if any(c in MODULOS_SIEMPRE_ENCENDIDOS for c in claves):
        return True
    return db.query(
        db.query(OrganizationModule).filter(
            OrganizationModule.organization_id == org_id,
            OrganizationModule.module_key.in_(claves),
            OrganizationModule.is_enabled == True,  # noqa: E712
        ).exists()
    ).scalar()


def _mensaje_modulo_apagado(module_key: str) -> str:
    return f"El módulo '{module_key}' no está habilitado para esta organización."


def exigir_modulo(db: Session, org_id: int, module_key: str, *alternativas: str) -> None:
    """Versión imperativa de `require_module`, para cuando el candado depende
    de lo que trae la petición (p. ej. editar la variante única vs. una talla)."""
    if not modulo_encendido(db, org_id, module_key, *alternativas):
        raise HTTPException(status_code=403, detail=_mensaje_modulo_apagado(module_key))


def require_module(module_key: str, *alternativas: str):
    """FastAPI dependency factory: ensure `module_key` is enabled for the active org.

    `alternativas`: otras claves que también abren la puerta (una clave vieja que
    se está retirando, p.ej. `warehouse` → `logistics`). Basta una encendida.

    Candado para todos los roles de la organización, ADMINISTRADOR y DUEÑO
    incluidos (hueco 7 de docs/RBAC.md, cerrado 2026-12-11: antes ellos pasaban
    con el módulo apagado). Solo el SUPERADMIN de plataforma conserva el paso:
    soporte necesita ver la pantalla de una tienda aunque el módulo esté apagado.
    """
    claves = (module_key, *alternativas)

    async def _enforce(
        request: Request,
        current_user: User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ):
        if getattr(current_user, "platform_role", None) == PlatformRole.SUPERADMIN:
            return True

        try:
            org_id = get_current_active_organization(request, None, current_user, db)
        except Exception:
            assoc = db.query(UserOrganization).filter(
                UserOrganization.user_id == current_user.id
            ).first()
            org_id = assoc.organization_id if assoc else None

        if not org_id:
            raise HTTPException(status_code=403, detail="No organization context found")

        if not modulo_encendido(db, org_id, *claves):
            raise HTTPException(status_code=403, detail=_mensaje_modulo_apagado(module_key))
        return True

    return _enforce


def tiene_capacidad(db: Session, org_id: int, clave: str) -> bool:
    """¿La organización puede usar esa función del catálogo?

    Lista blanca: una clave que no esté en el catálogo se considera siempre
    disponible. Así, agregar un candado nuevo exige declararlo primero.
    """
    try:
        from app.capacidades import modulo_de

        modulo = modulo_de(clave)
    except Exception:  # catálogo ausente o ilegible: la promesa es fallar abierto
        return True

    if modulo is None:
        return True
    return bool(db.query(
        db.query(OrganizationModule).filter(
            OrganizationModule.organization_id == org_id,
            OrganizationModule.module_key == modulo,
            OrganizationModule.is_enabled == True,  # noqa: E712
        ).exists()
    ).scalar())
