from fastapi import FastAPI, Request, Depends, status
from fastapi.exceptions import RequestValidationError
from fastapi.encoders import jsonable_encoder
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from app.core.database import get_db
from fastapi.staticfiles import StaticFiles
from fastapi.responses import JSONResponse, RedirectResponse, FileResponse
from fastapi.middleware.cors import CORSMiddleware
from datetime import datetime, timezone
from app.modules.platform.dependencies import require_platform_admin
from app.core.database import engine
from app.models import Base
from app.routers import (
    auth, users, branches, products,
    inventory, sales, cash, customers, reports, reports_valuacion, reports_inicio,
    printer, returns, quotes, organization, hr, portal, logistics,
    platform, transfers, purchases, expenses, branch,
    announcements,
)
from app.subscribers.abasto import setup_abasto_subscribers

import os
import sys
import json
import logging

# LOG_JSON=true: cada línea de log sale como JSON de un campo por nivel en
# vez de texto plano, para que Railway pueda filtrar por campo (ej. `org`,
# `branch`, `slow` de app/observability/timing.py). record.atlas (dict) se
# sube al primer nivel del payload — lo pone TimingMiddleware via `extra`.
LOG_JSON = os.getenv("LOG_JSON", "false").lower() == "true"


class _JsonLogFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "time": self.formatTime(record),
        }
        extra = getattr(record, "atlas", None)
        if isinstance(extra, dict):
            payload.update(extra)
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False)


# Logging básico hacia stderr — garantiza que los tracebacks lleguen a docker logs
# incluso cuando uvicorn corre en worker spawn (reload mode). Idempotente.
if not logging.getLogger().handlers:
    logging.basicConfig(
        level=os.getenv("LOG_LEVEL", "INFO"),
        stream=sys.stderr,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        force=True,
    )
    if LOG_JSON:
        for _h in logging.getLogger().handlers:
            _h.setFormatter(_JsonLogFormatter())

# 1.5 USERS BOOTSTRAP
if os.getenv("INIT_USERS_ON_BOOT") == "true":
    try:
        print("Bootstrapping users (INIT_USERS_ON_BOOT=true)...")
        from scripts.init_users import init_users
        init_users()
    except Exception as e:
        print(f"Error bootstrapping users: {e}")

app = FastAPI(
    title="Atlas ERP & POS",
    description="Sistema robusto de administración de recursos y punto de venta",
    version="2.0.0"
)

@app.on_event("startup")
async def startup_event():
    setup_abasto_subscribers()
    # Disponibilidad web (canal tienda_en_linea): listener before_flush global.
    # Ya lo registra app/models/__init__.py (cubre scripts); esto es idempotente.
    # Sale sin consultar nada en orgs sin el módulo.
    from app.services.canal_disponibilidad import registrar_listener
    registrar_listener()
    from app.core.database import SessionLocal
    from app.services.capabilities_service import seed_global_modules
    from app.modules.cargas.proceso import recuperar_cargas_colgadas
    db = SessionLocal()
    try:
        seed_global_modules(db)
        # Lecturas de cargas que un reinicio dejó a medias: quedan en `error`
        # para que el usuario las reintente. En un proceso recién arrancado
        # ninguna sigue viva, así que se marcan todas (minutos=0).
        try:
            recuperar_cargas_colgadas(db, minutos=0)
        except Exception:
            db.rollback()
            logging.getLogger(__name__).exception("No se pudieron recuperar las cargas colgadas")
    finally:
        db.close()
    # Worker del outbox transaccional: reintenta la entrega de eventos que la
    # entrega inmediata no cerró (fallo de handler, caída del proceso). No-op en SQLite.
    from app.core.outbox import start_outbox_worker
    start_outbox_worker()
    # FIX de Banxico para el equivalente en dolares del POS. No-op en SQLite y
    # sin BANXICO_TOKEN (ver el docstring del modulo).
    from app.core.exchange_rate_job import start_exchange_rate_job
    start_exchange_rate_job()
    # Corte por adeudo: cargos del periodo y tiendas que pasaron la gracia.
    # No-op en SQLite y con ATLAS_CORTE_JOB=off.
    from app.core.corte_job import start_corte_job
    start_corte_job()


