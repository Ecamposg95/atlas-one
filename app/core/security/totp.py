"""Atlas BOS core/security/totp — segundo paso del login (códigos de 6 dígitos).

TOTP de RFC 6238 (SHA-1, 30 s, 6 dígitos): lo que leen Google Authenticator,
Microsoft Authenticator, 1Password, Authy, etc. Se escribe aquí con la
biblioteca estándar en vez de sumar una dependencia por 40 líneas.

El secreto se guarda cifrado (Fernet con una llave derivada de `SECRET_KEY`):
quien lea un respaldo de la base no puede generar códigos sin la llave del
servidor. Ojo: rotar `SECRET_KEY` deja ilegibles los secretos guardados; tras
rotarla, cada quien vuelve a activar su verificación en dos pasos.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import struct
import time
from typing import Optional
from urllib.parse import quote

from cryptography.fernet import Fernet, InvalidToken

from app.core.security.config import SECRET_KEY

PASO_SEG = 30
DIGITOS = 6
EMISOR = "Atlas ONE"

_fernet = Fernet(base64.urlsafe_b64encode(
    hashlib.sha256(("atlas-totp:" + SECRET_KEY).encode()).digest()
))


def nuevo_secreto() -> str:
    """160 bits en base32 sin relleno (lo que piden las apps)."""
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def cifrar(secreto: str) -> str:
    return _fernet.encrypt(secreto.encode()).decode()


def descifrar(guardado: Optional[str]) -> Optional[str]:
    if not guardado:
        return None
    try:
        return _fernet.decrypt(guardado.encode()).decode()
    except InvalidToken:
        return None


def _codigo(secreto: str, paso: int) -> str:
    llave = base64.b32decode(secreto + "=" * (-len(secreto) % 8), casefold=True)
    digest = hmac.new(llave, struct.pack(">Q", paso), hashlib.sha1).digest()
    corte = digest[-1] & 0x0F
    numero = struct.unpack(">I", digest[corte:corte + 4])[0] & 0x7FFFFFFF
    return str(numero % 10 ** DIGITOS).zfill(DIGITOS)


def paso_actual(ahora: Optional[float] = None) -> int:
    return int((time.time() if ahora is None else ahora) // PASO_SEG)


def codigo_en(secreto: str, ahora: Optional[float] = None) -> str:
    return _codigo(secreto, paso_actual(ahora))


def verificar(secreto: str, codigo: str, ultimo_paso: Optional[int] = None,
              ahora: Optional[float] = None) -> Optional[int]:
    """El paso que valida `codigo`, o None.

    Acepta un paso de holgura a cada lado (relojes desfasados ±30 s) y rechaza
    un paso igual o anterior a `ultimo_paso`: un código ya usado no entra dos
    veces aunque siga vigente.
    """
    codigo = "".join(ch for ch in (codigo or "") if ch.isdigit())
    if len(codigo) != DIGITOS:
        return None
    actual = paso_actual(ahora)
    for paso in (actual - 1, actual, actual + 1):
        if ultimo_paso is not None and paso <= ultimo_paso:
            continue
        if hmac.compare_digest(_codigo(secreto, paso), codigo):
            return paso
    return None


def uri_de_alta(secreto: str, usuario: str) -> str:
    etiqueta = quote(f"{EMISOR}:{usuario}")
    return (f"otpauth://totp/{etiqueta}?secret={secreto}"
            f"&issuer={quote(EMISOR)}&algorithm=SHA1&digits={DIGITOS}&period={PASO_SEG}")
