"""Contratos de `/api/bodegas` (Pydantic v2)."""
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, List, Optional

from pydantic import BaseModel, Field, PlainSerializer

# Cantidades en JSON sin ceros de relleno (Numeric(.,2) devuelve '3.00'): '3', '2.5'.
Cant = Annotated[Decimal, PlainSerializer(lambda d: format(d.normalize(), 'f'), return_type=str, when_used='json')]


class UbicacionRead(BaseModel):
    id: int
    nombre: str
    tipo: str          # HQ | STORE | WAREHOUSE | OFFICE
    vende: bool


class ExistenciaRead(BaseModel):
    """Sin costos ni precios: es lo que ve el bodeguero."""
    variant_id: str
    nombre: str
    sku: Optional[str] = None
    barcode: Optional[str] = None
    talla: Optional[str] = None
    color: Optional[str] = None
    existencia: Cant
    apartado: Cant
    disponible: Cant


class ExistenciasPagina(BaseModel):
    total: int
    items: List[ExistenciaRead]


class LineaIn(BaseModel):
    variant_id: str
    cantidad: Decimal = Field(gt=0, max_digits=10, decimal_places=2)
    costo_unitario: Optional[Decimal] = Field(default=None, ge=0, max_digits=10, decimal_places=2)


class MovimientoIn(BaseModel):
    tipo: str
    branch_id: Optional[int] = None   # oficina elige; bodeguero y gerente usan la suya
    destino_branch_id: Optional[int] = None   # solo traspaso
    motivo: Optional[str] = Field(default=None, max_length=300)
    proveedor: Optional[str] = Field(default=None, max_length=200)
    notas: Optional[str] = Field(default=None, max_length=500)
    lineas: List[LineaIn] = Field(default_factory=list)


class MovimientoPatch(BaseModel):
    """Editar un borrador. `lineas`, si viene, REEMPLAZA los renglones."""
    destino_branch_id: Optional[int] = None
    motivo: Optional[str] = Field(default=None, max_length=300)
    proveedor: Optional[str] = Field(default=None, max_length=200)
    notas: Optional[str] = Field(default=None, max_length=500)
    lineas: Optional[List[LineaIn]] = None


class ResolucionIn(BaseModel):
    nota: Optional[str] = Field(default=None, max_length=300)


class RecepcionLinea(BaseModel):
    linea_id: int
    cantidad_recibida: Decimal = Field(ge=0, max_digits=10, decimal_places=2)


class RecepcionIn(BaseModel):
    """Lo que contó el destino. Un renglón que no viene se da por completo."""
    lineas: List[RecepcionLinea] = Field(default_factory=list)


class ResolucionLinea(BaseModel):
    linea_id: int
    resolucion: str   # MERMA | REGRESO | ERROR_CONTEO | RECHAZO


class ResolverIn(BaseModel):
    lineas: List[ResolucionLinea]
    nota: Optional[str] = Field(default=None, max_length=300)


class LineaRead(BaseModel):
    id: int
    variant_id: str
    nombre: str
    sku: Optional[str] = None
    barcode: Optional[str] = None
    cantidad: Cant
    costo_unitario: Optional[Cant] = None
    # Solo mientras el documento sigue vivo (borrador o pendiente): lo que hay hoy.
    existencia: Optional[Cant] = None
    # Traspaso: lo que contó el destino y cómo se aclaró si no cuadró.
    cantidad_recibida: Optional[Cant] = None
    resolucion: Optional[str] = None


class MovimientoRead(BaseModel):
    id: int
    folio: str
    tipo: str
    estado: str
    branch_id: int
    ubicacion: str
    destino_branch_id: Optional[int] = None
    destino: Optional[str] = None
    motivo: Optional[str] = None
    proveedor: Optional[str] = None
    notas: Optional[str] = None
    piezas: Cant
    renglones: int
    creado_por: Optional[str] = None
    creado_por_user_id: Optional[int] = None
    created_at: Optional[datetime] = None
    enviado_at: Optional[datetime] = None
    recibido_por: Optional[str] = None
    recibido_at: Optional[datetime] = None
    resuelto_por: Optional[str] = None
    resuelto_at: Optional[datetime] = None
    nota_resolucion: Optional[str] = None


class MovimientoDetalle(MovimientoRead):
    lineas: List[LineaRead]


class MovimientosPagina(BaseModel):
    total: int
    items: List[MovimientoRead]


class Pendientes(BaseModel):
    salidas_por_aprobar: int
    diferencias_por_resolver: int = 0
    por_recibir: int = 0


class RenglonBitacora(BaseModel):
    movimiento_id: int
    folio: str
    concepto: str            # «Traspaso», «Entrada de proveedor · Calzado MX», «Merma · rota»…
    nombre: str
    sku: Optional[str] = None
    cantidad: Cant


class TarjetaBitacora(BaseModel):
    """La tarjeta de papel: una por contraparte y por día. La contraparte es la
    tienda (en un traspaso) o la persona de bodega que hizo el movimiento."""
    clave: str               # «sucursal:12» | «persona:5»
    titulo: str
    subtitulo: str
    entradas: List[RenglonBitacora]
    salidas: List[RenglonBitacora]
    total_entradas: Cant
    total_salidas: Cant


class Bitacora(BaseModel):
    fecha: date
    branch_id: int
    ubicacion: str
    tarjetas: List[TarjetaBitacora]
    total_entradas: Cant
    total_salidas: Cant
