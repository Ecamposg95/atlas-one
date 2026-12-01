"""El ancho de papel es del dispositivo que imprime antes que de la sucursal:
la tablet con impresora portátil de 58 mm convive con la PC de 80 mm."""
from types import SimpleNamespace

from app.routers.printer import _resolve_printer


def _usuario(ancho=80):
    return SimpleNamespace(branch=SimpleNamespace(printer_name="POS-80", paper_width_mm=ancho))


def _peticion(valor=None):
    return SimpleNamespace(headers={} if valor is None else {"X-Paper-Width": valor})


def test_sin_cabecera_manda_la_sucursal():
    printer, _ = _resolve_printer(_usuario(80), None, request=_peticion())
    assert printer.paper_width_mm == 80
    printer, _ = _resolve_printer(_usuario(80), None)
    assert printer.paper_width_mm == 80


def test_la_cabecera_del_dispositivo_gana_a_la_sucursal():
    printer, _ = _resolve_printer(_usuario(80), None, request=_peticion("58"))
    assert printer.paper_width_mm == 58
    printer, _ = _resolve_printer(_usuario(58), None, request=_peticion("80"))
    assert printer.paper_width_mm == 80


def test_un_ancho_invalido_se_ignora():
    for basura in ("57", "abc", "", "58mm"):
        printer, _ = _resolve_printer(_usuario(80), None, request=_peticion(basura))
        assert printer.paper_width_mm == 80, basura


def test_el_ancho_pedido_en_la_prueba_gana_a_la_cabecera():
    printer, _ = _resolve_printer(_usuario(80), None, override_width=80, request=_peticion("58"))
    assert printer.paper_width_mm == 80


def test_el_ticket_de_prueba_sale_al_ancho_de_la_tablet(client, org, branch_a, cajero_a, auth_cajero_a, db):
    import base64
    from app.pos_printer import PosPrinter

    branch_a.paper_width_mm = 80
    db.commit()
    h = {**auth_cajero_a, "X-Organization-ID": str(org.id)}

    def lineas(extra):
        r = client.post("/api/printer/test-print", json={}, headers={**h, **extra})
        assert r.status_code == 200, r.text
        texto = base64.b64decode(r.json()["content_base64"]).decode("latin-1", "replace")
        return [l for l in texto.replace("\x1b", "").split("\n") if l.strip() and l.isprintable()]

    tope = PosPrinter(paper_width_mm=58).cols + 3
    assert any(len(l) > tope for l in lineas({}))
    assert all(len(l) <= tope for l in lineas({"X-Paper-Width": "58"}))
