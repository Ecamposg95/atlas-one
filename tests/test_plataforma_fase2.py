"""Plataforma, fase 2 (2026-12-14): usuarios, administradores y bitácora.

- Borrar definitivamente a un usuario: nunca a uno de plataforma ni a quien
  dejó huella en la bitácora; si tiene historia (ventas, cajas…) se pide
  desactivarlo; lo opcional que lo menciona se suelta (NULL).
- Nadie se quita su propio SUPERADMIN ni deja la plataforma sin ninguno.
- Alta/edición de usuario: organización y sucursal válidas antes de guardar,
  un solo commit y la bitácora dice qué cambió.
- Crear, arrancar y exportar una organización, y entrar/salir del contexto de
  soporte, quedan en la bitácora.
"""
import json
from decimal import Decimal

import pytest

from app.core.security import create_access_token
from app.models.cash import CashSession
from app.models.hr import Employee
from app.models.organization import Organization
from app.models.platform import PlatformAuditLog
from app.models.users import PlatformRole, Role, User
from tests.conftest import _make_user


def _h(u):
    return {"Authorization": f"Bearer {create_access_token(data={'sub': u.username})}"}


def _ultima(db, accion):
    db.expire_all()
    return (db.query(PlatformAuditLog).filter(PlatformAuditLog.action == accion)
            .order_by(PlatformAuditLog.id.desc()).first())


# ── Borrado definitivo de usuarios ───────────────────────────────────────────
def test_usuario_sin_historia_se_borra_y_suelta_lo_opcional(client, db, org, branch_a, auth_superadmin):
    u = _make_user(db, org, branch_a, "temporal", Role.CAJERO)
    emp = Employee(first_name="Tem", last_name="Poral", organization_id=org.id, user_id=u.id)
    db.add(emp)
    db.commit()
    uid, emp_id = u.id, emp.id
    r = client.delete(f"/api/platform/users/{uid}?force=true", headers=auth_superadmin)
    assert r.status_code == 200, r.text
    db.expire_all()
    assert db.get(User, uid) is None
    assert db.get(Employee, emp_id).user_id is None  # el expediente se queda


def test_usuario_con_caja_no_se_borra(client, db, org, branch_a, auth_superadmin):
    u = _make_user(db, org, branch_a, "con_caja", Role.CAJERO)
    db.add(CashSession(user_id=u.id, branch_id=branch_a.id, organization_id=org.id,
                       opening_balance=Decimal("0"), status="CLOSED"))
    db.commit()
    r = client.delete(f"/api/platform/users/{u.id}?force=true", headers=auth_superadmin)
    assert r.status_code == 409, r.text
    assert "desactívalo" in r.json()["detail"]
    # (El rollback del endpoint también deshace los datos de la prueba en la
    # sesión compartida; que no se borró lo dice el 409, que aborta antes.)


def test_usuario_de_plataforma_o_con_huella_no_se_borra(client, db, org, auth_superadmin, superadmin):
    soporte = _make_user(db, org, None, "soporte_x", Role.ADMINISTRADOR, PlatformRole.SUPPORT)
    r = client.delete(f"/api/platform/users/{soporte.id}?force=true", headers=auth_superadmin)
    assert r.status_code == 409 and "plataforma" in r.json()["detail"]

    ex = _make_user(db, org, None, "ex_admin", Role.ADMINISTRADOR)
    db.add(PlatformAuditLog(actor_user_id=ex.id, action="ALGO", entity_type="X", entity_id="1"))
    db.commit()
    r = client.delete(f"/api/platform/users/{ex.id}?force=true", headers=auth_superadmin)
    assert r.status_code == 409 and "bitácora" in r.json()["detail"]


# ── El último SUPERADMIN ─────────────────────────────────────────────────────
def test_no_te_quitas_tu_propio_superadmin(client, superadmin, auth_superadmin):
    r = client.patch(f"/api/platform/admins/{superadmin.id}/role",
                     json={"platform_role": "SUPPORT"}, headers=auth_superadmin)
    assert r.status_code == 409, r.text
    assert client.delete(f"/api/platform/admins/{superadmin.id}", headers=auth_superadmin).status_code == 409


