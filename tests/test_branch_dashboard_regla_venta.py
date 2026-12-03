"""Mi día de la cajera (/api/branch/dashboard) cuenta las ventas con la MISMA
regla que el corte de caja (`filtro_venta_reconocida`).

Antes contaba solo documentos PAID: devolver una pieza (REFUNDED_PARTIAL)
borraba el ticket entero de "Ventas hoy" y lo fiado a cliente no aparecía,
mientras el corte del mismo turno sí los sumaba. La cajera veía dos totales
distintos para el mismo dinero.
"""
from datetime import datetime, timezone
from decimal import Decimal

from app.crud import returns as crud_returns
from app.models.sales import DocumentStatus, PaymentMethod, SalesDocument
from app.routers.cash import get_session_audit_data
from app.schemas.returns import SaleReturnCreate

from tests.cobranza_helpers import _cliente, _escenario


def _vender(client, h, sku, qty, pagos, **extra):
    r = client.post("/api/sales/", json={
        "items": [{"sku": sku, "quantity": qty}], "payments": pagos, **extra,
    }, headers=h)
    assert r.status_code in (200, 201), r.text
    return r.json()


def _turno_con_devolucion_y_fiado(client, db, org, branch_a, cajero_a, auth_cajero_a, products_setup):
    """Producto A = 100. Turno con: una venta cobrada de 100, una de 200 a la
    que se le devuelve una pieza (queda en 100) y una fiada de 200."""
    h, variante, sesion = _escenario(client, db, org, branch_a, cajero_a, auth_cajero_a, products_setup)
    _vender(client, h, variante.sku, 1, [{"method": "CASH", "amount": 100}])
    con_devolucion = _vender(client, h, variante.sku, 2, [{"method": "CARD", "amount": 200}])
    cliente = _cliente(db, org)
    _vender(client, h, variante.sku, 2, [], doc_type="ORDER", customer_id=cliente.id)

    d = crud_returns.create_return(
        db=db,
        return_in=SaleReturnCreate(
            sale_id=con_devolucion["sale_id"], reason="prueba",
            total_refunded=Decimal("100.00"), refund_method=PaymentMethod.CASH,
            items=[{"variant_id": variante.id, "quantity": 1, "refund_amount": Decimal("100.00")}],
        ),
        user_id=cajero_a.id, branch_id=branch_a.id, organization_id=org.id,
    )
    crud_returns.approve_return(db, d.id, supervisor_id=cajero_a.id, organization_id=org.id)
    db.commit()
    db.expire_all()
    doc = db.query(SalesDocument).filter(SalesDocument.id == con_devolucion["sale_id"]).one()
    assert doc.status == DocumentStatus.REFUNDED_PARTIAL
    assert Decimal(str(doc.total_amount)) == Decimal("100.00")

    # Con el turno abierto la cajera no recibe importes (conteo ciego): el
    # tablero se lee con su turno ya cerrado, como en test_branch_dashboard_cambio.
    sesion.status = "CLOSED"
    sesion.closed_at = datetime.now(timezone.utc)
    db.commit()
    return h, sesion


def test_ventas_hoy_es_igual_a_ventas_totales_del_corte(
    client, db, org, branch_a, cajero_a, auth_cajero_a, products_setup
):
    h, sesion = _turno_con_devolucion_y_fiado(
        client, db, org, branch_a, cajero_a, auth_cajero_a, products_setup)

    hoy = client.get("/api/branch/dashboard", headers=h).json()["today"]
    corte = get_session_audit_data(db, sesion.id)

    # 100 cobrada + 100 que quedó de la devuelta + 200 fiada.
    assert Decimal(str(hoy["sales_total"])) == Decimal("400")
    assert Decimal(str(hoy["sales_total"])) == Decimal(str(corte["kpis"]["total_sales"]))
    assert hoy["sales_count"] == 3
    assert Decimal(str(hoy["avg_ticket"])).quantize(Decimal("0.01")) == Decimal(
        str(corte["kpis"]["avg_ticket"])).quantize(Decimal("0.01"))


def test_cobrado_por_metodo_es_igual_al_del_corte(
    client, db, org, branch_a, cajero_a, auth_cajero_a, products_setup
):
    h, sesion = _turno_con_devolucion_y_fiado(
        client, db, org, branch_a, cajero_a, auth_cajero_a, products_setup)

    hoy = client.get("/api/branch/dashboard", headers=h).json()["today"]
    metodos = {k: Decimal(str(v)) for k, v in hoy["payment_methods"].items()}
    corte = get_session_audit_data(db, sesion.id)["payments"]

    # La tarjeta de la venta con devolución sigue contando: ese dinero entró.
    assert metodos["CASH"] == Decimal("100") == Decimal(str(corte["cash"]["total"]))
    assert metodos["CARD"] == Decimal("200") == Decimal(str(corte["card"]["total"]))
