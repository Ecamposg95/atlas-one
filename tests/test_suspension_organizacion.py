"""Suspender una tienda completa bloquea de verdad (megaplan cobro, fase 2).

`organization.status == "SUSPENDED"` → 403 con la cabecera `X-Atlas-Bloqueo`
en cualquier petición de la gente de la tienda; la plataforma no se bloquea."""
import pytest

from app.core.security import create_access_token, get_password_hash
from app.models.organization import Organization
from app.models.platform import PlatformAuditLog
from app.models.users import PlatformRole, Role, User, UserOrganization
from app.services import suspension


def _token(user, org=None):
    h = {"Authorization": f"Bearer {create_access_token({'sub': user.username})}"}
    if org is not None:
        h["X-Organization-ID"] = str(org.id)
    return h


def _usuario(db, orgs, username, role=Role.CAJERO, platform_role=PlatformRole.NONE):
    u = User(username=username, password_hash=get_password_hash("test1234"), role=role,
             is_active=True, platform_role=platform_role)
    db.add(u); db.flush()
    for o in orgs:
        db.add(UserOrganization(user_id=u.id, organization_id=o.id, org_role="MEMBER", is_active=True))
    db.flush()
    return u


@pytest.fixture()
def otra_org(db):
    o = Organization(name="Otra Tienda", status="ACTIVE", plan="PRO")
    db.add(o); db.flush()
    return o


def _suspender(client, auth, org, motivo="Adeudo de mensualidad"):
    return client.post(f"/api/platform/organizations/{org.id}/suspend", json={"motivo": motivo}, headers=auth)


def test_suspender_bloquea_a_toda_la_tienda(client, db, org, auth_superadmin, auth_admin, auth_cajero_a):
    assert client.get("/api/auth/estado-cuenta", headers=auth_cajero_a).json()["suspendida"] is False
    r = _suspender(client, auth_superadmin, org)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "SUSPENDED"

    for auth in (auth_admin, auth_cajero_a):
        r = client.get("/api/announcements/active", headers=auth)
        assert r.status_code == 403
        assert r.headers[suspension.CABECERA_BLOQUEO] == suspension.VALOR_BLOQUEO
        assert "suspendida" in r.json()["detail"].lower()


def test_la_tienda_suspendida_si_puede_preguntar_su_estado(client, db, org, auth_superadmin, auth_cajero_a):
    _suspender(client, auth_superadmin, org, motivo="Un mes de adeudo")
    r = client.get("/api/auth/estado-cuenta", headers=auth_cajero_a)
    assert r.status_code == 200
    cuerpo = r.json()
    assert cuerpo["suspendida"] is True
    assert cuerpo["organizacion"] == org.name
    assert cuerpo["motivo"] == "Un mes de adeudo"
    assert cuerpo["desde"]


def test_sin_motivo_se_ensena_el_texto_por_omision(client, db, org, auth_superadmin, auth_cajero_a):
    r = client.post(f"/api/platform/organizations/{org.id}/suspend", headers=auth_superadmin)
    assert r.status_code == 200, r.text
    cuerpo = client.get("/api/auth/estado-cuenta", headers=auth_cajero_a).json()
    assert cuerpo["motivo"] == suspension.MOTIVO_POR_OMISION


def test_reactivar_devuelve_el_acceso_y_limpia_el_motivo(client, db, org, auth_superadmin, auth_cajero_a):
    _suspender(client, auth_superadmin, org)
    assert client.get("/api/announcements/active", headers=auth_cajero_a).status_code == 403
    r = client.post(f"/api/platform/organizations/{org.id}/activate", headers=auth_superadmin)
    assert r.status_code == 200
    assert client.get("/api/announcements/active", headers=auth_cajero_a).status_code == 200
    db.refresh(org)
    assert org.status == "ACTIVE"
    assert org.suspension_motivo is None and org.suspendida_en is None


def test_la_plataforma_no_se_bloquea(client, db, org, auth_superadmin):
    """El superadmin (miembro de la tienda en el fixture) sigue entrando: tiene
    que poder revisarla y reactivarla. Soporte, igual."""
    _suspender(client, auth_superadmin, org)
    assert client.get(f"/api/platform/organizations/{org.id}", headers=auth_superadmin).status_code == 200
    assert client.get("/api/announcements/active", headers={**auth_superadmin, "X-Organization-ID": str(org.id)}).status_code == 200
    soporte = _usuario(db, [org], "soporte_susp", Role.ADMINISTRADOR, PlatformRole.SUPPORT)
    assert client.get("/api/announcements/active", headers=_token(soporte)).status_code == 200


def test_otra_tienda_no_se_entera(client, db, org, otra_org, auth_superadmin):
    ajeno = _usuario(db, [otra_org], "cajero_ajeno")
    _suspender(client, auth_superadmin, org)
    assert client.get("/api/announcements/active", headers=_token(ajeno)).status_code == 200


def test_usuario_de_dos_tiendas_solo_pierde_la_suspendida(client, db, org, otra_org, auth_superadmin):
    doble = _usuario(db, [org, otra_org], "dueno_doble", Role.ADMINISTRADOR)
    _suspender(client, auth_superadmin, otra_org)
    assert client.get("/api/announcements/active", headers=_token(doble, org)).status_code == 200
    r = client.get("/api/announcements/active", headers=_token(doble, otra_org))
    assert r.status_code == 403
    assert r.headers[suspension.CABECERA_BLOQUEO] == suspension.VALOR_BLOQUEO


def test_suspender_queda_en_la_bitacora_con_el_motivo(client, db, org, auth_superadmin):
    _suspender(client, auth_superadmin, org, motivo="Adeudo de diciembre")
    fila = db.query(PlatformAuditLog).filter(PlatformAuditLog.action == "SUSPEND_ORGANIZATION").order_by(PlatformAuditLog.id.desc()).first()
    assert fila is not None and "Adeudo de diciembre" in (fila.payload or "")


def test_solo_superadmin_suspende(client, db, org, auth_admin):
    assert _suspender(client, auth_admin, org).status_code == 403
    db.refresh(org)
    assert org.status != "SUSPENDED"


def test_no_se_suspende_una_archivada(client, db, org, auth_superadmin):
    org.is_active = False
    db.flush()
    assert _suspender(client, auth_superadmin, org).status_code == 409


def test_la_lectura_de_plataforma_trae_motivo_y_fecha(client, db, org, auth_superadmin):
    _suspender(client, auth_superadmin, org, motivo="Adeudo")
    cuerpo = client.get(f"/api/platform/organizations/{org.id}", headers=auth_superadmin).json()
    assert cuerpo["status"] == "SUSPENDED"
    assert cuerpo["suspension_motivo"] == "Adeudo"
    assert cuerpo["suspendida_en"]
