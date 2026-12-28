#!/usr/bin/env python3
"""
Railway Deployment Initialization Script
Ejecuta la secuencia completa de inicialización:
1. Crear Superadmin
2. Crear Organización Rmazh con preset ATLAS_POS
3. Vincular Superadmin a Rmazh
"""
import sys
import os
import logging
import secrets

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Import app.models to ensure all tables are registered in Base.metadata
import app.models  # This imports all submodules defined in app/models/__init__.py

from app.core.database import SessionLocal, engine, Base
from app.models.users import User, PlatformRole, Role, UserOrganization
from app.models.organization import Organization, IndustryType
from app.core.security import get_password_hash
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

def init_database():
    """Initialize database tables"""
    print("🔧 Creating database tables...")
    Base.metadata.create_all(bind=engine)
    print("✅ Database tables created")


# ── Migraciones de esquema (regla 3 de CLAUDE.md) ────────────────────────────
#
# Estas listas son la UNICA fuente de la DDL incremental: `run_migrations()`
# las aplica en cada arranque (las cuatro rutas de despliegue —Procfile,
# nixpacks.toml, railway.json, Dockerfile— corren este script antes de
# uvicorn) y los envoltorios `scripts/migrate_*.py` importan de aqui el
# subconjunto que les toca, para que no exista una segunda copia del DDL que
# se pueda desincronizar.

# Atribucion del efectivo a la caja que lo recibio (rama pago-atribuido-a-caja).
# Sin esta columna, el codigo nuevo arranca contra el esquema viejo y la
# primera consulta que toque `Payment` revienta con UndefinedColumn: cobros,
# cortes y reportes en 500. Nullable a proposito — los pagos historicos y los
# de ventas sin caja se quedan sin atribucion explicita y caen al respaldo por
# documento (`session_payments_filter`).
MIGRACIONES_PAYMENTS_CASH_SESSION = [
    ("payments", "cash_session_id",
     "ALTER TABLE payments ADD COLUMN cash_session_id INTEGER REFERENCES cash_sessions(id);"),
]
INDICES_PAYMENTS_CASH_SESSION = [
    ("ix_payments_cash_session_id",
     "CREATE INDEX IF NOT EXISTS ix_payments_cash_session_id ON payments (cash_session_id);"),
]

# Autor del movimiento de caja. Las filas historicas quedan en NULL a
# proposito: inventarles un autor seria peor que reconocer que no se sabe.
MIGRACIONES_CASH_MOVEMENT_AUTHOR = [
    ("cash_movements", "created_by_user_id",
     "ALTER TABLE cash_movements ADD COLUMN created_by_user_id INTEGER REFERENCES users(id);"),
]
INDICES_CASH_MOVEMENT_AUTHOR = [
    ("ix_cash_movements_created_by",
     "CREATE INDEX IF NOT EXISTS ix_cash_movements_created_by ON cash_movements (created_by_user_id);"),
]


MIGRACIONES_DESGLOSE_FISCAL = [
    ("products", "sat_clave_prod_serv", "ALTER TABLE products ADD COLUMN sat_clave_prod_serv VARCHAR(8);"),
    ("products", "sat_clave_unidad", "ALTER TABLE products ADD COLUMN sat_clave_unidad VARCHAR(3);"),
    ("products", "sat_objeto_imp", "ALTER TABLE products ADD COLUMN sat_objeto_imp VARCHAR(2);"),
    ("products", "iva_tratamiento", "ALTER TABLE products ADD COLUMN iva_tratamiento VARCHAR(8);"),
    ("sales_documents", "iva_base_16", "ALTER TABLE sales_documents ADD COLUMN iva_base_16 NUMERIC(12,2);"),
    ("sales_documents", "iva_16", "ALTER TABLE sales_documents ADD COLUMN iva_16 NUMERIC(12,2);"),
    ("sales_documents", "iva_base_8", "ALTER TABLE sales_documents ADD COLUMN iva_base_8 NUMERIC(12,2);"),
    ("sales_documents", "iva_8", "ALTER TABLE sales_documents ADD COLUMN iva_8 NUMERIC(12,2);"),
    ("sales_documents", "iva_base_0", "ALTER TABLE sales_documents ADD COLUMN iva_base_0 NUMERIC(12,2);"),
    ("sales_documents", "iva_base_exenta", "ALTER TABLE sales_documents ADD COLUMN iva_base_exenta NUMERIC(12,2);"),
    ("sales_documents", "iva_base_no_objeto", "ALTER TABLE sales_documents ADD COLUMN iva_base_no_objeto NUMERIC(12,2);"),
    ("sales_documents", "lugar_expedicion", "ALTER TABLE sales_documents ADD COLUMN lugar_expedicion VARCHAR(5);"),
    ("sales_lines", "sat_clave_prod_serv", "ALTER TABLE sales_lines ADD COLUMN sat_clave_prod_serv VARCHAR(8);"),
    ("sales_lines", "sat_clave_unidad", "ALTER TABLE sales_lines ADD COLUMN sat_clave_unidad VARCHAR(3);"),
    ("sales_lines", "sat_objeto_imp", "ALTER TABLE sales_lines ADD COLUMN sat_objeto_imp VARCHAR(2);"),
    ("sales_lines", "iva_tipo_factor", "ALTER TABLE sales_lines ADD COLUMN iva_tipo_factor VARCHAR(6);"),
    ("sales_lines", "iva_tasa", "ALTER TABLE sales_lines ADD COLUMN iva_tasa NUMERIC(6,4);"),
    ("sales_lines", "iva_base", "ALTER TABLE sales_lines ADD COLUMN iva_base NUMERIC(12,2);"),
    ("sales_lines", "iva_importe", "ALTER TABLE sales_lines ADD COLUMN iva_importe NUMERIC(12,2);"),
    ("sales_lines", "iva_inferido", "ALTER TABLE sales_lines ADD COLUMN iva_inferido BOOLEAN;"),
    ("organization", "codigo_postal_fiscal", "ALTER TABLE organization ADD COLUMN codigo_postal_fiscal VARCHAR(5);"),
]

