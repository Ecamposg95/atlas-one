"""Revisión diaria del corte por adeudo (app/modules/suscripciones/corte.py).

Mismo patrón que `exchange_rate_job`: un `asyncio.Task` del startup. Corre al
arrancar y cada día a las 06:00 de México. Apagado en SQLite (tests, dev) y con
`ATLAS_CORTE_JOB=off`. La revisión es idempotente: repetirla no duplica cargos.
"""
from __future__ import annotations

import asyncio
import logging
import os
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from app.core.database import SQLALCHEMY_DATABASE_URL, SessionLocal

logger = logging.getLogger(__name__)

_IS_SQLITE = "sqlite" in (SQLALCHEMY_DATABASE_URL or "")
TZ_MX = ZoneInfo("America/Mexico_City")
HORA_CORRIDA = time(6, 0)

_job_task: "asyncio.Task | None" = None


def segundos_hasta_la_proxima_corrida(ahora: datetime) -> float:
    local = ahora.astimezone(TZ_MX)
    objetivo = local.replace(hour=HORA_CORRIDA.hour, minute=HORA_CORRIDA.minute, second=0, microsecond=0)
    if objetivo <= local:
        objetivo += timedelta(days=1)
    return (objetivo - local).total_seconds()


def correr_revision() -> None:
    """Una corrida con su propia sesión. NO lanza: un fallo se queda en el log."""
    from app.modules.suscripciones import corte

    db = SessionLocal()
    try:
        res = corte.revision_diaria(db)
        db.commit()
        logger.info(
            "CORTE_OK cargos=%s suspendidas=%s por_suspender=%s en_gracia=%s en_prorroga=%s avisos=%s",
            res.cargos_generados, res.suspendidas, res.por_suspender, res.en_gracia, res.en_prorroga, res.avisos,
        )
    except Exception:  # noqa: BLE001
        db.rollback()
        logger.exception("CORTE_FALLO")
    finally:
        db.close()


async def _job_loop():
    logger.info("Corte job started (revisión diaria de adeudos)")
    while True:
        try:
            await asyncio.to_thread(correr_revision)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            logger.exception("Corte job tick failed")
        await asyncio.sleep(segundos_hasta_la_proxima_corrida(datetime.now(TZ_MX)))


def start_corte_job():
    global _job_task
    if _IS_SQLITE:
        logger.info("Corte job disabled (SQLite backend)")
        return None
    if os.getenv("ATLAS_CORTE_JOB", "").strip().lower() in ("off", "0", "false", "no"):
        logger.info("Corte job disabled (ATLAS_CORTE_JOB=off)")
        return None
    if _job_task and not _job_task.done():
        return _job_task
    _job_task = asyncio.create_task(_job_loop())
    return _job_task


async def stop_corte_job():
    global _job_task
    if _job_task and not _job_task.done():
        _job_task.cancel()
        try:
            await _job_task
        except asyncio.CancelledError:
            pass
    _job_task = None
