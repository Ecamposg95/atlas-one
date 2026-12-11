"""Huecos 21 y 22 de docs/RBAC.md §5 (2026-12-11).

21 — El gerente opera las devoluciones de SU sucursal: lista, KPIs, detalle,
     aprobar, rechazar y autorizar con PIN. Una de otra tienda le responde 404
     (no se confirma que exista); dueño y administrador, toda la organización.
22 — La caja (cobrar, cancelar, turno, efectivo, devolver, convertir cotización)
     es de `ROLES_DE_CAJA`: SOPORTE_OPERATIVO queda fuera, el VENDEDOR dentro
     (rol de mostrador que cobra). El alta y edición de catálogo es de
     `PRODUCT_ADVANCED_ROLES`: VENDEDOR y SOPORTE_OPERATIVO, 403.
"""
from decimal import Decimal

import pytest

from app.models import CashSession
from app.models.modules import Module, OrganizationModule
from app.models.products import Brand, Department, ProductBranchStatus, ProductVariant
from app.models.returns import SaleReturn
from app.models.sales import DocumentStatus, PaymentMethod, SalesDocument
from app.models.users import Role
from tests.conftest import _auth_header, _make_user

DETALLE_CAJA = "Tu rol no maneja la caja"


def _h(auth, org):
    return {**auth, "X-Organization-ID": str(org.id)}


def _modulo(db, org, key):
    if db.query(Module).filter(Module.key == key).first() is None:
        db.add(Module(key=key, name=key))
        db.flush()
    if db.query(OrganizationModule).filter(
        OrganizationModule.organization_id == org.id, OrganizationModule.module_key == key,
    ).first() is None:
        db.add(OrganizationModule(organization_id=org.id, module_key=key, is_enabled=True))
    db.commit()


@pytest.fixture()
def soporte_a(db, org, branch_a):
    return _make_user(db, org, branch_a, "soporte_a", Role.SOPORTE_OPERATIVO)


@pytest.fixture()
def vendedor_a(db, org, branch_a):
    return _make_user(db, org, branch_a, "vendedor_a", Role.VENDEDOR)


@pytest.fixture()
def gerente_b(db, org, branch_b):
    return _make_user(db, org, branch_b, "gerente_b", Role.GERENTE)


# ── Hueco 21: devoluciones del gerente ──────────────────────────────────────

def _venta(db, org, branch, user, total="100"):
    doc = SalesDocument(organization_id=org.id, branch_id=branch.id, seller_id=user.id,
                        folio=1, series="A", subtotal=Decimal(total), tax_amount=Decimal("0"),
                        total_amount=Decimal(total), status=DocumentStatus.PAID, doc_type="INVOICE")
    db.add(doc)
    db.flush()
    return doc


def _devolucion(db, org, branch, user, status="PENDING", importe="30"):
    venta = _venta(db, org, branch, user)
    dev = SaleReturn(organization_id=org.id, sale_id=venta.id, user_id=user.id, branch_id=branch.id,
                     total_refunded=Decimal(importe), refund_method=PaymentMethod.CASH,
                     reason="Prueba", status=status)
    db.add(dev)
    db.commit()
    return dev


@pytest.fixture()
def dev_a(db, org, branch_a, cajero_a):
    return _devolucion(db, org, branch_a, cajero_a)


@pytest.fixture()
def dev_b(db, org, branch_b, gerente_b):
    return _devolucion(db, org, branch_b, gerente_b)


def test_gerente_lista_solo_su_sucursal_aunque_pida_otra(client, org, branch_b, dev_a, dev_b, auth_gerente_a):
    for q in ("", f"?branch_id={branch_b.id}"):
        r = client.get(f"/api/returns/{q}", headers=_h(auth_gerente_a, org))
        assert r.status_code == 200, r.text
        assert [d["id"] for d in r.json()] == [dev_a.id]


def test_admin_lista_toda_la_org_y_elige_sucursal(client, org, branch_b, dev_a, dev_b, auth_admin):
    r = client.get("/api/returns/", headers=_h(auth_admin, org))
    assert {d["id"] for d in r.json()} == {dev_a.id, dev_b.id}
    r = client.get(f"/api/returns/?branch_id={branch_b.id}", headers=_h(auth_admin, org))
    assert [d["id"] for d in r.json()] == [dev_b.id]


def test_stats_del_gerente_solo_de_su_sucursal(client, org, dev_a, dev_b, auth_gerente_a, auth_admin):
    assert client.get("/api/returns/stats", headers=_h(auth_gerente_a, org)).json()["pending_count"] == 1
    assert client.get("/api/returns/stats", headers=_h(auth_admin, org)).json()["pending_count"] == 2


