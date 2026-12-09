"""Roles confinados: solo alcanzan las rutas de su lista.

El RBAC del resto de la API es de lista negra (cada endpoint decide a quién
rechaza) y un rol nuevo hereda todo lo que nadie pensó en negarle: reportes,
gastos, cortes de caja (docs/RBAC.md §5). Para un rol que NO debe ver dinero
eso no sirve: aquí la regla se invierte. Un rol listado en `RUTAS_PERMITIDAS`
solo entra a esos prefijos de `/api/`; todo lo demás responde 403, exista o no
un candado propio en el endpoint.

Lo llama `get_current_user`, así que cubre cualquier endpoint autenticado,
incluidos los que se agreguen después. Los roles que no están en la lista no
cambian en nada.
"""
from fastapi import HTTPException

# Prefijos de ruta. Los marcados con método solo abren ese método.
_LECTURA = ("GET", "HEAD", "OPTIONS")

RUTAS_PERMITIDAS = {
    # Bodeguero (2026-12-03): su bodega y lo mínimo para que la pantalla
    # arranque (sesión, contexto, sucursales, avisos). Sin ventas, caja,
    # reportes, clientes, gastos ni catálogo con costos.
    "BODEGUERO": (
        ("/api/bodegas", None),
        ("/api/auth", None),
        ("/api/users/me", None),
        ("/api/announcements/active", _LECTURA),
        ("/api/org/capabilities", _LECTURA),
        ("/api/organization/exchange-rate", _LECTURA),
        ("/api/organization/card-surcharge", _LECTURA),
        ("/api/branches", _LECTURA),
    ),
    # Cliente del portal (2026-12-09, auditoría C1): la cuenta se crea sin
    # autenticar en /api/portal/booking/register con membresía en la org, así
    # que sin esta lista leía la API del personal (cartera de clientes con RFC,
    # teléfono y saldo). Solo su portal y su sesión.
    "CLIENTE": (
        ("/api/portal", None),
        ("/api/auth", None),
        ("/api/users/me", None),
        ("/api/announcements/active", _LECTURA),
        ("/api/org/capabilities", _LECTURA),
    ),
}

_MENSAJE = {
    "BODEGUERO": "Tu usuario solo tiene acceso a Bodega.",
    "CLIENTE": "Tu usuario solo tiene acceso al portal de clientes.",
}


def _coincide(ruta: str, prefijo: str) -> bool:
    return ruta == prefijo or ruta.startswith(prefijo + "/")


def exigir_ruta_permitida(rol, metodo: str, ruta: str) -> None:
    """403 si el rol es confinado y la ruta de `/api/` no está en su lista."""
    clave = getattr(rol, "value", rol)
    permitidas = RUTAS_PERMITIDAS.get(clave)
    if permitidas is None or not ruta.startswith("/api/"):
        return
    ruta = ruta.rstrip("/") or "/"
    for prefijo, metodos in permitidas:
        if _coincide(ruta, prefijo) and (metodos is None or metodo.upper() in metodos):
            return
    raise HTTPException(status_code=403, detail=_MENSAJE.get(clave, "Tu usuario no tiene acceso a esta sección."))
