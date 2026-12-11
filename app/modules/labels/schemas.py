"""Contrato HTTP del módulo de etiquetas (Pydantic v2).

El frontend dibuja la etiqueta a partir de `elements`, que es `layout()`
serializado: misma fuente que el ZPL, así la pantalla no puede mentir sobre lo
que sale del rollo.
"""
from __future__ import annotations

from datetime import datetime
from typing import List, Literal, Optional, Union

from pydantic import BaseModel, Field

from app.modules.impresion.schemas import PapelEtiqueta

# Topes del lote. `MAX_COPIAS` es por renglón (un error de dedo no vacía el
# rollo); `MAX_ETIQUETAS` es del trabajo entero.
MAX_COPIAS = 99
MAX_ETIQUETAS = 500

# Tamaño del rollo. Lo elige cada computadora (su Zebra, su rollo); por omisión
# la de 51 x 25 que Roma ya validó. Debe coincidir con `FORMATOS` de
# `app/services/labels/zpl.py`.
Formato = Literal["51x25", "51x51"]


class LabelCandidate(BaseModel):
    """Una variante viva con todo lo que la etiqueta y la tabla necesitan."""

    variant_id: str
    product_id: str
    sku: str = ""
    barcode: str = ""
    product_name: str = ""
    sale_name: str = ""
    brand: str = ""
    department: str = ""
    gender: str = ""
    size: str = ""
    color: str = ""
    price: float = 0.0
    stock: float = 0.0
    # Copias sugeridas = existencia, topada en MAX_COPIAS.
    copies_default: int = 0
    # Con `?carga_id=`: piezas que entraron en esa carga (copias por omisión).
    piezas_carga: Optional[int] = None
    printable: bool = True
    # Por qué NO se puede imprimir. `None` cuando `printable` es True.
    reason: Optional[str] = None
    # Alta de la TALLA (UTC). La pantalla ordena por esto y muestra la hora
    # para que la tienda imprima la tanda que acaba de capturar.
    created_at: Optional[datetime] = None


class CandidatesResponse(BaseModel):
    items: List[LabelCandidate]
    total: int


class PreviewRequest(BaseModel):
    """O `variant_id`, o los datos sueltos (para probar un texto sin catálogo)."""

    variant_id: Optional[str] = None
    sku: Optional[str] = None
    name: Optional[str] = None
    brand: Optional[str] = None
    barcode: Optional[str] = None
    price: Optional[str] = None
    size: Optional[str] = None
    color: Optional[str] = None
    formato: Formato = "51x25"
    # Papel explícito (la pantalla de configuración lo manda sin guardar aún).
    # Manda sobre el de la computadora y sobre `formato`.
    papel: Optional[PapelEtiqueta] = None


class TextElement(BaseModel):
    type: Literal["text"] = "text"
    x: int
    y: int
    height: int
    text: str
    width: Optional[int] = None  # caja ^FB; solo con align="R"
    align: str = "L"


class BarcodeElement(BaseModel):
    type: Literal["barcode"] = "barcode"
    x: int
    y: int
    height: int
    bits: str  # módulos '1' (barra) / '0' (espacio)
    module_width: int  # dots por módulo
    kind: str  # "EAN13" | "CODE128"
    data: str
    interpretation: str


class PreviewResponse(BaseModel):
    # Plantilla validada que se usó ("51x25" | "51x51") o None si el diseño es
    # el flexible.
    formato: Optional[str] = None
    papel: PapelEtiqueta
    descripcion: str
    width: int
    height: int
    kind: str
    warning: str = ""
    elements: List[Union[TextElement, BarcodeElement]]
    zpl: str


class JobItem(BaseModel):
    variant_id: str
    copies: int = Field(default=1, ge=1, le=MAX_COPIAS)


class JobRequest(BaseModel):
    items: List[JobItem] = Field(min_length=1)
    formato: Formato = "51x25"
    papel: Optional[PapelEtiqueta] = None


class CalibracionRequest(BaseModel):
    """Herramientas para ajustar la Zebra desde la pantalla, sin terminal."""

    herramienta: Literal["prueba", "alineacion", "guardar_en_impresora"]
    papel: Optional[PapelEtiqueta] = None


class SkippedItem(BaseModel):
    variant_id: str
    sku: str = ""
    reason: str


class JobResponse(BaseModel):
    # ZPL del lote en base64: el navegador se lo pasa tal cual al agente
    # (`POST https://localhost:9100/print`). El backend NO imprime.
    content_base64: str
    labels: int
    skipped: List[SkippedItem]


class TestLabelResponse(BaseModel):
    content_base64: str