COLUMN_MIGRATIONS = [
    # (table, column, ddl)
    ("products", "image_url",      "ALTER TABLE products ADD COLUMN image_url VARCHAR;"),
    ("product_variants", "has_iva", "ALTER TABLE product_variants ADD COLUMN has_iva BOOLEAN DEFAULT FALSE;"),
    # Variantes color/talla (2026-09-17, preset boutique). Opcionales.
    ("product_variants", "color", "ALTER TABLE product_variants ADD COLUMN color VARCHAR(60);"),
    ("product_variants", "size",  "ALTER TABLE product_variants ADD COLUMN size VARCHAR(30);"),
    ("brands",   "logo_url",       "ALTER TABLE brands ADD COLUMN logo_url VARCHAR;"),
    ("branches", "paper_width_mm", "ALTER TABLE branches ADD COLUMN paper_width_mm INTEGER DEFAULT 80;"),
    ("branches", "printer_cols",   "ALTER TABLE branches ADD COLUMN printer_cols INTEGER;"),
    ("branches", "open_drawer_on_print", "ALTER TABLE branches ADD COLUMN open_drawer_on_print BOOLEAN NOT NULL DEFAULT TRUE;"),
    # Precio libre en caja (2026-12-02): el cobro respeta el precio del carrito sobre el precio fijo de sucursal.
    ("branches", "precio_libre_pos", "ALTER TABLE branches ADD COLUMN precio_libre_pos BOOLEAN NOT NULL DEFAULT FALSE;"),
    # Precio libre en caja por usuaria (2026-12-08): lo mismo, pero para una sola persona.
    ("users", "precio_libre_pos", "ALTER TABLE users ADD COLUMN precio_libre_pos BOOLEAN NOT NULL DEFAULT FALSE;"),
    # Cashier Cockpit (PR #165) — Branch.daily_sales_goal and Branch.closing_time
    ("branches", "daily_sales_goal", "ALTER TABLE branches ADD COLUMN daily_sales_goal NUMERIC(12,2);"),
    ("branches", "closing_time",     "ALTER TABLE branches ADD COLUMN closing_time TIME;"),
    # Branch logo (E#2) — per-branch ticket logo override
    ("branches", "logo_url",         "ALTER TABLE branches ADD COLUMN logo_url VARCHAR;"),
    # Folio inicial por sucursal (2026-09-30, mudanza de Coqueta desde rmazh).
    ("branches", "folio_inicial",    "ALTER TABLE branches ADD COLUMN folio_inicial INTEGER;"),
    ("cash_sessions", "total_change_given", "ALTER TABLE cash_sessions ADD COLUMN total_change_given NUMERIC(10,2) DEFAULT 0.00;"),
    ("sales_lines", "discount_percent", "ALTER TABLE sales_lines ADD COLUMN discount_percent NUMERIC(5,2) DEFAULT 0.00;"),
    # Sprint 2 — multi-tenancy completa (S2.2)
    ("cash_sessions", "organization_id", "ALTER TABLE cash_sessions ADD COLUMN organization_id INTEGER REFERENCES organization(id);"),
    ("employees", "organization_id", "ALTER TABLE employees ADD COLUMN organization_id INTEGER REFERENCES organization(id);"),
    # Track 1 (POS bug-fix) — vincular venta a sesión de caja
    ("sales_documents", "cash_session_id", "ALTER TABLE sales_documents ADD COLUMN cash_session_id INTEGER REFERENCES cash_sessions(id);"),
    # Fase 1.3 — vuelto entregado por venta (persistido al crear, leído al cuadrar).
    # NULL = venta legada → reconciliación recomputa con la lógica antigua.
    ("sales_documents", "change_given", "ALTER TABLE sales_documents ADD COLUMN change_given NUMERIC(12,2);"),
    # Track 4 (POS bug-fix) — tracking per-PC en print_jobs
    ("print_jobs", "device_id",          "ALTER TABLE print_jobs ADD COLUMN device_id VARCHAR(64);"),
    ("print_jobs", "device_fingerprint", "ALTER TABLE print_jobs ADD COLUMN device_fingerprint VARCHAR(128);"),
    ("print_jobs", "client_ip",          "ALTER TABLE print_jobs ADD COLUMN client_ip VARCHAR(64);"),
    # CAJERO audit 2026-04-29 (H-2) — descuento global persistido para reportes.
    # No se agrega al modelo ORM; solo lectura defensiva via setattr.
    ("sales_documents", "global_discount_pct", "ALTER TABLE sales_documents ADD COLUMN global_discount_pct NUMERIC(5,2) DEFAULT 0;"),
    # CAJERO audit 2026-04-29 (M-3) — lifecycle de parked tickets. status='ACTIVE' default;
    # se setea a 'CONVERTED' cuando el ticket se materializa en una venta. converted_to_sale_id
    # da trazabilidad parked → sale.
    ("parked_tickets", "status",                "ALTER TABLE parked_tickets ADD COLUMN status VARCHAR(16) NOT NULL DEFAULT 'ACTIVE';"),
    ("parked_tickets", "converted_to_sale_id",  "ALTER TABLE parked_tickets ADD COLUMN converted_to_sale_id VARCHAR(36) REFERENCES sales_documents(id);"),
    # Atlas One presets expansion 2026-05-13 — upsell metadata per module.
    # Populated by scripts/init_presets_v2.py (run manually post-deploy).
    ("modules", "upsell_metadata", "ALTER TABLE modules ADD COLUMN upsell_metadata JSON;"),
    # Appointments MVP 2026-05-18 — slug for public portal URLs
    ("organization", "slug", "ALTER TABLE organization ADD COLUMN slug VARCHAR(64);"),
    # Preset deprecation 2026-06-09 — hide legacy presets from selectors
    ("industry_presets", "is_deprecated", "ALTER TABLE industry_presets ADD COLUMN is_deprecated BOOLEAN NOT NULL DEFAULT FALSE;"),
    # Hueco 23 (2026-12-11): un preset editado desde la plataforma ya no lo pisa
    # el seed de cada deploy. FALSE para las filas existentes: hasta hoy el seed
    # las reescribía en cada deploy, así que todas son copia fiel del código.
    ("industry_presets", "editado_en_plataforma", "ALTER TABLE industry_presets ADD COLUMN editado_en_plataforma BOOLEAN NOT NULL DEFAULT FALSE;"),
    # Gastro 2026-07-09 — propina cobrada y atribución al mesero (ventas por mesero)
    # Idempotencia del checkout. Hasta 2026-11-24 solo la creaba
    # `scripts/migrate_add_sales_client_uuid.py`, a mano.
    ("sales_documents", "client_uuid", "ALTER TABLE sales_documents ADD COLUMN client_uuid VARCHAR(64);"),
    ("sales_documents", "tip_amount",     "ALTER TABLE sales_documents ADD COLUMN tip_amount NUMERIC(10,2) DEFAULT 0;"),
    ("sales_documents", "server_user_id", "ALTER TABLE sales_documents ADD COLUMN server_user_id INTEGER REFERENCES users(id);"),
    # IVA — fuente única 2026-09-11 (auditoría Rmazh §3). Modo de precio por
    # organización, consumido por app/services/tax.py. DEFAULT FALSE a
    # propósito: es el comportamiento histórico (precio neto + IVA encima);
    # ponerlo en TRUE cambiaría el total cobrado a clientes vivos.
    ("organization", "price_includes_tax", "ALTER TABLE organization ADD COLUMN price_includes_tax BOOLEAN NOT NULL DEFAULT FALSE;"),
    # Equivalente en dolares 2026-09-17. Modo 'off' por DEFAULT a proposito:
    # ninguna organizacion viva ve nada hasta que su dueño lo encienda.
    # La tabla `exchange_rates` la crea `create_all` (modelo registrado en
    # app/models/__init__.py); aqui solo van las columnas de tablas ya vivas.
    ("organization", "usd_rate_mode",   "ALTER TABLE organization ADD COLUMN usd_rate_mode VARCHAR(10) NOT NULL DEFAULT 'off';"),
    ("organization", "usd_rate_manual", "ALTER TABLE organization ADD COLUMN usd_rate_manual NUMERIC(10,4);"),
    ("organization", "usd_rate_margin", "ALTER TABLE organization ADD COLUMN usd_rate_margin NUMERIC(10,4) NOT NULL DEFAULT 0;"),
    ("sales_documents", "usd_rate", "ALTER TABLE sales_documents ADD COLUMN usd_rate NUMERIC(10,4);"),
    # Comision por pago con tarjeta 2026-09-17. DEFAULT 0 a proposito:
    # ninguna organizacion viva cobra nada hasta que su dueño lo encienda.
    # `card_surcharge_amount` es NOT NULL DEFAULT 0 para que el histórico
    # entero quede en 0.00 sin backfill; en Postgres >= 11 un ADD COLUMN
    # NOT NULL con DEFAULT constante no reescribe la tabla.
    ("organization", "card_surcharge_pct", "ALTER TABLE organization ADD COLUMN card_surcharge_pct NUMERIC(5,2) NOT NULL DEFAULT 0;"),
    ("sales_documents", "card_surcharge_pct", "ALTER TABLE sales_documents ADD COLUMN card_surcharge_pct NUMERIC(5,2);"),
    ("sales_documents", "card_surcharge_amount", "ALTER TABLE sales_documents ADD COLUMN card_surcharge_amount NUMERIC(10,2) NOT NULL DEFAULT 0;"),
    # PIN de reimpresion por usuario 2026-09-19. NULL a proposito: quien no
    # se ponga PIN sigue autorizando con su contrasena, que es como funciono
    # hasta hoy (app/services/reprint_auth.py). Nunca se expone el hash.
    ("users", "reprint_pin_hash", "ALTER TABLE users ADD COLUMN reprint_pin_hash VARCHAR;"),
    # Fase 3 de plataforma (2026-12-15): cerrar sesiones abiertas y verificación en dos pasos.
    ("users", "token_version", "ALTER TABLE users ADD COLUMN token_version INTEGER NOT NULL DEFAULT 0;"),
    ("users", "totp_secret", "ALTER TABLE users ADD COLUMN totp_secret VARCHAR;"),
    ("users", "totp_activo", "ALTER TABLE users ADD COLUMN totp_activo BOOLEAN NOT NULL DEFAULT FALSE;"),
    ("users", "totp_ultimo_paso", "ALTER TABLE users ADD COLUMN totp_ultimo_paso BIGINT;"),
    # Secciones boutique del ticket 2026-09-19. Los cinco campos de texto
    # nacen NULL: quien no los capture imprime el ticket de siempre.
    # `ticket_show_vendor` nace FALSE: ningun negocio vivo estrena lineas en
    # su ticket por un deploy; su dueño lo enciende desde Empresa.
    ("organization", "ticket_terms",       "ALTER TABLE organization ADD COLUMN ticket_terms TEXT;"),
    ("organization", "ticket_terms_url",   "ALTER TABLE organization ADD COLUMN ticket_terms_url VARCHAR;"),
    ("organization", "ticket_instagram",   "ALTER TABLE organization ADD COLUMN ticket_instagram VARCHAR;"),
    ("organization", "ticket_facebook",    "ALTER TABLE organization ADD COLUMN ticket_facebook VARCHAR;"),
    ("organization", "ticket_tiktok",      "ALTER TABLE organization ADD COLUMN ticket_tiktok VARCHAR;"),
    ("organization", "ticket_whatsapp",    "ALTER TABLE organization ADD COLUMN ticket_whatsapp VARCHAR;"),
    ("organization", "ticket_show_vendor", "ALTER TABLE organization ADD COLUMN ticket_show_vendor BOOLEAN NOT NULL DEFAULT FALSE;"),
    # Conteo ciego opcional 2026-11-21. Nace TRUE: toda tienda viva conserva el
    # corte ciego de siempre; su dueño lo apaga desde Empresa.
    ("organization", "conteo_ciego", "ALTER TABLE organization ADD COLUMN conteo_ciego BOOLEAN NOT NULL DEFAULT TRUE;"),
    # Ventas pasadas y devoluciones de la caja 2026-11-24. La caja consulta 30
    # dias de su sucursal (antes solo hoy). El monto libre nace en 0: ninguna
    # tienda viva empieza a devolver dinero sin gerente por un deploy.
    ("organization", "dias_ventas_caja", "ALTER TABLE organization ADD COLUMN dias_ventas_caja INTEGER NOT NULL DEFAULT 30;"),
    ("organization", "devolucion_libre_hasta", "ALTER TABLE organization ADD COLUMN devolucion_libre_hasta NUMERIC(10,2) NOT NULL DEFAULT 0;"),
    # Motivo de catalogo y como se autorizo cada devolucion (POLITICA | PIN | SUPERVISOR).
    ("sale_returns", "reason_code", "ALTER TABLE sale_returns ADD COLUMN reason_code VARCHAR;"),
    ("sale_returns", "autorizacion", "ALTER TABLE sale_returns ADD COLUMN autorizacion VARCHAR;"),
    ("sale_returns", "destino", "ALTER TABLE sale_returns ADD COLUMN destino VARCHAR;"),
    ("sale_returns", "vale_id", "ALTER TABLE sale_returns ADD COLUMN vale_id VARCHAR(36);"),
    # Traspasos de bodega 2026-12-06: quien conto lo recibido (la tabla ya existe en prod).
    ("movimientos_bodega", "recibido_at", "ALTER TABLE movimientos_bodega ADD COLUMN recibido_at TIMESTAMPTZ;"),
    ("movimientos_bodega", "recibido_por_user_id", "ALTER TABLE movimientos_bodega ADD COLUMN recibido_por_user_id INTEGER REFERENCES users(id);"),
    # CRM (2026-11-24): tipo de cliente, cumpleaños, negocio y campos propios.
    ("customers", "tipo", "ALTER TABLE customers ADD COLUMN tipo VARCHAR NOT NULL DEFAULT 'MENUDEO';"),
    ("customers", "birthday", "ALTER TABLE customers ADD COLUMN birthday DATE;"),
    ("customers", "company", "ALTER TABLE customers ADD COLUMN company VARCHAR;"),
    ("customers", "campos", "ALTER TABLE customers ADD COLUMN campos JSON;"),
    # Precio por sucursal 2026-11-23. Nace FALSE: ninguna tienda cambia de
    # comportamiento hasta que se encienda (Eleven Fashion lo pidio).
    ("organization", "precio_por_sucursal", "ALTER TABLE organization ADD COLUMN precio_por_sucursal BOOLEAN NOT NULL DEFAULT FALSE;"),
    # La cajera cambia el precio de lista 2026-12-14. Nace FALSE: ninguna tienda
    # pierde el candado de A3 por un deploy; el dueño lo enciende desde Empresa.
    ("organization", "cajera_cambia_precio_lista", "ALTER TABLE organization ADD COLUMN cajera_cambia_precio_lista BOOLEAN NOT NULL DEFAULT FALSE;"),
    # Ficha boutique 2026-09-21. Los tres campos del producto nacen NULL: el
    # nombre de venta de quien no los capture sigue siendo su `name` de hoy.
    # `ticket_line_style` nace 'compact': ninguna tienda viva estrena un
    # renglon de tres lineas por un deploy; su dueño lo enciende en Empresa.
    # Catalogo web (canal tienda_en_linea). Nacen apagados/NULL.
    ("products", "web_published",    "ALTER TABLE products ADD COLUMN web_published BOOLEAN NOT NULL DEFAULT FALSE;"),
    ("products", "web_published_at", "ALTER TABLE products ADD COLUMN web_published_at TIMESTAMPTZ;"),
    ("brands", "is_premium",         "ALTER TABLE brands ADD COLUMN is_premium BOOLEAN NOT NULL DEFAULT FALSE;"),
    ("departments", "parent_id",     "ALTER TABLE departments ADD COLUMN parent_id VARCHAR(36);"),
    ("products", "gender",   "ALTER TABLE products ADD COLUMN gender VARCHAR(10);"),
    ("products", "model",    "ALTER TABLE products ADD COLUMN model VARCHAR(80);"),
    ("products", "material", "ALTER TABLE products ADD COLUMN material VARCHAR(80);"),
    ("organization", "ticket_line_style", "ALTER TABLE organization ADD COLUMN ticket_line_style VARCHAR(12) NOT NULL DEFAULT 'compact';"),
    # Modo básico 2026-10. Las dos nacen NULL: NULL = 'auto' (el perfil sale
    # del plan: las FREE ven la interfaz corta, las de paga la de siempre) y
    # NULL = tope de 3 piezas en "se está acabando".
    ("organization", "perfil_ui", "ALTER TABLE organization ADD COLUMN perfil_ui VARCHAR(12);"),
    ("organization", "umbral_poca_existencia", "ALTER TABLE organization ADD COLUMN umbral_poca_existencia INTEGER;"),
    # Asistente IA (SP4, 2026-10): instrucciones del dueño. NULL para todas
    # las organizaciones vivas; las tablas ai_* las crea `create_all`.
    ("organization", "ai_instrucciones", "ALTER TABLE organization ADD COLUMN ai_instrucciones TEXT;"),
    # Cargar mercancia con IA (2026-11): reglas por organizacion. Las tablas cargas_* las crea create_all.
    ("organization", "reglas_carga", "ALTER TABLE organization ADD COLUMN reglas_carga JSON;"),
    # IA, fase A0 (2026-11): excepcion de modelos por tarea y cupo diario propio.
    # NULL para todas = lista global y cupo del plan. `ai_llamadas` la crea create_all.
    ("organization", "ai_modelos", "ALTER TABLE organization ADD COLUMN ai_modelos JSON;"),
    ("organization", "ai_tokens_dia", "ALTER TABLE organization ADD COLUMN ai_tokens_dia INTEGER;"),
    # Suspensión de la tienda (2026-12-21): motivo que ve la tienda y desde cuándo.
    ("organization", "suspension_motivo", "ALTER TABLE organization ADD COLUMN suspension_motivo VARCHAR(300);"),
    ("organization", "suspendida_en", "ALTER TABLE organization ADD COLUMN suspendida_en TIMESTAMP WITH TIME ZONE;"),
    ("organization", "suspension_origen", "ALTER TABLE organization ADD COLUMN suspension_origen VARCHAR(20);"),
    # Prórroga de pago (2026-12-22): hasta ese día no procede suspender por adeudo.
    ("suscripciones", "prorroga_hasta", "ALTER TABLE suscripciones ADD COLUMN prorroga_hasta DATE;"),
    # Agente, fase A1 (2026-11): lo que el proveedor exige reenviar intacto y las
    # tablas que la pantalla muestra junto a la respuesta. NULL en lo ya guardado.
    ("ai_messages", "nativo", "ALTER TABLE ai_messages ADD COLUMN nativo JSON;"),
    ("ai_messages", "tablas", "ALTER TABLE ai_messages ADD COLUMN tablas JSON;"),
    # IVA de toda venta y claves del SAT (2026-11, megaplan CFDI fase 3).
    # Todas nullable y sin DEFAULT: el ADD COLUMN no reescribe la tabla y el
    # historico queda en NULL (= "sin desglose"); nada cambia en lo cobrado.
    # El relleno del historico es opcional y aparte:
    # scripts/backfill_desglose_fiscal.py (no corre en el deploy).
    *MIGRACIONES_DESGLOSE_FISCAL,
    # Atribucion por pago (2026-09-02) — ver los bloques de arriba.
    *MIGRACIONES_PAYMENTS_CASH_SESSION,
    *MIGRACIONES_CASH_MOVEMENT_AUTHOR,
    # Conteo fisico, fase 2 (ajustar la existencia al conteo). Las tablas ya
    # existen en produccion (fase 1), por eso hace falta el ALTER.
    ("inventory_count_lines", "ajustada_at",
     "ALTER TABLE inventory_count_lines ADD COLUMN IF NOT EXISTS ajustada_at TIMESTAMPTZ;"),
    ("inventory_counts", "aplicado_at",
     "ALTER TABLE inventory_counts ADD COLUMN IF NOT EXISTS aplicado_at TIMESTAMPTZ;"),
    ("inventory_counts", "aplicado_por_user_id",
     "ALTER TABLE inventory_counts ADD COLUMN IF NOT EXISTS aplicado_por_user_id INTEGER REFERENCES users(id);"),
]

