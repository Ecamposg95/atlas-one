"""Borrado definitivo guiado por el esquema (fase 2 plataforma, 2026-12-14).

La lista a mano de `DELETE /platform/organizations/{id}?force=true` no cubría
~25 tablas y fallaba en 6 de las 10 organizaciones de producción (tickets
pausados, fotos, `hq_branch_id`…). `app/services/borrado_en_cascada.py` lee el
esquema real: estas pruebas montan una tienda con esas tablas y comprueban que
no queda NADA de ella en ninguna tabla con `organization_id`, que otra
organización queda intacta y que los usuarios de plataforma sobreviven.
"""
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import inspect, text

from app.models.cash import CashSession
from app.models.cash_audit import CashAuditLog
from app.models.organization import Branch, BranchType, Organization
from app.models.platform import FeatureFlag, OrgFeatureOverride, PlatformAlert
from app.models.sales import ParkedTicket
from app.models.users import PlatformRole, User
from app.modules.products.imagenes import ProductImage
from app.services.borrado_en_cascada import (
    BorradoBloqueado, borrar_en_cascada, borrar_organizacion,
)
from conftest import _make_product, _make_user
from app.models.users import Role


def _tablas_con_org(db):
    insp = inspect(db.get_bind())
    return [t for t in insp.get_table_names()
            if "organization_id" in {c["name"] for c in insp.get_columns(t)}]


def _filas_de(db, org_id):
    return {t: n for t in _tablas_con_org(db)
            if (n := db.execute(text(f'SELECT count(*) FROM "{t}" WHERE organization_id = :o'),
                                {"o": org_id}).scalar())}


@pytest.fixture()
def otra_org(db):
    """Un cliente vecino que el borrado no debe tocar."""
    o = Organization(name="Vecina", status="ACTIVE")
    db.add(o)
    db.flush()
    b = Branch(name="Vecina matriz", organization_id=o.id, branch_type=BranchType.STORE,
               can_sell=True, is_active=True)
    db.add(b)
    db.flush()
    _make_product(db, o, "Vecino", "VEC-1", 10, [(b.id, True)])
    db.commit()
    return o


@pytest.fixture()
def tienda_completa(client, db, org, branch_a, hq_branch, cajero_a, superadmin,
                    modulos_de_tienda, otra_org):
    """`org` con venta cobrada, caja, ticket pausado, foto, alerta, flag con
    override, bitácora de caja sin FK y `hq_branch_id`."""
    p, v = _make_product(db, org, "Playera", "PLY-1", 100, [(branch_a.id, True)])
    caja = CashSession(user_id=cajero_a.id, branch_id=branch_a.id, organization_id=org.id,
                       opening_balance=Decimal("0"), status="OPEN")
    db.add(caja)
    db.commit()
    from conftest import _auth_header
    r = client.post("/api/sales/", headers={**_auth_header(cajero_a), "X-Organization-ID": str(org.id)},
                    json={"doc_type": "INVOICE", "items": [{"sku": "PLY-1", "quantity": 1}],
                          "payments": [{"method": "CASH", "amount": 100}]})
    assert r.status_code in (200, 201), r.text

    db.add(ParkedTicket(organization_id=org.id, branch_id=branch_a.id, user_id=cajero_a.id,
                        cart_json={"items": []}))
    db.add(ProductImage(organization_id=org.id, product_id=p.id, url="https://x/y.jpg"))
    db.add(PlatformAlert(organization_id=org.id, severity="info", kind="custom", title="t"))
    if db.get(FeatureFlag, "prueba_borrado") is None:
        db.add(FeatureFlag(key="prueba_borrado", default_enabled=False, rollout_pct=0))
        db.flush()
    db.add(OrgFeatureOverride(organization_id=org.id, flag_key="prueba_borrado", enabled=True))
    db.add(CashAuditLog(organization_id=org.id, event_type="PRUEBA", session_id=caja.id))
    org.hq_branch_id = hq_branch.id
    db.commit()
    return org


def test_borra_todo_de_la_org_y_nada_de_otra(client, db, tienda_completa, otra_org,
                                             superadmin, auth_superadmin, cajero_a):
    org_id = tienda_completa.id
    antes_vecina = _filas_de(db, otra_org.id)
    assert _filas_de(db, org_id).get("sales_documents") == 1

    r = client.delete(f"/api/platform/organizations/{org_id}?force=true", headers=auth_superadmin)
    assert r.status_code == 200, r.text

    db.expire_all()
    assert _filas_de(db, org_id) == {}, "quedaron filas de la org borrada"
    # Ni huérfanas: romper el ciclo organization↔branches no debe dejar
    # sucursales con organization_id NULL.
    assert db.query(Branch).filter(Branch.organization_id.is_(None)).count() == 0
    assert db.get(Organization, org_id) is None
    assert _filas_de(db, otra_org.id) == antes_vecina
    # El superadmin (miembro de la org como prueba) sobrevive; la cajera se va.
    assert db.get(User, superadmin.id) is not None
    assert db.get(User, superadmin.id).branch_id is None
    assert db.query(User).filter(User.username == "cajero_a").first() is None
    borrados = r.json()["deleted"]
    for tabla in ("parked_tickets", "product_images", "platform_alert", "org_feature_override",
                  "cash_audit_log", "sales_documents", "branches"):
        assert borrados.get(tabla), (tabla, borrados)