@app.on_event("shutdown")
async def shutdown_event():
    from app.core.outbox import stop_outbox_worker
    await stop_outbox_worker()
    from app.core.exchange_rate_job import stop_exchange_rate_job
    await stop_exchange_rate_job()
    from app.core.corte_job import stop_corte_job
    await stop_corte_job()


# ── Middleware ────────────────────────────────────────────────────────────────
from fastapi.middleware.trustedhost import TrustedHostMiddleware

# El "*" comodín anulaba por completo TrustedHostMiddleware. Se listan los hosts
# reales: Railway (healthcheck + subdominio del servicio) y los dominios propios
# (incluye el destino del corte a app.atlasone.com.mx). Extensible por env sin
# tocar código.
_EXTRA_HOSTS = [h.strip() for h in os.getenv("ALLOWED_HOSTS", "").split(",") if h.strip()]
app.add_middleware(
    TrustedHostMiddleware,
    allowed_hosts=[
        "healthcheck.railway.app",
        "*.up.railway.app",
        "atlasone.com.mx",
        "*.atlasone.com.mx",
        "localhost",
        "127.0.0.1",
        *_EXTRA_HOSTS,
    ],
)

# Duración de cada petición en el log (org, sucursal y usuario incluidos).
# ASGI puro a propósito: BaseHTTPMiddleware puede impedir que corra el
# `finally: db.close()` de `get_db()` si el cliente se desconecta a media
# request (terminales POS en redes inestables) — ver el detalle en
# app/observability/timing.py.
from app.observability.timing import TimingMiddleware
app.add_middleware(TimingMiddleware)

# Huella de las escrituras de un SUPERADMIN en organizaciones donde no es
# miembro (huecos 5 y 9 de docs/RBAC.md §5). ASGI puro por la misma razón.
from app.core.auditoria_plataforma import AuditoriaPlataformaMiddleware
app.add_middleware(AuditoriaPlataformaMiddleware)

# allow_credentials=False: la sesión viaja en el header Authorization (token en
# localStorage), no en cookies. Con credentials=True + allow_origins=["*"],
# Starlette reflejaba cualquier Origin — superficie innecesaria para una API de
# token en header servida en el mismo origen que su SPA.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ── Healthcheck & PWA ─────────────────────────────────────────────────────────
@app.get("/health", include_in_schema=False)
def health_check():
    return {"status": "ok"}

@app.get("/manifest.json", include_in_schema=False)
def pwa_manifest():
    return FileResponse("app/static/manifest.json", media_type="application/manifest+json")

@app.get("/sw.js", include_in_schema=False)
def pwa_sw():
    return FileResponse("app/static/sw.js", media_type="application/javascript")

# Timezone
try:
    from zoneinfo import ZoneInfo
except ImportError:
    from backports.zoneinfo import ZoneInfo

MX_TZ = ZoneInfo("America/Mexico_City")

# ── Static files ──────────────────────────────────────────────────────────────
@app.middleware("http")
async def static_cache_headers(request: Request, call_next):
    response = await call_next(request)
    if request.url.path.startswith("/static/"):
        if request.url.path.endswith((".js", ".css")):
            response.headers["Cache-Control"] = "public, max-age=3600, must-revalidate"
        elif request.url.path.endswith((".png", ".jpg", ".jpeg", ".webp", ".svg", ".ico")):
            response.headers["Cache-Control"] = "public, max-age=604800"
        else:
            response.headers["Cache-Control"] = "public, max-age=3600"
    return response

app.mount("/static", StaticFiles(directory="app/static"), name="static")

import os as _os
_REACT_DIST = "frontend/dist"
if _os.path.isdir(_REACT_DIST):
    app.mount("/assets", StaticFiles(directory=f"{_REACT_DIST}/assets"), name="react-assets")


