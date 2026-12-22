from typing import Optional

from pydantic import BaseModel, Field, field_validator

from app.models.organization import BranchType


class AgenteSucursal(BaseModel):
    id: Optional[int] = None          # None en una simulación: todavía no existe
    nombre: str
    tipo: BranchType
    vende: bool
    activa: bool
    es_matriz: bool


class AgenteUsuario(BaseModel):
    id: int
    usuario: str
    nombre: Optional[str] = None
    rol: Optional[str] = None
    sucursal_id: Optional[int] = None
    activo: bool


class AgenteSucursalNueva(BaseModel):
    nombre: str = Field(min_length=1, max_length=120)
    tipo: BranchType = BranchType.STORE
    # Sin valor: lo decide el tipo (una tienda vende; matriz, bodega y oficina no).
    vende: Optional[bool] = None
    heredar_catalogo: bool = False
    # Valida todo y responde qué se crearía, sin guardar nada.
    simular: bool = False

    @field_validator("nombre")
    @classmethod
    def _nombre(cls, v: str) -> str:
        v = " ".join((v or "").split())
        if not v:
            raise ValueError("nombre requerido")
        return v


class AgenteSucursalCreada(BaseModel):
    simulacion: bool
    sucursal: AgenteSucursal
    hereda_catalogo: bool
    # Variantes del catálogo que la sucursal recibe (con existencia en cero).
    variantes: int
