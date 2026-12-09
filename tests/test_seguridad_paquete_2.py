"""Auditoría 2026-12-09, segundo paquete.

- Portal: el cliente ve sus perfiles solo en las organizaciones donde tiene
  membresía, y el registro público no se liga a un cliente que ya existe.
- Candados de módulo en compras, gastos, citas y la gestión de RR.HH.
- `/setup/initialize`: el giro se elige una vez; ENTERPRISE es de plataforma.
- El 500 no devuelve el texto de la excepción.
- El borrado forzado de una organización incluye bodegas.
"""
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient

from app.models.modules import Module, OrganizationModule
from app.models.organization import Branch, BranchType, Organization
from app.models.users import Role
from app.modules.bodegas.models import MovimientoBodega, MovimientoBodegaLinea
from app.modules.customers.models import Customer
from conftest import _auth_header, _make_product, _make_user


def _h(auth, org):
    return {**auth, "X-Organization-ID": str(org.id)}


def _habilitar(db, org, clave):
    if db.query(Module).filter(Module.key == clave).first() is None:
        db.add(Module(key=clave, name=clave))
        db.flush()
    if db.query(OrganizationModule).filter_by(organization_id=org.id, module_key=clave).first() is None:
        db.add(OrganizationModule(organization_id=org.id, module_key=clave, is_enabled=True))
    db.commit()


@pytest.fixture()
def otra_org(db):
    o = Organization(name="Otra Tienda P2", status="ACTIVE")
    db.add(o)
    db.flush()
    b = Branch(name="Sucursal otra P2", branch_type=BranchType.STORE, can_sell=True,
               is_active=True, organization_id=o.id)
    db.add(b)
    db.commit()
    return o, b


# ── Portal ──────────────────────────────────────────────────────────────────
def test_portal_solo_ve_sus_perfiles_en_organizaciones_con_membresia(client, db, org, otra_org):
    o2, _ = otra_org
    correo = "victima.p2@example.com"
    db.add(Customer(organization_id=org.id, name="Perfil propio", email=correo, current_balance=Decimal("10")))
    db.add(Customer(organization_id=o2.id, name="Perfil ajeno", email=correo, current_balance=Decimal("999")))
    u = _make_user(db, org, None, correo, Role.CLIENTE)
    db.commit()
    h = _auth_header(u)
    cuentas = client.get("/api/portal/accounts", headers=h).json()
    assert [c["organization_id"] for c in cuentas] == [org.id]
    saldo = client.get("/api/portal/my-account/balance", headers=h).json()
    assert Decimal(str(saldo["current_balance"])) == Decimal("10")
    assert client.get(f"/api/portal/my-account/balance?org_id={o2.id}", headers=h).status_code == 404


def test_registro_publico_no_se_liga_a_un_cliente_existente(client, db, org):
    org.slug = "tienda-p2"
    db.add(Customer(organization_id=org.id, name="Ya cliente", email="ya.cliente.p2@example.com"))
    db.commit()
    r = client.post("/api/portal/booking/register", json={
        "org_slug": "tienda-p2", "name": "Impostor", "email": "ya.cliente.p2@example.com",
        "password": "clavesegura123",
    })
    assert r.status_code == 409, r.text
    from app.models.users import User
    assert db.query(User).filter(User.username == "ya.cliente.p2@example.com").first() is None


def test_registro_publico_de_un_cliente_nuevo_sigue_funcionando(client, db, org):
    org.slug = "tienda-p2b"
    db.commit()
    r = client.post("/api/portal/booking/register", json={
        "org_slug": "tienda-p2b", "name": "Nueva", "email": "nueva.p2@example.com",
        "password": "clavesegura123",
    })
    assert r.status_code == 201, r.text


# ── Candados de módulo ──────────────────────────────────────────────────────
@pytest.mark.parametrize("ruta,modulo", [
    ("/api/expenses/", "finance"),
    ("/api/purchases/", "purchasing"),
    ("/api/appointments/services", "appointments"),
    ("/api/hr/employees", "hr"),
    ("/api/hr/attendance/report", "hr"),
])
def test_modulo_apagado_responde_403_y_encendido_abre(client, db, org, auth_gerente_a, ruta, modulo):
    assert client.get(ruta, headers=_h(auth_gerente_a, org)).status_code == 403
    _habilitar(db, org, modulo)
    assert client.get(ruta, headers=_h(auth_gerente_a, org)).status_code != 403


def test_mi_expediente_sigue_abierto_sin_modulo_hr(client, org, auth_gerente_a):
    assert client.get("/api/hr/employees/me", headers=_h(auth_gerente_a, org)).status_code == 200


# ── /setup/initialize ───────────────────────────────────────────────────────
def test_setup_el_giro_se_elige_una_vez(client, db, org, auth_admin):
    org.industry_type = None
    db.commit()
    r = client.post("/api/setup/initialize", json={"industry_type": "ATLAS_POS_BOUTIQUE"}, headers=_h(auth_admin, org))
    assert r.status_code == 200, r.text
    # Repetir el mismo giro es idempotente; cambiarlo, no.
    assert client.post("/api/setup/initialize", json={"industry_type": "ATLAS_POS_BOUTIQUE"},
                       headers=_h(auth_admin, org)).status_code == 200
    r = client.post("/api/setup/initialize", json={"industry_type": "ATLAS_POS"}, headers=_h(auth_admin, org))
    assert r.status_code == 409, r.text


def test_setup_enterprise_no_es_de_autoservicio(client, db, org, auth_admin):
    org.industry_type = None
    db.commit()
    r = client.post("/api/setup/initialize", json={"industry_type": "ATLAS_ONE_ENTERPRISE"}, headers=_h(auth_admin, org))
    assert r.status_code == 403, r.text


# ── 500 ─────────────────────────────────────────────────────────────────────
def test_el_500_no_devuelve_el_texto_de_la_excepcion(app):
    ruta = "/api/__prueba_500_p2"
    if not any(getattr(r, "path", None) == ruta for r in app.routes):
        def _explota():
            raise RuntimeError("SELECT secreto FROM tabla_interna")
        app.add_api_route(ruta, _explota, methods=["GET"])
        # Antes del catch-all de la SPA, que si no se queda con la ruta.
        app.router.routes.insert(0, app.router.routes.pop())
    with TestClient(app, raise_server_exceptions=False, base_url="http://localhost") as c:
        r = c.get(ruta)
    assert r.status_code == 500
    cuerpo = r.json()
    assert "secreto" not in r.text and "RuntimeError" not in r.text
    assert cuerpo["error_id"] and cuerpo["error_id"] in cuerpo["detail"]


# ── Borrado forzado ─────────────────────────────────────────────────────────
def test_borrado_forzado_incluye_bodegas(client, db, otra_org, auth_superadmin):
    o2, b2 = otra_org
    _, v = _make_product(db, o2, "Caja P2", "CAJA-P2", 100, [(b2.id, True)])
    m = MovimientoBodega(organization_id=o2.id, folio="E-1", tipo="ENTRADA", estado="APLICADO", branch_id=b2.id)
    db.add(m)
    db.flush()
    db.add(MovimientoBodegaLinea(organization_id=o2.id, movimiento_id=m.id, variant_id=v.id, cantidad=Decimal("2")))
    db.commit()
    r = client.delete(f"/api/platform/organizations/{o2.id}?force=true", headers=auth_superadmin)
    assert r.status_code == 200, r.text
    borrado = r.json()["deleted"]
    assert borrado["movimientos_bodega_lineas"] == 1 and borrado["movimientos_bodega"] == 1