# ── API Routers ───────────────────────────────────────────────────────────────
app.include_router(auth.router,             prefix="/api/auth",             tags=["Autenticación"])
app.include_router(organization.router,     prefix="/api/organization",     tags=["Organización"])
app.include_router(users.router,            prefix="/api/users",            tags=["Usuarios"])
app.include_router(branches.router,         prefix="/api/branches",         tags=["Sucursales"])
# `departments_router` y `brands_router` viven en products.py (Fase A cleanup).
# Mantenemos los prefixes históricos /api/departments y /api/brands para no
# romper al frontend.
app.include_router(products.departments_router, prefix="/api/departments", tags=["Departamentos"])
app.include_router(products.brands_router,      prefix="/api/brands",      tags=["Marcas"])
app.include_router(products.router,         prefix="/api/products",         tags=["Catálogo"])
app.include_router(inventory.router,        prefix="/api/inventory",        tags=["Inventario"])
app.include_router(sales.router,            prefix="/api/sales",            tags=["Ventas"])
app.include_router(cash.router,             prefix="/api/cash",             tags=["Caja"])
app.include_router(returns.router,          prefix="/api/returns",          tags=["Devoluciones"])
app.include_router(quotes.router,           prefix="/api/quotes",           tags=["Cotizaciones"])
# Antes del router de clientes: sus rutas fijas (`/campos`, `/seguimiento`) no
# deben caer en `/{customer_id}`.
from app.modules.customers.router_crm import router as customers_crm_router
app.include_router(customers_crm_router,    prefix="/api/customers",        tags=["Clientes"])
app.include_router(customers.router,        prefix="/api/customers",        tags=["Clientes"])
from app.routers import vales as vales_router
app.include_router(vales_router.router,     prefix="/api/vales",            tags=["Vales de tienda"])
# documents.router eliminado en Sprint 4: estaba broken (template pdf/statement.html
# nunca existió + import faltante de datetime). PDF de estados de cuenta se genera
# via app/modules/customers/router.py (GET /{customer_id}/pdf-statement) →
# app/modules/customers/statement_pdf.generate_account_statement_pdf (fpdf2).
app.include_router(reports.router,          prefix="/api/reports",          tags=["Reportes"])
app.include_router(reports_valuacion.router, prefix="/api/reports", tags=["Reportes"])
app.include_router(reports_inicio.router,   prefix="/api/reports", tags=["Reportes"])
app.include_router(printer.router,          prefix="/api/printer",          tags=["Impresora"])
app.include_router(hr.router,               prefix="/api/hr",               tags=["RRHH"])
app.include_router(portal.router,           prefix="/api/portal",           tags=["Portal"])
app.include_router(logistics.router,        prefix="/api/logistics",        tags=["Logística"])
app.include_router(platform.router,         prefix="/api/platform",         tags=["Platform"])
# Consumidor del inquilino: el paquete /api/platform/* esta detras de
# require_platform_admin, asi que los avisos necesitan su propia ruta de lectura.
app.include_router(announcements.router,    prefix="/api/announcements",    tags=["Avisos"])
app.include_router(transfers.router,        prefix="/api/transfers",        tags=["Transferencias"])
# `capabilities_router` vive en organization.py (Fase A cleanup). Mantiene
# el prefix histórico /api/org/capabilities para no romper al frontend.
app.include_router(organization.capabilities_router, prefix="/api/org/capabilities", tags=["Capacidades"])
app.include_router(purchases.router,        prefix="/api/purchases",        tags=["Compras"])
app.include_router(expenses.router,         prefix="/api/expenses",         tags=["Gastos"])
app.include_router(branch.router,           prefix="/api/branch",           tags=["Branch"])

from app.routers import setup
app.include_router(setup.router, prefix="/api/setup", tags=["Setup"])

# ─── Atlas One stub modules (2026-05-14) ────────────────────────────
# Beta scaffolds exposing only /health. Real endpoints will be added
# when each module is built out per docs/modules/MODULE_GUIDE.md.
from app.modules.appointments.router import router as appointments_router
from app.modules.commissions.router  import router as commissions_router
from app.modules.memberships.router  import router as memberships_router
from app.modules.recipes.router      import router as recipes_router
from app.modules.ai.router           import router as ai_router
from app.modules.purchasing.router   import router as purchasing_router
# Gastro modules (2026-06-22) — Mesas, Cocina/KDS, Recetas
from app.modules.tables.router       import router as tables_router
from app.modules.bar.router          import router as bar_router
from app.modules.kitchen.router      import router as kitchen_router
# Etiquetas (2026-09-22) — ZPL para la Zebra; el agente local imprime
from app.modules.labels.router       import router as labels_router
# Centro de impresión (2026-12-11) — impresoras y papel por computadora
from app.modules.impresion.router    import router as impresion_router
# Conteo físico con escáner (2026-10-22) — sesiones por departamento, solo reporte
from app.modules.conteos.router      import router as conteos_router
from app.modules.bodegas.router      import router as bodegas_router
# Cargar mercancía con IA (2026-11-14) — PDF/planilla → plan → catálogo
from app.modules.cargas.router       import router as cargas_router
# Canal «Tienda en línea» (2026-11) — configuración del canal
from app.modules.canal.config_router import router as canal_config_router
from app.modules.canal.leads_router import router as canal_leads_router
from app.modules.canal.reporte_router import router as canal_reporte_router

