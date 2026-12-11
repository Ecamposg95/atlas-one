"""Motor de papel de etiqueta: Atlas se adapta al rollo de la tienda.

Tres garantías:
1. Las plantillas validadas (51x25, 51x51 a 203 dpi) salen byte por byte igual
   que con el motor anterior cuando los ajustes están en su valor de omisión.
2. Cualquier otro papel dentro de los límites produce una etiqueta que NO se
   sale del lienzo ni encima renglones, o falla con `EtiquetaNoCabe` (nunca
   imprime basura en silencio).
3. Los ajustes finos solo emiten comandos cuando se piden.
"""
from decimal import Decimal

import pytest

from app.services.labels import (
    FORMATO_51X25,
    FORMATO_51X51,
    PAPEL_51X25,
    PAPEL_51X51,
    Bars,
    DatosEtiqueta,
    EspecPapel,
    EtiquetaNoCabe,
    Text,
    alineacion_papel,
    build_label,
    build_test_label,
    guardar_en_impresora,
    layout_papel,
    lote_papel,
    prueba_papel,
    zpl_papel,
)
from app.services.labels.zpl import text_width

CORTO = DatosEtiqueta(sku="A-1", name="Playera", brand="Nike", barcode="2017000000013",
                      price=Decimal("199"), size="M", color="Negro")
LARGO = DatosEtiqueta(
    sku="CHT-ONC-CLOUDMONSTER-NEGRO-40",
    name="Tenis On Cloud Cloudmonster 2 edición negra total con suela reforzada",
    brand="On Cloud Running Switzerland", barcode="2017000000013",
    price=Decimal("12450.50"), size="40", color="Negro / Blanco",
)
CODE128 = DatosEtiqueta(sku="X", name="Cinturón", brand="LV", barcode="LV-CINT-2024-NEGRO-95",
                        price=Decimal("2500"), size="", color="Negro")


# ── 1. Plantillas validadas: byte por byte ──────────────────────────────────
@pytest.mark.parametrize("producto", [CORTO, LARGO, CODE128])
def test_plantillas_identicas_al_motor_anterior(producto):
    assert zpl_papel(producto, PAPEL_51X25, 3) == build_label(producto, 3)
    assert zpl_papel(producto, PAPEL_51X51, 2) == build_label(producto, 2, formato=FORMATO_51X51)
    assert prueba_papel(PAPEL_51X25) == build_test_label()
    assert prueba_papel(PAPEL_51X51) == build_test_label(FORMATO_51X51)
    assert build_test_label().startswith("^XA\n^PW408\n^LL200\n^LH0,0\n^CI28")


def test_lienzo_de_plantillas_y_de_papel_libre():
    assert PAPEL_51X25.lienzo == (408, 200)
    assert PAPEL_51X51.lienzo == (408, 406)
    assert EspecPapel(ancho_mm=102, alto_mm=51).lienzo == (815, 408)
    assert EspecPapel(ancho_mm=51, alto_mm=25, dpi=300).lienzo == (602, 295)
    assert EspecPapel(ancho_mm=51, alto_mm=25, dpi=300).plantilla is None


# ── 2. Cualquier papel: dentro del lienzo y sin encimarse ───────────────────
def _caja(el):
    if isinstance(el, Bars):
        legible = 10 * el.module_width + 8
        return el.x, el.y, el.x + len(el.bits) * el.module_width, el.y + el.height + legible
    tinta = text_width(el.text, el.height)
    if el.align == "R" and el.width is not None:
        # Alineado a la derecha dentro de su caja: la tinta ocupa el final.
        assert tinta <= el.width, f"{el.text!r} no cabe en su caja"
        return el.x + el.width - tinta, el.y, el.x + el.width, el.y + el.height
    return el.x, el.y, el.x + tinta, el.y + el.height


def _revisa(producto, papel):
    W, H = papel.lienzo
    elementos = layout_papel(producto, papel)
    assert any(isinstance(e, Bars) for e in elementos), "sin código de barras"
    cajas = [_caja(e) for e in elementos]
    for x0, y0, x1, y1 in cajas:
        assert 0 <= x0 and x1 <= W, f"{papel.descripcion}: se sale a lo ancho {x0}-{x1} de {W}"
        assert 0 <= y0 and y1 <= H, f"{papel.descripcion}: se sale a lo alto {y0}-{y1} de {H}"
    for i, a in enumerate(cajas):
        for b in cajas[i + 1:]:
            encima_vertical = a[1] < b[3] and b[1] < a[3]
            encima_horizontal = a[0] < b[2] and b[0] < a[2]
            assert not (encima_vertical and encima_horizontal), f"{papel.descripcion}: {a} encima {b}"
    textos = [e.text for e in elementos if isinstance(e, Text)]
    if producto.price is not None:
        assert producto.price_display in textos or any(t.endswith("..") for t in textos), "falta el precio"


