"""Contrato del centro de impresión (Pydantic v2).

El papel de etiqueta se valida aquí con los mismos límites que
`app/services/labels/papel.py::EspecPapel`, que es quien lo usa.
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.services.labels.papel import (
    ALTO_MAX_MM,
    ALTO_MIN_MM,
    ANCHO_MAX_MM,
    ANCHO_MIN_MM,
    DESPLAZAMIENTO_MAX,
    TONO_MAX,
    TONO_MIN,
    VELOCIDAD_MAX,
    VELOCIDAD_MIN,
    EspecPapel,
)

ROLES = ("tickets", "etiquetas")
MAX_IMPRESORAS = 6
# Mismo criterio que `_safe_queue_name` del agente: lo que el agente rechaza no
# se deja guardar (evita configurar una cola que nunca imprimirá).
_COLA_VALIDA = re.compile(r"^[A-Za-z0-9 _\-.@()+#:]{1,128}$")
# `utils/device.ts` genera un UUID v4 (o un equivalente con el mismo formato).
# Lo demás —incluido su "no-storage" cuando no hay localStorage— no identifica
# una computadora y no se guarda.
DEVICE_ID_VALIDO = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")


class PapelEtiqueta(BaseModel):
    ancho_mm: float = Field(51.0, ge=ANCHO_MIN_MM, le=ANCHO_MAX_MM)
    alto_mm: float = Field(25.0, ge=ALTO_MIN_MM, le=ALTO_MAX_MM)
    dpi: Literal[203, 300] = 203
    medio: Literal["gap", "marca", "continuo"] = "gap"
    dx: int = Field(0, ge=-DESPLAZAMIENTO_MAX, le=DESPLAZAMIENTO_MAX)
    dy: int = Field(0, ge=-DESPLAZAMIENTO_MAX, le=DESPLAZAMIENTO_MAX)
    tono: Optional[int] = Field(None, ge=TONO_MIN, le=TONO_MAX)
    velocidad: Optional[int] = Field(None, ge=VELOCIDAD_MIN, le=VELOCIDAD_MAX)

    @field_validator("ancho_mm", "alto_mm")
    @classmethod
    def _decimo_de_mm(cls, v: float) -> float:
        return round(float(v), 1)

    def espec(self) -> EspecPapel:
        return EspecPapel(**self.model_dump())


class PapelTicket(BaseModel):
    # El motor de tickets (`app/pos_printer.py`) conoce 58 y 80 mm. Solo se
    # modela lo que de verdad se aplica.
    ancho_mm: Literal[58, 80] = 80


class ImpresoraEstacion(BaseModel):
    rol: Literal["tickets", "etiquetas"]
    cola: str
    papel_etiqueta: Optional[PapelEtiqueta] = None
    papel_ticket: Optional[PapelTicket] = None

    @field_validator("cola")
    @classmethod
    def _cola(cls, v: str) -> str:
        v = (v or "").strip()
        if not _COLA_VALIDA.match(v):
            raise ValueError("Nombre de cola inválido")
        return v

    @model_validator(mode="after")
    def _papel_del_rol(self):
        if self.rol == "etiquetas":
            self.papel_etiqueta = self.papel_etiqueta or PapelEtiqueta()
            self.papel_ticket = None
        else:
            self.papel_ticket = self.papel_ticket or PapelTicket()
            self.papel_etiqueta = None
        return self


class EstacionIn(BaseModel):
    nombre: str = Field("", max_length=80)
    impresoras: List[ImpresoraEstacion] = Field(default_factory=list, max_length=MAX_IMPRESORAS)

    @field_validator("nombre")
    @classmethod
    def _nombre(cls, v: str) -> str:
        return (v or "").strip()

    @model_validator(mode="after")
    def _un_rol_una_impresora(self):
        roles = [i.rol for i in self.impresoras]
        repetidos = {r for r in roles if roles.count(r) > 1}
        if repetidos:
            raise ValueError(f"Solo una impresora por rol; repetido: {', '.join(sorted(repetidos))}")
        return self


class EstacionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    device_id: str
    branch_id: Optional[int] = None
    branch_name: Optional[str] = None
    nombre: str = ""
    impresoras: List[ImpresoraEstacion] = Field(default_factory=list)
    es_esta_computadora: bool = False
    updated_at: Optional[datetime] = None
    updated_by: Optional[str] = None


class EstacionActual(BaseModel):
    estacion: Optional[EstacionOut] = None
