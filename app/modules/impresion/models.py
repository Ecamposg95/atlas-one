"""Estación de impresión: una computadora de tienda y sus impresoras."""
import uuid

from sqlalchemy import JSON, Column, DateTime, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.sql import func

from app.core.database import Base
from app.models.mixins import TenantMixin


class EstacionImpresion(Base, TenantMixin):
    __tablename__ = "estaciones_impresion"
    __table_args__ = (
        UniqueConstraint("organization_id", "device_id", name="uq_estacion_org_device"),
        {"extend_existing": True},
    )

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    # El `X-Device-ID` del navegador (UUID que genera `utils/device.ts`).
    device_id = Column(String(64), nullable=False, index=True)
    branch_id = Column(Integer, ForeignKey("branches.id"), nullable=True, index=True)
    nombre = Column(String(80), nullable=False, default="")
    # Lista de impresoras, validada SIEMPRE por `schemas.ImpresoraEstacion` al
    # escribir y al leer (lo que no valide se descarta, no tumba la pantalla).
    impresoras = Column(JSON, nullable=False, default=list)
    updated_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