INDEX_MIGRATIONS = [
    # (name, ddl)
    # Folio race fix 2026-07-29 — garantía dura contra folios fiscales
    # duplicados. get_next_folio hace MAX(folio)+1 sin bloqueo; dos ventas
    # concurrentes de la misma sucursal podían compartir folio. El advisory
    # lock en app/utils/folios.py lo previene; este índice lo hace imposible.
    # Verificado 0 duplicados en prod antes de crearlo. Parcial: los folios
    # son permanentes una vez asignados (soft-delete incluido).
    (
        "uq_sales_documents_branch_series_folio",
        """
        CREATE UNIQUE INDEX IF NOT EXISTS uq_sales_documents_branch_series_folio
            ON sales_documents (branch_id, series, folio)
            WHERE folio IS NOT NULL;
        """,
    ),
    (
        "ix_pbs_branch_active_pos",
        """
        CREATE INDEX IF NOT EXISTS ix_pbs_branch_active_pos
            ON product_branch_status (branch_id, variant_id)
            WHERE is_active_pos = true;
        """,
    ),
    # Sprint 2 — índices para filtros por organization_id
    (
        "ix_cash_sessions_organization_id",
        "CREATE INDEX IF NOT EXISTS ix_cash_sessions_organization_id ON cash_sessions (organization_id);",
    ),
    (
        "ix_employees_organization_id",
        "CREATE INDEX IF NOT EXISTS ix_employees_organization_id ON employees (organization_id);",
    ),
    # Track 1 (POS bug-fix)
    (
        "ix_sales_documents_cash_session_id",
        "CREATE INDEX IF NOT EXISTS ix_sales_documents_cash_session_id ON sales_documents (cash_session_id);",
    ),
    # Track 4 (POS bug-fix)
    (
        "ix_print_jobs_device_id",
        "CREATE INDEX IF NOT EXISTS ix_print_jobs_device_id ON print_jobs (device_id);",
    ),
    # Platform pack 2026-04-30 — Control Tower / Stats endpoints filtran sales_documents
    # por created_at en cada request (sales-now, system-health-summary, kpis-extended,
    # cohort-retention, etc). Sin este índice, full table scan = endpoints cuelgan.
    (
        "ix_sales_documents_created_at",
        "CREATE INDEX IF NOT EXISTS ix_sales_documents_created_at ON sales_documents (created_at);",
    ),
    # Cashier perf 2026-05-07 — /cash/summary y /cash/branch-summary filtran por
    # (seller_id, created_at) cada vez que el cajero refresca el dashboard del turno.
    # Sin composite, plan = bitmap heap scan sobre miles de filas.
    # Fase 1 plataforma 2026-12-14 — llaves foraneas hacia la venta sin indice.
    # Medido en produccion: sales_lines llevaba 8,500 millones de filas leidas
    # en scans completos y payments 2,500 millones; cada join venta→renglones o
    # venta→pagos (ticket, devoluciones, reportes, borrado de org) recorria la
    # tabla entera. Mismo nombre que `index=True` en el modelo: create_all y este
    # ALTER no duplican.
    (
        "ix_sales_lines_document_id",
        "CREATE INDEX IF NOT EXISTS ix_sales_lines_document_id ON sales_lines (document_id);",
    ),
    (
        "ix_payments_sales_document_id",
        "CREATE INDEX IF NOT EXISTS ix_payments_sales_document_id ON payments (sales_document_id);",
    ),
    (
        "ix_sale_returns_sale_id",
        "CREATE INDEX IF NOT EXISTS ix_sale_returns_sale_id ON sale_returns (sale_id);",
    ),
    # Fase 2 plataforma 2026-12-14 — más llaves foráneas sin índice. Al ensayar
    # el borrado de organizaciones sobre una copia de producción, cada variante
    # borrada leía inventory_movements entero (142 mil filas) para revisar la
    # FK; el kardex y el historial por cliente filtran por estas mismas columnas.
    (
        "ix_inventory_movements_variant_id",
        "CREATE INDEX IF NOT EXISTS ix_inventory_movements_variant_id ON inventory_movements (variant_id);",
    ),
    (
        "ix_sales_lines_variant_id",
        "CREATE INDEX IF NOT EXISTS ix_sales_lines_variant_id ON sales_lines (variant_id);",
    ),
    (
        "ix_product_variants_product_id",
        "CREATE INDEX IF NOT EXISTS ix_product_variants_product_id ON product_variants (product_id);",
    ),
    (
        "ix_sales_documents_customer_id",
        "CREATE INDEX IF NOT EXISTS ix_sales_documents_customer_id ON sales_documents (customer_id);",
    ),
    (
        "ix_payments_customer_id",
        "CREATE INDEX IF NOT EXISTS ix_payments_customer_id ON payments (customer_id);",
    ),
    (
        "ix_sales_seller_created",
        "CREATE INDEX IF NOT EXISTS ix_sales_seller_created ON sales_documents (seller_id, created_at);",
    ),
    # Cashier perf 2026-05-07 — cierre de turno scanea parked_tickets por user+branch+created_at
    # para detectar tickets pausados. Composite acelera tanto el cierre como el polling
    # del badge de pendientes en POS.
    (
        "ix_parked_tickets_user_branch_created",
        "CREATE INDEX IF NOT EXISTS ix_parked_tickets_user_branch_created ON parked_tickets (user_id, branch_id, created_at);",
    ),
    # Appointments MVP 2026-05-18 — critical indexes for availability + lifecycle
    (
        "ix_appt_org_branch_starts",
        "CREATE INDEX IF NOT EXISTS ix_appt_org_branch_starts ON appointments (organization_id, branch_id, starts_at);",
    ),
    (
        "ix_appt_professional_range",
        "CREATE INDEX IF NOT EXISTS ix_appt_professional_range ON appointments (professional_id, starts_at, ends_at);",
    ),
    (
        "ix_appt_customer",
        "CREATE INDEX IF NOT EXISTS ix_appt_customer ON appointments (customer_id);",
    ),
    (
        "ix_appt_events",
        "CREATE INDEX IF NOT EXISTS ix_appt_events ON appointments_events (appointment_id, created_at);",
    ),
    (
        "ix_blocks_prof_range",
        "CREATE INDEX IF NOT EXISTS ix_blocks_prof_range ON appointments_blocks (professional_id, starts_at, ends_at);",
    ),
    # Atribucion por pago (2026-09-02)
    *INDICES_PAYMENTS_CASH_SESSION,
    *INDICES_CASH_MOVEMENT_AUTHOR,
    # Sincronizacion de la tienda web por `updated_at` (canal tienda_en_linea).
    *[
        (f"ix_{t}_org_updated",
         f"CREATE INDEX IF NOT EXISTS ix_{t}_org_updated ON {t} (organization_id, updated_at);")
        for t in ("products", "product_variants", "brands", "departments", "product_images")
    ],
]