app.include_router(appointments_router, prefix="/api/appointments", tags=["Agenda"])

from app.modules.appointments.portal_router import router as appointments_portal_router

app.include_router(
    appointments_portal_router,
    prefix="/api/portal/booking",
    tags=["Portal: Booking (público)"],
)
app.include_router(commissions_router,  prefix="/api/commissions",  tags=["Comisiones (Beta)"])
app.include_router(memberships_router,  prefix="/api/memberships",  tags=["Membresías (Beta)"])
app.include_router(recipes_router,      prefix="/api/recipes",      tags=["Recetas (Beta)"])
app.include_router(ai_router,           prefix="/api/ai",           tags=["IA (Beta)"])
app.include_router(purchasing_router,   prefix="/api/purchasing",   tags=["Compras (Beta)"])
app.include_router(tables_router,       prefix="/api/tables",       tags=["Mesas"])
app.include_router(bar_router,          prefix="/api/bar",          tags=["Bar líquido"])
app.include_router(kitchen_router,      prefix="/api/kitchen",      tags=["Cocina / KDS"])
app.include_router(labels_router,       prefix="/api/labels",       tags=["Etiquetas"])
app.include_router(impresion_router,    prefix="/api/impresion",    tags=["Impresión"])
app.include_router(conteos_router,      prefix="/api/inventory/counts", tags=["Conteos"])
app.include_router(bodegas_router,      prefix="/api/bodegas",      tags=["Bodegas"])
app.include_router(cargas_router,       prefix="/api/cargas",       tags=["Cargas de mercancía"])
app.include_router(canal_config_router, prefix="/api/canal",        tags=["Canal tienda en línea"])
# Cobro de suscripciones (megaplan F3): lo que Atlas le cobra a cada tienda.
# Plataforma registra a mano; la tienda (admin/dueño) solo lee lo suyo.
from app.modules.suscripciones.router import (
    plataforma_router as suscripciones_plataforma_router,
    tienda_router as suscripciones_tienda_router,
)
app.include_router(suscripciones_plataforma_router, prefix="/api/platform", tags=["Suscripciones (plataforma)"])
app.include_router(suscripciones_tienda_router, prefix="/api/suscripcion", tags=["Suscripción"])
# API de catálogo de solo lectura para la tienda externa (llave de servidor, sin CORS)
from app.modules.canal.router import router as canal_api_router
app.include_router(canal_api_router,    prefix="/api/channel/v1",   tags=["Canal API v1"])
app.include_router(canal_leads_router,  prefix="/api/channel/v1",   tags=["Canal tienda en línea"])
# API del agente: administración por llave de servidor (scopes admin:read, branches:write)
from app.modules.agente_api.router import router as agente_api_router
app.include_router(agente_api_router,   prefix="/api/agente/v1",    tags=["API del agente v1"])
app.include_router(canal_reporte_router, prefix="/api/reports",     tags=["Reportes"])
# daxpos.router eliminado en Sprint 3 (tech-debt roadmap).
# Sus 15 rutas SSR fueron desactivadas: las que coinciden con rutas React
# caen al catch-all de la SPA; las que necesitan cambio de destino están
# listadas en la sección "Redirects legacy" más abajo.

# Alias de compatibilidad para departamentos (URLs históricas).
# El handler canonical vive en products.list_departments — aquí lo
# re-exportamos bajo prefijos legacy para no romper llamadas viejas.
from app.core.security import get_current_user as _gcu_for_alias
from app.core.tenant_context import get_current_active_organization as _gcao_for_alias
from app.routers.products import list_departments as _list_departments_canonical