def test_gerente_ve_el_detalle_de_la_suya_y_no_el_de_otra(client, org, dev_a, dev_b, auth_gerente_a, auth_admin):
    assert client.get(f"/api/returns/{dev_a.id}", headers=_h(auth_gerente_a, org)).status_code == 200
    assert client.get(f"/api/returns/{dev_b.id}", headers=_h(auth_gerente_a, org)).status_code == 404
    assert client.get(f"/api/returns/{dev_b.id}", headers=_h(auth_admin, org)).status_code == 200


def test_gerente_no_aprueba_ni_rechaza_devolucion_de_otra_sucursal(client, db, org, dev_b, auth_gerente_a):
    for accion in ("approve", "reject"):
        r = client.post(f"/api/returns/{dev_b.id}/{accion}", headers=_h(auth_gerente_a, org))
        assert r.status_code == 404, r.text
    db.refresh(dev_b)
    assert dev_b.status == "PENDING"


def test_gerente_rechaza_la_de_su_sucursal(client, db, org, dev_a, auth_gerente_a):
    r = client.post(f"/api/returns/{dev_a.id}/reject", headers=_h(auth_gerente_a, org))
    assert r.status_code == 200, r.text
    db.refresh(dev_a)
    assert dev_a.status == "REJECTED"


def test_admin_rechaza_la_de_cualquier_sucursal(client, db, org, dev_b, auth_admin):
    r = client.post(f"/api/returns/{dev_b.id}/reject", headers=_h(auth_admin, org))
    assert r.status_code == 200, r.text


def test_pin_de_gerente_de_otra_sucursal_no_autoriza(client, db, org, dev_a, gerente_b, auth_cajero_a):
    # La cajera de A teclea el PIN (contraseña) del gerente de B: PIN incorrecto.
    r = client.post(f"/api/returns/{dev_a.id}/autorizar", json={"pin": "test1234"},
                    headers=_h(auth_cajero_a, org))
    assert r.status_code == 403, r.text
    assert r.json()["detail"]["code"] == "PIN_INCORRECTO"
    db.refresh(dev_a)
    assert dev_a.status == "PENDING"


def test_pin_del_gerente_de_la_sucursal_si_pasa_el_candado(client, db, org, dev_a, gerente_a, auth_cajero_a):
    # Con el gerente de A el PIN coincide; lo que siga lo decide approve_return
    # (esta devolución no trae renglones), pero ya no es PIN_INCORRECTO.
    r = client.post(f"/api/returns/{dev_a.id}/autorizar", json={"pin": "test1234"},
                    headers=_h(auth_cajero_a, org))
    assert not (r.status_code == 403 and isinstance(r.json().get("detail"), dict)), r.text


# ── Hueco 22: la caja ───────────────────────────────────────────────────────

def _cuerpo_venta(variant):
    return {"doc_type": "ORDER", "items": [{"sku": variant.sku, "quantity": 1}],
            "payments": [{"method": "CASH", "amount": "100.00"}]}


def _turno(db, org, branch, user):
    db.add(CashSession(user_id=user.id, branch_id=branch.id, organization_id=org.id,
                       opening_balance=Decimal("0"), status="OPEN"))
    db.commit()


def test_soporte_no_cobra(client, db, org, branch_a, soporte_a, products_setup):
    _modulo(db, org, "pos")
    _turno(db, org, branch_a, soporte_a)
    _, variant = products_setup["product_a"]
    r = client.post("/api/sales/", json=_cuerpo_venta(variant), headers=_h(_auth_header(soporte_a), org))
    assert r.status_code == 403 and DETALLE_CAJA in r.json()["detail"]
    assert db.query(SalesDocument).count() == 0


def test_vendedor_si_cobra(client, db, org, branch_a, vendedor_a, products_setup):
    _modulo(db, org, "pos")
    _turno(db, org, branch_a, vendedor_a)
    _, variant = products_setup["product_a"]
    r = client.post("/api/sales/", json=_cuerpo_venta(variant), headers=_h(_auth_header(vendedor_a), org))
    assert r.status_code == 200, r.text


def test_soporte_no_cancela_ventas(client, db, org, branch_a, cajero_a, soporte_a):
    _modulo(db, org, "pos")
    venta = _venta(db, org, branch_a, cajero_a)
    db.commit()
    r = client.delete(f"/api/sales/{venta.id}", headers=_h(_auth_header(soporte_a), org))
    assert r.status_code == 403
    db.refresh(venta)
    assert venta.status == DocumentStatus.PAID