# Indices unicos que protegen dinero real. Hasta 2026-11-24 solo existian en
# scripts manuales (`migrate_add_sales_client_uuid.py`,
# `migrate_add_unique_pending_return.py`): produccion los tenia, pero una base
# nueva o restaurada arrancaba sin ellos y nadie se enteraba.
# (nombre, que protege, consulta de duplicados, ddl)
INDICES_UNICOS_DE_DINERO = [
    (
        "uq_sales_org_client_uuid",
        "el cobro doble (dos ventas con el mismo client_uuid)",
        """
        SELECT organization_id, client_uuid, COUNT(*) FROM sales_documents
        WHERE client_uuid IS NOT NULL AND deleted_at IS NULL
        GROUP BY organization_id, client_uuid HAVING COUNT(*) > 1
        """,
        """
        CREATE UNIQUE INDEX IF NOT EXISTS uq_sales_org_client_uuid
            ON sales_documents (organization_id, client_uuid)
            WHERE client_uuid IS NOT NULL AND deleted_at IS NULL
        """,
    ),
    (
        "uq_sale_return_pending_per_sale",
        "la devolucion duplicada (dos PENDING de la misma venta)",
        """
        SELECT sale_id, COUNT(*) FROM sale_returns
        WHERE status = 'PENDING' AND deleted_at IS NULL
        GROUP BY sale_id HAVING COUNT(*) > 1
        """,
        """
        CREATE UNIQUE INDEX IF NOT EXISTS uq_sale_return_pending_per_sale
            ON sale_returns (sale_id)
            WHERE status = 'PENDING' AND deleted_at IS NULL
        """,
    ),
]


