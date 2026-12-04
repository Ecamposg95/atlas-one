"""Rol BODEGUERO: existe, entra a lo suyo y no alcanza nada de dinero.

El resto de la API rechaza por lista negra, así que un rol nuevo heredaba
reportes, cortes y gastos. `rol_confinado` lo invierte para este rol; esta
prueba recorre TODAS las rutas GET de la app para que un endpoint nuevo no
quede abierto por descuido.
"""
import pytest

from app.core.security.rol_confinado import RUTAS_PERMITIDAS, exigir_ruta_permitida
from app.models.users import Role
from conftest import _auth_header, _make_user


@pytest.fixture()
def bodeguero(db, org, branch_a):
    u = _make_user(db, org, branch_a, "bodeguero_rol_t", Role.BODEGUERO)
    db.commit()
    return u


def _h(user, org):
    return {**_auth_header(user), "X-Organization-ID": str(org.id)}


def _permitida(ruta: str) -> bool:
    return any(ruta == p or ruta.startswith(p + "/") for p, _ in RUTAS_PERMITIDAS["BODEGUERO"])


def test_el_rol_existe_y_tiene_contexto(client, org, bodeguero):
    r = client.get("/api/users/me/context", headers=_h(bodeguero, org))
    assert r.status_code == 200, r.text
    assert client.get("/api/users/me", headers=_h(bodeguero, org)).json()["role"] == "BODEGUERO"


def test_no_alcanza_ninguna_ruta_fuera_de_su_lista(client, app, org, bodeguero):
    h = _h(bodeguero, org)
    abiertas = []
    for r in app.routes:
        metodos = getattr(r, "methods", None) or set()
        if "GET" not in metodos or not r.path.startswith("/api/") or _permitida(r.path.rstrip("/")):
            continue
        ruta = r.path.replace("{", "").replace("}", "")   # un id cualquiera: el 403 va antes
        try:
            codigo = client.get(ruta, headers=h).status_code
        except Exception as ex:   # noqa: BLE001 - un 500 del endpoint también cuenta como "entró"
            codigo = type(ex).__name__
        if codigo in (403, 401, 404, 405):
            continue
        # Una ruta pública (reservas del portal, descarga del agente) responde
        # igual sin sesión: no es un acceso del rol.
        try:
            sin_sesion = client.get(ruta).status_code
        except Exception as ex:   # noqa: BLE001
            sin_sesion = type(ex).__name__
        if sin_sesion != codigo:
            abiertas.append(f"{codigo} {r.path}")
    assert abiertas == []


@pytest.mark.parametrize("metodo,ruta", [
    ("post", "/api/sales/"),
    ("get", "/api/sales/"),
    ("get", "/api/sales/stats"),
    ("get", "/api/cash/status"),
    ("get", "/api/cash/history"),
    ("post", "/api/cash/open"),
    ("get", "/api/reports/dashboard"),
    ("get", "/api/reports/daily-summary"),
    ("get", "/api/customers/"),
    ("get", "/api/expenses/"),
    ("get", "/api/purchases/"),
    ("get", "/api/products/"),
    ("post", "/api/inventory/adjust"),
    ("post", "/api/inventory/transfer"),
    ("post", "/api/branches/"),
    ("get", "/api/users/"),
])
def test_dinero_y_catalogo_cerrados(client, org, bodeguero, metodo, ruta):
    r = getattr(client, metodo)(ruta, headers=_h(bodeguero, org), **({"json": {}} if metodo == "post" else {}))
    assert r.status_code == 403 and "Bodega" in r.json()["detail"], f"{ruta}: {r.status_code} {r.text[:120]}"


def test_lo_minimo_para_arrancar_la_pantalla_si_abre(client, org, bodeguero):
    h = _h(bodeguero, org)
    for ruta in ("/api/users/me", "/api/branches/", "/api/announcements/active"):
        assert client.get(ruta, headers=h).status_code == 200, ruta


def test_los_demas_roles_no_cambian():
    for rol in (Role.CAJERO, Role.GERENTE, Role.ADMINISTRADOR, Role.DUEÑO, Role.VENDEDOR, "CAJERO"):
        exigir_ruta_permitida(rol, "POST", "/api/sales/")   # no lanza
    exigir_ruta_permitida(Role.BODEGUERO, "GET", "/pos")     # la SPA no es /api/
