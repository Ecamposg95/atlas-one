"""Layout ZPL de la etiqueta 51 x 25 mm a 203 dpi (y su versión de 51 x 51).

PORTADO de `atlas_labels/zpl.py` del agente de impresión
(<https://github.com/Ecamposg95/Atlas-Print-Agent>). Lo único que cambia
respecto del original es de dónde salen los datos: allá era el `Product`
dataclass que leía el CSV, aquí es `DatosEtiqueta`, que se arma desde la
variante de Atlas One. **Coordenadas, alturas, márgenes y el ZPL generado son
idénticos** — la tienda ya validó esa etiqueta en papel.

`layout()` es la única fuente tanto del ZPL como de la vista previa: la
pantalla no puede mentir sobre lo que va a salir del rollo.

**51 x 51 mm** (`FORMATO_51X51`, 2026-12-11): rollo cuadrado de Chetumal
(Zebra ZP 550e). Mismos datos que la chica, más grandes: el nombre en dos
renglones, la talla legible de lejos, el código más alto y el precio grande. La
geometría de 51 x 25 NO se toca: Roma la validó en papel.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Optional, Union

from .barcode import BarcodeSpec, detect

DPI = 203
LABEL_WIDTH = 408
LABEL_HEIGHT = 200
MARGIN = 12
TEXT_WIDTH = LABEL_WIDTH - 2 * MARGIN  # 384
SKU_WIDTH = 240
PRICE_WIDTH = 150
BARCODE_HEIGHT = 48
# Tamaños de rollo: clave → (ancho, alto) en dots a 203 dpi.
FORMATO_51X25 = "51x25"
FORMATO_51X51 = "51x51"
FORMATOS = {FORMATO_51X25: (LABEL_WIDTH, LABEL_HEIGHT), FORMATO_51X51: (408, 406)}

# Ancho promedio de un carácter en fuente escalable A0, como fracción de su altura.
CHAR_WIDTH_FACTOR = 0.55


@dataclass(frozen=True)
class DatosEtiqueta:
    """Lo que se imprime de UNA variante. Equivale al `Product` del agente.

    `price_text` guarda el precio cuando no es numérico (nunca pasa viniendo de
    la BD, donde es `Numeric`; se conserva por el endpoint de datos sueltos).
    """

    sku: str = ""
    name: str = ""
    brand: str = ""
    barcode: str = ""
    price: Optional[Decimal] = None
    price_text: str = ""
    size: str = ""
    color: str = ""
    gender: str = ""  # solo lo llena lo que no tiene talla (cinturones)

    @property
    def price_display(self) -> str:
        if self.price is not None:
            return f"${self.price:,.2f}"
        return self.price_text


def parse_price(text: str) -> tuple[Optional[Decimal], str]:
    """Devuelve (Decimal, "") si el texto es un número, o (None, texto) si no."""
    raw = (text or "").strip()
    if not raw:
        return None, ""
    cleaned = raw.replace("$", "").replace(",", "").replace(" ", "")
    try:
        return Decimal(cleaned), ""
    except InvalidOperation:
        return None, raw


def zpl_safe(value) -> str:
    return str(value or "").replace("^", " ").replace("~", " ").strip()


def text_width(text: str, height: int) -> int:
    return int(len(text) * height * CHAR_WIDTH_FACTOR)


def fit_text(value, height: int, max_width: int) -> str:
    text = zpl_safe(value)
    if text_width(text, height) <= max_width:
        return text
    while text and text_width(text + "..", height) > max_width:
        text = text[:-1]
    return text.rstrip() + ".."


@dataclass(frozen=True)
class Text:
    x: int
    y: int
    height: int
    text: str
    width: Optional[int] = None  # caja ^FB; solo se usa con align="R"
    align: str = "L"  # "L" | "R"


@dataclass(frozen=True)
class Bars:
    x: int
    y: int
    height: int
    bits: str  # módulos '1'/'0'
    module_width: int
    interpretation: str  # línea legible bajo las barras
    kind: str  # "EAN13" | "CODE128"
    data: str


Elemento = Union[Text, Bars]


def dos_renglones(value, height: int, max_width: int) -> list[str]:
    """Parte el texto en a lo más dos renglones por palabras; el segundo se
    recorta con `..` si aún no cabe. Una palabra sola más ancha que el renglón
    se recorta en el primero."""
    text = zpl_safe(value)
    if text_width(text, height) <= max_width:
        return [text] if text else []
    palabras = text.split()
    primero = ""
    while palabras and text_width((primero + " " + palabras[0]).strip(), height) <= max_width:
        primero = (primero + " " + palabras.pop(0)).strip()
    if not primero:
        return [fit_text(text, height, max_width)]
    resto = " ".join(palabras)
    return [primero, fit_text(resto, height, max_width)] if resto else [primero]


def _variante(product: DatosEtiqueta, height: int) -> str:
    return fit_text(
        " / ".join(x for x in (zpl_safe(product.size), zpl_safe(product.color), zpl_safe(product.gender)) if x),
        height,
        TEXT_WIDTH,
    )


def _layout_51x51(product: DatosEtiqueta, spec: BarcodeSpec) -> list[Elemento]:
    """51 x 51 mm: 408 x 406 dots. Mismo margen y ancho útil que la chica."""
    elements: list[Elemento] = [Text(MARGIN, 14, 34, fit_text(product.brand, 34, TEXT_WIDTH))]
    for i, renglon in enumerate(dos_renglones(product.name, 26, TEXT_WIDTH)):
        elements.append(Text(MARGIN, 58 + 30 * i, 26, renglon))
    variant = _variante(product, 28)
    if variant:
        elements.append(Text(MARGIN, 122, 28, variant))
    # Módulo de 3 dots si el código cabe: barras más anchas se escanean mejor.
    modulo = 3 if spec.module_width == 2 and len(spec.bits) * 3 <= TEXT_WIDTH else spec.module_width
    ancho = len(spec.bits) * modulo
    x = max(MARGIN, (LABEL_WIDTH - ancho) // 2)
    elements.append(Bars(x, 162, 90, spec.bits, modulo, spec.data, spec.kind, spec.data))
    elements.append(Text(MARGIN, 292, 20, fit_text(product.sku, 20, TEXT_WIDTH)))
    price = fit_text(product.price_display, 60, TEXT_WIDTH)
    if price:
        elements.append(Text(MARGIN, 326, 60, price, TEXT_WIDTH, "R"))
    return elements


def layout(
    product: DatosEtiqueta, spec: Optional[BarcodeSpec] = None, formato: str = FORMATO_51X25,
) -> list[Elemento]:
    """Elementos de la etiqueta con sus coordenadas en dots. Única fuente para ZPL y preview."""
    spec = spec if spec is not None else detect(product.barcode)
    if spec is None:
        raise ValueError(f"{product.sku or product.name}: sin código de barras")
    if formato == FORMATO_51X51:
        return _layout_51x51(product, spec)

    elements: list[Elemento] = [
        Text(MARGIN, 8, 22, fit_text(product.brand, 22, TEXT_WIDTH)),
        Text(MARGIN, 34, 18, fit_text(product.name, 18, TEXT_WIDTH)),
    ]
    variant = fit_text(
        " / ".join(x for x in (zpl_safe(product.size), zpl_safe(product.color), zpl_safe(product.gender)) if x),
        15,
        TEXT_WIDTH,
    )
    if variant:
        elements.append(Text(MARGIN, 56, 15, variant))
    x = max(MARGIN, (LABEL_WIDTH - spec.width_dots) // 2)
    elements.append(Bars(x, 76, BARCODE_HEIGHT, spec.bits, spec.module_width, spec.data, spec.kind, spec.data))
    elements.append(Text(MARGIN, 168, 14, fit_text(product.sku, 14, SKU_WIDTH)))
    price = fit_text(product.price_display, 22, PRICE_WIDTH)
    if price:
        elements.append(Text(LABEL_WIDTH - MARGIN - PRICE_WIDTH, 162, 22, price, PRICE_WIDTH, "R"))
    return elements


def _element_lines(el: Elemento) -> list[str]:
    if isinstance(el, Bars):
        lines = [f"^FO{el.x},{el.y}^BY{el.module_width},2,{el.height}"]
        if el.kind == "EAN13":
            lines.append(f"^BEN,{el.height},Y,N^FD{el.data}^FS")
        else:
            lines.append(f"^BCN,{el.height},Y,N,N,A^FD{el.data}^FS")
        return lines
    if el.width is not None and el.align == "R":
        return [f"^FO{el.x},{el.y}^A0N,{el.height},{el.height}^FB{el.width},1,0,R^FD{el.text}^FS"]
    return [f"^FO{el.x},{el.y}^A0N,{el.height},{el.height}^FD{el.text}^FS"]


def build_label(
    product: DatosEtiqueta, copies: int = 1, spec: Optional[BarcodeSpec] = None,
    formato: str = FORMATO_51X25,
) -> str:
    ancho, alto = FORMATOS[formato]
    lines = [
        "^XA",
        f"^PW{ancho}",
        f"^LL{alto}",
        "^LH0,0",
        "^CI28",
        f"^PQ{max(1, int(copies))}",
    ]
    for el in layout(product, spec, formato):
        lines.extend(_element_lines(el))
    lines.append("^XZ")
    return "\n".join(lines)


def build_batch(items: list[tuple[DatosEtiqueta, int]], formato: str = FORMATO_51X25) -> str:
    return "".join(build_label(product, copies, formato=formato) + "\n" for product, copies in items)


def build_test_label(formato: str = FORMATO_51X25) -> str:
    medida = formato.replace("x", " x ")
    product = DatosEtiqueta(
        sku=f"PRUEBA-{formato.upper()}", name=f"Etiqueta de prueba {medida} mm", brand="ATLAS TECH",
        barcode="2017000000013", price=Decimal("1800"), size="M", color="Negro",
    )
    return build_label(product, 1, formato=formato)