def test_aborta_si_otra_org_apunta_a_sus_datos(db, org, branch_a, otra_org):
    # Un dato cruzado (no debería existir): un movimiento de la vecina hacia una
    # sucursal de ésta. Se aborta sin borrar nada de nadie.
    from app.models.inventory import InventoryMovement, MovementType
    p, v = _make_product(db, otra_org, "Cruce", "CRZ-1", 5, None)
    vecina_suc = db.query(Branch).filter(Branch.organization_id == otra_org.id).first()
    db.add(InventoryMovement(organization_id=otra_org.id, variant_id=v.id, branch_id=vecina_suc.id,
                             to_branch_id=branch_a.id, qty_change=Decimal("1"),
                             qty_before=Decimal("0"), qty_after=Decimal("1"),
                             movement_type=MovementType.TRANSFER_OUT))
    db.commit()
    # Aborta en la revisión, ANTES de cualquier DELETE (paso 2 del motor).
    with pytest.raises(BorradoBloqueado, match="1 fila\\(s\\) de inventory_movements de OTRA organización"):
        borrar_organizacion(db, org.id)
    db.rollback()


def test_protegida_sin_null_aborta(db, org, branch_a):
    # `users` está protegida: si una columna NOT NULL suya apuntara a lo que se
    # va, se aborta en vez de borrar al usuario. Se simula protegiendo
    # `parked_tickets` (user_id/branch_id NOT NULL).
    u = _make_user(db, org, branch_a, "con_ticket", Role.CAJERO)
    db.add(ParkedTicket(organization_id=org.id, branch_id=branch_a.id, user_id=u.id, cart_json={}))
    db.commit()
    with pytest.raises(BorradoBloqueado, match="parked_tickets"):
        borrar_en_cascada(db, raiz="branches", cond_raiz="id = :b", params={"b": branch_a.id},
                          protegidas=frozenset({"users", "organization", "parked_tickets"}))
    db.rollback()


# ── Sucursal ─────────────────────────────────────────────────────────────────
def test_sucursal_con_ventas_no_se_borra(client, db, tienda_completa, branch_a, auth_superadmin):
    r = client.delete(f"/api/platform/branches/{branch_a.id}?force=true", headers=auth_superadmin)
    assert r.status_code == 409, r.text
    assert "Archívala" in r.json()["detail"]
    db.expire_all()
    assert db.get(Branch, branch_a.id) is not None


def test_sucursal_sin_ventas_suelta_lo_opcional(client, db, org, branch_a, branch_b, admin_a,
                                                superadmin, auth_superadmin):
    from app.models.finance import Expense
    from app.models.hr import Employee
    from app.models.inventory import StockOnHand
    p, v = _make_product(db, org, "Taza", "TZ-1", 50, [(branch_a.id, True), (branch_b.id, True)])
    emp = Employee(first_name="Ana", last_name="Paz", organization_id=org.id, base_branch_id=branch_b.id)
    gasto = Expense(amount=Decimal("10"), category="luz", user_id=admin_a.id,
                    organization_id=org.id, branch_id=branch_b.id)
    db.add_all([emp, gasto])
    db.add(CashSession(user_id=admin_a.id, branch_id=branch_b.id, organization_id=org.id,
                       opening_balance=Decimal("0"), status="CLOSED"))
    org.hq_branch_id = branch_b.id
    admin_a.branch_id = branch_b.id
    db.commit()
    emp_id, gasto_id, b_id = emp.id, gasto.id, branch_b.id

    r = client.delete(f"/api/platform/branches/{b_id}?force=true", headers=auth_superadmin)
    assert r.status_code == 200, r.text

    db.expire_all()
    assert db.get(Branch, b_id) is None
    # Lo que la mencionaba de forma opcional se queda, sin sucursal.
    assert db.get(Employee, emp_id).base_branch_id is None
    assert db.get(Expense, gasto_id).branch_id is None
    assert db.get(Organization, org.id).hq_branch_id is None
    assert db.get(User, admin_a.id).branch_id is None
    # Lo que colgaba por FK obligatoria se fue; la otra sucursal intacta.
    assert db.query(StockOnHand).filter(StockOnHand.branch_id == b_id).count() == 0
    assert db.query(CashSession).filter(CashSession.branch_id == b_id).count() == 0
    assert db.query(StockOnHand).filter(StockOnHand.branch_id == branch_a.id).count() == 1
