"""Contratos de `/api/bodegas` (Pydantic v2)."""
from datetime import datetime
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
    motivo: Optional[str] = Field(default=None, max_length=300)
    proveedor: Optional[str] = Field(default=None, max_length=200)
    notas: Optional[str] = Field(default=None, max_length=500)
    lineas: List[LineaIn] = Field(default_factory=list)


class MovimientoPatch(BaseModel):
    """Editar un borrador. `lineas`, si viene, REEMPLAZA los renglones."""
    motivo: Optional[str] = Field(default=None, max_length=300)
    proveedor: Optional[str] = Field(default=None, max_length=200)
    notas: Optional[str] = Field(default=None, max_length=500)
    lineas: Optional[List[LineaIn]] = None


class ResolucionIn(BaseModel):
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


class MovimientoRead(BaseModel):
    id: int
    folio: str
    tipo: str
    estado: str
    branch_id: int
    ubicacion: str
    motivo: Optional[str] = None
    proveedor: Optional[str] = None
    notas: Optional[str] = None
    piezas: Cant
    renglones: int
    creado_por: Optional[str] = None
    creado_por_user_id: Optional[int] = None
    created_at: Optional[datetime] = None
    enviado_at: Optional[datetime] = None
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
