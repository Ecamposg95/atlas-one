"""El cobro cuadra: lo que la caja manda es lo que se guarda, o se rechaza.

Auditoria 2026-12-03 (venta A-60027: total 2400 con transferencia de 2500).
`create_sale` cambiaba el precio en silencio y aceptaba un pago sin efectivo
mayor al total; el corte por metodo dejaba de coincidir con las ventas.
"""
from decimal import Decimal

import pytest

from app.models.products import ProductBranchStatus
from app.models.sales import Payment, SalesDocument
from conftest import _make_product
from tests.cobranza_helpers import _abrir_caja
from tests.test_ticket_comision_router import _habilitar_pos


@pytest.fixture()
def tienda(db, org, branch_a, cajero_a):
    _habilitar_pos(db, org)
    _, fijo = _make_product(db, org, "Chamarra", "CHA-01", Decimal("4000"), [(branch_a.id, True)])
    pbs = db.query(ProductBranchStatus).filter(ProductBranchStatus.variant_id == fijo.id,
                                               ProductBranchStatus.branch_id == branch_a.id).one()
    pbs.price_override = Decimal("2400")
    _make_product(db, org, "Chicle", "CHI-01", Decimal("18"), [(branch_a.id, True)])
    _abrir_caja(db, org, branch_a, cajero_a)
    db.commit()


def _vender(client, org, auth, item, pagos, **extra):
    return client.post("/api/sales/", json={"doc_type": "ORDER", "items": [item], "payments": pagos, **extra},
                       headers={**auth, "X-Organization-ID": str(org.id)})


def _pago(metodo, monto):
    return {"method": metodo, "amount": monto}


class TestPagoSinEfectivoNoExcedeElTotal:
    @pytest.mark.parametrize("metodo", ["TRANSFER", "CARD", "OTHER"])
    def test_de_mas_se_rechaza(self, client, org, tienda, auth_cajero_a, metodo):
        r = _vender(client, org, auth_cajero_a, {"sku": "CHA-01", "quantity": 1}, [_pago(metodo, 2500)])
        assert r.status_code == 422, r.text
        assert "mayor al total por cobrar (2,400.00)" in r.json()["detail"]

    def test_con_tarjeta_el_mensaje_nombra_la_comision(self, client, org, tienda, auth_cajero_a):
        # Es la señal con la que el POS recarga un porcentaje que quedo viejo.
        r = _vender(client, org, auth_cajero_a, {"sku": "CHA-01", "quantity": 1}, [_pago("CARD", 2484)])
        assert r.status_code == 422 and "comisión tarjeta" in r.json()["detail"]

    def test_exacto_pasa_y_el_pago_es_el_total(self, client, db, org, tienda, auth_cajero_a):
        r = _vender(client, org, auth_cajero_a, {"sku": "CHA-01", "quantity": 1}, [_pago("TRANSFER", 2400)])
        assert r.status_code in (200, 201), r.text
        venta = db.query(SalesDocument).filter(SalesDocument.id == r.json()["sale_id"]).one()
        pagos = db.query(Payment).filter(Payment.sales_document_id == venta.id).all()
        assert venta.total_amount == sum(p.amount for p in pagos) == Decimal("2400.00")

    def test_mixto_la_transferencia_no_puede_pasarse_aunque_haya_efectivo(self, client, org, tienda, auth_cajero_a):
        r = _vender(client, org, auth_cajero_a, {"sku": "CHA-01", "quantity": 1},
                    [_pago("CASH", 100), _pago("TRANSFER", 2500)])
        assert r.status_code == 422 and "mayor al total" in r.json()["detail"]

    def test_mixto_exacto_y_efectivo_con_cambio_siguen_pasando(self, client, org, tienda, auth_cajero_a):
        r = _vender(client, org, auth_cajero_a, {"sku": "CHA-01", "quantity": 1},
                    [_pago("CASH", 500), _pago("TRANSFER", 2000)])
        assert r.status_code in (200, 201), r.text
        assert r.json()["change"] == 100


class TestEfectivoConBilleteGrande:
    def test_un_billete_de_200_sobre_18_pesos_es_normal(self, client, org, tienda, auth_cajero_a):
        r = _vender(client, org, auth_cajero_a, {"sku": "CHI-01", "quantity": 1}, [_pago("CASH", 200)])
        assert r.status_code in (200, 201), r.text
        assert r.json()["change"] == 182

    def test_un_dedazo_de_miles_sigue_rebotando(self, client, org, tienda, auth_cajero_a):
        r = _vender(client, org, auth_cajero_a, {"sku": "CHI-01", "quantity": 1}, [_pago("CASH", 2000)])
        assert r.status_code == 422 and r.json()["detail"] == "Sobrepago anómalo, revisa el monto"


class TestTopeDeDescuentoConPrecioFijo:
    def test_la_cajera_no_regala_un_precio_fijo_con_descuento_de_linea(self, client, org, tienda, auth_cajero_a):
        r = _vender(client, org, auth_cajero_a, {"sku": "CHA-01", "quantity": 1, "discount": 99}, [_pago("TRANSFER", 24)])
        assert r.status_code == 403 and "1200.00" in r.json()["detail"], r.text
        r = _vender(client, org, auth_cajero_a, {"sku": "CHA-01", "quantity": 1, "unit_price": 2400, "discount": 99},
                    [_pago("TRANSFER", 24)])
        assert r.status_code == 403

    def test_hasta_la_mitad_si_puede(self, client, db, org, tienda, auth_cajero_a):
        r = _vender(client, org, auth_cajero_a, {"sku": "CHA-01", "quantity": 1, "discount": 50}, [_pago("TRANSFER", 1200)])
        assert r.status_code in (200, 201), r.text

    def test_con_cliente_el_precio_distinto_no_se_vuelve_deuda(self, client, db, org, tienda, auth_cajero_a):
        from app.modules.customers.models import Customer
        cliente = Customer(name="Nataly", organization_id=org.id)
        db.add(cliente); db.commit()
        r = _vender(client, org, auth_cajero_a, {"sku": "CHA-01", "quantity": 1, "unit_price": 2000},
                    [_pago("TRANSFER", 2000)], customer_id=cliente.id)
        assert r.status_code == 422 and "precio fijo" in r.json()["detail"], r.text
        db.refresh(cliente)
        assert not cliente.current_balance


def test_la_talla_con_precio_fijo_lo_dice(client, db, org, branch_a, tienda, auth_cajero_a):
    r = client.get("/api/products/pos/search", params={"q": "CHA-01"},
                   headers={**auth_cajero_a, "X-Organization-ID": str(org.id)})
    assert r.status_code == 200, r.text
    cuerpo = r.json()
    productos = cuerpo["items"] if isinstance(cuerpo, dict) else cuerpo
    talla = productos[0]["variants"][0]
    assert talla["precio_fijo"] is True and float(talla["effective_price"]) == 2400
