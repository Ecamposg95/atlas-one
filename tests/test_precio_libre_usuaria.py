"""Precio libre en caja por usuaria (2026-12-08).

`branches.precio_libre_pos` abre el precio a toda la sucursal. Eleven Boutique
quería dárselo a una sola cajera: `users.precio_libre_pos` quita el tope de
descuento del 50 % solo a quien lo tiene, y lo concede el administrador.
"""
from decimal import Decimal

from app.models.sales import SalesDocument
from conftest import _make_product
from tests.cobranza_helpers import _abrir_caja
from tests.test_ticket_comision_router import _habilitar_pos


def _preparar(db, org, branch, cajero, *, libre):
    _habilitar_pos(db, org)
    _make_product(db, org, "Cinturón", "CIN-01", Decimal("2500"), [(branch.id, True)])
    cajero.precio_libre_pos = libre
    _abrir_caja(db, org, branch, cajero)
    db.commit()


def _vender(client, org, auth, precio):
    return client.post("/api/sales/", json={
        "doc_type": "ORDER",
        "items": [{"sku": "CIN-01", "quantity": 1, "unit_price": precio}],
        "payments": [{"method": "CASH", "amount": precio}],
    }, headers={**auth, "X-Organization-ID": str(org.id)})


def test_sin_permiso_sigue_el_tope_del_50(client, db, org, branch_a, cajero_a, auth_cajero_a):
    _preparar(db, org, branch_a, cajero_a, libre=False)
    r = _vender(client, org, auth_cajero_a, 1000)
    assert r.status_code == 403 and "Descuento excede" in r.json()["detail"], r.text


def test_con_permiso_cobra_el_precio_que_pone(client, db, org, branch_a, cajero_a, auth_cajero_a):
    _preparar(db, org, branch_a, cajero_a, libre=True)
    r = _vender(client, org, auth_cajero_a, 1000)
    assert r.status_code in (200, 201), r.text
    db.expire_all()
    doc = db.query(SalesDocument).filter(SalesDocument.id == r.json()["sale_id"]).one()
    assert doc.total_amount == Decimal("1000.00")


def test_solo_el_admin_lo_concede(client, org, cajero_a, auth_admin, auth_cajero_a):
    h = lambda a: {**a, "X-Organization-ID": str(org.id)}
    r = client.put(f"/api/users/{cajero_a.id}", json={"precio_libre_pos": True}, headers=h(auth_cajero_a))
    assert r.status_code == 403
    r = client.put(f"/api/users/{cajero_a.id}", json={"precio_libre_pos": True}, headers=h(auth_admin))
    assert r.status_code == 200, r.text
    assert r.json()["precio_libre_pos"] is True
    r = client.get(f"/api/users/{cajero_a.id}", headers=h(auth_admin))
    assert r.json()["precio_libre_pos"] is True
