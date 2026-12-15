"""Seguridad, paquete 3: aislamiento por sucursal (huecos 2 y 20 de docs/RBAC.md §5).

Regla (la de `app/services/metricas_ventas.py`): dueño, administrador y
superadmin ven la organización o eligen una sucursal de SU organización; el
gerente y los roles de piso, solo la suya, mande el `branch_id` que mande.
Un caso por endpoint cerrado: gerente de la sucursal A pidiendo la B (o la
organización entera) queda confinado o bloqueado; el administrador sí ve todo.
"""
from datetime import datetime, timezone
from decimal import Decimal

import pytest

from app.models import Customer, InventoryMovement, MovementType
from app.models.cash import CashSession, CashSessionStatus
from app.models.logistics import TransferOrder, TransferStatus
from app.models.organization import Branch, BranchType, Organization
from app.models.users import Role
from tests.conftest import _auth_header, _make_user
from tests.test_reports_dashboard import _v, _venta


# El admin ya no salta `require_module` (hueco 7): la tienda trae sus módulos.
pytestmark = pytest.mark.usefixtures("modulos_de_tienda")

@pytest.fixture()
def ventas_a_y_b(db, org, branch_a, branch_b, cajero_a, products_setup):
    """Venta de 100 en la sucursal A y de 200 en la B (hoy)."""
    _venta(db, org, branch_a, cajero_a, _v(products_setup), "100")
    _venta(db, org, branch_b, cajero_a, _v(products_setup), "200")


@pytest.fixture()
def sucursal_de_otra_org(db):
    otra = Organization(name="Otra Org", status="ACTIVE")
    db.add(otra)
    db.flush()
    b = Branch(name="Ajena", branch_type=BranchType.STORE, can_sell=True, is_active=True,
               organization_id=otra.id)
    db.add(b)
    db.flush()
    return b


@pytest.fixture()
def auth_gerente_sin_sucursal(db, org):
    return _auth_header(_make_user(db, org, None, "gerente_sin_sucursal", Role.GERENTE))


# ── Reportes de ventas que dejan elegir sucursal ─────────────────────────────

@pytest.mark.parametrize("pedido", ["", "&branch_id=0", "&branch_id={b}"])
def test_daily_summary_gerente_confinado(client, ventas_a_y_b, branch_b, auth_gerente_a, auth_admin, pedido):
    q = pedido.format(b=branch_b.id)
    g = client.get(f"/api/reports/daily-summary?x=1{q}", headers=auth_gerente_a)
    assert g.status_code == 200, g.text
    assert g.json()["total_revenue"] == 100.0
    assert client.get("/api/reports/daily-summary", headers=auth_admin).json()["total_revenue"] == 300.0
    assert client.get(f"/api/reports/daily-summary?branch_id={branch_b.id}",
                      headers=auth_admin).json()["total_revenue"] == 200.0


@pytest.mark.parametrize("pedido", ["", "&branch_id=0", "&branch_id={b}"])
def test_ventas_por_hora_gerente_confinado(client, ventas_a_y_b, branch_b, auth_gerente_a, auth_admin, pedido):
    q = pedido.format(b=branch_b.id)
    g = client.get(f"/api/reports/sales-by-hour?x=1{q}", headers=auth_gerente_a).json()
    assert sum(h["amount"] for h in g["hourly"]) == 100.0
    a = client.get("/api/reports/sales-by-hour", headers=auth_admin).json()
    assert sum(h["amount"] for h in a["hourly"]) == 300.0


@pytest.mark.parametrize("pedido", ["&branch_id=0", "&branch_id={b}"])
def test_por_mesero_gerente_confinado(client, ventas_a_y_b, branch_b, auth_gerente_a, auth_admin, pedido):
    q = pedido.format(b=branch_b.id)
    g = client.get(f"/api/reports/by-waiter?x=1{q}", headers=auth_gerente_a).json()
    assert sum(w["revenue"] for w in g["waiters"]) == 100.0
    a = client.get("/api/reports/by-waiter?branch_id=0", headers=auth_admin).json()
    assert sum(w["revenue"] for w in a["waiters"]) == 300.0


def test_por_mesero_sin_sucursal_no_ve_la_organizacion(client, ventas_a_y_b, auth_vendedor_sin_sucursal):
    r = client.get("/api/reports/by-waiter", headers=auth_vendedor_sin_sucursal)
    assert r.status_code == 200 and r.json()["waiters"] == []