# Auditoria 2026-09-22, M7: el codigo de barras solo era unico por una consulta
# previa en la app (`barcode_en_uso`), que dos altas simultaneas o un script de
# carga se saltan. Misma regla que esa consulta: variantes vivas de la misma
# organizacion, con codigo. Mismo mecanismo que los de dinero: si la tienda ya
# trae codigos repetidos se avisa en cada arranque y se crea cuando se resuelvan.
INDICE_BARCODE_POR_ORG = "uq_variant_barcode_per_org"
INDICES_UNICOS_DE_CATALOGO = [
    (
        INDICE_BARCODE_POR_ORG,
        "dos productos con el mismo codigo de barras en una tienda",
        """
        SELECT organization_id, barcode, COUNT(*) FROM product_variants
        WHERE barcode IS NOT NULL AND barcode <> '' AND deleted_at IS NULL
        GROUP BY organization_id, barcode HAVING COUNT(*) > 1
        """,
        f"""
        CREATE UNIQUE INDEX IF NOT EXISTS {INDICE_BARCODE_POR_ORG}
            ON product_variants (organization_id, barcode)
            WHERE barcode IS NOT NULL AND barcode <> '' AND deleted_at IS NULL
        """,
    ),
]


def asegurar_indices_unicos_de_dinero(motor, indices=None):
    """Crea los indices unicos de dinero que falten. Nunca tumba el arranque.

    Si la base ya trae duplicados, el `CREATE UNIQUE INDEX` no puede crearse:
    en vez de dejar la tienda sin servicio por un dato viejo, se avisa fuerte
    (print + log) con las filas que estorban y se sigue; el siguiente
    despliegue lo reintenta. Cualquier otro fallo al crearlo se trata igual.
    Cada indice va en su propia transaccion para que uno no arrastre al otro.

    Devuelve los nombres de los indices que NO quedaron creados (para pruebas
    y para el resumen del arranque).
    """
    if indices is None:
        indices = INDICES_UNICOS_DE_DINERO
    pendientes = []
    for nombre, protege, sql_duplicados, ddl in indices:
        try:
            with motor.begin() as conn:
                duplicados = conn.execute(text(sql_duplicados)).fetchall()
                if duplicados:
                    muestra = "; ".join(str(tuple(d)) for d in duplicados[:10])
                    raise RuntimeError(
                        f"{len(duplicados)} grupo(s) duplicados: {muestra}"
                    )
                conn.execute(text(ddl))
            print(f"  ✓ index {nombre} ensured")
        except Exception as exc:  # noqa: BLE001 — el arranque no se cae por esto
            pendientes.append(nombre)
            aviso = (
                f"{nombre} NO se creo ({exc}). Sin el, la base no impide "
                f"{protege}. Resuelve los duplicados y vuelve a desplegar."
            )
            print(f"  ⚠ {aviso}")
            logging.getLogger(__name__).warning("RAILWAY_INIT: %s", aviso)
    return pendientes


def aplicar_migraciones_de_columna(conn, migraciones=None):
    """Aplica los ALTER de columna que falten. Idempotente.

    Se consulta el inspector de SQLAlchemy en vez de `information_schema`
    porque esta misma funcion corre en PostgreSQL (produccion) y en SQLite
    (pruebas y los envoltorios `scripts/migrate_*.py`). Devuelve las columnas
    que efectivamente se crearon, para poder afirmarlo en pruebas.
    """
    if migraciones is None:
        migraciones = COLUMN_MIGRATIONS
    aplicadas = []
    for table, column, ddl in migraciones:
        inspector = inspect(conn)
        if not inspector.has_table(table):
            # create_all() ya la habra creado con la columna incluida si el
            # modelo la declara; no hay nada que ALTERar.
            print(f"  · {table} no existe todavia — {table}.{column} omitida")
            continue
        if column in {c["name"] for c in inspector.get_columns(table)}:
            print(f"  · {table}.{column} already exists")
            continue
        conn.execute(text(ddl))
        conn.commit()
        aplicadas.append(f"{table}.{column}")
        print(f"  ✓ {table}.{column} added")
    return aplicadas


