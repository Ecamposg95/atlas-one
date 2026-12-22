# app/schemas/organization.py
from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, Field, field_validator
from typing import Optional
from app.models.organization import IndustryType
from app.services.perfil_ui import normalizar_perfil_ui
from app.modules.cargas.reglas import ReglasCarga
from app.services.desglose_fiscal import normalizar_codigo_postal

# Tope de los terminos de compra. El mismo numero vive en el `maxLength` del
# panel de Empresa: API y pantalla tienen que coincidir o el dueño escribe un
# texto que el PUT rechaza.
TERMS_MAX_LEN = 2000

# Tope de las instrucciones del asistente IA. El textarea de Empresa usa el
# mismo `maxLength`.
AI_INSTRUCCIONES_MAX = 4000

# Estilo del renglon de producto del ticket. 'compact' es el de siempre (una
# linea); 'detailed' imprime marca / nombre completo / talla (boutique).
TICKET_LINE_STYLES = ("compact", "detailed")


def _valida_estilo_de_linea(v):
    """None pasa (el PUT no lo manda); cualquier otro valor tiene que ser uno
    de los dos estilos, o el ticket quedaria con una configuracion muerta."""
    if v is None:
        return v
    limpio = str(v).strip().lower()
    if limpio not in TICKET_LINE_STYLES:
        raise ValueError(f"debe ser uno de: {', '.join(TICKET_LINE_STYLES)}")
    return limpio


def _valida_codigo_postal(v):
    return normalizar_codigo_postal(v)


class OrganizationBase(BaseModel):
    name: str = "Mi Empresa"
    legal_name: Optional[str] = None
    tax_id: Optional[str] = None
    tax_regime: Optional[str] = None
    # Codigo postal del domicilio fiscal (5 digitos); respaldo del lugar de
    # expedicion cuando la sucursal no tiene CP.
    codigo_postal_fiscal: Optional[str] = None

    address: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[str] = None
    website: Optional[str] = None

    logo_url: Optional[str] = None
    ticket_header: Optional[str] = "ATLAS POS - Nota de Venta"
    ticket_footer: Optional[str] = "Gracias por su compra!"
    printer_name: Optional[str] = None

    # Secciones boutique del ticket (2026-09-19). None = la seccion no se
    # imprime; la linea del proveedor viene apagada, como en la base.
    ticket_terms: Optional[str] = Field(default=None, max_length=TERMS_MAX_LEN)
    ticket_terms_url: Optional[str] = Field(default=None, max_length=255)
    ticket_instagram: Optional[str] = None
    ticket_facebook: Optional[str] = None
    ticket_tiktok: Optional[str] = None
    ticket_whatsapp: Optional[str] = None
    ticket_show_vendor: bool = False
    # Renglon del producto: 'compact' (el de siempre) o 'detailed'.
    ticket_line_style: str = "compact"

    latitude: Optional[float] = None
    longitude: Optional[float] = None
    maps_url: Optional[str] = None
    timezone: Optional[str] = "America/Mexico_City"

    # SaaS Fields
    status: Optional[str] = "ACTIVE"
    plan: Optional[str] = "FREE"
    branding_config: Optional[str] = None


    _estilo_valido = field_validator("ticket_line_style")(_valida_estilo_de_linea)
    _cp_valido = field_validator("codigo_postal_fiscal")(_valida_codigo_postal)


class OrganizationCreate(OrganizationBase):
    # Default ATLAS_POS — preset se aplica automáticamente al crear (ver router).
    industry_type: Optional[IndustryType] = IndustryType.ATLAS_POS

    model_config = {"extra": "ignore"}