def test_export_csv_gerente_confinado(client, ventas_a_y_b, auth_gerente_a, auth_admin):
    g = client.get("/api/reports/export/csv?branch_id=0", headers=auth_gerente_a)
    assert g.status_code == 200
    assert "Ventas Totales,100.00" in g.text
    a = client.get("/api/reports/export/csv?branch_id=0", headers=auth_admin)
    assert "Ventas Totales,300.00" in a.text


def test_dashboard_y_stats_admin_con_sucursal_ajena_404(client, auth_admin, sucursal_de_otra_org):
    b = sucursal_de_otra_org.id
    for url in (f"/api/reports/dashboard?branch_id={b}", f"/api/reports/daily-summary?branch_id={b}",
                f"/api/reports/sales-by-hour?branch_id={b}", f"/api/reports/by-waiter?branch_id={b}",
                f"/api/reports/export/csv?branch_id={b}", f"/api/sales/stats?branch_id={b}"):
        assert client.get(url, headers=auth_admin).status_code == 404, url


# ── Reportes sin elección: analítica de producto y antigüedad de saldos ──────

def test_analitica_de_producto_gerente_solo_su_sucursal(client, ventas_a_y_b, products_setup,
                                                       auth_gerente_a, auth_admin, auth_cajero_a):
    pid = products_setup["product_a"][0].id
    g = client.get(f"/api/reports/product/{pid}", headers=auth_gerente_a).json()
    assert g["total_revenue"] == 100.0
    a = client.get(f"/api/reports/product/{pid}", headers=auth_admin).json()
    assert a["total_revenue"] == 300.0
    assert client.get(f"/api/reports/product/{pid}", headers=auth_cajero_a).status_code == 403


def test_antiguedad_de_saldos_por_rol(client, db, org, branch_a, branch_b, cajero_a, products_setup,
                                      auth_gerente_a, auth_admin, auth_cajero_a):
    de_a = Customer(organization_id=org.id, name="Cliente A", current_balance=Decimal("50"))
    de_b = Customer(organization_id=org.id, name="Cliente B", current_balance=Decimal("80"))
    db.add_all([de_a, de_b])
    db.flush()
    va = _venta(db, org, branch_a, cajero_a, _v(products_setup), "50")
    vb = _venta(db, org, branch_b, cajero_a, _v(products_setup), "80")
    va.customer_id, vb.customer_id = de_a.id, de_b.id
    db.commit()

    assert client.get("/api/reports/aging-report", headers=auth_cajero_a).status_code == 403
    g = client.get("/api/reports/aging-report", headers=auth_gerente_a).json()
    assert [c["customer_name"] for c in g["customers"]] == ["Cliente A"]
    a = client.get("/api/reports/aging-report", headers=auth_admin).json()
    assert {c["customer_name"] for c in a["customers"]} == {"Cliente A", "Cliente B"}


# ── Inventario: kardex ───────────────────────────────────────────────────────

def test_kardex_gerente_no_mira_otra_sucursal(client, db, org, branch_a, branch_b, products_setup,
                                              auth_gerente_a, auth_admin):
    v = products_setup["product_both"][1]
    for b, ref in ((branch_a, "mov-A"), (branch_b, "mov-B")):
        db.add(InventoryMovement(organization_id=org.id, branch_id=b.id, variant_id=v.id,
                                 movement_type=MovementType.ADJUSTMENT_IN, qty_change=Decimal("1"),
                                 qty_before=Decimal("0"), qty_after=Decimal("1"), reference=ref))
    db.commit()
    g = client.get(f"/api/inventory/kardex/{v.id}?branch_id={branch_b.id}", headers=auth_gerente_a).json()
    assert [m["reference"] for m in g] == ["mov-A"]
    a = client.get(f"/api/inventory/kardex/{v.id}?branch_id={branch_b.id}", headers=auth_admin).json()
    assert [m["reference"] for m in a] == ["mov-B"]


# ── Caja: corte de otra sucursal sin sucursal asignada ───────────────────────

def test_corte_gerente_sin_sucursal_403(client, db, branch_b, admin_user, auth_gerente_sin_sucursal,
                                        auth_admin_sin_sucursal):
    s = CashSession(user_id=admin_user.id, branch_id=branch_b.id, status=CashSessionStatus.CLOSED,
                    opening_balance=Decimal("100"), closing_balance=Decimal("100"),
                    closed_at=datetime.now(timezone.utc))
    db.add(s)
    db.commit()
    assert client.get(f"/api/cash/{s.id}/ticket", headers=auth_gerente_sin_sucursal).status_code == 403
    assert client.get(f"/api/cash/{s.id}/ticket", headers=auth_admin_sin_sucursal).status_code == 200


