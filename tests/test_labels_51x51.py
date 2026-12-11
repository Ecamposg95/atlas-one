"""Etiqueta de 51 x 51 mm (rollo cuadrado de Chetumal).

La de 51 x 25 sigue byte por byte igual (la vigila `test_labels_zpl.py`); aquí
se prueba que la grande cabe en el papel y que el formato viaja por la API.
"""
import base64
from decimal import Decimal

from app.services.labels import (
    FORMATO_51X25,
    FORMATO_51X51,
    FORMATOS,
    MARGIN,
    Bars,
    DatosEtiqueta,
    Text,
    build_batch,
    build_label,
    build_test_label,
    layout,
)
from app.services.labels.zpl import CHAR_WIDTH_FACTOR, dos_renglones, text_width
from tests.test_labels_api import EAN_OK, _h, tienda  # noqa: F401  (fixture)

TENIS = DatosEtiqueta(
    sku="CHT-ADI-357099-BLANCO-36",
    name="Tenis Adidas 35-7099 edición especial de temporada",
    brand="Adidas",
    barcode="2017000000013",
    price=Decimal("650.00"),
    size="36",
    color="Blanco",
)

ANCHO, ALTO = FORMATOS[FORMATO_51X51]


def _caja(el):
    """(x0, y0, x1, y1) aproximada en dots de un elemento."""
    if isinstance(el, Bars):
        # El renglón legible del código ocupa ~1/3 del alto bajo las barras.
        return el.x, el.y, el.x + len(el.bits) * el.module_width, el.y + el.height + 32
    ancho = el.width if el.width is not None else text_width(el.text, el.height)
    return el.x, el.y, el.x + ancho, el.y + el.height


def test_geometria_51x51():
    assert (ANCHO, ALTO) == (408, 406)
    assert FORMATOS[FORMATO_51X25] == (408, 200)


def test_todo_cabe_en_el_papel_y_nada_se_encima():
    elementos = layout(TENIS, formato=FORMATO_51X51)
    cajas = [_caja(el) for el in elementos]
    for x0, y0, x1, y1 in cajas:
        assert x0 >= MARGIN and y0 >= 0
        assert x1 <= ANCHO - MARGIN + 1 and y1 <= ALTO
    ordenadas = sorted(cajas, key=lambda c: c[1])
    for arriba, abajo in zip(ordenadas, ordenadas[1:]):
        assert arriba[3] <= abajo[1], f"{arriba} se encima con {abajo}"


def test_nombre_largo_va_en_dos_renglones():
    textos = [el.text for el in layout(TENIS, formato=FORMATO_51X51) if isinstance(el, Text)]
    assert "Adidas" in textos
    assert "36 / Blanco" in textos
    assert "$650.00" in textos
    assert textos[1].startswith("Tenis Adidas")
    assert len(textos[2]) > 0  # segundo renglón del nombre


def test_dos_renglones():
    assert dos_renglones("Corto", 26, 384) == ["Corto"]
    assert dos_renglones("", 26, 384) == []
    partes = dos_renglones("palabra " * 40, 26, 384)
    assert len(partes) == 2 and partes[1].endswith("..")
    assert all(len(p) * 26 * CHAR_WIDTH_FACTOR <= 384 for p in partes)


def test_ean_con_barras_anchas_y_centrado():
    barras = next(el for el in layout(TENIS, formato=FORMATO_51X51) if isinstance(el, Bars))
    assert barras.module_width == 3
    assert barras.x == (408 - 95 * 3) // 2


def test_zpl_51x51():
    zpl = build_label(TENIS, 2, formato=FORMATO_51X51)
    assert zpl.startswith("^XA\n^PW408\n^LL406\n")
    assert "^PQ2" in zpl
    assert "^BY3,2,90" in zpl
    assert build_batch([(TENIS, 1), (TENIS, 3)], FORMATO_51X51).count("^LL406") == 2
    assert "^LL406" in build_test_label(FORMATO_51X51)


def test_51x25_no_cambia_por_omision():
    assert build_label(TENIS) == build_label(TENIS, formato=FORMATO_51X25)
    assert "^LL200" in build_test_label()


def test_api_preview_jobs_y_prueba_51x51(client, tienda, auth_admin, org):  # noqa: F811
    _, variante = tienda["chamarra"]
    h = _h(auth_admin, org)
    r = client.post("/api/labels/preview", headers=h,
                    json={"variant_id": variante.id, "formato": "51x51"})
    assert r.status_code == 200
    cuerpo = r.json()
    assert (cuerpo["formato"], cuerpo["width"], cuerpo["height"]) == ("51x51", 408, 406)
    assert "^LL406" in cuerpo["zpl"]

    r = client.post("/api/labels/jobs", headers=h,
                    json={"items": [{"variant_id": variante.id, "copies": 1}], "formato": "51x51"})
    assert r.status_code == 200
    assert "^LL406" in base64.b64decode(r.json()["content_base64"]).decode()

    r = client.get("/api/labels/test?formato=51x51", headers=h)
    assert "^LL406" in base64.b64decode(r.json()["content_base64"]).decode()

    # Sin formato: la de siempre.
    r = client.post("/api/labels/preview", headers=h, json={"variant_id": variante.id})
    assert (r.json()["formato"], r.json()["height"]) == ("51x25", 200)

    r = client.post("/api/labels/preview", headers=h,
                    json={"variant_id": variante.id, "formato": "99x99"})
    assert r.status_code == 422