class OrganizationUpdate(BaseModel):
    name: Optional[str] = None
    legal_name: Optional[str] = None
    tax_id: Optional[str] = None
    tax_regime: Optional[str] = None
    # Codigo postal del domicilio fiscal (5 digitos); respaldo del lugar de
    # expedicion cuando la sucursal no tiene CP.
    codigo_postal_fiscal: Optional[str] = None

    address: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[str] = None
    website: Optional[str] = None

    logo_url: Optional[str] = None
    ticket_header: Optional[str] = None
    ticket_footer: Optional[str] = None
    printer_name: Optional[str] = None

    # Secciones boutique del ticket (2026-09-19). Caen FUERA de la whitelist de
    # no-admins del router, asi que solo ADMINISTRADOR/DUEÑO las cambia.
    ticket_terms: Optional[str] = Field(default=None, max_length=TERMS_MAX_LEN)
    ticket_terms_url: Optional[str] = Field(default=None, max_length=255)
    ticket_instagram: Optional[str] = None
    ticket_facebook: Optional[str] = None
    ticket_tiktok: Optional[str] = None
    ticket_whatsapp: Optional[str] = None
    ticket_show_vendor: Optional[bool] = None
    # Conteo ciego del corte: fuera de la whitelist de no-admins del router.
    conteo_ciego: Optional[bool] = None
    # Plazo de ventas/devoluciones de la caja y monto que devuelve sin
    # autorizacion: fuera de la whitelist de no-admins.
    dias_ventas_caja: Optional[int] = Field(default=None, ge=0, le=3650)
    devolucion_libre_hasta: Optional[Decimal] = Field(default=None, ge=0, le=Decimal("99999999.99"))
    # Precio por sucursal: tambien fuera de la whitelist de no-admins.
    precio_por_sucursal: Optional[bool] = None
    # La cajera cambia el precio de lista: fuera de la whitelist de no-admins.
    cajera_cambia_precio_lista: Optional[bool] = None
    # Cae FUERA de la whitelist de no-admins del router: solo
    # ADMINISTRADOR/DUEÑO cambia el estilo del ticket.
    ticket_line_style: Optional[str] = None

    latitude: Optional[float] = None
    longitude: Optional[float] = None
    maps_url: Optional[str] = None
    timezone: Optional[str] = None

    # SaaS Fields
    status: Optional[str] = None
    plan: Optional[str] = None
    branding_config: Optional[str] = None
    industry_type: Optional[IndustryType] = None
    is_active: Optional[bool] = None

    # Equivalente en dolares (2026-09-17). Los tres caen FUERA de la whitelist
    # de no-admins del router (linea 67 de router.py), asi que solo
    # ADMINISTRADOR/DUEÑO pueden cambiarlos: no hace falta guardia nueva.
    usd_rate_mode: Optional[str] = None
    usd_rate_manual: Optional[Decimal] = None
    usd_rate_margin: Optional[Decimal] = None

    # Comision por pago con tarjeta (2026-09-17). Cae FUERA de la whitelist de
    # no-admins del router (linea 76 de router.py), asi que solo
    # ADMINISTRADOR/DUEÑO puede cambiarla: no hace falta guardia nueva.
    card_surcharge_pct: Optional[Decimal] = None

    # Modo básico (2026-10). `perfil_ui` es de PLATAFORMA: el PUT de tenant lo
    # descarta como a `plan`; solo `/api/platform/organizations/{id}` lo guarda.
    perfil_ui: Optional[str] = None
    # Tope de "se está acabando" del Inicio básico. Cae FUERA de la whitelist
    # de no-admins del router: solo ADMINISTRADOR/DUEÑO lo cambia.
    umbral_poca_existencia: Optional[int] = Field(default=None, ge=0, le=1000)
    # Instrucciones para el asistente IA (SP4). Caen FUERA de la whitelist de
    # no-admins del router: solo ADMINISTRADOR/DUEÑO las cambia.
    ai_instrucciones: Optional[str] = Field(default=None, max_length=AI_INSTRUCCIONES_MAX)
    # Reglas de Cargar mercancía con IA; solo admin (fuera de la whitelist del router).
    reglas_carga: Optional[ReglasCarga] = None
    # IA, fase A0. Las dos son de PLATAFORMA (el PUT de tenant las descarta como
    # a `plan`): lista de modelos por tarea y cupo diario propio de la organización.
    ai_modelos: Optional[dict] = None
    ai_tokens_dia: Optional[int] = Field(default=None, ge=1)

    @field_validator("ai_modelos")
    @classmethod
    def _ai_modelos_validos(cls, v):
        from app.modules.ai.tareas import validar_ai_modelos
        return validar_ai_modelos(v)

    _estilo_valido = field_validator("ticket_line_style")(_valida_estilo_de_linea)
    _cp_valido = field_validator("codigo_postal_fiscal")(_valida_codigo_postal)
    _perfil_valido = field_validator("perfil_ui")(normalizar_perfil_ui)

    model_config = {"extra": "ignore"}


class OrganizationRead(OrganizationBase):
    id: int
    is_active: Optional[bool] = True
    industry_type: Optional[str] = None
    # Suspensión: la plataforma pinta el motivo y la fecha en la ficha.
    suspension_motivo: Optional[str] = None
    suspendida_en: Optional[datetime] = None
    suspension_origen: Optional[str] = None

    # Equivalente en dolares. Se exponen en la lectura para que el panel de
    # Empresa arme el formulario sin un GET extra.
    usd_rate_mode: str = "off"
    usd_rate_manual: Optional[Decimal] = None
    usd_rate_margin: Decimal = Decimal("0")

    # Comision por pago con tarjeta. Se expone en la lectura para que el panel
    # de Empresa arme el formulario sin un GET extra.
    card_surcharge_pct: Decimal = Decimal("0")

    # Conteo ciego del corte de caja; el panel de Empresa pinta el interruptor.
    conteo_ciego: bool = True
    # Caja: plazo de ventas pasadas y monto de devolucion sin autorizacion.
    dias_ventas_caja: int = 30
    devolucion_libre_hasta: Decimal = Decimal("0")
    # Precio por sucursal; el panel de Empresa pinta el interruptor.
    precio_por_sucursal: bool = False
    # La cajera cambia el precio de lista; el panel de Empresa pinta el interruptor.
    cajera_cambia_precio_lista: bool = False

    # Modo básico: la plataforma lee el perfil forzado; Empresa, el tope.
    perfil_ui: Optional[str] = None
    umbral_poca_existencia: Optional[int] = None
    # Instrucciones para el asistente IA; el panel de Empresa las edita.
    ai_instrucciones: Optional[str] = None
    reglas_carga: Optional[ReglasCarga] = None
    # IA: la plataforma lee la excepción de modelos y el cupo propio.
    ai_modelos: Optional[dict] = None
    ai_tokens_dia: Optional[int] = None

    class Config:
        from_attributes = True


class ExchangeRateRead(BaseModel):
    """Lo que el POS necesita para pintar el equivalente en dolares.

    `rate is None` significa "no mostrar nada": pasa en modo 'off' y tambien en
    modo 'auto' cuando todavia no hay FIX descargado. El POS NO debe distinguir
    esos dos casos.
    """
    mode: str
    rate: Optional[Decimal] = None        # tipo efectivo, ya con el margen
    source: Optional[str] = None          # 'banxico' | 'manual'
    fix_rate: Optional[Decimal] = None    # FIX crudo del dia (informativo)
    fix_date: Optional[date] = None
    margin: Decimal = Decimal("0")
    manual_rate: Optional[Decimal] = None


class CardSurchargeRead(BaseModel):
    """Lo unico que el POS necesita para cobrar la comision de tarjeta.

    `pct = 0` significa "no mostrar ni cobrar nada", que es el estado de toda
    organizacion que no la configuro.
    """
    pct: Decimal = Decimal("0")