# ── Tablero de sucursal: header X-Branch-ID ──────────────────────────────────

def test_tablero_x_branch_id_solo_para_oficina(client, branch_b, auth_gerente_sin_sucursal, auth_admin_sin_sucursal):
    h = {"X-Branch-ID": str(branch_b.id)}
    assert client.get("/api/branch/dashboard", headers={**auth_gerente_sin_sucursal, **h}).status_code == 403
    assert client.get("/api/branch/dashboard", headers={**auth_admin_sin_sucursal, **h}).status_code == 200


# ── Traspasos (/api/transfers) ───────────────────────────────────────────────

def test_traspasos_gerente_solo_su_sucursal(client, db, org, branch_a, branch_b, products_setup,
                                            auth_gerente_a, auth_admin, sucursal_de_otra_org):
    v = products_setup["product_both"][1]
    de_b = TransferOrder(organization_id=org.id, requesting_branch_id=branch_b.id,
                         status=TransferStatus.REQUESTED, notes="de B")
    de_a = TransferOrder(organization_id=org.id, requesting_branch_id=branch_a.id,
                         status=TransferStatus.REQUESTED, notes="de A")
    db.add_all([de_a, de_b])
    db.commit()

    # Lista: el gerente ve lo de su sucursal; el admin, todo.
    assert [t["notes"] for t in client.get("/api/transfers/", headers=auth_gerente_a).json()] == ["de A"]
    assert {t["notes"] for t in client.get("/api/transfers/", headers=auth_admin).json()} == {"de A", "de B"}

    # Pedir a nombre de otra sucursal: 403; de la suya, 200.
    cuerpo = {"lines": [{"variant_id": v.id, "qty_requested": 1}]}
    assert client.post("/api/transfers/", headers=auth_gerente_a,
                       json={**cuerpo, "requesting_branch_id": branch_b.id}).status_code == 403
    assert client.post("/api/transfers/", headers=auth_gerente_a,
                       json={**cuerpo, "requesting_branch_id": branch_a.id}).status_code == 200

    # Surtir desde otra sucursal: 403 al gerente; sucursal de otra org: 404 al admin.
    surtir = {"lines": []}
    assert client.post(f"/api/transfers/{de_a.id}/fulfill", headers=auth_gerente_a,
                       json={**surtir, "source_branch_id": branch_b.id}).status_code == 403
    assert client.post(f"/api/transfers/{de_a.id}/fulfill", headers=auth_admin,
                       json={**surtir, "source_branch_id": sucursal_de_otra_org.id}).status_code == 404
    r = client.post(f"/api/transfers/{de_a.id}/fulfill", headers=auth_admin,
                    json={**surtir, "source_branch_id": branch_b.id})
    assert r.status_code == 200, r.text

    # Enviar lo que surte la B: 403 al gerente de A.
    assert client.post(f"/api/transfers/fulfillment/{r.json()['id']}/ship",
                       headers=auth_gerente_a).status_code == 403


# ── Logística: recibir una entrada en otra sucursal ──────────────────────────

def test_recibir_entrada_en_sucursal_ajena(client, db, org, branch_b, auth_gerente_a, auth_admin,
                                           sucursal_de_otra_org):
    from app.models import InboundShipment
    from app.models.modules import Module, OrganizationModule
    if db.query(Module).filter(Module.key == "logistics").first() is None:
        db.add(Module(key="logistics", name="Logística"))
        db.flush()
    db.add(OrganizationModule(organization_id=org.id, module_key="logistics", is_enabled=True))
    s = InboundShipment(organization_id=org.id, status="PENDING")
    db.add(s)
    db.commit()
    assert client.post(f"/api/logistics/shipments/{s.id}/receive?branch_id={branch_b.id}",
                       headers=auth_gerente_a).status_code == 403
    assert client.post(f"/api/logistics/shipments/{s.id}/receive?branch_id={sucursal_de_otra_org.id}",
                       headers=auth_admin).status_code == 404
    assert client.post(f"/api/logistics/shipments/{s.id}/receive?branch_id={branch_b.id}",
                       headers=auth_admin).status_code == 200
