from pydantic import BaseModel, Field
from typing import List, Optional
from enum import Enum
from decimal import Decimal
from datetime import datetime

# Replicamos el Enum de métodos de pago
class PaymentMethodSchema(str, Enum):
    CASH = "CASH"
    CARD = "CARD"
    TRANSFER = "TRANSFER"
    OTHER = "OTHER"

# --- Models for Creation ---

class SaleItemCreate(BaseModel):
    sku: str
    # Variante exacta (boutique: la talla/color elegida). Si viene, manda sobre
    # `sku`, que se conserva como respaldo y para los mensajes de error.
    variant_id: Optional[str] = None
    # `gt=0`: una cantidad negativa pasaba el chequeo de stock
    # (`current_stock < qty_dec` es falso contra un negativo) y el descuento de
    # inventario la SUMABA, con un total de linea negativo. Auditoria C-2.
    quantity: float = Field(default=1.0, gt=0.0)
    unit_price: Optional[Decimal] = None
    discount: Optional[float] = Field(default=0.0, ge=0.0, le=100.0)   # porcentaje 0-100
    notes: Optional[str] = None

class PaymentCreate(BaseModel):
    method: PaymentMethodSchema
    amount: Decimal
    reference: Optional[str] = None

class SaleCreate(BaseModel):
    id: Optional[str] = None # permite que el cliente móvil envíe su UUID (DRAFT)
    # Idempotencia del checkout: el POS lo genera una vez por intento de cobro
    # y lo reenvía igual en cada reintento. Ver app/routers/sales.py.
    client_uuid: Optional[str] = None
    doc_type: Optional[str] = "QUOTE" # QUOTE or ORDER
    customer_id: Optional[int] = None
    customer_name: Optional[str] = None # Nuevo campo libre
    requires_invoice: bool = False
    items: List[SaleItemCreate]
    payments: List[PaymentCreate]
    # H-2: descuento global aplicado por el cajero (auditoría). El frontend ya
    # multiplica el factor en cada unit_price; aquí guardamos el % para reportes.
    global_discount_pct: Optional[Decimal] = Decimal("0")
    # Gastro — propina cobrada al cliente (se suma al total; los pagos deben cubrirla).
    tip_amount: Optional[Decimal] = Decimal("0")
    # M-3: si la venta proviene de un ticket pausado, lo marcamos CONVERTED al
    # crear (o lo soft-deleteamos) para evitar doble cobro por reanudar dos veces.
    parked_ticket_id: Optional[str] = None
    # Notas libres del documento (cotizaciones: observaciones del vendedor).
    notes: Optional[str] = None

# --- Models for Reading (History) ---

class SaleLineRead(BaseModel):
    id: str # UUID
    variant_id: str # UUID
    sku: Optional[str] = None # Added SKU for POS handling
    description: Optional[str] = "Item"
    quantity: float
    unit_price: Decimal
    total_line: Decimal
    has_iva: bool = False
    tax_rate: float = 0.0
    # Fotografía fiscal del renglón al cobrar (NULL en ventas anteriores).
    sat_clave_prod_serv: Optional[str] = None
    sat_clave_unidad: Optional[str] = None
    sat_objeto_imp: Optional[str] = None
    iva_tipo_factor: Optional[str] = None
    iva_tasa: Optional[Decimal] = None
    iva_base: Optional[Decimal] = None
    iva_importe: Optional[Decimal] = None
    iva_inferido: Optional[bool] = None

    class Config:
        from_attributes = True

class EnrichedSaleLineRead(SaleLineRead):
    product_id: Optional[str] = None
    stock: float = 0.0
    packaging_units: Optional[List[dict]] = None
    
    class Config:
        from_attributes = True

class PaymentRead(BaseModel):
    id: str # UUID
    amount: Decimal
    method: PaymentMethodSchema
    created_at: datetime

    class Config:
        from_attributes = True

class SaleRead(BaseModel):
    id: str # UUID
    doc_type: str
    status: str
    branch_id: int
    branch_name: Optional[str] = None
    seller_id: int
    customer_id: Optional[int]
    customer_name: Optional[str]

    series: Optional[str]
    folio: Optional[int]

    subtotal: Optional[Decimal] = Decimal(0)
    tax_amount: Optional[Decimal] = Decimal(0)
    total_amount: Decimal
    # Comision por pago con tarjeta (2026-09-17). `total_amount` NO la incluye:
    # lo que el cliente pago es la suma de los dos. `card_surcharge_pct` es
    # NULL cuando no aplico.
    card_surcharge_pct: Optional[Decimal] = None
    card_surcharge_amount: Decimal = Decimal("0")
    requires_invoice: Optional[bool] = False
    # Desglose fiscal de toda venta (NULL = venta anterior a la función).
    # Suma de las siete == total_amount - tip_amount.
    iva_base_16: Optional[Decimal] = None
    iva_16: Optional[Decimal] = None
    iva_base_8: Optional[Decimal] = None
    iva_8: Optional[Decimal] = None
    iva_base_0: Optional[Decimal] = None
    iva_base_exenta: Optional[Decimal] = None
    iva_base_no_objeto: Optional[Decimal] = None
    lugar_expedicion: Optional[str] = None
    created_at: datetime
    
    # We can include details if needed, but for list view usually lightweight is better.
    # We will include them for now for simplicity of the "View Details" modal
    lines: List[SaleLineRead] = []
    payments: List[PaymentRead] = []
    returns: List["SaleReturn"] = []

    class Config:
        from_attributes = True

# Import at the end to avoid circularity if any
from app.schemas.returns import SaleReturn
SaleRead.model_rebuild()

class QuoteDetailRead(SaleRead):
    lines: List[EnrichedSaleLineRead] = []
    
    class Config:
        from_attributes = True


# ── Track 2 (POS bug-fix): tickets pausados ──────────────────────────────────
class ParkedTicketCreate(BaseModel):
    """Snapshot del carrito + customer para guardar como pausado."""
    cart_json: dict
    customer_id: Optional[int] = None
    notes: Optional[str] = None
    expires_in_hours: Optional[int] = 24


class ParkedTicketUpdate(BaseModel):
    """Cambia una cuenta abierta (mesa).

    - `cart_json`: shallow-merge de llaves de nivel superior (el POS).
    - `append_items`: renglones que se AGREGAN a `cart_json.items` con la fila
      bloqueada (la comanda). Dos meseros que mandan a la vez ya no se borran
      los platillos uno al otro (auditoría de frontend 2026-12-15).
    """
    cart_json: Optional[dict] = None
    append_items: Optional[list] = None
    notes: Optional[str] = None


class ParkedTicketRead(BaseModel):
    id: str
    branch_id: int
    user_id: int
    customer_id: Optional[int] = None
    cart_json: dict
    notes: Optional[str] = None
    parked_at: datetime
    expires_at: Optional[datetime] = None

    class Config:
        from_attributes = True
