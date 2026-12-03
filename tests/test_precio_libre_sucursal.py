"""Precio libre en caja (2026-12-02).

Con precio fijo de sucursal el cobro ignoraba el precio del carrito: un precio
libre o un descuento general más barato rebotaba con "Pagos insuficientes" (la
caja mandaba menos de lo que el servidor calculaba) y uno más caro quedaba
registrado al precio fijo. `branches.precio_libre_pos` deja que la sucursal
decida que manda el precio de la caja mientras sus precios no estén bien.
"""
from decimal import Decimal

from app.models.products import ProductBranchStatus
from app.models.sales import SalesDocument
from conftest import _make_product
from tests.cobranza_helpers import _abrir_caja
from tests.test_ticket_comision_router import _habilitar_pos


def _preparar(db, org, branch, cajero, *, libre):
    _habilitar_pos(db, org)
    _, v = _make_product(db, org, "Chamarra", "CHA-01", Decimal("4000"), [(branch.id, True)])
    pbs = db.query(ProductBranchStatus).filter(ProductBranchStatus.variant_id == v.id,
                                               ProductBranchStatus.branch_id == branch.id).one()
    pbs.price_override = Decimal("2400")
    branch.precio_libre_pos = libre
    _abrir_caja(db, org, branch, cajero)
    db.commit()


def _vender(client, org, auth, precio, pago):
    return client.post("/api/sales/", json={
        "doc_type": "ORDER",
        "items": [{"sku": "CHA-01", "quantity": 1, "unit_price": precio}],
        "payments": [{"method": "TRANSFER", "amount": pago}],
    }, headers={**auth, "X-Organization-ID": str(org.id)})


def _total(db, resp):
    db.expire_all()
    return db.query(SalesDocument).filter(SalesDocument.id == resp.json()["sale_id"]).one().total_amount


def test_apagado_el_precio_fijo_sigue_mandando(client, db, org, branch_a, cajero_a, auth_cajero_a):
    _preparar(db, org, branch_a, cajero_a, libre=False)
    # El precio distinto ya no se cambia en silencio: se rechaza diciendo cual
    # es el fijo, pague lo que pague la caja.
    for pago in (2000, 2400):
        r = _vender(client, org, auth_cajero_a, 2000, pago)
        assert r.status_code == 422 and "precio fijo" in r.json()["detail"], r.text
        assert "2,400.00" in r.json()["detail"]
    r = _vender(client, org, auth_cajero_a, 2400, 2400)
    assert r.status_code in (200, 201), r.text
    assert _total(db, r) == Decimal("2400.00")


def test_encendido_cobra_el_precio_mas_barato_de_la_caja(client, db, org, branch_a, cajero_a, auth_cajero_a):
    _preparar(db, org, branch_a, cajero_a, libre=True)
    r = _vender(client, org, auth_cajero_a, 2000, 2000)
    assert r.status_code in (200, 201), r.text
    assert _total(db, r) == Decimal("2000.00")


def test_encendido_cobra_el_precio_mas_caro_de_la_caja(client, db, org, branch_a, cajero_a, auth_cajero_a):
    _preparar(db, org, branch_a, cajero_a, libre=True)
    r = _vender(client, org, auth_cajero_a, 2500, 2500)
    assert r.status_code in (200, 201), r.text
    assert _total(db, r) == Decimal("2500.00")


def test_encendido_sin_precio_en_el_carrito_cobra_el_fijo(client, db, org, branch_a, cajero_a, auth_cajero_a):
    _preparar(db, org, branch_a, cajero_a, libre=True)
    r = client.post("/api/sales/", json={
        "doc_type": "ORDER", "items": [{"sku": "CHA-01", "quantity": 1}],
        "payments": [{"method": "TRANSFER", "amount": 2400}],
    }, headers={**auth_cajero_a, "X-Organization-ID": str(org.id)})
    assert r.status_code in (200, 201), r.text
    assert _total(db, r) == Decimal("2400.00")


def test_encendido_la_cajera_pone_precio_y_descuento_sin_tope(client, db, org, branch_a, cajero_a, auth_cajero_a):
    # 2026-12-03: en la sucursal con precio libre no hay piso de 50% ni en el
    # precio, ni en el descuento de renglon, ni en el descuento general.
    _preparar(db, org, branch_a, cajero_a, libre=True)
    r = _vender(client, org, auth_cajero_a, 500, 500)
    assert r.status_code in (200, 201), r.text
    assert _total(db, r) == Decimal("500.00")
    h = {**auth_cajero_a, "X-Organization-ID": str(org.id)}
    r = client.post("/api/sales/", json={
        "doc_type": "ORDER", "items": [{"sku": "CHA-01", "quantity": 1, "unit_price": 2400, "discount": 80}],
        "payments": [{"method": "TRANSFER", "amount": 480}],
    }, headers=h)
    assert r.status_code in (200, 201), r.text
    assert _total(db, r) == Decimal("480.00")
    r = client.post("/api/sales/", json={
        "doc_type": "ORDER", "global_discount_pct": 70,
        "items": [{"sku": "CHA-01", "quantity": 1, "unit_price": 720}],
        "payments": [{"method": "TRANSFER", "amount": 720}],
    }, headers=h)
    assert r.status_code in (200, 201), r.text


def test_apagado_los_topes_siguen(client, db, org, branch_a, cajero_a, auth_cajero_a):
    _preparar(db, org, branch_a, cajero_a, libre=False)
    h = {**auth_cajero_a, "X-Organization-ID": str(org.id)}
    r = client.post("/api/sales/", json={
        "doc_type": "ORDER", "items": [{"sku": "CHA-01", "quantity": 1, "discount": 80}],
        "payments": [{"method": "TRANSFER", "amount": 480}],
    }, headers=h)
    assert r.status_code == 403 and "límite" in r.json()["detail"]
    r = client.post("/api/sales/", json={
        "doc_type": "ORDER", "global_discount_pct": 70, "items": [{"sku": "CHA-01", "quantity": 1}],
        "payments": [{"method": "TRANSFER", "amount": 2400}],
    }, headers=h)
    assert r.status_code == 422


def test_solo_el_admin_lo_enciende(client, db, org, branch_a, auth_admin, auth_cajero_a):
    h = lambda a: {**a, "X-Organization-ID": str(org.id)}
    r = client.put(f"/api/branches/{branch_a.id}", json={"precio_libre_pos": True}, headers=h(auth_cajero_a))
    assert r.status_code == 403
    r = client.put(f"/api/branches/{branch_a.id}", json={"precio_libre_pos": True}, headers=h(auth_admin))
    assert r.status_code == 200, r.text
    assert r.json()["precio_libre_pos"] is True
    assert client.get(f"/api/branches/{branch_a.id}", headers=h(auth_cajero_a)).json()["precio_libre_pos"] is True
