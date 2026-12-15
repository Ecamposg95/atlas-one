"""Atlas BOS core/security/guards — generic role guards (admin, owner)."""
from fastapi import Depends, HTTPException

from app.core.security.auth import get_current_user
from app.models.users import PlatformRole, Role


def require_admin_or_owner(current_user=Depends(get_current_user)):
    if current_user.platform_role == PlatformRole.SUPERADMIN:
        return current_user
    if current_user.role not in (Role.ADMINISTRADOR, Role.DUEÑO):
        raise HTTPException(status_code=403, detail="No autorizado")
    return current_user


# Quién mueve dinero en la caja: cobrar, cancelar un ticket, abrir/cerrar turno,
# entradas y salidas de efectivo, registrar o autorizar una devolución y
# convertir una cotización en venta. Lista blanca (hueco 22 de docs/RBAC.md):
# un rol nuevo no hereda la caja por omisión. SOPORTE_OPERATIVO queda fuera
# (su menú es consulta y cotización móvil, sin POS); BODEGUERO y CLIENTE ya
# están confinados en `rol_confinado.py`. El VENDEDOR sí cobra: es rol de
# mostrador con «Cobrar» y «Corte de caja» en su menú (`ROLE_ROUTES.VENDEDOR`).
ROLES_DE_CAJA = frozenset({
    Role.ADMINISTRADOR, Role.DUEÑO, Role.GERENTE, Role.CAJERO, Role.VENDEDOR,
})


def require_rol_de_caja(current_user=Depends(get_current_user)):
    """Dependencia: 403 si el rol no maneja la caja (ver `ROLES_DE_CAJA`)."""
    if current_user.platform_role == PlatformRole.SUPERADMIN:
        return current_user
    if current_user.role not in ROLES_DE_CAJA:
        raise HTTPException(
            status_code=403,
            detail="Tu rol no maneja la caja: no puede cobrar, devolver ni mover efectivo.",
        )
    return current_user
