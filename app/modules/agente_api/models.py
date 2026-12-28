"""Tablas de la API del agente."""
from sqlalchemy import Column, DateTime, Integer, String, Text, UniqueConstraint
from sqlalchemy.sql import func

from app.core.database import Base


class AgenteIdempotencia(Base):
    """Resultado de una escritura hecha con llave, por `Idempotency-Key`.

    Repetir la misma clave devuelve lo guardado en vez de escribir otra vez.
    Sin llaves foráneas a propósito, como el resto de tablas derivadas: el
    borrado de una llave o de una org no debe tropezar aquí. Las filas viejas
    se pueden borrar sin consecuencias.
    """
    __tablename__ = "agente_idempotencia"
    __table_args__ = (
        UniqueConstraint("api_key_id", "clave", name="uq_agente_idempotencia_llave_clave"),
        {"extend_existing": True},
    )

    id = Column(Integer, primary_key=True)
    api_key_id = Column(Integer, nullable=False, index=True)
    organization_id = Column(Integer, nullable=False, index=True)
    clave = Column(String(200), nullable=False)
    huella = Column(String(64), nullable=False)      # sha256 del cuerpo de la petición
    respuesta = Column(Text, nullable=False)         # JSON de lo que se respondió
    created_at = Column(DateTime(timezone=True), server_default=func.now())
