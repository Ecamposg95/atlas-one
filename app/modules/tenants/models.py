"""Atlas BOS modules/tenants/models — Organizational / Tenancy.

MOONSHOT_ENGINE: Nucleus
DOMAIN: Organizational / Tenancy
STATUS: Stable

Phase 2 / S1 Phase B: this module owns the Organization, Branch, BranchType,
and IndustryType classes (the tenant root + its operational units). The
legacy `app/models/organization.py` is now a reverse-shim re-exporting
from here.
"""
import enum

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    JSON,
    Numeric,
    String,
    Text,
    Time,
)
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func

from app.core.database import Base
from app.models.mixins import TenantMixin


class BranchType(str, enum.Enum):
    HQ = "HQ"
    STORE = "STORE"
    WAREHOUSE = "WAREHOUSE"
    OFFICE = "OFFICE"


class IndustryType(str, enum.Enum):
    # Retail / Comercio
    ATLAS_POS = "ATLAS_POS"
    # Boutique de ropa/moda: ATLAS_POS + modulo `scanner` (camara para cajeros).
    ATLAS_POS_BOUTIQUE = "ATLAS_POS_BOUTIQUE"
    DISTRIBUTOR_POS = "DISTRIBUTOR_POS"
    RETAIL_CHAIN = "RETAIL_CHAIN"
    ECOMMERCE = "ECOMMERCE"
    WHOLESALE_B2B = "WHOLESALE_B2B"

    # Servicios
    SALON = "SALON"
    CLINIC = "CLINIC"
    DENTAL = "DENTAL"
    PROFESSIONAL_SERVICES = "PROFESSIONAL_SERVICES"

    # Hospitality
    RESTAURANT_QSR = "RESTAURANT_QSR"
    RESTAURANT_FULL = "RESTAURANT_FULL"
    CAFE_BAKERY = "CAFE_BAKERY"

    # Automotriz / Taller
    AUTO_REPAIR_SHOP = "AUTO_REPAIR_SHOP"
    FLEET_SERVICE = "FLEET_SERVICE"

    # Comercial / Ventas
    SALES_DISTRIBUTION = "SALES_DISTRIBUTION"
    B2B_ENTERPRISE = "B2B_ENTERPRISE"

    # Logística / Inventario
    WAREHOUSE_LOGISTICS = "WAREHOUSE_LOGISTICS"
    MANUFACTURING_LIGHT = "MANUFACTURING_LIGHT"

    # Genérico
    CUSTOM = "CUSTOM"

    # Atlas One commercial suite (2026-05-13)
    ATLAS_ONE_RETAIL = "ATLAS_ONE_RETAIL"
    ATLAS_ONE_BEAUTY = "ATLAS_ONE_BEAUTY"          # legacy — use BEAUTY_WELLNESS or BARBER
    ATLAS_ONE_GASTRO = "ATLAS_ONE_GASTRO"          # legacy — use RESTAURANT, CAFE, or BAR
    ATLAS_ONE_SERVICES = "ATLAS_ONE_SERVICES"
    ATLAS_ONE_ENTERPRISE = "ATLAS_ONE_ENTERPRISE"

    # Atlas One vertical-specific presets (2026-05-15 taxonomy v2)
    ATLAS_ONE_BARBER = "ATLAS_ONE_BARBER"
    ATLAS_ONE_BEAUTY_WELLNESS = "ATLAS_ONE_BEAUTY_WELLNESS"
    ATLAS_ONE_HEALTH = "ATLAS_ONE_HEALTH"
    ATLAS_ONE_RESTAURANT = "ATLAS_ONE_RESTAURANT"
    ATLAS_ONE_CAFE = "ATLAS_ONE_CAFE"
    ATLAS_ONE_BAR = "ATLAS_ONE_BAR"


