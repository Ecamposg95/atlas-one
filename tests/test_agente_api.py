"""API del agente (`/api/agente/v1`): scopes, aislamiento, simulación, idempotencia y auditoría."""
import json

import pytest

from app.core.security import channel_keys
from app.models.organization import Branch, BranchType, Organization
from app.models.platform import ApiKey, PlatformAuditLog
from app.models.users import Role
from app.modules.agente_api.models import AgenteIdempotencia
from app.modules.platform.api_keys import generate_api_key
from tests.conftest import _make_user

BASE = "/api/agente/v1"
TODO = ["admin:read", "branches:write"]


@pytest.fixture(autouse=True)
def _limpiar_estado():
    channel_keys.reiniciar_rate_limit()
    yield
    channel_keys.reiniciar_rate_limit()


def _emitir(db, org, scopes):
    full, prefix, hashed = generate_api_key()
    row = ApiKey(organization_id=org.id, name="agente", prefix=prefix,
                 hashed_key=hashed, scopes=json.dumps(scopes))
    db.add(row)
    db.flush()
    return full, row


def _h(k, clave=None):
    h = {"Authorization": f"Bearer {k}"}
    if clave:
        h["Idempotency-Key"] = clave
    return h


@pytest.fixture()
def otra_org(db):
    o = Organization(name="Otra Org", status="ACTIVE")
    db.add(o)
    db.flush()
    db.add(Branch(name="Ajena", branch_type=BranchType.STORE, can_sell=True,
                  is_active=True, organization_id=o.id))
    db.flush()
    return o


# ── Autenticación y scopes ───────────────────────────────────────────────────
def test_no_pide_el_modulo_del_canal(client, db, org, branch_a):
    k, _ = _emitir(db, org, ["admin:read"])
    r = client.get(f"{BASE}/sucursales", headers=_h(k))
    assert r.status_code == 200


def test_sin_llave_y_con_jwt(client, db, org, auth_admin):
    assert client.get(f"{BASE}/sucursales").status_code == 401
    assert client.get(f"{BASE}/sucursales", headers=auth_admin).status_code == 401
    assert client.post(f"{BASE}/sucursales", json={"nombre": "X"}, headers=auth_admin).status_code == 401


def test_cada_ruta_pide_su_scope(client, db, org):
    canal, _ = _emitir(db, org, ["catalog:read", "leads:write"])
    lectura, _ = _emitir(db, org, ["admin:read"])
    escritura, _ = _emitir(db, org, ["branches:write"])
    assert client.get(f"{BASE}/sucursales", headers=_h(canal)).status_code == 403
    assert client.get(f"{BASE}/usuarios", headers=_h(canal)).status_code == 403
    assert client.get(f"{BASE}/usuarios", headers=_h(escritura)).status_code == 403
    r = client.post(f"{BASE}/sucursales", json={"nombre": "X"}, headers=_h(lectura, "c1"))
    assert r.status_code == 403
    assert db.query(Branch).filter(Branch.organization_id == org.id).count() == 0


def test_la_llave_del_agente_no_vale_en_rutas_de_usuario(client, db, org):
    k, _ = _emitir(db, org, TODO)
    assert client.get("/api/branches/", headers=_h(k)).status_code == 401
    assert client.post("/api/branches/", json={"name": "X"}, headers=_h(k)).status_code == 401


def test_el_superadmin_puede_emitir_los_scopes_nuevos(client, db, org, auth_superadmin):
    r = client.post("/api/platform/api-keys", headers=auth_superadmin,
                    json={"organization_id": org.id, "name": "Cortex", "scopes": TODO})
    assert r.status_code == 201 and r.json()["scopes"] == TODO
    r = client.post("/api/platform/api-keys", headers=auth_superadmin,
                    json={"organization_id": org.id, "name": "Mala", "scopes": ["users:write"]})
    assert r.status_code == 422


# ── Lecturas ─────────────────────────────────────────────────────────────────
def test_sucursales_solo_de_la_org_de_la_llave(client, db, org, branch_a, hq_branch, otra_org):
    k, _ = _emitir(db, org, ["admin:read"])
    r = client.get(f"{BASE}/sucursales", headers=_h(k))
    assert r.status_code == 200
    filas = r.json()
    assert [f["nombre"] for f in filas] == ["Sucursal A", "HQ"]
    assert filas[0] == {"id": branch_a.id, "nombre": "Sucursal A", "tipo": "STORE",
                        "vende": True, "activa": True, "es_matriz": False}
    assert filas[1]["es_matriz"] is True and filas[1]["vende"] is False


def test_usuarios_solo_de_la_org_y_sin_secretos(client, db, org, branch_a, otra_org):
    _make_user(db, org, branch_a, "caja1", Role.CAJERO)
    _make_user(db, otra_org, None, "ajeno", Role.CAJERO)
    k, _ = _emitir(db, org, ["admin:read"])
    r = client.get(f"{BASE}/usuarios", headers=_h(k))
    assert r.status_code == 200
    filas = r.json()
    assert [f["usuario"] for f in filas] == ["caja1"]
    assert filas[0]["sucursal_id"] == branch_a.id and filas[0]["activo"] is True
    assert filas[0]["rol"] == "CAJERO"
    assert not any("pass" in campo or "pin" in campo or "hash" in campo for campo in filas[0])