@app.get("/api/products/departments",   tags=["Departamentos"], include_in_schema=False)
@app.get("/api/productos/departaments", tags=["Departamentos"], include_in_schema=False)
@app.get("/api/productos/departamentos",tags=["Departamentos"], include_in_schema=False)
def departments_alias(
    db: Session = Depends(get_db),
    current_user = Depends(_gcu_for_alias),
    org_id: int = Depends(_gcao_for_alias),
):
    return _list_departments_canonical(db=db, current_user=current_user, org_id=org_id)

# ── Redirects legacy ──────────────────────────────────────────────────────────
@app.get("/command-center", include_in_schema=False)
async def command_center_redirect():
    return RedirectResponse(url="/hq/operations", status_code=302)

@app.get("/hq/reports", include_in_schema=False)
async def hq_reports_redirect():
    return RedirectResponse(url="/hq/reports-hub", status_code=302)

@app.get("/pos/inbox", include_in_schema=False)
async def pos_inbox_redirect():
    return RedirectResponse(url="/pos", status_code=302)

@app.get("/portal/dashboard", include_in_schema=False)
async def portal_dashboard_redirect():
    return RedirectResponse(url="/portal", status_code=302)

@app.get("/branches", include_in_schema=False)
async def branches_redirect():
    return RedirectResponse(url="/configuracion?tab=sucursales", status_code=302)

@app.get("/home", include_in_schema=False)
async def home_redirect():
    return RedirectResponse(url="/atlas-pos", status_code=302)

@app.get("/sales/light", include_in_schema=False)
async def sales_light_redirect():
    return RedirectResponse(url="/sales", status_code=302)

@app.get("/boxes-old", include_in_schema=False)
async def boxes_old_redirect():
    return RedirectResponse(url="/boxes", status_code=302)

# Sprint 3 — rescate de un redirect que estaba en daxpos.py antes de su deprecación.
# /boxes redirige al tab de empaques en /brands (UX consolidada).
@app.get("/boxes", include_in_schema=False)
async def boxes_redirect():
    return RedirectResponse(url="/brands?tab=empaques", status_code=302)

# ── Platform support context cookies (usados por impersonation) ───────────────
# Antes no pedían sesión: cualquiera podía plantarse la cookie. Ahora solo el
# personal de plataforma (SUPERADMIN o SUPPORT), y el lector
# (`app/core/tenant_context.py`) la ignora si quien la trae no lo es.
# Entrar y salir del contexto de soporte queda en la bitácora de plataforma
# (fase 2, 2026-12-14): antes no dejaba rastro de quién miró qué tienda.
@app.post("/api/platform/set-support-context")
def set_support_context(request: Request, payload: dict, _staff=Depends(require_platform_admin),
                        db=Depends(get_db)):
    from app.models.organization import Organization
    from app.routers.platform._shared import _audit
    try:
        org_id = int(payload.get("organization_id"))
    except (TypeError, ValueError):
        return JSONResponse(status_code=400, content={"detail": "organization_id debe ser un número"})
    if db.get(Organization, org_id) is None:
        return JSONResponse(status_code=404, content={"detail": "La organización no existe"})
    motivo = str(payload.get("reason") or "")[:500] or None
    _audit(db, _staff.id, "SUPPORT_CONTEXT_SET", "ORGANIZATION", org_id,
           json.dumps({"reason": motivo}))
    db.commit()
    response = JSONResponse({"status": "ok"})
    from app.core.security.cookies import cookie_segura
    response.set_cookie(key="support_org_id", value=str(org_id), httponly=True, max_age=14400,
                        secure=cookie_segura(request))
    return response

@app.post("/api/platform/clear-support-context")
def clear_support_context(request: Request, _staff=Depends(require_platform_admin), db=Depends(get_db)):
    from app.routers.platform._shared import _audit
    _audit(db, _staff.id, "SUPPORT_CONTEXT_CLEAR", "ORGANIZATION",
           request.cookies.get("support_org_id") or "")
    db.commit()
    response = JSONResponse({"status": "ok"})
    response.delete_cookie("support_org_id")
    return response