class Branch(Base, TenantMixin):
    __tablename__ = "branches"
    __table_args__ = {"extend_existing": True}

    id = Column(Integer, primary_key=True, index=True)

    # Datos base
    name = Column(String, index=True, nullable=False)
    address = Column(String, nullable=True)
    phone = Column(String, nullable=True)
    email = Column(String, nullable=True)

    # Type & permissions
    branch_type = Column(Enum(BranchType), default=BranchType.STORE, nullable=False)
    can_sell = Column(Boolean, default=True)

    # Flags
    is_active = Column(Boolean, default=True)
    is_headquarters = Column(Boolean, default=False)  # legacy compat — prefer branch_type=HQ

    # Printer config (per branch)
    printer_name = Column(String, nullable=True)
    logo_url = Column(String, nullable=True)
    ticket_header = Column(String, nullable=True)
    ticket_footer = Column(String, nullable=True)
    paper_width_mm = Column(Integer, nullable=True, default=80)
    open_drawer_on_print = Column(Boolean, default=True, nullable=False)

    # Precio libre en caja: con esto encendido, el cobro respeta el precio que
    # la caja puso en el carrito aunque el producto tenga precio fijo de
    # sucursal (`product_branch_status.price_override`). Para tiendas cuyos
    # precios todavía no están bien cargados. Apagado = el precio fijo manda.
    precio_libre_pos = Column(Boolean, default=False, nullable=False, server_default="false")

    # Primer folio que emite esta sucursal (todas las series). Sirve para que
    # una tienda que llega de otro sistema siga su numeracion en vez de
    # volver al 1 (Coqueta: rmazh llego al 1463, aqui arranca en 1464).
    # NULL = comportamiento de siempre. Ver app/utils/folios.py.
    folio_inicial = Column(Integer, nullable=True)

    # Cockpit / day-mode
    daily_sales_goal = Column(Numeric(12, 2), nullable=True)
    closing_time = Column(Time, nullable=True)

    # Geolocalización detallada
    address_line1 = Column(String, nullable=True)
    address_line2 = Column(String, nullable=True)
    neighborhood = Column(String, nullable=True)
    city = Column(String, nullable=True)
    state = Column(String, nullable=True)
    postal_code = Column(String, nullable=True)
    country = Column(String, default="MX", nullable=True)

    latitude = Column(Numeric(9, 6), nullable=True)
    longitude = Column(Numeric(9, 6), nullable=True)
    maps_url = Column(String, nullable=True)
    place_id = Column(String, nullable=True)
    timezone = Column(String, nullable=True)

    # organization_id comes from TenantMixin

    users = relationship("User", back_populates="branch")

    outgoing_movements = relationship(
        "InventoryMovement",
        foreign_keys="InventoryMovement.from_branch_id",
        back_populates="from_branch",
    )
    incoming_movements = relationship(
        "InventoryMovement",
        foreign_keys="InventoryMovement.to_branch_id",
        back_populates="to_branch",
    )


