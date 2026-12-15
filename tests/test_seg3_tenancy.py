"""Hueco 6 (docs/RBAC.md §5): ids del cuerpo que no validaban la organización.

Cada caso: la org A manda un id de la org B (cliente, sucursal, variante,
usuario, departamento, renglón) y debe recibir 404/422 sin que nada quede
ligado a la otra tienda. Los ids de la ruta ya los cubre `get_tenant_scoped`;
estos son los que llegaban en el cuerpo o en la query.
"""
from decimal import Decimal

import pytest

from app.models import Department
from app.models.hr import Employee
from app.models.logistics import TransferOrder, TransferOrderLine
from app.models.organization import Branch, BranchType, Organization
from app.models.users import Role
from app.modules.customers.models import Customer
from conftest import _make_product, _make_user


# El admin ya no salta `require_module` (hueco 7): la tienda de estas pruebas
# trae encendidos los módulos que tocan (cotizaciones, agenda, RR.HH., entradas).
@pytest.fixture(autouse=True)
def _modulos(client, db, org):
    from conftest import MODULOS_DE_TIENDA, encender_modulos
    encender_modulos(db, org, *MODULOS_DE_TIENDA, "quotes", "appointments", "hr", "logistics", "warehouse")


def _h(auth, org):
    return {**auth, "X-Organization-ID": str(org.id)}


@pytest.fixture()
def org_b(db):
    o = Organization(name="Tienda ajena S3", status="ACTIVE")
    db.add(o)
    db.flush()
    b = Branch(name="Sucursal ajena S3", branch_type=BranchType.STORE, can_sell=True,
               is_active=True, organization_id=o.id)
    db.add(b)
    db.flush()
    cliente = Customer(organization_id=o.id, name="Cliente ajeno S3", email="ajeno.s3@example.com")
    db.add(cliente)
    usuario = _make_user(db, o, b, "usuario_ajeno_s3", Role.CAJERO)
    usuario.full_name = "Nombre Ajeno S3"
    depto = Department(name="Depto ajeno S3", organization_id=o.id)
    db.add(depto)
    _, variante = _make_product(db, o, "Producto ajeno S3", "AJENO-S3", 50, [(b.id, True)])
    db.commit()
    return {"org": o, "branch": b, "cliente": cliente, "usuario": usuario,
            "depto": depto, "variante": variante}


@pytest.fixture()
def propio(db, org, branch_a, admin_user):
    _, v = _make_product(db, org, "Producto propio S3", "PROPIO-S3", 20, [(branch_a.id, True)])
    db.commit()
    return v


# ── Clientes ────────────────────────────────────────────────────────────────
def test_cotizacion_no_acepta_cliente_de_otra_org(client, db, org, auth_admin, org_b, propio):
    body = {"items": [{"sku": "PROPIO-S3", "quantity": 1}], "payments": [],
            "customer_id": org_b["cliente"].id}
    r = client.post("/api/quotes/", json=body, headers=_h(auth_admin, org))
    assert r.status_code == 404, r.text


def test_editar_cotizacion_no_acepta_cliente_de_otra_org(client, db, org, auth_admin, org_b, propio, branch_a, admin_user):
    admin_user.branch_id = branch_a.id
    db.commit()
    body = {"items": [{"sku": "PROPIO-S3", "quantity": 1}], "payments": []}
    r = client.post("/api/quotes/", json=body, headers=_h(auth_admin, org))
    assert r.status_code == 200, r.text
    qid = r.json()["quote_id"]
    r = client.put(f"/api/quotes/{qid}", json={**body, "customer_id": org_b["cliente"].id},
                   headers=_h(auth_admin, org))
    assert r.status_code == 404, r.text
    from app.models import SalesDocument
    db.expire_all()
    assert db.query(SalesDocument).filter(SalesDocument.id == qid).one().customer_id is None


