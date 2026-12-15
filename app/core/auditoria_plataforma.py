"""Atlas BOS core/auditoria_plataforma — huella de lo que el personal de
plataforma escribe en organizaciones ajenas (huecos 5 y 9 de docs/RBAC.md §5).

`get_current_active_organization` marca la petición cuando un SUPERADMIN
escribe (POST/PUT/PATCH/DELETE) en una organización donde no tiene membresía
activa, entrando por `X-Organization-ID` o por la cookie `support_org_id`. Este
middleware, al terminar la respuesta, guarda un `PlatformAuditLog`
(`TENANT_WRITE_AS_PLATFORM`) con actor, organización, método, ruta y status.

ASGI puro (como `app/observability/timing.py`) y en su propia sesión: el
renglón queda aunque el handler haya hecho rollback o respondido 4xx/5xx.
Auditar nunca tumba la petición: si falla, solo se registra en el log.
"""
import json
import logging

from starlette.concurrency import run_in_threadpool

from app.core.database import get_db

logger = logging.getLogger("app.auditoria_plataforma")

ACCION = "TENANT_WRITE_AS_PLATFORM"
_METODOS_DE_ESCRITURA = ("POST", "PUT", "PATCH", "DELETE")


def _ruta_con_plantilla(scope) -> str:
    ruta = scope.get("route")
    return getattr(ruta, "path", None) or scope.get("path", "?")


def _guardar(scope, marca: dict, status: int) -> None:
    from app.models.platform import PlatformAuditLog

    # Respeta `dependency_overrides[get_db]` (las pruebas inyectan su sesión).
    app = scope.get("app")
    proveedor = getattr(app, "dependency_overrides", {}).get(get_db, get_db)
    gen = proveedor()
    db = next(gen)
    try:
        db.add(PlatformAuditLog(
            actor_user_id=marca["actor_user_id"],
            action=ACCION,
            entity_type="ORGANIZATION",
            entity_id=str(marca["organization_id"]),
            payload=json.dumps({
                "metodo": scope.get("method"),
                "ruta": _ruta_con_plantilla(scope),
                "path": scope.get("path"),
                "status": status,
                "via": marca.get("via"),
            }, ensure_ascii=False),
        ))
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        gen.close()


class AuditoriaPlataformaMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope.get("method") not in _METODOS_DE_ESCRITURA:
            await self.app(scope, receive, send)
            return

        estado = {"status": 500}  # si nunca responde, queda como fallo

        async def send_wrapper(message):
            if message["type"] == "http.response.start":
                estado["status"] = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            marca = (scope.get("state") or {}).get("escritura_plataforma")
            if marca:
                try:
                    await run_in_threadpool(_guardar, scope, marca, estado["status"])
                except Exception:
                    logger.exception(
                        "No se pudo auditar la escritura de plataforma: %s", marca,
                    )
