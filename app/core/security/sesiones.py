"""Atlas BOS core/security/sesiones — emitir y cerrar sesiones (JWT con `tv`).

Un JWT vale 12 horas y antes no había forma de anularlo: a quien se le
desactivaba o se le cambiaba la contraseña seguía dentro hasta que caducara.
Ahora cada token lleva `tv` (la `users.token_version` al emitirlo) y
`get_current_user` rechaza el que no coincide. `cerrar_sesiones(user)` sube la
versión: todas las sesiones abiertas de esa persona caen en su siguiente
petición. Un token sin `tv` (emitido antes de este cambio) cuenta como versión 0,
así que el deploy no saca a nadie.
"""
from datetime import timedelta
from typing import Optional

from app.core.security.config import ACCESS_TOKEN_EXPIRE_MINUTES
from app.core.security.jwt import create_access_token


def version_de(user) -> int:
    return int(getattr(user, "token_version", 0) or 0)


def token_de_sesion(user, ctx_id=None, ctx_type: Optional[str] = None,
                    minutos: int = ACCESS_TOKEN_EXPIRE_MINUTES, **extra) -> str:
    datos = {"sub": user.username, "tv": version_de(user), **extra}
    if getattr(user, "role", None) is not None:
        datos["role"] = getattr(user.role, "value", user.role)
    if ctx_type is not None:
        datos["ctx_id"] = ctx_id
        datos["ctx_type"] = ctx_type
    return create_access_token(data=datos, expires_delta=timedelta(minutes=minutos))


def cerrar_sesiones(user) -> None:
    """Anula todas las sesiones abiertas del usuario (no hace commit)."""
    user.token_version = version_de(user) + 1