def test_ticket_pausado_no_acepta_cliente_de_otra_org(client, db, org, auth_admin, org_b):
    r = client.post("/api/sales/parked", json={"cart_json": {"items": [1]}, "customer_id": org_b["cliente"].id},
                    headers=_h(auth_admin, org))
    assert r.status_code == 404, r.text


def test_cita_no_acepta_cliente_ni_sucursal_de_otra_org(client, db, org, branch_a, admin_user, auth_admin, org_b):
    from app.modules.appointments.models import Professional
    pro = Professional(organization_id=org.id, user_id=admin_user.id, branch_id=branch_a.id)
    db.add(pro)
    db.commit()
    base = {"professional_id": pro.id, "service_ids": [], "starts_at": "2030-01-01T10:00:00Z"}
    r = client.post("/api/appointments/appointments",
                    json={**base, "customer_id": org_b["cliente"].id, "branch_id": branch_a.id},
                    headers=_h(auth_admin, org))
    assert r.status_code == 404, r.text


def test_mesa_no_se_abre_con_cliente_de_otra_org(client, db, org, branch_a, auth_admin, org_b):
    from app.modules.tables.models import DiningTable
    mesa = DiningTable(organization_id=org.id, branch_id=branch_a.id, code="S3-1")
    db.add(mesa)
    db.commit()
    r = client.post(f"/api/tables/{mesa.id}/open", json={"customer_id": org_b["cliente"].id},
                    headers=_h(auth_admin, org))
    assert r.status_code == 404, r.text
    db.refresh(mesa)
    assert mesa.current_ticket_id is None


# ── Usuarios ────────────────────────────────────────────────────────────────
def test_profesional_no_se_liga_a_usuario_de_otra_org(client, db, org, branch_a, auth_admin, org_b):
    r = client.post("/api/appointments/professionals",
                    json={"user_id": org_b["usuario"].id, "branch_id": branch_a.id},
                    headers=_h(auth_admin, org))
    assert r.status_code == 404, r.text
    listado = client.get("/api/appointments/professionals", headers=_h(auth_admin, org)).json()
    assert all(p.get("user_full_name") != "Nombre Ajeno S3" for p in listado)


def test_mesero_de_otra_org_no_se_asigna(client, db, org, branch_a, auth_admin, org_b):
    from app.modules.tables.models import DiningTable
    mesa = DiningTable(organization_id=org.id, branch_id=branch_a.id, code="S3-2")
    db.add(mesa)
    db.commit()
    r = client.post(f"/api/tables/{mesa.id}/assign-server", json={"server_user_id": org_b["usuario"].id},
                    headers=_h(auth_admin, org))
    assert r.status_code == 404, r.text


def test_empleado_no_se_liga_a_usuario_de_otra_org(client, db, org, branch_a, auth_admin, org_b):
    r = client.post("/api/hr/employees", json={
        "first_name": "Ana", "last_name": "S3", "base_branch_id": branch_a.id,
        "user_id": org_b["usuario"].id,
    }, headers=_h(auth_admin, org))
    assert r.status_code == 404, r.text
    assert db.query(Employee).filter(Employee.user_id == org_b["usuario"].id).first() is None


def test_empleado_no_se_muda_a_sucursal_de_otra_org(client, db, org, branch_a, auth_admin, org_b):
    emp = Employee(organization_id=org.id, first_name="Luis", last_name="S3", base_branch_id=branch_a.id)
    db.add(emp)
    db.commit()
    r = client.put(f"/api/hr/employees/{emp.id}", json={"base_branch_id": org_b["branch"].id},
                   headers=_h(auth_admin, org))
    assert r.status_code == 404, r.text
    db.refresh(emp)
    assert emp.base_branch_id == branch_a.id


# ── Sucursales ──────────────────────────────────────────────────────────────
def test_area_de_mesas_no_acepta_sucursal_de_otra_org(client, db, org, auth_admin, org_b):
    r = client.post("/api/tables/areas", json={"name": "Terraza", "branch_id": org_b["branch"].id},
                    headers=_h(auth_admin, org))
    assert r.status_code == 404, r.text