def aplicar_migraciones_de_indice(conn, indices=None):
    """CREATE INDEX IF NOT EXISTS — idempotente en Postgres y en SQLite."""
    if indices is None:
        indices = INDEX_MIGRATIONS
    for name, ddl in indices:
        conn.execute(text(ddl))
        conn.commit()
        print(f"  ✓ index {name} ensured")


def rellenar_payments_cash_session(motor):
    """Relleno historico de `payments.cash_session_id`.

    Hasta la rama que introdujo la columna, el pago se creaba en la misma
    transaccion que la venta, asi que la caja del DOCUMENTO si era la que
    recibio el dinero. Se hereda esa atribucion, nunca se pisa una ya escrita
    y no se inventa sesion donde el documento tampoco la tiene.

    Corre en cada despliegue y es seguro que lo haga: el filtro
    `session_payments_filter` ya trata un pago sin atribucion como perteneciente
    a la sesion de su documento (rama de respaldo), asi que escribirla no mueve
    ningun numero — solo la vuelve explicita. Devuelve (rellenados, pendientes).
    """
    with motor.begin() as conn:
        resultado = conn.execute(text("""
            UPDATE payments
            SET cash_session_id = (
                SELECT s.cash_session_id
                FROM sales_documents s
                WHERE s.id = payments.sales_document_id
            )
            WHERE payments.cash_session_id IS NULL
              AND payments.sales_document_id IS NOT NULL
              AND EXISTS (
                  SELECT 1 FROM sales_documents s
                  WHERE s.id = payments.sales_document_id
                    AND s.cash_session_id IS NOT NULL
              )
        """))
        rellenados = resultado.rowcount
        pendientes = conn.execute(text(
            "SELECT COUNT(*) FROM payments WHERE cash_session_id IS NULL"
        )).scalar()
    return rellenados, pendientes


def asegurar_valores_de_rol(engine) -> int:
    """Agrega al tipo `role` de Postgres los valores del enum `Role` que falten.

    `ADD VALUE` no corre dentro de una transacción → AUTOCOMMIT. Si la base no
    es Postgres o el tipo no existe (columna de texto), no hace nada. Devuelve
    cuántos valores revisó."""
    from sqlalchemy import text
    from app.models.users import Role
    if engine.dialect.name != "postgresql":
        return 0
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        if not conn.execute(text("SELECT 1 FROM pg_type WHERE typname = 'role'")).first():
            print("  RAILWAY_INIT: tipo `role` no encontrado; no se sincronizan roles")
            return 0
        for member in Role:
            conn.execute(text(f"ALTER TYPE role ADD VALUE IF NOT EXISTS '{member.value}'"))
    print(f"  ✓ role enum synced ({len(list(Role))} values)")
    return len(list(Role))


