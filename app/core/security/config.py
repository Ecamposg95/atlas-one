"""Atlas BOS core/security/config — JWT secret, algorithm, password hasher, oauth scheme."""
import os
import warnings
from typing import Mapping, Optional

from dotenv import load_dotenv
from fastapi.security import OAuth2PasswordBearer
from passlib.context import CryptContext

# Igual que app/core/database.py: un `.env` local cuenta como variables de entorno.
load_dotenv()

_DEFAULT_SECRET = "atlas_erp_secret_key_change_me_in_prod"

# `ATLAS_ENTORNO` decide a mano; si no está, manda la base: Postgres = producción
# (el VPS solo define DATABASE_URL de Postgres, no hay otra variable de entorno
# que diga "prod"), SQLite = pruebas o desarrollo local.
_ENTORNOS_NO_PRODUCTIVOS = {"desarrollo", "dev", "local", "pruebas", "test"}


def es_produccion(env: Optional[Mapping[str, str]] = None) -> bool:
    env = os.environ if env is None else env
    entorno = (env.get("ATLAS_ENTORNO") or "").strip().lower()
    if entorno:
        return entorno not in _ENTORNOS_NO_PRODUCTIVOS
    url = (env.get("DATABASE_URL") or "").strip().lower()
    return url.startswith("postgres")


def resolver_secret_key(env: Optional[Mapping[str, str]] = None) -> str:
    """Hueco 1 de docs/RBAC.md §5: en producción no hay respaldo.

    Sin `SECRET_KEY` (o con el valor público del repositorio) cualquiera que lea
    el código firma un JWT de SUPERADMIN. En producción la app no arranca; en
    pruebas y desarrollo se usa el valor por omisión con un aviso.
    """
    env = os.environ if env is None else env
    secreto = env.get("SECRET_KEY") or ""
    if secreto.strip() and secreto != _DEFAULT_SECRET:
        return secreto  # tal cual: recortarlo invalidaría las sesiones vigentes
    if es_produccion(env):
        raise RuntimeError(
            "SECRET_KEY no configurada (o con el valor por omisión del repositorio) "
            "en producción: la app no arranca. Define SECRET_KEY en el entorno "
            "(openssl rand -hex 32). Para desarrollo local con Postgres usa "
            "ATLAS_ENTORNO=desarrollo."
        )
    warnings.warn(
        "SECRET_KEY no configurada — usando valor por defecto (solo pruebas/desarrollo).",
        stacklevel=2,
    )
    return _DEFAULT_SECRET


SECRET_KEY = resolver_secret_key()

ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 60 * 12

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto", bcrypt__ident="2a")
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/login", auto_error=False)