# ── Error handlers ────────────────────────────────────────────────────────────
@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    """Registra QUE campo rechazo un 422, y devuelve la respuesta de siempre.

    Sin esto, un 422 solo aparece como `POST /api/products/ 422` y no hay forma
    de saber que le fallo al usuario sin reproducirlo a ciegas. Paso justo eso
    con un producto que un dueño no podia dar de alta.

    Se registran los NOMBRES de los campos y el motivo, NUNCA los valores: un
    payload de producto o de venta lleva datos del negocio.
    """
    campos = "; ".join(
        f"{'.'.join(str(x) for x in e.get('loc', [])[1:]) or '(cuerpo)'}: {e.get('msg', '')}"
        for e in exc.errors()
    )
    logging.getLogger("app.errors").warning(
        "VALIDATION_ERROR: %s %s -> %s",
        request.method, request.url.path, campos or "(sin detalle)",
    )
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        content=jsonable_encoder({"detail": exc.errors()}),
    )


@app.exception_handler(404)
async def not_found_handler(request: Request, exc):
    if request.url.path.startswith("/api/"):
        detail = getattr(exc, "detail", "Recurso no encontrado")
        return JSONResponse(status_code=404, content={"detail": detail})
    # Para rutas de navegador — React Router maneja el 404 client-side
    _REACT_INDEX = "frontend/dist/index.html"
    if _os.path.isfile(_REACT_INDEX):
        return FileResponse(_REACT_INDEX)
    return JSONResponse(status_code=404, content={"detail": "Not found"})

@app.exception_handler(401)
async def unauthorized_handler(request: Request, exc):
    # El motivo viaja (sesión cerrada, código incorrecto, clave mala): antes
    # todo 401 decía "No autenticado" y la pantalla no podía explicar nada.
    detail = getattr(exc, "detail", None) or "No autenticado"
    headers = getattr(exc, "headers", None)
    return JSONResponse(status_code=401, content={"detail": detail}, headers=headers)

@app.exception_handler(403)
async def forbidden_handler(request: Request, exc):
    detail = getattr(exc, "detail", "No autorizado")
    if request.url.path.startswith("/api/") or request.url.path.startswith("/platform/"):
        # Las cabeceras viajan: `X-Atlas-Bloqueo` distingue la tienda
        # suspendida de un 403 cualquiera (app/services/suspension.py).
        return JSONResponse(status_code=403, content={"detail": detail},
                            headers=getattr(exc, "headers", None))
    _REACT_INDEX = "frontend/dist/index.html"
    if _os.path.isfile(_REACT_INDEX):
        return FileResponse(_REACT_INDEX)
    return JSONResponse(status_code=403, content={"detail": detail})


@app.exception_handler(IntegrityError)
async def integridad_handler(request: Request, exc: IntegrityError):
    # El índice único del código de barras (`railway_init.py`, M7) es la red
    # bajo `validar_barcode_libre`: si dos altas simultáneas pasan la consulta
    # previa, la segunda choca aquí. Eso es un 409 que la pantalla sabe
    # mostrar, no un 500. Cualquier otro choque sigue el camino del 500.
    if "uq_variant_barcode_per_org" in str(getattr(exc, "orig", exc)):
        return JSONResponse(
            status_code=409,
            content={"detail": "Ese código de barras ya lo tiene otro producto de la tienda."},
        )
    return await unhandled_exception_handler(request, exc)


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    # Log con traceback completo para que docker logs capture el error real.
    # El texto de la excepción (SQL, datos) se queda en el log; al cliente solo
    # le llega un código para buscarlo (auditoría 2026-12-09).
    import uuid as _uuid
    error_id = _uuid.uuid4().hex[:12]
    logging.getLogger("app.errors").exception(
        "Unhandled exception error_id=%s on %s %s: %s",
        error_id, request.method, request.url.path, exc,
    )
    return JSONResponse(
        status_code=500,
        content={"detail": f"Error interno del servidor (código {error_id}).", "error_id": error_id},
    )

# ── React SPA catch-all ───────────────────────────────────────────────────────
_REACT_INDEX = "frontend/dist/index.html"

@app.get("/{full_path:path}", include_in_schema=False)
async def serve_react_app(full_path: str):
    # No servir SPA para rutas /api/* — evita que el catch-all intercepte
    # sub-rutas API con trailing slash antes del redirect de FastAPI
    if full_path.startswith("api/"):
        return JSONResponse(status_code=404, content={"detail": "Not found"})
    if _os.path.isfile(_REACT_INDEX):
        return FileResponse(_REACT_INDEX, headers={"Cache-Control": "no-cache, no-store, must-revalidate"})
    return JSONResponse(
        status_code=404,
        content={"detail": f"Route /{full_path} not found and React build is not available"}
    )
