# app/schemas/presets.py
from pydantic import BaseModel
from typing import List, Optional

class IndustryPresetBase(BaseModel):
    industry_type: str
    display_name: str
    description: Optional[str] = None
    modules: List[str]
    is_system: bool = False
    is_deprecated: bool = False

class IndustryPresetCreate(IndustryPresetBase):
    pass

class IndustryPresetUpdate(BaseModel):
    display_name: Optional[str] = None
    description: Optional[str] = None
    modules: Optional[List[str]] = None
    is_deprecated: Optional[bool] = None

class IndustryPresetRead(IndustryPresetBase):
    id: int
    # True = lo editó la plataforma y el seed del deploy ya no lo toca.
    editado_en_plataforma: bool = False

    class Config:
        from_attributes = True
