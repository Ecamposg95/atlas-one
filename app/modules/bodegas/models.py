"""Documentos de bodega: entradas, salidas y traspasos, con sus renglones.

Un documento ocurre en UNA sucursal (`branch_id`; en un traspaso es el
origen). Nada de aquí es existencia: la existencia sigue en `stock_on_hand` y
el rastro de piezas en `inventory_movements` (con `reference = folio`). El
documento dice quién pidió qué, por qué y quién lo autorizó.

Diseño: docs/superpowers/specs/2026-12-03-bodegas-design.md §3 y §4.
"""
from sqlalchemy import (
    Column, DateTime, ForeignKey, Integer, Numeric, String, UniqueConstraint,
)
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func

from app.core.database import Base
from app.models.mixins import TenantMixin

# Tipos y estados como String + constantes (CLAUDE.md §5: sin enums de Postgres).
ENTRADA_PROVEEDOR = "ENTRADA_PROVEEDOR"
MERMA = "MERMA"
DEVOLUCION_PROVEEDOR = "DEVOLUCION_PROVEEDOR"
USO_INTERNO = "USO_INTERNO"
TRASPASO = "TRASPASO"   # fase 2
INTERNO = "INTERNO"     # fase 3 (bodega <-> piso dentro de una tienda)

TIPOS_SALIDA = (MERMA, DEVOLUCION_PROVEEDOR, USO_INTERNO)
TIPOS_FASE_1 = (ENTRADA_PROVEEDOR, *TIPOS_SALIDA)
TIPOS = (*TIPOS_FASE_1, TRASPASO, INTERNO)

BORRADOR = "BORRADOR"
PENDIENTE = "PENDIENTE"        # salida esperando autorización: aparta piezas
APROBADA = "APROBADA"          # salida autorizada: ya descontó
RECHAZADA = "RECHAZADA"
APLICADA = "APLICADA"          # entrada de proveedor: ya sumó
CANCELADA = "CANCELADA"
EN_TRANSITO = "EN_TRANSITO"    # fase 2
RECIBIDO = "RECIBIDO"          # fase 2
CON_DIFERENCIA = "CON_DIFERENCIA"  # fase 2


class MovimientoBodega(Base, TenantMixin):
    __tablename__ = "movimientos_bodega"
    __table_args__ = (
        UniqueConstraint("organization_id", "folio", name="uq_movimientos_bodega_org_folio"),
    )

    id = Column(Integer, primary_key=True, index=True)
    folio = Column(String(20), nullable=False)
    tipo = Column(String(24), nullable=False, index=True)
    estado = Column(String(16), nullable=False, default=BORRADOR, index=True)

    branch_id = Column(Integer, ForeignKey("branches.id"), nullable=False, index=True)
    destino_branch_id = Column(Integer, ForeignKey("branches.id"), nullable=True)  # solo traspaso

    motivo = Column(String, nullable=True)      # obligatorio en las salidas
    proveedor = Column(String, nullable=True)   # entrada y devolución a proveedor
    notas = Column(String, nullable=True)

    creado_por_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    # Salida: cuándo se pidió autorización. Traspaso: cuándo salió del origen.
    enviado_at = Column(DateTime(timezone=True), nullable=True)
    enviado_por_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    # Aprobación / rechazo / aplicación (y recepción del traspaso).
    resuelto_at = Column(DateTime(timezone=True), nullable=True)
    resuelto_por_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    nota_resolucion = Column(String, nullable=True)

    lineas = relationship(
        "MovimientoBodegaLinea", back_populates="movimiento",
        cascade="all, delete-orphan", order_by="MovimientoBodegaLinea.id",
    )
    branch = relationship("Branch", foreign_keys=[branch_id])
    destino = relationship("Branch", foreign_keys=[destino_branch_id])
    creado_por = relationship("User", foreign_keys=[creado_por_user_id])
    enviado_por = relationship("User", foreign_keys=[enviado_por_user_id])
    resuelto_por = relationship("User", foreign_keys=[resuelto_por_user_id])


class MovimientoBodegaLinea(Base, TenantMixin):
    __tablename__ = "movimientos_bodega_lineas"

    id = Column(Integer, primary_key=True, index=True)
    movimiento_id = Column(Integer, ForeignKey("movimientos_bodega.id"), nullable=False, index=True)
    variant_id = Column(String(36), ForeignKey("product_variants.id"), nullable=False, index=True)
    cantidad = Column(Numeric(10, 2), nullable=False)
    costo_unitario = Column(Numeric(10, 2), nullable=True)   # informativo; solo entrada
    cantidad_recibida = Column(Numeric(10, 2), nullable=True)  # traspaso (fase 2)
    resolucion = Column(String(16), nullable=True)             # traspaso con diferencia (fase 2)

    movimiento = relationship("MovimientoBodega", back_populates="lineas")
    variant = relationship("ProductVariant")
