"""Auditoría de roles 2026-12-09: C1, A1, A2 y A3.

C1  La cuenta CLIENTE (que cualquiera crea sin autenticar en el registro del
    portal de citas) leía la API del personal: cartera de clientes con RFC,
    teléfono y saldo. Queda confinada a su portal (`rol_confinado`).
A1  Una devolución en efectivo aceptaba el `cash_session_id` que mandara la
    pantalla y, al aprobarla, cargaba la salida a ese turno aunque fuera de
    otra sucursal u otra organización.
A2  Editar un usuario le asignaba una sucursal de otra organización.
A3  La cajera cambiaba el precio de lista de toda la organización (ficha,
    talla o importación) y el tope de descuento medía contra ese precio.
"""
from decimal import Decimal

import pytest

from app.crud import returns as crud_returns
from app.models.cash import CashMovement, CashSession, CashSessionStatus
from app.models.modules import Module, OrganizationModule
from app.models.organization import Branch, BranchType, Organization
from app.models.products import ProductVariant
from app.models.sales import DocumentStatus, PaymentMethod, SalesDocument, SalesLineItem
from app.models.users import Role
from app.schemas.returns import SaleReturnCreate
from conftest import _auth_header, _make_product, _make_user


def _h(auth, org):
    return {**auth, "X-Organization-ID": str(org.id)}


def _habilitar(db, org, clave):
    if db.query(Module).filter(Module.key == clave).first() is None:
        db.add(Module(key=clave, name=clave))
        db.flush()
    if db.query(OrganizationModule).filter_by(organization_id=org.id, module_key=clave).first() is None:
        db.add(OrganizationModule(organization_id=org.id, module_key=clave, is_enabled=True))
    db.flush()


@pytest.fixture()
def otra_org(db):
    o = Organization(name="Otra Org", status="ACTIVE")
    db.add(o)
    db.flush()
    b = Branch(name="Sucursal ajena", branch_type=BranchType.STORE, can_sell=True,
               is_active=True, organization_id=o.id)
    db.add(b)
    db.flush()
    u = _make_user(db, o, b, "cajera_ajena_seg", Role.CAJERO)
    turno = CashSession(user_id=u.id, branch_id=b.id, organization_id=o.id,
                        opening_balance=Decimal("500"), status=CashSessionStatus.OPEN)
    db.add(turno)
    db.commit()
    return o, b, turno


# ── C1 ───────────────────────────────────────────────────────────────────────
@pytest.fixture()
def cliente_portal(db, org, branch_a):
    _habilitar(db, org, "crm")
    u = _make_user(db, org, None, "cliente.portal.seg@example.com", Role.CLIENTE)
    db.commit()
    return u


@pytest.mark.parametrize("ruta", [
    "/api/customers/",
    "/api/customers/stats",
    "/api/sales/",
    "/api/products/",
    "/api/cash/history",
    "/api/reports/daily-summary",
])
def test_c1_el_cliente_no_alcanza_la_api_del_personal(client, org, cliente_portal, ruta):
    r = client.get(ruta, headers=_h(_auth_header(cliente_portal), org))
    assert r.status_code == 403, f"{ruta}: {r.status_code} {r.text[:200]}"


def test_c1_el_cliente_conserva_su_portal_y_su_sesion(client, org, cliente_portal):
    h = _h(_auth_header(cliente_portal), org)
    assert client.get("/api/portal/accounts", headers=h).status_code == 200
    assert client.get("/api/users/me", headers=h).status_code == 200


def test_c1_el_registro_publico_no_abre_la_cartera(client, db, org, cliente_portal):
    org.slug = "tienda-seg"
    db.commit()
    r = client.post("/api/portal/booking/register", json={
        "org_slug": "tienda-seg", "name": "Intruso", "email": "intruso.seg@example.com",
        "phone": "5555555555", "password": "clavesegura123",
    })
    assert r.status_code == 201, r.text
    token = {"Authorization": f"Bearer {r.json()['access_token']}"}
    assert client.get("/api/customers/", headers=_h(token, org)).status_code == 403


# ── A1 ───────────────────────────────────────────────────────────────────────
def _venta(db, org, branch, user, variante, total=Decimal("100")):
    s = SalesDocument(
        organization_id=org.id, branch_id=branch.id, seller_id=user.id,
        folio=9901, series="A", subtotal=total, tax_amount=Decimal("0"),
        total_amount=total, status=DocumentStatus.PAID, doc_type="INVOICE",
    )
    db.add(s)
    db.flush()
    db.add(SalesLineItem(document_id=s.id, variant_id=variante.id, description="Producto",
                         quantity=1, unit_price=total, total_line=total, organization_id=org.id))
    db.commit()
    return s


def _solicitud(sale, variante, cash_session_id):
    return {
        "sale_id": sale.id, "reason": "prueba A1", "total_refunded": "1.00",
        "refund_method": "CASH", "cash_session_id": cash_session_id,
        "items": [{"variant_id": variante.id, "quantity": "1", "refund_amount": "1.00",
                   "is_inventory_reentry": True}],
    }


