"""Seguridad, tercer paquete: huecos 1, 5, 9 y 10 de docs/RBAC.md §5.

1. SECRET_KEY: en producción (Postgres o `ATLAS_ENTORNO` productivo) la app no
   arranca sin una llave propia; en pruebas/desarrollo sí.
10. SUPPORT es de solo lectura en /api/platform/* (impersonar sí puede).
5 y 9. Lo que un SUPERADMIN escribe en una organización donde no es miembro
   (`X-Organization-ID` o cookie de soporte) queda en `PlatformAuditLog`.
"""
import json
import os
import subprocess
import sys

import pytest

from app.core.security import create_access_token
from app.core.security.config import _DEFAULT_SECRET, es_produccion, resolver_secret_key
from app.models.organization import Organization
from app.models.platform import PlatformAuditLog
from app.models.users import PlatformRole, Role
from tests.conftest import _make_user

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PG = "postgresql://u:p@db:5432/x"


# ── Hueco 1 ───────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("env, prod", [
    ({"DATABASE_URL": PG}, True),
    ({"DATABASE_URL": "postgres://u:p@h/x"}, True),
    ({"DATABASE_URL": "sqlite:///file::memory:?cache=shared"}, False),
    ({}, False),
    ({"DATABASE_URL": PG, "ATLAS_ENTORNO": "desarrollo"}, False),
    ({"DATABASE_URL": "sqlite:///x.db", "ATLAS_ENTORNO": "produccion"}, True),
])
def test_que_cuenta_como_produccion(env, prod):
    assert es_produccion(env) is prod


@pytest.mark.parametrize("secreto", [None, "", "   ", _DEFAULT_SECRET])
def test_produccion_sin_llave_propia_no_arranca(secreto):
    env = {"DATABASE_URL": PG}
    if secreto is not None:
        env["SECRET_KEY"] = secreto
    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        resolver_secret_key(env)


def test_produccion_con_llave_la_usa_tal_cual():
    assert resolver_secret_key({"DATABASE_URL": PG, "SECRET_KEY": " abc123 "}) == " abc123 "


def test_pruebas_sin_llave_usan_el_valor_por_omision():
    with pytest.warns(UserWarning):
        assert resolver_secret_key({"DATABASE_URL": "sqlite:///x.db"}) == _DEFAULT_SECRET


def _importar_config(env_extra):
    env = {k: v for k, v in os.environ.items() if k not in ("SECRET_KEY", "ATLAS_ENTORNO", "DATABASE_URL")}
    env.update(env_extra)
    env["PYTHONPATH"] = RAIZ
    return subprocess.run(
        [sys.executable, "-c", "import app.core.security.config"],
        cwd=RAIZ, env=env, capture_output=True, text=True, timeout=120,
    )


def test_arranque_real_en_produccion_sin_llave_falla():
    r = _importar_config({"DATABASE_URL": PG})
    assert r.returncode != 0
    assert "SECRET_KEY" in r.stderr


def test_arranque_real_en_produccion_con_llave_y_en_pruebas_sin_llave():
    assert _importar_config({"DATABASE_URL": PG, "SECRET_KEY": "x" * 64}).returncode == 0
    assert _importar_config({"DATABASE_URL": "sqlite:///file::memory:?cache=shared"}).returncode == 0
    assert _importar_config({"DATABASE_URL": PG, "ATLAS_ENTORNO": "desarrollo"}).returncode == 0


# ── Hueco 10 ──────────────────────────────────────────────────────────────────

@pytest.fixture()
def auth_soporte(db, org):
    u = _make_user(db, org, None, "soporte_seg3", Role.ADMINISTRADOR, PlatformRole.SUPPORT)
    return {"Authorization": f"Bearer {create_access_token(data={'sub': u.username})}"}


def _escrituras_cerradas(org_id):
    return [
        ("post", "/api/platform/organizations", {"json": {"name": "Intrusa"}}),
        ("put", f"/api/platform/organizations/{org_id}", {"json": {"phone": "5550001111"}}),
        ("put", f"/api/platform/organizations/{org_id}", {"json": {"status": "SUSPENDED", "is_active": False}}),
        ("put", f"/api/platform/organizations/{org_id}", {"json": {"perfil_ui": "basico"}}),
        ("post", f"/api/platform/organizations/{org_id}/archive", {}),
        ("post", f"/api/platform/organizations/{org_id}/unarchive", {}),
        ("post", f"/api/platform/organizations/{org_id}/suspend", {}),
        ("post", f"/api/platform/organizations/{org_id}/activate", {}),
        ("patch", f"/api/platform/organizations/{org_id}/industry?industry_type=RETAIL", {}),
        ("post", f"/api/platform/organizations/{org_id}/apply-preset", {}),
        ("post", f"/api/platform/organizations/{org_id}/reset-preset", {}),
        ("patch", f"/api/platform/organizations/{org_id}/modules/pos?enable=false", {}),
        ("get", "/api/platform/audit/logs", {}),
        # Fuera de la lista del hueco: la regla del paquete las cierra también.
        ("post", "/api/platform/branches", {"json": {"name": "X", "organization_id": org_id}}),
        ("post", "/api/platform/alerts/scan", {}),
    ]


