"""El ticket reimpreso de una venta con devolución aprobada imprime el total
REAL de la venta.

`approve_return` (app/crud/returns.py) ya deja `subtotal` / `tax_amount` /
`total_amount` netos al aprobar. El ticket volvía a restar lo devuelto: 2 × 500
con una pieza devuelta reimprimía TOTAL 0.00, y una venta devuelta completa
salía en negativo.
"""
import re
from decimal import Decimal
from unittest.mock import MagicMock

from app.pos_printer import PosPrinter
from app.services.tax import prorate_sale_after_refund

from tests.test_pos_printer import _make_line, _make_org, _make_sale


def _devolucion(qty, monto, variant_id="v1"):
    item = MagicMock()
    item.quantity = qty
    item.refund_amount = Decimal(str(monto))
    item.variant_id = variant_id
    item.variant = None          # el renglón dice "PRODUCTO"
    ret = MagicMock()
    ret.items = [item]
    ret.status = "APPROVED"
    return ret


def _venta_tras_devolver(lines, subtotal, tax, devuelto):
    """La venta tal como queda en la base después de `approve_return`: mismos
    renglones, totales netos calculados por la fuente única de IVA."""
    netos = prorate_sale_after_refund(
        current_subtotal=Decimal(subtotal), current_tax=Decimal(tax),
        refunded_amount=Decimal(devuelto), refund_includes_tax=False,
    )
    return _make_sale(lines=lines, subtotal=str(netos.subtotal),
                      tax_amount=str(netos.tax), total_amount=str(netos.total))


def _totales(text):
    out = {}
    for etiqueta in ("SUBTOTAL", "IVA", "TOTAL"):
        m = re.search(rf"(?<![A-Z]){etiqueta}:\s+(-?\d+\.\d{{2}})", text)
        if m:
            out[etiqueta] = float(m.group(1))
    return out


def _reimprimir(sale, returns):
    raw = PosPrinter(paper_width_mm=80).build_ticket_bytes(
        sale=sale, paid=1000.0, change=0.0, method="CASH", cashier="test",
        is_reprint=True, organization=_make_org(), returns=returns,
    )
    return raw.decode("latin-1", errors="replace")


def test_devolucion_parcial_imprime_el_neto_y_no_lo_resta_dos_veces():
    lines = [_make_line("Blusa", 2, "500.00", "1000.00")]
    sale = _venta_tras_devolver(lines, "1000.00", "0.00", "500.00")
    assert sale.total_amount == Decimal("500.00")     # lo que guarda approve_return

    text = _reimprimir(sale, [_devolucion(1, "500.00")])

    assert "1000.00" in text, "se sigue viendo la partida original"
    assert re.search(r"- DEVUELTO 1x .*-500\.00", text), "y el renglón de lo devuelto"
    t = _totales(text)
    assert t["TOTAL"] == 500.00, "antes imprimía 0.00"
    assert t["SUBTOTAL"] == 500.00
    assert t["IVA"] == 0.00


def test_devolucion_total_imprime_cero_nunca_negativo():
    lines = [_make_line("Blusa", 2, "500.00", "1000.00")]
    sale = _venta_tras_devolver(lines, "1000.00", "0.00", "1000.00")

    text = _reimprimir(sale, [_devolucion(2, "1000.00")])

    t = _totales(text)
    assert t["TOTAL"] == 0.00, "antes imprimía -1000.00"
    assert t["SUBTOTAL"] == 0.00
    assert "-1000.00" in text      # solo en el renglón DEVUELTO
    assert not re.search(r"TOTAL:\s+-", text)


def test_devolucion_parcial_con_iva_conserva_subtotal_e_iva_netos():
    # 2 × 500 + 16% = 1160; se devuelve una pieza (500 netos).
    lines = [_make_line("Blusa", 2, "500.00", "1000.00")]
    sale = _venta_tras_devolver(lines, "1000.00", "160.00", "500.00")

    t = _totales(_reimprimir(sale, [_devolucion(1, "500.00")]))

    assert t == {"SUBTOTAL": 500.00, "IVA": 80.00, "TOTAL": 580.00}


def test_sin_devoluciones_el_ticket_no_cambia():
    lines = [_make_line("Blusa", 2, "500.00", "1000.00")]
    sale = _make_sale(lines=lines, subtotal="1000.00", tax_amount="160.00", total_amount="1160.00")
    assert _totales(_reimprimir(sale, None)) == {"SUBTOTAL": 1000.00, "IVA": 160.00, "TOTAL": 1160.00}


# --- Ticket reemitido (/printer/reprint-refunded) ---------------------------

def _reemitir(sale, returns):
    raw = PosPrinter(paper_width_mm=80).build_reissued_ticket_bytes(
        sale=sale, cashier="test", organization=_make_org(), branch=None, returns=returns,
    )
    return raw.decode("latin-1", errors="replace")


def test_reemitido_respeta_el_descuento_de_la_partida():
    """2 × 500 con 20% de descuento = 800 cobrados. Se devuelve una pieza (400).
    El reemitido calculaba `1 × 500`: imprimía 500 por la pieza que se quedó,
    100 más de lo que la clienta pagó por ella."""
    lines = [_make_line("Blusa", 2, "500.00", "800.00")]
    sale = _venta_tras_devolver(lines, "800.00", "0.00", "400.00")

    text = _reemitir(sale, [_devolucion(1, "400.00")])

    t = _totales(text)
    assert t["TOTAL"] == 400.00
    assert t["SUBTOTAL"] == 400.00
    renglon = next(l for l in text.split("\n") if "BLUSA" in l.upper())
    assert renglon.rstrip().endswith("400.00"), renglon


def test_reemitido_de_venta_devuelta_completa_queda_en_cero():
    lines = [_make_line("Blusa", 2, "500.00", "1000.00")]
    sale = _venta_tras_devolver(lines, "1000.00", "0.00", "1000.00")

    text = _reemitir(sale, [_devolucion(2, "1000.00")])

    assert _totales(text)["TOTAL"] == 0.00
    assert "BLUSA" not in text.upper()