class Organization(Base):
    """Tenant root — fiscal identity, branding, ticket config."""
    __tablename__ = "organization"
    __table_args__ = {"extend_existing": True}

    id = Column(Integer, primary_key=True, index=True)

    # Identidad
    name = Column(String, default="Mi Empresa")
    legal_name = Column(String, nullable=True)
    tax_id = Column(String, nullable=True)
    tax_regime = Column(String, nullable=True)
    # Codigo postal del domicilio fiscal (2026-11, CFDI). Respaldo del lugar
    # de expedicion cuando la sucursal no tiene `postal_code`. NULL por omision.
    codigo_postal_fiscal = Column(String(5), nullable=True)

    # Contacto
    address = Column(String, nullable=True)
    phone = Column(String, nullable=True)
    email = Column(String, nullable=True)
    website = Column(String, nullable=True)

    # Branding / tickets
    logo_url = Column(String, nullable=True)
    ticket_header = Column(String, nullable=True, default="ATLAS POS - Nota de Venta")
    ticket_footer = Column(String, nullable=True, default="Gracias por su compra!")
    printer_name = Column(String, nullable=True)

    # Secciones boutique del ticket (2026-09-19). Todas NULL por defecto: una
    # organizacion que no las capture imprime el ticket de siempre, byte por
    # byte (app/pos_printer.py::_build_boutique_footer).
    ticket_terms = Column(Text, nullable=True)
    # Enlace a la politica completa: el ticket lo imprime como QR nativo mas la
    # URL en texto, para no gastar papel copiando el reglamento entero.
    ticket_terms_url = Column(String, nullable=True)
    ticket_instagram = Column(String, nullable=True)
    ticket_facebook = Column(String, nullable=True)
    ticket_tiktok = Column(String, nullable=True)
    ticket_whatsapp = Column(String, nullable=True)
    # La linea del proveedor viene APAGADA: encenderla agrega dos lineas al
    # ticket de un negocio vivo, y eso lo decide su dueño desde Empresa.
    ticket_show_vendor = Column(Boolean, nullable=False, default=False, server_default="false")

    # Conteo ciego del corte de caja (2026-11-21). ENCENDIDO por omision: con el
    # turno abierto la caja no ve el esperado ni su desglose. El dueño puede
    # apagarlo desde Empresa. Viaja en /me/context y, encendido, el servidor
    # tampoco le manda esos importes a la cajera (`ventas_cajero.cajera_a_ciegas`).
    conteo_ciego = Column(Boolean, nullable=False, default=True, server_default="true")

    # Caja y ventas pasadas (2026-11-24). Días hacia atrás que la cajera (y el
    # vendedor) consultan y devuelven ventas de su sucursal; 0 = solo hoy. Es
    # el plazo de devolución de la tienda. Regla: `ventas_cajero.dias_ventas_caja`.
    dias_ventas_caja = Column(Integer, nullable=False, default=30, server_default="30")
    # Monto hasta el que la caja devuelve SIN autorización. Nace en 0: toda
    # devolución de la caja sigue pidiendo gerente (PIN en la misma caja o
    # aprobación después), como antes; el dueño lo sube desde Empresa.
    devolucion_libre_hasta = Column(Numeric(10, 2), nullable=False, default=0, server_default="0")

    # Precio por sucursal (2026-11-23). APAGADO por omision. Encendido, el precio
    # que alguien con sucursal edita (ficha o talla) se guarda como el precio de
    # SU sucursal (`price_override`) y no toca el precio base de las demas; la
    # ficha le muestra ese mismo precio. Sin sucursal se edita el precio base.
    precio_por_sucursal = Column(Boolean, nullable=False, default=False, server_default="false")
    # La cajera cambia el precio de lista (2026-12-14). APAGADO por omision: la
    # auditoria A3 (2026-12-09) dejo el precio de lista solo a gerencia. Las
    # tiendas donde la cajera es quien pone precios (Kaory, Coqueta, America,
    # Andy) lo encienden desde Empresa. Regla: `precio_sucursal.cambia_precio_de_lista`.
    cajera_cambia_precio_lista = Column(Boolean, nullable=False, default=False, server_default="false")

    # Estilo del renglon de producto del ticket (2026-09-21):
    #   'compact'  -> una linea: cantidad + descripcion recortada + precios
    #                 (DEFAULT, y es lo que sigue viendo toda tienda viva)
    #   'detailed' -> tres lineas: marca / nombre completo envuelto / talla y
    #                 precios (app/pos_printer.py::_product_lines_detailed)
    ticket_line_style = Column(String(12), default="compact", server_default="compact", nullable=False)

    # Geolocalización
    latitude = Column(Numeric(9, 6), nullable=True)
    longitude = Column(Numeric(9, 6), nullable=True)
    maps_url = Column(String, nullable=True)
    timezone = Column(String, nullable=True, default="America/Mexico_City")

    # Fiscal — modo de precio. False (default): el precio del catálogo es neto y
    # el IVA se suma encima (comportamiento histórico de Atlas ONE). True: el
    # precio ya trae el IVA y se desglosa. Lo consume app/services/tax.py.
    price_includes_tax = Column(Boolean, default=False, server_default="false", nullable=False)

    # Equivalente en dolares (2026-09-17). `usd_rate_mode`:
    #   'off'    -> apagado: el POS y el ticket no muestran nada (DEFAULT, y es
    #               lo que queda para todas las organizaciones ya existentes)
    #   'auto'   -> FIX de Banxico del dia + `usd_rate_margin`
    #   'manual' -> `usd_rate_manual`, capturado por el administrador
    # VARCHAR con constantes en app/services/exchange_rate.py, NO enum de DB
    # (CLAUDE.md §5: un enum nuevo obliga a ALTER TYPE por cada modo).
    usd_rate_mode = Column(String(10), default="off", server_default="off", nullable=False)
    usd_rate_manual = Column(Numeric(10, 4), nullable=True)
    # Pesos que se suman al FIX en modo 'auto' (el spread de ventanilla del
    # negocio). Puede ser negativo.
    usd_rate_margin = Column(Numeric(10, 4), default=0, server_default="0", nullable=False)

    # Comision por pago con tarjeta (2026-09-17). Porcentaje que se suma a la
    # parte de la venta cobrada con TARJETA (solo `PaymentMethod.CARD`; en un
    # pago mixto, solo a esa parte). 0 = apagado, y es el DEFAULT para todas
    # las organizaciones ya existentes.
    #
    # NUMERIC(5,2) y no (6,3) a proposito: `app/pos_printer.py::_total_line` da
    # 20 columnas de etiqueta en papel de 58 mm y NO trunca, asi que un tercer
    # decimal desbordaria el renglon "COM. TARJETA 19.999%" del ticket.
    # La regla de calculo vive en app/services/card_surcharge.py.
    card_surcharge_pct = Column(Numeric(5, 2), default=0, server_default="0", nullable=False)

    # Modo básico (2026-10). `perfil_ui`: NULL o 'auto' = se deriva del plan
    # (FREE → básico); 'basico'/'completo' = forzado por la plataforma. Solo
    # decide qué muestra la interfaz (app/services/perfil_ui.py).
    perfil_ui = Column(String(12), nullable=True)
    # Tope de "se está acabando" del Inicio básico, en piezas. NULL = 3.
    umbral_poca_existencia = Column(Integer, nullable=True)
    # Instrucciones del dueño para el asistente IA (SP4, 2026-10): escala de
    # tallas, abreviaturas de marca en el SKU, departamentos. NULL = solo las
    # convenciones del preset (app/modules/ai/prompts/).
    ai_instrucciones = Column(Text, nullable=True)
    # Reglas de Cargar mercancía con IA (app/modules/cargas/reglas.py::ReglasCarga).
    reglas_carga = Column(JSON, nullable=True)
    # IA, fase A0 (2026-11). Las dos son de PLATAFORMA y nacen NULL.
    # `ai_modelos`: excepción a la lista global de modelos por tarea,
    # {"consulta": ["anthropic:claude-haiku-5-5", …]} (app/modules/ai/tareas.py).
    # `ai_tokens_dia`: cupo diario propio; NULL = el del plan (app/modules/ai/uso.py).
    ai_modelos = Column(JSON, nullable=True)
    ai_tokens_dia = Column(Integer, nullable=True)

    # SaaS
    status = Column(String, default="ACTIVE", index=True)  # ACTIVE, SUSPENDED
    # Suspensión (2026-12-21). `status == "SUSPENDED"` SÍ bloquea a la tienda
    # (app/services/suspension.py). El motivo se le enseña a la tienda en la
    # pantalla «Cuenta suspendida»; ambos se limpian al reactivar.
    suspension_motivo = Column(String(300), nullable=True)
    suspendida_en = Column(DateTime(timezone=True), nullable=True)
    # "adeudo" | "manual". Solo la de adeudo se reactiva sola al pagar.
    suspension_origen = Column(String(20), nullable=True)
    plan = Column(String, default="FREE")
    branding_config = Column(String, nullable=True)  # JSON storable

    # Modular suite
    industry_type = Column(Enum(IndustryType), nullable=True)
    slug = Column(String(64), nullable=True, unique=True)
    hq_branch_id = Column(
        Integer,
        ForeignKey("branches.id", use_alter=True, name="fk_organization_hq_branch"),
        nullable=True,
    )
    is_active = Column(Boolean, default=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())

    users_association = relationship("UserOrganization", back_populates="organization")
    modules_association = relationship("OrganizationModule", back_populates="organization")