def test_soporte_no_abre_turno_ni_mueve_efectivo(client, db, org, soporte_a):
    h = _h(_auth_header(soporte_a), org)
    assert client.post("/api/cash/open", json={"opening_balance": "100"}, headers=h).status_code == 403
    assert db.query(CashSession).count() == 0
    assert client.post("/api/cash/close", json={"closing_balance": "0"}, headers=h).status_code == 403
    for ruta in ("/api/cash/inflow", "/api/cash/outflow"):
        assert client.post(ruta, json={"amount": "10", "reason": "x"}, headers=h).status_code == 403
    assert client.post("/api/cash/movements", json={"amount": "10", "type": "IN", "reason": "x"},
                       headers=h).status_code == 403


def test_vendedor_si_abre_turno(client, db, org, vendedor_a):
    r = client.post("/api/cash/open", json={"opening_balance": "100"}, headers=_h(_auth_header(vendedor_a), org))
    assert r.status_code in (200, 201), r.text


def test_soporte_no_registra_ni_autoriza_devoluciones(client, db, org, soporte_a, dev_a):
    h = _h(_auth_header(soporte_a), org)
    r = client.post("/api/returns/", json={"sale_id": dev_a.sale_id, "items": [], "reason": "x"}, headers=h)
    assert r.status_code == 403
    r = client.post(f"/api/returns/{dev_a.id}/autorizar", json={"pin": "test1234"}, headers=h)
    assert r.status_code == 403


def test_soporte_no_convierte_cotizacion_en_venta(client, db, org, soporte_a):
    _modulo(db, org, "quotes")
    r = client.post("/api/quotes/no-existe/convert-to-sale", headers=_h(_auth_header(soporte_a), org))
    assert r.status_code == 403 and DETALLE_CAJA in r.json()["detail"]


# ── Hueco 22: el catálogo ───────────────────────────────────────────────────

def _alta(dept, brand, sku):
    return {"name": f"Prueba {sku}", "sku": sku, "price": 100, "cost": 50,
            "department_id": dept.id, "brand_id": brand.id}


@pytest.fixture()
def dept_y_marca(db, org):
    d = Department(name="Abarrotes", organization_id=org.id)
    b = Brand(name="Marca", organization_id=org.id)
    db.add_all([d, b])
    db.flush()
    return d, b


@pytest.mark.parametrize("rol", [Role.VENDEDOR, Role.SOPORTE_OPERATIVO])
def test_vendedor_y_soporte_no_dan_de_alta_productos(client, db, org, branch_a, catalog_module_enabled,
                                                     dept_y_marca, rol):
    u = _make_user(db, org, branch_a, f"u_{rol.value.lower()}", rol)
    r = client.post("/api/products/", json=_alta(*dept_y_marca, "NO-1"), headers=_h(_auth_header(u), org))
    assert r.status_code == 403, r.text
    assert db.query(ProductVariant).filter(ProductVariant.sku == "NO-1").count() == 0


def test_cajera_si_da_de_alta(client, db, org, catalog_module_enabled, dept_y_marca, auth_cajero_a):
    r = client.post("/api/products/", json=_alta(*dept_y_marca, "SI-1"), headers=_h(auth_cajero_a, org))
    assert r.status_code == 200, r.text


@pytest.mark.parametrize("rol", [Role.VENDEDOR, Role.SOPORTE_OPERATIVO])
def test_vendedor_y_soporte_no_cambian_precio_de_sucursal(client, db, org, branch_a, products_setup, rol):
    u = _make_user(db, org, branch_a, f"p_{rol.value.lower()}", rol)
    _, variant = products_setup["product_a"]
    r = client.patch(f"/api/products/variants/{variant.id}/branch-status", json={"price_override": "1"},
                     headers=_h(_auth_header(u), org))
    assert r.status_code == 403, r.text
    pbs = db.query(ProductBranchStatus).filter(ProductBranchStatus.variant_id == variant.id,
                                               ProductBranchStatus.branch_id == branch_a.id).first()
    assert pbs is None or pbs.price_override is None


def test_cajera_si_cambia_disponibilidad_de_su_sucursal(client, org, products_setup, auth_cajero_a):
    _, variant = products_setup["product_a"]
    r = client.patch(f"/api/products/variants/{variant.id}/branch-status", json={"is_active_pos": False},
                     headers=_h(auth_cajero_a, org))
    assert r.status_code == 200, r.text


@pytest.mark.parametrize("ruta", ["/api/departments/", "/api/brands/"])
def test_vendedor_no_da_de_alta_departamentos_ni_marcas(client, db, org, vendedor_a, auth_cajero_a, ruta):
    cuerpo = {"name": "Nueva"}
    assert client.post(ruta, json=cuerpo, headers=_h(_auth_header(vendedor_a), org)).status_code == 403
    assert client.post(ruta, json=cuerpo, headers=_h(auth_cajero_a, org)).status_code == 200