# ── Crear sucursal ───────────────────────────────────────────────────────────
def test_simular_valida_y_no_guarda(client, db, org, branch_a):
    k, _ = _emitir(db, org, TODO)
    r = client.post(f"{BASE}/sucursales", headers=_h(k),
                    json={"nombre": "  Bodega   Norte ", "tipo": "WAREHOUSE", "vende": True, "simular": True})
    assert r.status_code == 200
    cuerpo = r.json()
    assert cuerpo["simulacion"] is True
    # Una bodega no vende aunque se pida, y el nombre llega limpio.
    assert cuerpo["sucursal"] == {"id": None, "nombre": "Bodega Norte", "tipo": "WAREHOUSE",
                                  "vende": False, "activa": True, "es_matriz": False}
    assert db.query(Branch).filter(Branch.organization_id == org.id).count() == 1
    assert db.query(AgenteIdempotencia).count() == 0


def test_crear_guarda_audita_y_no_repite(client, db, org, otra_org):
    k, llave = _emitir(db, org, TODO)
    datos = {"nombre": "Polanco", "tipo": "STORE"}
    assert client.post(f"{BASE}/sucursales", json=datos, headers=_h(k)).status_code == 400   # falta la clave

    r = client.post(f"{BASE}/sucursales", json=datos, headers=_h(k, "accion-41"))
    assert r.status_code == 200
    cuerpo = r.json()
    assert cuerpo["simulacion"] is False and cuerpo["sucursal"]["vende"] is True
    nueva = db.query(Branch).filter(Branch.id == cuerpo["sucursal"]["id"]).one()
    assert nueva.organization_id == org.id and nueva.name == "Polanco"

    # Misma clave: mismo resultado, ninguna sucursal más.
    r2 = client.post(f"{BASE}/sucursales", json=datos, headers=_h(k, "accion-41"))
    assert r2.status_code == 200 and r2.json() == cuerpo
    assert db.query(Branch).filter(Branch.organization_id == org.id).count() == 1
    # Misma clave con otros datos: se rechaza.
    r3 = client.post(f"{BASE}/sucursales", json={"nombre": "Otra"}, headers=_h(k, "accion-41"))
    assert r3.status_code == 409
    # La otra organización no recibió nada.
    assert db.query(Branch).filter(Branch.organization_id == otra_org.id).count() == 1

    audit = db.query(PlatformAuditLog).filter(PlatformAuditLog.action == "AGENTE_CREATE_BRANCH").one()
    payload = json.loads(audit.payload)
    assert audit.actor_user_id is None and audit.entity_id == str(nueva.id)
    assert payload["organization_id"] == org.id
    assert payload["meta"]["api_key_id"] == llave.id and payload["meta"]["api_key_prefix"] == llave.prefix
    assert k not in audit.payload


def test_la_clave_es_por_llave(client, db, org):
    k1, _ = _emitir(db, org, TODO)
    k2, _ = _emitir(db, org, TODO)
    org.plan = "ULTRA_PLUS"
    db.flush()
    a = client.post(f"{BASE}/sucursales", json={"nombre": "Uno"}, headers=_h(k1, "misma"))
    b = client.post(f"{BASE}/sucursales", json={"nombre": "Dos"}, headers=_h(k2, "misma"))
    assert a.status_code == 200 and b.status_code == 200
    assert a.json()["sucursal"]["id"] != b.json()["sucursal"]["id"]


def test_matriz_unica_y_matriz_sin_venta_por_omision(client, db, org, hq_branch):
    k, _ = _emitir(db, org, TODO)
    r = client.post(f"{BASE}/sucursales", json={"nombre": "Otra matriz", "tipo": "HQ"}, headers=_h(k, "c1"))
    assert r.status_code == 400 and "HQ" in r.json()["detail"]
    r = client.post(f"{BASE}/sucursales", json={"nombre": "Otra matriz", "tipo": "HQ", "simular": True}, headers=_h(k))
    assert r.status_code == 400


def test_matriz_nueva_no_vende_salvo_que_se_pida(client, db, org):
    k, _ = _emitir(db, org, TODO)
    r = client.post(f"{BASE}/sucursales", json={"nombre": "Matriz", "tipo": "HQ", "simular": True}, headers=_h(k))
    assert r.status_code == 200 and r.json()["sucursal"]["vende"] is False and r.json()["sucursal"]["es_matriz"] is True
    r = client.post(f"{BASE}/sucursales", json={"nombre": "Matriz", "tipo": "HQ", "vende": True, "simular": True}, headers=_h(k))
    assert r.json()["sucursal"]["vende"] is True


def test_respeta_el_tope_del_plan(client, db, org, branch_a):
    org.plan = "FREE"
    db.flush()
    k, _ = _emitir(db, org, TODO)
    for cuerpo, cabeceras in (({"nombre": "Segunda", "simular": True}, _h(k)), ({"nombre": "Segunda"}, _h(k, "c1"))):
        r = client.post(f"{BASE}/sucursales", json=cuerpo, headers=cabeceras)
        assert r.status_code == 403 and "plan" in r.json()["detail"].lower()
    # Una bodega no cuenta para el tope.
    r = client.post(f"{BASE}/sucursales", json={"nombre": "Bodega", "tipo": "WAREHOUSE"}, headers=_h(k, "c2"))
    assert r.status_code == 200
    assert db.query(Branch).filter(Branch.organization_id == org.id).count() == 2


def test_nombre_vacio_o_enorme(client, db, org):
    k, _ = _emitir(db, org, TODO)
    assert client.post(f"{BASE}/sucursales", json={"nombre": "   ", "simular": True}, headers=_h(k)).status_code == 422
    assert client.post(f"{BASE}/sucursales", json={"nombre": "x" * 121, "simular": True}, headers=_h(k)).status_code == 422
    assert client.post(f"{BASE}/sucursales", json={"nombre": "X", "organization_id": 999, "simular": True},
                       headers=_h(k)).json()["sucursal"]["nombre"] == "X"
