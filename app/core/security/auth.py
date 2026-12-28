"""Atlas BOS core/security/auth — JWT/cookie auth dependency.

`get_current_user` is the canonical FastAPI dependency for authenticated
routes. Reads JWT from Authorization header or `access_token` cookie,
validates against User table, attaches ctx_id/ctx_type to request state.
"""
from typing import Optional

from fastapi import Depends, HTTPException, Request, status
from jose import JWTError, jwt
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security.config import ALGORITHM, SECRET_KEY, oauth2_scheme
from app.core.security.rol_confinado import exigir_ruta_permitida
from app.models import User


async def get_current_user(
    request: Request,
    token: Optional[str] = Depends(oauth2_scheme),
    db: Session = Depends(get_db),
):
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Credenciales no válidas",
        headers={"WWW-Authenticate": "Bearer"},
    )

    # Header token; fallback to cookie.
    if not token:
        token = request.cookies.get("access_token")
        if token and token.startswith("Bearer "):
            token = token.split(" ")[1]

    if not token:
        raise credentials_exception

    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        username: str = payload.get("sub")
        if username is None:
            raise credentials_exception

        ctx_id = payload.get("ctx_id")
        ctx_type = payload.get("ctx_type")
    except JWTError:
        raise credentials_exception

    user = db.query(User).filter(User.username == username).first()
    if user is None:
        raise credentials_exception
    if not user.is_active:
        raise HTTPException(status_code=403, detail="Usuario inactivo")
    # Un token de un solo uso (segundo paso del login) no abre sesión.
    if payload.get("uso"):
        raise credentials_exception
    # Sesión cerrada desde que se emitió el token (ver app/core/security/sesiones.py).
    try:
        tv = int(payload.get("tv") or 0)
    except (TypeError, ValueError):
        raise credentials_exception
    if tv != int(user.token_version or 0):
        raise HTTPException(
            status_code=401,
            detail="Tu sesión se cerró. Vuelve a iniciar sesión.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # Tienda suspendida: nadie de la tienda opera (app/services/suspension.py).
    from app.services.suspension import exigir_cuenta_activa
    exigir_cuenta_activa(db, user, request)

    # Roles confinados (bodeguero): fuera de su lista de rutas, 403.
    exigir_ruta_permitida(user.role, request.method, request.url.path)

    request.state.ctx_id = ctx_id
    request.state.ctx_type = ctx_type
    return user