ANCHOS = [25, 30, 38, 40, 50, 51, 57, 60, 76, 80, 100, 102, 104]
ALTOS = [12, 15, 19, 20, 25, 30, 38, 40, 51, 60, 76, 102, 152]


@pytest.mark.parametrize("dpi", [203, 300])
@pytest.mark.parametrize("producto", [CORTO, LARGO, CODE128], ids=["corto", "largo", "code128"])
def test_rejilla_de_tamanos(producto, dpi):
    cabidas = 0
    for ancho in ANCHOS:
        for alto in ALTOS:
            papel = EspecPapel(ancho_mm=ancho, alto_mm=alto, dpi=dpi)
            try:
                _revisa(producto, papel)
                cabidas += 1
            except EtiquetaNoCabe:
                pass
    # Lo usual (de 38 x 19 mm para arriba) siempre debe caber.
    assert cabidas >= len(ANCHOS) * len(ALTOS) * 0.6


@pytest.mark.parametrize("ancho,alto", [(38, 25), (40, 25), (50, 25), (51, 25), (57, 32), (102, 51), (102, 152), (76, 51)])
@pytest.mark.parametrize("dpi", [203, 300])
def test_tamanos_comerciales_siempre_caben(ancho, alto, dpi):
    for producto in (CORTO, LARGO, CODE128):
        _revisa(producto, EspecPapel(ancho_mm=ancho, alto_mm=alto, dpi=dpi))


def test_lo_que_no_cabe_falla_con_motivo():
    with pytest.raises(EtiquetaNoCabe) as e:
        layout_papel(CODE128, EspecPapel(ancho_mm=20, alto_mm=10))
    assert "no cabe" in str(e.value) or "demasiado chica" in str(e.value)


def test_300_dpi_engrosa_las_barras():
    b203 = next(e for e in layout_papel(CORTO, EspecPapel(ancho_mm=50, alto_mm=30)) if isinstance(e, Bars))
    b300 = next(e for e in layout_papel(CORTO, EspecPapel(ancho_mm=50, alto_mm=30, dpi=300)) if isinstance(e, Bars))
    assert b300.module_width > b203.module_width


# ── 3. Ajustes finos ────────────────────────────────────────────────────────
def test_ajustes_solo_cuando_se_piden():
    base = zpl_papel(CORTO, EspecPapel(ancho_mm=50, alto_mm=30))
    for cmd in ("^MN", "^MD", "^PR"):
        assert cmd not in base
    ajustado = zpl_papel(CORTO, EspecPapel(ancho_mm=50, alto_mm=30, medio="marca", dx=-8, dy=4,
                                           tono=5, velocidad=3))
    assert "^LH-8,4" in ajustado and "^MNM" in ajustado and "^MD5" in ajustado and "^PR3" in ajustado


def test_desplazamiento_en_plantilla_conserva_el_diseno():
    zpl = zpl_papel(CORTO, EspecPapel(ancho_mm=51, alto_mm=25, dx=10))
    assert "^LH10,0" in zpl
    assert zpl.replace("^LH10,0", "^LH0,0") == build_label(CORTO)


@pytest.mark.parametrize("kw", [
    {"dpi": 600}, {"ancho_mm": 5}, {"alto_mm": 500}, {"medio": "x"}, {"dx": 999},
    {"tono": 40}, {"velocidad": 0},
])
def test_papel_invalido(kw):
    with pytest.raises(ValueError):
        EspecPapel(**kw)


def test_herramientas_de_calibracion():
    papel = EspecPapel(ancho_mm=102, alto_mm=51, dx=6)
    W, H = papel.lienzo
    alineacion = alineacion_papel(papel)
    assert f"^GB{W},{H}," in alineacion and "^LH6,0" in alineacion and alineacion.endswith("^XZ")
    guardar = guardar_en_impresora(papel)
    assert f"^PW{W}" in guardar and f"^LL{H}" in guardar and "^MNY" in guardar
    assert "^JUS" in guardar and "^FD" not in guardar  # no imprime nada
    assert lote_papel([(CORTO, 2), (LARGO, 1)], papel).count("^XA") == 2