def test_ajuste_de_inventario_no_acepta_sucursal_de_otra_org(client, db, org, auth_admin, org_b, propio):
    r = client.post("/api/inventory/adjust", json={
        "variant_id": propio.id, "quantity": "5", "reason": "Merma", "branch_id": org_b["branch"].id,
    }, headers=_h(auth_admin, org))
    assert r.status_code == 404, r.text


# ── Variantes y catálogo ────────────────────────────────────────────────────
def test_receta_no_acepta_insumo_de_otra_org(client, db, org, auth_admin, org_b, propio):
    r = client.post("/api/recipes/", json={
        "product_variant_id": propio.id, "name": "Receta S3",
        "ingredients": [{"ingredient_variant_id": org_b["variante"].id, "qty": "1"}],
    }, headers=_h(auth_admin, org))
    assert r.status_code == 404, r.text


def test_comanda_no_acepta_variante_de_otra_org(client, db, org, branch_a, auth_admin, org_b):
    r = client.post("/api/kitchen/tickets", json={
        "branch_id": branch_a.id,
        "items": [{"variant_id": org_b["variante"].id, "description": "x"}],
    }, headers=_h(auth_admin, org))
    assert r.status_code == 404, r.text


def test_botella_no_acepta_variante_de_otra_org(client, db, org, branch_a, auth_admin, org_b):
    r = client.post("/api/bar/bottles", json={
        "branch_id": branch_a.id, "name": "Ron", "variant_id": org_b["variante"].id,
    }, headers=_h(auth_admin, org))
    assert r.status_code == 404, r.text


def test_entrada_de_mercancia_no_enseña_variante_de_otra_org(client, db, org, auth_admin, org_b):
    r = client.post("/api/logistics/shipments", json={"reference": "S3"}, headers=_h(auth_admin, org))
    assert r.status_code == 200, r.text
    sid = r.json()["id"]
    r = client.post(f"/api/logistics/shipments/{sid}/items",
                    json={"variant_id": org_b["variante"].id, "quantity_boxes": 1, "units_per_box": 1},
                    headers=_h(auth_admin, org))
    assert r.status_code == 404, r.text
    assert "AJENO-S3" not in r.text


def test_producto_no_toma_departamento_de_otra_org(client, db, org, auth_admin, org_b, propio):
    r = client.put(f"/api/products/{propio.product_id}", json={"department_id": org_b["depto"].id},
                   headers=_h(auth_admin, org))
    assert r.status_code == 422, r.text
    assert "Depto ajeno S3" not in r.text


# ── Traspasos ───────────────────────────────────────────────────────────────
def test_surtido_no_toca_renglon_de_otra_org(client, db, org, branch_a, hq_branch, auth_admin, org_b, propio):
    ajena = TransferOrder(organization_id=org_b["org"].id, requesting_branch_id=org_b["branch"].id)
    db.add(ajena)
    db.flush()
    renglon_ajeno = TransferOrderLine(organization_id=org_b["org"].id, transfer_id=ajena.id,
                                      variant_id=org_b["variante"].id, qty_requested=Decimal("3"))
    db.add(renglon_ajeno)
    db.commit()
    r = client.post("/api/transfers/", json={
        "requesting_branch_id": branch_a.id, "lines": [{"variant_id": propio.id, "qty_requested": "1"}],
    }, headers=_h(auth_admin, org))
    assert r.status_code == 200, r.text
    oid = r.json()["id"]
    r = client.post(f"/api/transfers/{oid}/fulfill", json={
        "source_branch_id": hq_branch.id,
        "lines": [{"transfer_line_id": renglon_ajeno.id, "qty_fulfilled": "3"}],
    }, headers=_h(auth_admin, org))
    assert r.status_code == 404, r.text
    r = client.post(f"/api/transfers/{oid}/fulfill", json={
        "source_branch_id": org_b["branch"].id, "lines": [],
    }, headers=_h(auth_admin, org))
    assert r.status_code == 404, r.text