def test_support_recibe_403_en_cada_escritura_cerrada(client, db, org, auth_soporte):
    antes = (org.name, org.status, org.is_active, org.industry_type)
    for metodo, url, kw in _escrituras_cerradas(org.id):
        r = getattr(client, metodo)(url, headers=auth_soporte, **kw)
        assert r.status_code == 403, f"{metodo.upper()} {url}: {r.status_code} {r.text}"
    db.expire_all()
    o = db.query(Organization).filter(Organization.id == org.id).one()
    assert (o.name, o.status, o.is_active, o.industry_type) == antes
    assert db.query(Organization).filter(Organization.name == "Intrusa").count() == 0


def test_support_sigue_leyendo(client, org, auth_soporte):
    for url in (
        "/api/platform/organizations",
        f"/api/platform/organizations/{org.id}",
        f"/api/platform/organizations/{org.id}/modules",
        f"/api/platform/organizations/{org.id}/dependencies",
        "/api/platform/stats/top-tenants",
        "/api/platform/branches",
        "/api/platform/users",
    ):
        r = client.get(url, headers=auth_soporte)
        assert r.status_code == 200, f"GET {url}: {r.status_code} {r.text}"


def test_support_puede_impersonar_con_auditoria(client, db, org, auth_soporte):
    r = client.post(f"/api/platform/impersonate?org_id={org.id}&reason=ticket-42", headers=auth_soporte)
    assert r.status_code == 200, r.text
    assert client.post("/api/platform/impersonate/exit", headers=auth_soporte).status_code == 200
    acciones = {a.action for a in db.query(PlatformAuditLog).all()}
    assert {"IMPERSONATE_START", "IMPERSONATE_END"} <= acciones
    r = client.post("/api/platform/set-support-context", json={"organization_id": org.id}, headers=auth_soporte)
    assert r.status_code == 200


def test_superadmin_conserva_las_escrituras(client, db, org, auth_superadmin):
    h = auth_superadmin
    assert client.put(f"/api/platform/organizations/{org.id}", json={"phone": "5550002222"}, headers=h).status_code == 200
    assert client.post(f"/api/platform/organizations/{org.id}/suspend", headers=h).status_code == 200
    assert client.post(f"/api/platform/organizations/{org.id}/activate", headers=h).status_code == 200
    assert client.get("/api/platform/audit/logs", headers=h).status_code == 200
    r = client.post("/api/platform/organizations", json={"name": "Nueva seg3"}, headers=h)
    assert r.status_code == 200, r.text


# ── Huecos 5 y 9 ──────────────────────────────────────────────────────────────

@pytest.fixture()
def org_ajena(db):
    o = Organization(name="Ajena seg3", status="ACTIVE")
    db.add(o)
    db.flush()
    return o


def _huella(db, org_id):
    db.expire_all()
    return db.query(PlatformAuditLog).filter(
        PlatformAuditLog.action == "TENANT_WRITE_AS_PLATFORM",
        PlatformAuditLog.entity_id == str(org_id),
    ).all()


def test_superadmin_escribiendo_en_org_ajena_deja_huella(client, db, superadmin, auth_superadmin, org_ajena):
    r = client.post("/api/customers/", json={"name": "Cliente seg3"},
                    headers={**auth_superadmin, "X-Organization-ID": str(org_ajena.id)})
    assert r.status_code == 200, r.text
    filas = _huella(db, org_ajena.id)
    assert len(filas) == 1
    f = filas[0]
    assert f.actor_user_id == superadmin.id and f.entity_type == "ORGANIZATION"
    datos = json.loads(f.payload)
    assert datos["metodo"] == "POST"
    assert datos["ruta"] == "/api/customers/"
    assert datos["status"] == 200
    assert datos["via"] == "header"


def test_la_huella_queda_aunque_la_escritura_falle(client, db, auth_superadmin, org_ajena):
    h = {**auth_superadmin, "X-Organization-ID": str(org_ajena.id)}
    r1 = client.post("/api/customers/", json={}, headers=h)
    assert r1.status_code == 422
    r2 = client.post("/api/customers/999999/pay", json={"amount": "10"}, headers=h)
    assert r2.status_code >= 400
    estados = sorted(json.loads(f.payload)["status"] for f in _huella(db, org_ajena.id))
    assert estados == sorted([r1.status_code, r2.status_code])


def test_la_cookie_de_soporte_tambien_deja_huella(client, db, auth_superadmin, org_ajena):
    client.cookies.set("support_org_id", str(org_ajena.id))
    try:
        r = client.post("/api/customers/", json={"name": "Por cookie"}, headers=auth_superadmin)
    finally:
        client.cookies.clear()
    assert r.status_code == 200, r.text
    filas = _huella(db, org_ajena.id)
    assert len(filas) == 1 and json.loads(filas[0].payload)["via"] == "cookie"


def test_sin_huella_en_su_propia_org_ni_en_lecturas(client, db, org, auth_superadmin, org_ajena):
    r = client.post("/api/customers/", json={"name": "En casa"},
                    headers={**auth_superadmin, "X-Organization-ID": str(org.id)})
    assert r.status_code == 200, r.text
    assert client.get("/api/customers/", headers={**auth_superadmin, "X-Organization-ID": str(org_ajena.id)}).status_code == 200
    assert _huella(db, org.id) == []
    assert _huella(db, org_ajena.id) == []