def run_migrations():
    """Run incremental column migrations (idempotent)."""
    print("\n🔄 Running column migrations...")
    from sqlalchemy import text

    # Sync EVERY value of the Python IndustryType enum into the Postgres
    # `industrytype` type. The DB enum was originally created with the legacy
    # taxonomy (incl. DATAXPOS); create_all() never ALTERs an existing type, so
    # renamed/added values — ATLAS_POS itself and the whole ATLAS_ONE_* family —
    # must be backfilled here, otherwise INSERT org with industry_type='ATLAS_POS'
    # raises InvalidTextRepresentation. ADD VALUE cannot run in a txn block → AUTOCOMMIT.
    print("\n  Atlas One — ensuring industrytype enum values…")
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        for member in IndustryType:
            conn.execute(text(
                f"ALTER TYPE industrytype ADD VALUE IF NOT EXISTS '{member.value}'"
            ))
    print(f"  ✓ industrytype enum synced ({len(list(IndustryType))} values)")

    # Mismo caso para `role` (users.role, `create_type=False`): un rol nuevo en
    # el enum de Python —BODEGUERO, 2026-12-03— no existe en el tipo de Postgres
    # hasta agregarlo, y el primer INSERT con ese rol truena. Idempotente.
    asegurar_valores_de_rol(engine)

    # Track 1 — Un pago nunca queda huérfano, pero SÍ puede no tener venta.
    # La version anterior ponia `sales_document_id` en NOT NULL para que ningun
    # pago quedara suelto. Iba demasiado lejos: el modelo documenta desde
    # siempre que un ABONO A CUENTA de un cliente no pertenece a una venta
    # (`app/models/sales.py`, `sales_document_id = ... nullable=True`), y con el
    # NOT NULL puesto `POST /api/customers/{id}/pay` sin documento reventaba con
    # 500 (NotNullViolation) — un saldo a favor no se podia registrar.
    # La garantia se conserva con un CHECK: todo pago apunta a una venta O a un
    # cliente. Lo que se prohibe es el pago sin dueño, que es la evidencia de un
    # checkout a medias que la migracion original queria cazar.
    print("\n  Track 1 — Auditando payments sin venta NI cliente…")
    with engine.begin() as conn:
        orphan_count = conn.execute(text(
            "SELECT count(*) FROM payments "
            "WHERE sales_document_id IS NULL AND customer_id IS NULL"
        )).scalar() or 0
        print(f"  · payments sin dueño detectados: {orphan_count}")
        if orphan_count > 0:
            # Un pago sin venta y sin cliente es EVIDENCIA de dinero recibido:
            # puede venir de un checkout que fallo a medias. Borrarlo en
            # silencio en cada arranque destruye el rastro. Solo se limpia si
            # alguien lo pide con ATLAS_PURGE_ORPHAN_PAYMENTS=1.
            if os.getenv("ATLAS_PURGE_ORPHAN_PAYMENTS", "").strip().lower() in {"1", "true", "yes"}:
                conn.execute(text(
                    "DELETE FROM payments "
                    "WHERE sales_document_id IS NULL AND customer_id IS NULL"
                ))
                print(f"  ✓ {orphan_count} payments sin dueño eliminados (purga explícita)")
            else:
                print(
                    f"  ⚠ {orphan_count} payments sin dueño NO se tocan. Revísalos a mano; "
                    f"para purgarlos usa ATLAS_PURGE_ORPHAN_PAYMENTS=1."
                )
        # Quitar el NOT NULL si quedo puesto por la migracion anterior.
        is_nullable = conn.execute(text(
            "SELECT is_nullable FROM information_schema.columns "
            "WHERE table_name='payments' AND column_name='sales_document_id'"
        )).scalar()
        if is_nullable == 'NO':
            conn.execute(text(
                "ALTER TABLE payments ALTER COLUMN sales_document_id DROP NOT NULL"
            ))
            print("  ✓ payments.sales_document_id vuelve a aceptar NULL (abono a cuenta)")
        else:
            print("  · payments.sales_document_id ya aceptaba NULL")
        # El CHECK solo se puede poner si no hay filas que lo violen; si las
        # hay, el aviso de arriba ya las reporto y se deja para la proxima.
        if orphan_count == 0:
            ya = conn.execute(text(
                "SELECT 1 FROM pg_constraint WHERE conname = 'ck_payments_venta_o_cliente'"
            )).first()
            if not ya:
                conn.execute(text(
                    "ALTER TABLE payments ADD CONSTRAINT ck_payments_venta_o_cliente "
                    "CHECK (sales_document_id IS NOT NULL OR customer_id IS NOT NULL)"
                ))
                print("  ✓ CHECK ck_payments_venta_o_cliente creado")
            else:
                print("  · CHECK ck_payments_venta_o_cliente ya existía")

    with engine.connect() as conn:
        aplicar_migraciones_de_columna(conn, COLUMN_MIGRATIONS)

    # Galeria de la tienda web: una imagen primaria por producto con image_url
    # y sin galeria. Idempotente (solo toca productos sin ninguna imagen).
    from app.modules.products.imagenes import backfill_imagenes
    with SessionLocal() as _db:
        _n = backfill_imagenes(_db)
        _db.commit()
    print(f"  ✓ product_images backfill: {_n} imagen(es) primaria(s) creadas")

    # --- Index migrations (idempotent via CREATE INDEX IF NOT EXISTS) ---
    with engine.connect() as conn:
        aplicar_migraciones_de_indice(conn, INDEX_MIGRATIONS)

    # Partial index — only Postgres supports CREATE INDEX ... WHERE
    if engine.dialect.name == "postgresql":
        with engine.connect() as conn:
            conn.execute(text(
                "CREATE INDEX IF NOT EXISTS ix_appt_resource_range "
                "ON appointments (resource_id, starts_at, ends_at) "
                "WHERE resource_id IS NOT NULL;"
            ))
            conn.commit()
            print("  ✓ index ix_appt_resource_range (partial) ensured")

    # Carrera al abrir caja 2026-09-11 (auditoría Rmazh §5) — una sola sesión
    # ABIERTA por (usuario, sucursal). Parcial: el historial de cortes cerrados
    # acumula muchas filas del mismo par y no debe estorbar.
    #
    # Si la base ya trae duplicados (los que creó la carrera antes de este
    # arreglo) el CREATE UNIQUE fallaría y tumbaría el deploy. Preferimos
    # reportarlos y seguir: el arreglo del endpoint ya impide crear nuevos, y
    # los existentes se resuelven cerrando la sesión sobrante a mano.
    if engine.dialect.name == "postgresql":
        with engine.connect() as conn:
            duplicados = conn.execute(text(
                "SELECT user_id, branch_id, COUNT(*) AS n FROM cash_sessions "
                "WHERE status = 'OPEN' GROUP BY user_id, branch_id HAVING COUNT(*) > 1"
            )).fetchall()
            if duplicados:
                detalle = ", ".join(f"user={d[0]} branch={d[1]} ({d[2]})" for d in duplicados)
                aviso = (
                    f"uq_cash_sessions_open_user_branch NO se crea: hay sesiones "
                    f"abiertas duplicadas — {detalle}. Cierra las sobrantes y vuelve a desplegar."
                )
                print(f"  ⚠ {aviso}")
                # El print se pierde en el scroll del arranque; el warning queda
                # en el log estructurado, que es donde se busca despues.
                logging.getLogger(__name__).warning("RAILWAY_INIT: %s", aviso)
            else:
                conn.execute(text(
                    "CREATE UNIQUE INDEX IF NOT EXISTS uq_cash_sessions_open_user_branch "
                    "ON cash_sessions (user_id, branch_id) "
                    "WHERE status = 'OPEN';"
                ))
                conn.commit()
                print("  ✓ index uq_cash_sessions_open_user_branch (partial) ensured")

    # --- Indices unicos de dinero (cobro doble, devolucion duplicada) ---
    # Avisa y sigue si hay duplicados preexistentes; no tumba el arranque.
    print("\n  Indices unicos de dinero…")
    asegurar_indices_unicos_de_dinero(engine)

    # --- Indice unico del codigo de barras por tienda (mismo mecanismo) ---
    print("\n  Indices unicos de catalogo…")
    asegurar_indices_unicos_de_dinero(engine, INDICES_UNICOS_DE_CATALOGO)

    # --- Backfill: atribucion historica de payments.cash_session_id ---
    # Vive aqui, y no en un script suelto, porque un script suelto no lo corre
    # nadie en un despliegue por push (regla 3 de CLAUDE.md). Repetirlo en cada
    # arranque es seguro: nunca pisa una atribucion ya escrita y solo vuelve
    # explicita la que `session_payments_filter` ya deducia por documento.
    print("\n  Backfill payments.cash_session_id…")
    rellenados, sin_atribucion = rellenar_payments_cash_session(engine)
    print(f"  ✓ payments backfill: {rellenados} rellenados, "
          f"{sin_atribucion} sin atribucion (nulo a proposito)")

    # --- Sprint 2 backfill: cash_sessions.organization_id y employees.organization_id ---
    # Derivado de branches.organization_id. Idempotente (solo filas con NULL).
    print("\n  Backfill organization_id (Sprint 2)…")
    with engine.begin() as conn:
        result_cs = conn.execute(text(
            "UPDATE cash_sessions cs "
            "SET organization_id = b.organization_id "
            "FROM branches b "
            "WHERE cs.branch_id = b.id AND cs.organization_id IS NULL "
            "RETURNING cs.id"
        ))
        cs_count = len(result_cs.fetchall())
        print(f"  ✓ cash_sessions backfill: {cs_count} filas actualizadas")

        result_emp = conn.execute(text(
            "UPDATE employees e "
            "SET organization_id = b.organization_id "
            "FROM branches b "
            "WHERE e.base_branch_id = b.id "
            "AND e.organization_id IS NULL "
            "AND e.base_branch_id IS NOT NULL "
            "RETURNING e.id"
        ))
        emp_count = len(result_emp.fetchall())
        print(f"  ✓ employees backfill: {emp_count} filas actualizadas")

        orphans = conn.execute(text(
            "SELECT COUNT(*) FROM employees WHERE organization_id IS NULL"
        )).scalar()
        if orphans:
            print(f"  ⚠ {orphans} employees sin organization_id (sin base_branch_id) — resolver manual antes de Sprint 9.")

    # Appointments MVP — backfill slug from name for orgs that don't have one.
    # Create UNIQUE INDEX first so concurrent backfills (e.g., two Railway
    # replicas booting) fail-fast with IntegrityError instead of producing
    # silent duplicates after the fact. Base slug is truncated to 60 chars
    # so the "-N" suffix (n < 1000 → up to 4 chars) always fits within 64.
    import re
    print("\n  Backfill organization.slug…")
    with engine.connect() as conn:
        conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ux_organization_slug ON organization (slug);"))
        conn.commit()
    with engine.begin() as conn:
        # Postgres advisory lock to serialize concurrent backfills
        if engine.dialect.name == "postgresql":
            conn.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": 91827364})
        rows = conn.execute(text("SELECT id, name FROM organization WHERE slug IS NULL")).fetchall()
        if not rows:
            print("  ✓ nothing to backfill")
        for org_id, name in rows:
            base = re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")[:60] or f"org-{org_id}"
            cand, n = base, 1
            while conn.execute(text("SELECT 1 FROM organization WHERE slug = :s"), {"s": cand}).scalar():
                n += 1
                cand = f"{base}-{n}"
                if len(cand) > 64:
                    # Should never happen with base ≤ 60 and n < 9999, but safe-guard
                    cand = f"org-{org_id}"
            conn.execute(text("UPDATE organization SET slug = :s WHERE id = :id"), {"s": cand, "id": org_id})
            print(f"    · org {org_id} ('{name}') → slug='{cand}'")
        if rows:
            print(f"  ✓ backfilled {len(rows)} orgs")

    print("✅ Migrations complete")

def should_seed_demo() -> bool:
    """Si se siembran organizaciones demo en este arranque.

    Por omision si, para no alterar el comportamiento historico. En una base
    de produccion con un cliente real se apaga con ATLAS_SEED_DEMO=0: usuarios
    demo con contrasena conocida no tienen nada que hacer junto a datos de un
    negocio que factura.
    """
    valor = os.getenv("ATLAS_SEED_DEMO")
    if valor is None:
        return True
    return valor.strip().lower() not in {"0", "false", "no", "off"}