def test_no_se_quita_el_ultimo_superadmin(client, db, org, superadmin, auth_superadmin):
    otro = _make_user(db, org, None, "otro_super", Role.ADMINISTRADOR, PlatformRole.SUPERADMIN)
    db.commit()
    # Con dos, el primero sí puede quitarle el rol al otro…
    r = client.delete(f"/api/platform/admins/{otro.id}", headers=auth_superadmin)
    assert r.status_code == 200, r.text
    # …y si el otro vuelve a serlo y el primero se desactiva, el otro no se
    # puede quitar a sí mismo ni nadie dejarlo en cero.
    otro.platform_role = PlatformRole.SUPERADMIN
    superadmin.is_active = False
    db.commit()
    # (Quitarle el rol cerró sus sesiones: entra de nuevo.)
    from app.core.security.sesiones import token_de_sesion
    r = client.patch(f"/api/platform/admins/{otro.id}/role", json={"platform_role": "NONE"},
                     headers={"Authorization": f"Bearer {token_de_sesion(otro)}"})
    assert r.status_code == 409


# ── Alta y edición de usuario ────────────────────────────────────────────────
def test_alta_con_organizacion_inexistente_no_deja_huerfano(client, db, auth_superadmin):
    r = client.post("/api/platform/users", headers=auth_superadmin, json={
        "username": "huerfano", "password": "12345678", "organization_id": 999999})
    assert r.status_code == 422, r.text
    db.expire_all()
    assert db.query(User).filter(User.username == "huerfano").first() is None


def test_alta_con_sucursal_de_otra_org(client, db, org, branch_a, auth_superadmin):
    otra = Organization(name="Otra", status="ACTIVE")
    db.add(otra)
    db.commit()
    r = client.post("/api/platform/users", headers=auth_superadmin, json={
        "username": "cruzado", "password": "12345678", "organization_id": otra.id,
        "branch_id": branch_a.id})
    assert r.status_code == 422 and "no es de esa organización" in r.json()["detail"]


def test_editar_usuario_deja_en_bitacora_que_cambio(client, db, org, branch_a, auth_superadmin):
    u = _make_user(db, org, branch_a, "editable", Role.CAJERO)
    db.commit()
    r = client.put(f"/api/platform/users/{u.id}", headers=auth_superadmin,
                   json={"full_name": "Nombre Nuevo", "password": "otraclave1", "is_active": False})
    assert r.status_code == 200, r.text
    cambios = json.loads(_ultima(db, "UPDATE_USER").payload)["cambios"]
    assert cambios["full_name"]["a"] == "Nombre Nuevo"
    assert cambios["is_active"] == {"de": True, "a": False}
    assert cambios["password_changed"] is True
    assert "otraclave1" not in _ultima(db, "UPDATE_USER").payload


# ── Bitácora de acciones que no dejaban rastro ───────────────────────────────
def test_crear_arrancar_y_exportar_quedan_en_bitacora(client, db, auth_superadmin, superadmin):
    r = client.post("/api/platform/organizations", headers=auth_superadmin, json={"name": "Nueva SA"})
    assert r.status_code in (200, 201), r.text
    oid = r.json()["id"]
    assert _ultima(db, "CREATE_ORGANIZATION").entity_id == str(oid)
    assert client.post(f"/api/platform/organizations/{oid}/bootstrap", headers=auth_superadmin).status_code == 200
    assert _ultima(db, "BOOTSTRAP_ORGANIZATION").actor_user_id == superadmin.id
    assert client.get(f"/api/platform/organizations/{oid}/export", headers=auth_superadmin).status_code == 200
    assert _ultima(db, "EXPORT_ORGANIZATION").entity_id == str(oid)


def test_contexto_de_soporte_queda_en_bitacora(client, db, org, auth_superadmin):
    r = client.post("/api/platform/set-support-context", headers=auth_superadmin,
                    json={"organization_id": org.id, "reason": "ticket 42"})
    assert r.status_code == 200, r.text
    fila = _ultima(db, "SUPPORT_CONTEXT_SET")
    assert fila.entity_id == str(org.id) and json.loads(fila.payload)["reason"] == "ticket 42"
    assert client.post("/api/platform/set-support-context", headers=auth_superadmin,
                       json={"organization_id": 999999}).status_code == 404
    assert client.post("/api/platform/clear-support-context", headers=auth_superadmin).status_code == 200
    assert _ultima(db, "SUPPORT_CONTEXT_CLEAR") is not None
