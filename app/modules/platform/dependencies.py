"""Atlas BOS modules/platform/dependencies — SUPERADMIN/SUPPORT auth guards.

These are platform-domain (not transversal): all 26 callers are inside
`app/routers/platform/*`. Owning them here aligns with pack §10.

Phase 2 (S0.3): owns the bodies. The legacy `app.security` module remains
as a reverse-shim re-exporting these symbols for callers not yet rewritten.
"""
from fastapi import Depends, HTTPException, Request

from app.core.security.auth import get_current_user
from app.models.users import PlatformRole, User


def require_platform_admin(current_user: User = Depends(get_current_user)):
    """Allow SUPERADMIN or SUPPORT (read-only). Destructive endpoints must
    additionally check `platform_role == SUPERADMIN` inside the handler."""
    if current_user.platform_role not in (PlatformRole.SUPERADMIN, PlatformRole.SUPPORT):
        raise HTTPException(
            status_code=403,
            detail="Requiere Rol de Plataforma (SUPERADMIN o SUPPORT)",
        )
    return current_user


def require_superadmin(current_user: User = Depends(get_current_user)):
    """Strict SUPERADMIN guard for destructive ops."""
    if current_user.platform_role != PlatformRole.SUPERADMIN:
        raise HTTPException(status_code=403, detail="Requiere SUPERADMIN")
    return current_user


# Hueco 10 de docs/RBAC.md §5. SUPPORT es de solo lectura en /api/platform/*:
# cualquier método que no sea de lectura le responde 403, salvo lo que el
# soporte necesita para entrar a una tienda (la impersonación, que se audita).
# `set-support-context`/`clear-support-context` viven en app/main.py, fuera del
# paquete, y siguen abiertos a SUPPORT. Las escrituras sensibles además llevan
# `require_superadmin` en su handler: si alguien quita esta regla, no se abren.
_METODOS_DE_LECTURA = {"GET", "HEAD", "OPTIONS"}
ESCRITURAS_DE_SOPORTE = {
    "/api/platform/impersonate",
    "/api/platform/impersonate/exit",
}


def support_solo_lectura(
    request: Request,
    current_user: User = Depends(require_platform_admin),
):
    if (
        current_user.platform_role == PlatformRole.SUPPORT
        and request.method.upper() not in _METODOS_DE_LECTURA
        and request.url.path.rstrip("/") not in ESCRITURAS_DE_SOPORTE
    ):
        raise HTTPException(
            status_code=403,
            detail="SUPPORT es de solo lectura en la plataforma; pídeselo a un SUPERADMIN.",
        )
    return current_user