def test_a1_no_acepta_el_turno_de_otra_organizacion(
    client, db, org, branch_a, admin_user, auth_admin, products_setup, otra_org
):
    variante = products_setup["product_a"][1]
    venta = _venta(db, org, branch_a, admin_user, variante)
    _, _, turno_ajeno = otra_org
    r = client.post("/api/returns/", json=_solicitud(venta, variante, turno_ajeno.id),
                    headers=_h(auth_admin, org))
    assert r.status_code == 400, r.text
    assert "turno" in r.json()["detail"]


def test_a1_acepta_el_turno_de_la_sucursal_de_la_venta(
    client, db, org, branch_a, cajero_a, admin_user, auth_admin, products_setup
):
    variante = products_setup["product_a"][1]
    venta = _venta(db, org, branch_a, admin_user, variante)
    turno = CashSession(user_id=cajero_a.id, branch_id=branch_a.id, organization_id=org.id,
                        opening_balance=Decimal("500"), status=CashSessionStatus.OPEN)
    db.add(turno)
    db.commit()
    r = client.post("/api/returns/", json=_solicitud(venta, variante, turno.id),
                    headers=_h(auth_admin, org))
    assert r.status_code in (200, 201), r.text


def test_a1_al_aprobar_no_carga_la_salida_a_un_turno_ajeno(
    db, org, branch_a, cajero_a, admin_user, products_setup, otra_org
):
    # Una devolución vieja (o creada por otro camino) con el id de un turno
    # ajeno: la salida cae en un turno de su sucursal, nunca en el ajeno.
    variante = products_setup["product_a"][1]
    venta = _venta(db, org, branch_a, admin_user, variante)
    _, _, turno_ajeno = otra_org
    propio = CashSession(user_id=cajero_a.id, branch_id=branch_a.id, organization_id=org.id,
                         opening_balance=Decimal("0"), status=CashSessionStatus.CLOSED)
    db.add(propio)
    db.commit()
    dev = crud_returns.create_return(
        db=db,
        return_in=SaleReturnCreate(
            sale_id=venta.id, reason="vieja", total_refunded=Decimal("0"),
            refund_method=PaymentMethod.CASH, cash_session_id=turno_ajeno.id,
            items=[{"variant_id": variante.id, "quantity": 1, "refund_amount": Decimal("0")}],
        ),
        user_id=cajero_a.id, branch_id=branch_a.id, organization_id=org.id,
    )
    crud_returns.approve_return(db, dev.id, supervisor_id=admin_user.id, organization_id=org.id)
    movs = db.query(CashMovement).filter(CashMovement.reason.like(f"Devolución #{dev.id[:8].upper()}%")).all()
    assert movs, "la devolución en efectivo deja su salida de caja"
    assert all(m.session_id == propio.id for m in movs)
    assert not db.query(CashMovement).filter(CashMovement.session_id == turno_ajeno.id).count()


# ── A2 ───────────────────────────────────────────────────────────────────────
def test_a2_editar_usuario_no_acepta_sucursal_ajena(client, db, org, cajero_a, auth_admin, otra_org):
    _, sucursal_ajena, _ = otra_org
    r = client.put(f"/api/users/{cajero_a.id}", json={"branch_id": sucursal_ajena.id},
                   headers=_h(auth_admin, org))
    assert r.status_code == 400, r.text
    db.expire_all()
    assert db.get(type(cajero_a), cajero_a.id).branch_id != sucursal_ajena.id


def test_a2_editar_usuario_si_acepta_sucursal_propia(client, db, org, cajero_a, branch_b, auth_admin):
    r = client.put(f"/api/users/{cajero_a.id}", json={"branch_id": branch_b.id},
                   headers=_h(auth_admin, org))
    assert r.status_code == 200, r.text


# ── A3 ───────────────────────────────────────────────────────────────────────
@pytest.fixture()
def producto(db, org, branch_a, catalog_module_enabled):
    _habilitar(db, org, "variants")
    p, v = _make_product(db, org, "Gorra A3", "GOR-A3", 1000, [(branch_a.id, True)])
    db.commit()
    return p, v


def test_a3_la_cajera_no_baja_el_precio_de_lista_de_la_talla(client, db, org, producto, auth_cajero_a):
    _, v = producto
    r = client.put(f"/api/products/variants/{v.id}", json={"price": 1}, headers=_h(auth_cajero_a, org))
    assert r.status_code == 403, r.text
    db.expire_all()
    assert db.get(ProductVariant, v.id).price == Decimal("1000")


def test_a3_el_gerente_si_cambia_el_precio_de_lista(client, db, org, producto, auth_gerente_a):
    _, v = producto
    r = client.put(f"/api/products/variants/{v.id}", json={"price": 900}, headers=_h(auth_gerente_a, org))
    assert r.status_code == 200, r.text
    db.expire_all()
    assert db.get(ProductVariant, v.id).price == Decimal("900")


def test_a3_la_cajera_no_cambia_el_precio_por_la_ficha(client, db, org, producto, auth_cajero_a):
    p, v = producto
    r = client.put(f"/api/products/{p.id}", json={"price": 1, "precio_a_todas_las_tallas": True},
                   headers=_h(auth_cajero_a, org))
    assert r.status_code == 403, r.text
    db.expire_all()
    assert db.get(ProductVariant, v.id).price == Decimal("1000")