def superadmin_password() -> str:
    """Contrasena del superadministrador al crear una base desde cero.

    Sale de SUPERADMIN_PASSWORD. Sin esa variable se genera una aleatoria y se
    avisa por consola: el valor historico estaba escrito en este archivo y por
    tanto publicado en el repositorio.
    """
    del_entorno = os.getenv("SUPERADMIN_PASSWORD")
    if del_entorno:
        return del_entorno
    return secrets.token_urlsafe(24)


def create_superadmin(db):
    """Create superadmin user if not exists"""
    print("\n👤 Creating Superadmin...")
    
    # Check if superadmin exists
    existing = db.query(User).filter(User.username == "superadmin").first()
    if existing:
        print("⚠️  Superadmin already exists, skipping...")
        return existing
    
    clave = superadmin_password()
    superadmin = User(
        username="superadmin",
        password_hash=get_password_hash(clave),
        role=Role.ADMINISTRADOR,
        platform_role=PlatformRole.SUPERADMIN,
        is_active=True
    )
    
    db.add(superadmin)
    db.commit()
    db.refresh(superadmin)
    
    print(f"✅ Superadmin created: {superadmin.username}")
    if os.getenv("SUPERADMIN_PASSWORD"):
        print("   Password: la de SUPERADMIN_PASSWORD")
    else:
        print(f"   Password GENERADA (guardala, no se vuelve a mostrar): {clave}")
    return superadmin

def create_rmazh_organization(db):
    """Create Rmazh organization with ATLAS_POS preset"""
    print("\n🏢 Creating Rmazh Organization...")
    
    # Check if organization exists
    existing = db.query(Organization).filter(Organization.name == "Rmazh").first()
    if existing:
        print("⚠️  Rmazh organization already exists, skipping...")
        return existing
    
    rmazh = Organization(
        name="Rmazh",
        industry_type=IndustryType.ATLAS_POS,
        is_active=True,
        plan="Pro",
        status="ACTIVE"
    )
    
    db.add(rmazh)
    db.commit()
    db.refresh(rmazh)
    
    print(f"✅ Organization created: {rmazh.name}")
    print(f"   Industry: {rmazh.industry_type.value}")
    return rmazh

def link_superadmin_to_rmazh(db, superadmin, organization):
    """Link superadmin to Rmazh organization"""
    print("\n🔗 Linking Superadmin to Rmazh...")
    
    # Check if link exists
    existing_link = db.query(UserOrganization).filter(
        UserOrganization.user_id == superadmin.id,
        UserOrganization.organization_id == organization.id
    ).first()
    
    if existing_link:
        print("⚠️  Link already exists, skipping...")
        return
    
    link = UserOrganization(
        user_id=superadmin.id,
        organization_id=organization.id,
        is_active=True
    )
    
    db.add(link)
    db.commit()
    
    print(f"✅ Superadmin linked to {organization.name}")

def initialize_modules(db, organization):
    """Initialize ATLAS_POS modules for organization"""
    print("\n📦 Initializing ATLAS_POS modules...")
    
    from app.models.modules import Module, OrganizationModule
    
    # ATLAS_POS module keys — alineado con scripts/init_presets_v2.py preset
    # canónico (Wave 2: removidos purchasing/fulfillment/documents/
    # sales_pipeline/invoicing/quotes que no son parte del preset Atlas POS).
    atlas_pos_modules = [
        "core", "pos", "cash_management", "inventory", "catalog",
        "branch_catalog_enablement", "returns", "pricing", "promotions",
        "payments", "crm", "reports",
    ]

    modules_created = 0
    for module_key in atlas_pos_modules:
        # Check if module exists in catalog
        module = db.query(Module).filter(Module.key == module_key).first()
        if not module:
            # Create module if doesn't exist
            module = Module(
                key=module_key,
                name=module_key.replace("_", " ").title(),
                description=f"Module for {module_key}"
            )
            db.add(module)
            db.commit()
            db.refresh(module)
        
        # Check if already enabled for org
        org_module = db.query(OrganizationModule).filter(
            OrganizationModule.organization_id == organization.id,
            OrganizationModule.module_key == module.key
        ).first()
        
        if not org_module:
            org_module = OrganizationModule(
                organization_id=organization.id,
                module_key=module.key,
                is_enabled=True
            )
            db.add(org_module)
            modules_created += 1
    
    db.commit()
    print(f"✅ {modules_created} modules initialized for {organization.name}")
    
def initialize_presets(db):
    """Initialize Industry Presets"""
    print("\n📋 Initializing Industry Presets...")
    
    from app.models.modules import IndustryPreset, Module
    
    # ATLAS_POS Preset
    preset_data = {
        "industry_type": "ATLAS_POS",
        "display_name": "Atlas POS Retail",
        "description": "Configuración completa para punto de venta retail con inventario avanzado.",
        "modules": [
            "pos", "inventory", "sales", "customers", "finance", 
            "reports", "users", "branches", "cash_register",
            "products", "categories", "suppliers", "returns",
            "invoicing", "receipts", "dashboard"
        ],
        "is_system": True
    }
    
    existing = db.query(IndustryPreset).filter(IndustryPreset.industry_type == preset_data["industry_type"]).first()
    if not existing:
        preset = IndustryPreset(**preset_data)
        db.add(preset)
        print("✅ Created preset: ATLAS_POS Retail")
    else:
        print("⚠️  Preset ATLAS_POS already exists, skipping...")
        
    db.commit()

def main():
    """Main initialization sequence"""
    print("=" * 60)
    print("🚀 RAILWAY DEPLOYMENT INITIALIZATION")
    print("=" * 60)
    
    try:
        # Initialize database
        init_database()

        # Run incremental migrations
        run_migrations()

        # Create database session
        db = SessionLocal()
        
        try:
            # Step 1: Create Superadmin
            create_superadmin(db)

            # Step 2: Initialize Presets (legacy)
            initialize_presets(db)

            # Step 3: Atlas One presets seed (2026-05-13)
            # Idempotent upsert — adds 6 new modules + Atlas One presets
            # (ATLAS_POS aligerado + ATLAS_ONE_*) + CUSTOM, and retires the
            # legacy DATAXPOS naming (orgs migrated → ATLAS_POS, preset row dropped).
            print("\n🌐 Atlas One — seeding modules & presets...")
            try:
                from scripts.init_presets_v2 import seed_modules_and_presets
                seed_modules_and_presets(db)
                print("✅ Atlas One seed complete")
            except Exception as e:
                print(f"⚠️ Atlas One seed failed (non-fatal): {e}")
                import traceback
                traceback.print_exc()

            # Step 4: Demo organizations + users + sample products (2026-05-14)
            # Idempotent: skip if a demo org already exists by name.
            # Creates 7 orgs (1 per Atlas One preset) with branch HQ, admin
            # user demo_<preset>/demo1234, applied preset, and sample products.
            # Wrapped in try/except so a partial failure does not crash boot.
            if not should_seed_demo():
                print("\n🎭 Atlas One — demo orgs OMITIDAS (ATLAS_SEED_DEMO apagado)")
            else:
                print("\n🎭 Atlas One — seeding demo organizations...")
                try:
                    from scripts.seed_demo_orgs import seed_all as seed_demo_orgs_all
                    seed_demo_orgs_all(db)
                    print("✅ Demo organizations seed complete")
                except Exception as e:
                    print(f"⚠️ Demo orgs seed failed (non-fatal): {e}")
                    import traceback
                    traceback.print_exc()

            print("\n" + "=" * 60)
            print("✅ INITIALIZATION COMPLETE!")
            print("=" * 60)
            print("\n📋 Summary:")
            print(f"   • Superadmin: superadmin")
            print(f"   • Presets: Initialized")
            print("=" * 60)
            
        finally:
            db.close()
            
    except Exception as e:
        print(f"\n❌ ERROR: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)

if __name__ == "__main__":
    main()
