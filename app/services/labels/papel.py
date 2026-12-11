"""El papel de la etiqueta y el diseño que se acomoda a él.

Atlas se adapta al hardware de la tienda, no al revés: el rollo se describe con
sus medidas (mm), la resolución de la Zebra (dpi), el tipo de rollo y los ajustes
finos (desplazamiento, tono, velocidad), y de ahí sale el ZPL.

Reglas que este archivo garantiza (y `tests/test_labels_papel.py` vigila):

* **Lo validado en papel no se mueve.** 51 x 25 y 51 x 51 a 203 dpi usan sus
  diseños escritos a mano (`zpl.layout`), y con los ajustes en su valor por
  omisión el ZPL sale byte por byte igual que antes.
* **Cualquier otro tamaño** usa `_layout_flexible`: un diseño por renglones que
  escala letras y barras al lienzo y, si no cabe todo, suelta primero lo menos
  importante (segundo renglón del nombre, SKU, marca). Nunca dibuja fuera del
  papel: si ni lo esencial cabe, levanta `EtiquetaNoCabe` con un motivo legible.
* Los comandos extra (`^MN`, `^MD`, `^PR`) solo se emiten cuando el ajuste no es
  el de omisión, así una Zebra ya calibrada no recibe cambios que nadie pidió.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from .barcode import BarcodeSpec, detect
from .zpl import (
    FORMATO_51X25,
    FORMATO_51X51,
    FORMATOS,
    Bars,
    DatosEtiqueta,
    Elemento,
    Text,
    _element_lines,
    dos_renglones,
    fit_text,
    layout,
    text_width,
    zpl_safe,
)

MM_POR_PULGADA = 25.4
DPI_VALIDOS = (203, 300)
MEDIOS = {"gap": "Y", "marca": "M", "continuo": "N"}

# Límites de lo que se acepta (los mismos que valida el esquema de la API).
ANCHO_MIN_MM, ANCHO_MAX_MM = 20.0, 120.0
ALTO_MIN_MM, ALTO_MAX_MM = 10.0, 300.0
DESPLAZAMIENTO_MAX = 200  # dots
TONO_MIN, TONO_MAX = -30, 30
VELOCIDAD_MIN, VELOCIDAD_MAX = 1, 14


class EtiquetaNoCabe(ValueError):
    """El contenido mínimo de la etiqueta no cabe en el papel configurado."""


@dataclass(frozen=True)
class EspecPapel:
    ancho_mm: float = 51.0
    alto_mm: float = 25.0
    dpi: int = 203
    medio: str = "gap"  # gap | marca | continuo
    dx: int = 0  # desplazamiento horizontal en dots (^LH)
    dy: int = 0  # desplazamiento vertical en dots (^LH)
    tono: Optional[int] = None  # ^MD, relativo a lo que trae la Zebra
    velocidad: Optional[int] = None  # ^PR, pulgadas por segundo

    def __post_init__(self):
        if self.dpi not in DPI_VALIDOS:
            raise ValueError(f"Resolución no soportada: {self.dpi} dpi")
        if not (ANCHO_MIN_MM <= self.ancho_mm <= ANCHO_MAX_MM):
            raise ValueError(f"Ancho fuera de rango: {self.ancho_mm} mm")
        if not (ALTO_MIN_MM <= self.alto_mm <= ALTO_MAX_MM):
            raise ValueError(f"Alto fuera de rango: {self.alto_mm} mm")
        if self.medio not in MEDIOS:
            raise ValueError(f"Tipo de rollo desconocido: {self.medio}")
        if abs(self.dx) > DESPLAZAMIENTO_MAX or abs(self.dy) > DESPLAZAMIENTO_MAX:
            raise ValueError("Desplazamiento fuera de rango")
        if self.tono is not None and not (TONO_MIN <= self.tono <= TONO_MAX):
            raise ValueError("Tono fuera de rango")
        if self.velocidad is not None and not (VELOCIDAD_MIN <= self.velocidad <= VELOCIDAD_MAX):
            raise ValueError("Velocidad fuera de rango")

    @property
    def plantilla(self) -> Optional[str]:
        """El diseño escrito a mano que corresponde a este papel, si hay uno."""
        if self.dpi != 203:
            return None
        if (self.ancho_mm, self.alto_mm) == (51.0, 25.0):
            return FORMATO_51X25
        if (self.ancho_mm, self.alto_mm) == (51.0, 51.0):
            return FORMATO_51X51
        return None

    @property
    def lienzo(self) -> tuple[int, int]:
        """(ancho, alto) en dots. Las plantillas conservan sus dots validados."""
        if self.plantilla:
            return FORMATOS[self.plantilla]
        return (round(self.ancho_mm * self.dpi / MM_POR_PULGADA),
                round(self.alto_mm * self.dpi / MM_POR_PULGADA))

    @property
    def descripcion(self) -> str:
        def n(v: float) -> str:
            return f"{v:g}"
        return f"{n(self.ancho_mm)} × {n(self.alto_mm)} mm · {self.dpi} dpi"


PAPEL_51X25 = EspecPapel()
PAPEL_51X51 = EspecPapel(ancho_mm=51.0, alto_mm=51.0)


def papel_de_formato(formato: str) -> EspecPapel:
    return PAPEL_51X51 if formato == FORMATO_51X51 else PAPEL_51X25


# ── Diseño flexible ──────────────────────────────────────────────────────────
@dataclass
class _Renglon:
    clave: str
    alto: int  # dots que ocupa, contando el hueco de abajo
    elementos: list = field(default_factory=list)


def _modulo_barras(spec: BarcodeSpec, preferido: int, ancho_util: int) -> int:
    """El módulo más ancho (≤ preferido) con el que el código cabe a lo ancho."""
    largo = len(spec.bits)
    for m in range(max(1, preferido), 0, -1):
        if largo * m <= ancho_util:
            return m
    raise EtiquetaNoCabe(
        f"El código de barras ({spec.data}) no cabe a lo ancho de la etiqueta: "
        "usa un rollo más ancho o un código más corto."
    )


def _layout_flexible(product: DatosEtiqueta, spec: BarcodeSpec, papel: EspecPapel) -> list[Elemento]:
    W, H = papel.lienzo
    escala_dpi = papel.dpi / 203
    margen = max(8, round(12 * escala_dpi))
    util = W - 2 * margen
    # La A0 de la Zebra no es monoespaciada: el ancho estimado de un texto es
    # aproximado. Se deja 8 % de holgura para que nada toque la orilla.
    util_texto = int(util * 0.92)
    amplio = papel.alto_mm / papel.ancho_mm >= 0.75

    # Medidas de referencia: las de 51x51 (amplio) o 51x25 (compacto), en dots
    # de 203 dpi, escaladas al lienzo por el lado que más aprieta.
    ref_alto = 406 if amplio else 200
    f = min(W / 408, H / ref_alto)
    minimo = max(12, round(12 * escala_dpi))

    def letra(ref: int) -> int:
        return max(minimo, round(ref * f))

    hueco = max(2, round((4 if amplio else 3) * f))
    alto_marca = letra(34 if amplio else 22)
    alto_nombre = letra(26 if amplio else 18)
    alto_var = letra(28 if amplio else 15)
    alto_sku = letra(20 if amplio else 14)
    alto_precio = letra(60 if amplio else 22)

    # `f` ya trae la resolución (a 300 dpi el lienzo tiene más dots), así que
    # el módulo preferido crece con ella; `_modulo_barras` lo baja si no cabe.
    modulo = _modulo_barras(spec, max(1, round((3 if amplio else 2) * f)), util)
    ancho_barras = len(spec.bits) * modulo
    # Renglón legible bajo las barras: crece con el módulo.
    legible = 10 * modulo + 8
    barras_ideal = max(round((90 if amplio else 48) * f), 30)
    barras_min = max(24, round(24 * escala_dpi))

    nombre = dos_renglones(product.name, alto_nombre, util_texto)
    variante = fit_text(
        " / ".join(x for x in (zpl_safe(product.size), zpl_safe(product.color), zpl_safe(product.gender)) if x),
        alto_var, util_texto,
    )
    precio = fit_text(product.price_display, alto_precio, util_texto)

    # Renglones opcionales en orden de qué se suelta primero si no cabe.
    opcionales = ["nombre2", "sku", "marca", "nombre1", "variante"]
    activos = {
        "marca": bool(zpl_safe(product.brand)),
        "nombre1": len(nombre) >= 1,
        "nombre2": len(nombre) >= 2,
        "variante": bool(variante),
        "sku": bool(zpl_safe(product.sku)),
        "precio": bool(precio),
    }

    def alto_total(barras: int) -> int:
        total = hueco
        if activos["marca"]:
            total += alto_marca + hueco
        if activos["nombre1"]:
            total += alto_nombre + hueco
        if activos["nombre2"]:
            total += alto_nombre + hueco
        if activos["variante"]:
            total += alto_var + hueco
        total += barras + legible + hueco
        # Abajo: en el compacto SKU y precio comparten renglón.
        if amplio:
            if activos["sku"]:
                total += alto_sku + hueco
            if activos["precio"]:
                total += alto_precio + hueco
        else:
            fila = max(alto_sku if activos["sku"] else 0, alto_precio if activos["precio"] else 0)
            if fila:
                total += fila + hueco
        return total

    barras = barras_ideal
    for clave in [None] + opcionales:
        if clave is not None:
            activos[clave] = False
        # Primero se encogen las barras hasta su mínimo, luego se suelta un renglón.
        sobra = H - alto_total(barras_min)
        if sobra >= 0:
            barras = min(barras_ideal, barras_min + sobra)
            break
    else:
        raise EtiquetaNoCabe(
            f"La etiqueta de {papel.descripcion} es demasiado chica para el código de barras y el precio."
        )
    # Si sobra alto (rollos grandes), las barras crecen hasta 35 % de la
    # etiqueta —se escanean mejor— y lo que quede se reparte arriba y abajo.
    sobra = H - alto_total(barras)
    if sobra > 0:
        crecer = max(0, min(sobra, int(H * 0.35) - barras))
        barras += crecer
        sobra -= crecer
    arriba = max(0, sobra // 2)

    # En el compacto, si el SKU no cabe junto al precio, se queda solo el precio.
    ancho_precio = text_width(precio, alto_precio) if activos["precio"] else 0
    separacion = max(2 * margen, alto_precio)
    ancho_sku = int((util - ancho_precio - separacion) * 0.92) if not amplio else util_texto
    # El SKU va en mayúsculas, más anchas que el promedio de `text_width`:
    # se mide como si la letra fuera 20 % más alta para no invadir el precio.
    sku = fit_text(product.sku, int(alto_sku * 1.2), max(0, ancho_sku)) if activos["sku"] else ""
    if not amplio and activos["sku"] and (ancho_sku < text_width("XXXX", alto_sku)):
        activos["sku"] = False

    elementos: list[Elemento] = []
    y = hueco + arriba
    if activos["marca"]:
        elementos.append(Text(margen, y, alto_marca, fit_text(product.brand, alto_marca, util_texto)))
        y += alto_marca + hueco
    if activos["nombre1"]:
        elementos.append(Text(margen, y, alto_nombre, nombre[0]))
        y += alto_nombre + hueco
    if activos["nombre2"]:
        elementos.append(Text(margen, y, alto_nombre, nombre[1]))
        y += alto_nombre + hueco
    if activos["variante"]:
        elementos.append(Text(margen, y, alto_var, variante))
        y += alto_var + hueco
    x = max(margen, (W - ancho_barras) // 2)
    elementos.append(Bars(x, y, barras, spec.bits, modulo, spec.data, spec.kind, spec.data))
    y += barras + legible + hueco
    if amplio:
        if activos["sku"]:
            elementos.append(Text(margen, y, alto_sku, sku))
            y += alto_sku + hueco
        if activos["precio"]:
            elementos.append(Text(margen, y, alto_precio, precio, util, "R"))
    else:
        fila = max(alto_sku if activos["sku"] else 0, alto_precio if activos["precio"] else 0)
        if activos["sku"]:
            elementos.append(Text(margen, y + fila - alto_sku, alto_sku, sku))
        if activos["precio"]:
            caja = min(util, ancho_precio + 4)
            elementos.append(Text(margen + util - caja, y + fila - alto_precio, alto_precio, precio, caja, "R"))
    return elementos


def layout_papel(product: DatosEtiqueta, papel: EspecPapel, spec: Optional[BarcodeSpec] = None) -> list[Elemento]:
    """Elementos de la etiqueta para este papel. Única fuente de ZPL y vista previa."""
    spec = spec if spec is not None else detect(product.barcode)
    if spec is None:
        raise ValueError(f"{product.sku or product.name}: sin código de barras")
    if papel.plantilla:
        return layout(product, spec, papel.plantilla)
    return _layout_flexible(product, spec, papel)


def _encabezado(papel: EspecPapel, copias: Optional[int]) -> list[str]:
    W, H = papel.lienzo
    lineas = ["^XA", f"^PW{W}", f"^LL{H}", f"^LH{papel.dx},{papel.dy}"]
    if papel.medio != "gap":
        lineas.append(f"^MN{MEDIOS[papel.medio]}")
    if papel.tono is not None:
        lineas.append(f"^MD{papel.tono}")
    if papel.velocidad is not None:
        lineas.append(f"^PR{papel.velocidad}")
    lineas.append("^CI28")
    if copias is not None:
        lineas.append(f"^PQ{max(1, int(copias))}")
    return lineas


def zpl_papel(product: DatosEtiqueta, papel: EspecPapel, copies: int = 1,
              spec: Optional[BarcodeSpec] = None) -> str:
    lineas = _encabezado(papel, copies)
    for el in layout_papel(product, papel, spec):
        lineas.extend(_element_lines(el))
    lineas.append("^XZ")
    return "\n".join(lineas)


def lote_papel(items: list[tuple[DatosEtiqueta, int]], papel: EspecPapel) -> str:
    return "".join(zpl_papel(product, papel, copies) + "\n" for product, copies in items)


def prueba_papel(papel: EspecPapel) -> str:
    """Etiqueta de prueba con datos de ejemplo en el papel configurado."""
    from decimal import Decimal

    if papel.plantilla:
        # La de siempre (`build_test_label`), con los ajustes de este papel.
        medida = papel.plantilla.replace("x", " x ")
        sku, nombre = f"PRUEBA-{papel.plantilla.upper()}", f"Etiqueta de prueba {medida} mm"
    else:
        sku, nombre = "PRUEBA", f"Etiqueta de prueba {papel.descripcion}"
    product = DatosEtiqueta(
        sku=sku, name=nombre, brand="ATLAS TECH",
        barcode="2017000000013", price=Decimal("1800"), size="M", color="Negro",
    )
    return zpl_papel(product, papel)


def alineacion_papel(papel: EspecPapel) -> str:
    """Marco al borde del lienzo, cruz al centro y las medidas escritas.

    Si el marco sale cortado o corrido, el desplazamiento (dx, dy) o el tamaño
    no coinciden con el rollo: se corrige en pantalla y se vuelve a imprimir.
    """
    W, H = papel.lienzo
    grueso = max(2, round(3 * papel.dpi / 203))
    letra = max(14, min(28, H // 8))
    cx, cy = W // 2, H // 2
    brazo = min(W, H) // 6
    lineas = _encabezado(papel, 1)
    lineas += [
        f"^FO0,0^GB{W},{H},{grueso}^FS",
        f"^FO{cx - brazo},{cy}^GB{2 * brazo},{grueso},{grueso}^FS",
        f"^FO{cx},{cy - brazo}^GB{grueso},{2 * brazo},{grueso}^FS",
        f"^FO{grueso + 6},{grueso + 6}^A0N,{letra},{letra}^FD{zpl_safe(papel.descripcion)}^FS",
        f"^FO{grueso + 6},{H - grueso - 6 - letra}^A0N,{letra},{letra}^FDdx {papel.dx} dy {papel.dy}^FS",
        "^XZ",
    ]
    return "\n".join(lineas)


def guardar_en_impresora(papel: EspecPapel) -> str:
    """Deja el tamaño, el tipo de rollo y el desplazamiento guardados en la Zebra
    (`^JUS`). Es lo que resolvió la Zebra de Chetumal: sin ancho guardado, la
    impresora dibujaba fuera del rollo y las etiquetas salían en blanco."""
    lineas = _encabezado(papel, None)
    if papel.medio == "gap":
        lineas.insert(4, "^MNY")
    lineas.append("^JUS")
    lineas.append("^XZ")
    return "\n".join(lineas)
