"""Atlas BOS core/security/intentos_login — freno a la adivinanza de contraseñas.

Antes de 2026-12-15 `/api/auth/login` aceptaba intentos sin límite: un script
podía probar PINs de 4 dígitos de una cajera (10 000 combinaciones) o
contraseñas del SUPERADMIN a la velocidad de bcrypt. Ahora cada intento fallido
cuenta en tres ventanas de 15 minutos:

- equipo + usuario (`LIMITE_IP_USUARIO`): quien se equivoca de contraseña
  desde su caja espera unos minutos, no más.
- equipo (`LIMITE_IP`): un mismo equipo probando muchos usuarios. No aplica a
  la red privada del servidor (WMS y CRM entran por su gente desde ahí; ver
  `es_servicio_interno`): a esos los frenan las otras dos ventanas.
- usuario (`LIMITE_USUARIO`): muchos equipos probando un mismo usuario. Es alto
  a propósito: bajo, cualquiera podría dejar sin entrar a una cajera a media
  jornada tecleando mal su usuario a propósito.

Al pasar el tope la respuesta es 429 con `Retry-After`. Un acierto limpia el
contador de ese equipo + usuario.

Vive en memoria del proceso: producción corre un solo worker de uvicorn
(`Dockerfile`), así que el conteo es uno. Un deploy lo reinicia, y con varios
workers cada uno tendría el suyo (el tope se multiplicaría): si eso cambia,
muévelo a la base.
"""
from __future__ import annotations

import ipaddress
import logging
import math
import threading
import time
from collections import deque
from typing import Deque, Dict, Optional, Tuple

from fastapi import HTTPException, Request

log = logging.getLogger("atlas.seguridad")

VENTANA_SEG = 15 * 60
LIMITE_IP_USUARIO = 5
LIMITE_IP = 20
LIMITE_USUARIO = 30

_candado = threading.Lock()
_fallos: Dict[Tuple[str, ...], Deque[float]] = {}


def ip_de(request: Request) -> str:
    # uvicorn corre con --proxy-headers detrás de Caddy: `client.host` ya es la
    # IP real del cliente, no la del proxy.
    return (request.client.host if request.client else "") or "desconocida"


def es_servicio_interno(ip: str) -> bool:
    """La petición llega de la red privada del servidor, no de un navegador.

    El WMS y el CRM inician sesión por su gente desde su propio contenedor
    (`ATLAS_API_URL=http://atlas-one-prod:8000`, sin pasar por Caddy): todas sus
    personas comparten esa IP. Con la ventana por equipo, veinte PIN mal
    tecleados entre todas las bodegas dejarían sin entrar a todas. Un navegador
    nunca llega así: pasa por Caddy y trae su IP pública.
    """
    try:
        dir_ip = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return dir_ip.is_private or dir_ip.is_loopback


def _claves(ip: str, usuario: str):
    u = (usuario or "").strip().lower()
    claves = [(("iu", ip, u), LIMITE_IP_USUARIO), (("u", u), LIMITE_USUARIO)]
    if not es_servicio_interno(ip):
        claves.append((("i", ip), LIMITE_IP))
    return tuple(claves)


def _vigentes(clave, ahora: float) -> Deque[float]:
    cola = _fallos.get(clave)
    if cola is None:
        return deque()
    while cola and ahora - cola[0] >= VENTANA_SEG:
        cola.popleft()
    if not cola:
        _fallos.pop(clave, None)
    return cola


def segundos_de_espera(ip: str, usuario: str, ahora: Optional[float] = None) -> int:
    """0 si puede intentar; si no, cuántos segundos faltan para el siguiente."""
    ahora = time.monotonic() if ahora is None else ahora
    espera = 0.0
    with _candado:
        for clave, limite in _claves(ip, usuario):
            cola = _vigentes(clave, ahora)
            if len(cola) >= limite:
                # Se libera cuando caduca el fallo que dejó la cola en el tope.
                espera = max(espera, cola[len(cola) - limite] + VENTANA_SEG - ahora)
    return int(math.ceil(espera)) if espera > 0 else 0


def exigir_que_pueda_intentar(request: Request, usuario: str) -> None:
    espera = segundos_de_espera(ip_de(request), usuario)
    if espera:
        minutos = max(1, math.ceil(espera / 60))
        raise HTTPException(
            status_code=429,
            detail=(f"Demasiados intentos fallidos. Espera {minutos} "
                    f"minuto{'s' if minutos != 1 else ''} y vuelve a intentar."),
            headers={"Retry-After": str(espera)},
        )


def registrar_fallo(request: Request, usuario: str, ahora: Optional[float] = None) -> None:
    ip = ip_de(request)
    ahora = time.monotonic() if ahora is None else ahora
    topados = []
    with _candado:
        for clave, limite in _claves(ip, usuario):
            cola = _vigentes(clave, ahora)
            cola.append(ahora)
            _fallos[clave] = cola
            if len(cola) == limite:
                topados.append(clave[0])
    if topados:
        log.warning("login frenado: usuario=%r ip=%s ventanas=%s", usuario, ip, ",".join(topados))


def registrar_acierto(request: Request, usuario: str) -> None:
    u = (usuario or "").strip().lower()
    with _candado:
        _fallos.pop(("iu", ip_de(request), u), None)


def reiniciar() -> None:
    """Solo pruebas: vacía todos los contadores."""
    with _candado:
        _fallos.clear()
