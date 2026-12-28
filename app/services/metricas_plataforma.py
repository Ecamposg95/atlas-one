"""Ventas vistas desde la plataforma (todas las organizaciones).

La regla es la misma que la de los reportes de cada tienda
(`app/services/metricas_ventas.py`); aquí solo cambia el ámbito:

- **Qué cuenta como venta:** `filtro_venta_reconocida` (cobrada o fiada a un
  cliente; ni cotizaciones, ni pedidos, ni tickets pendientes sin cliente, ni
  cancelados).
- **Importe:** el original del ticket (`total_original`); las devoluciones
  aprobadas se restan el día en que se aprobaron.
- **Día:** el de México (`America/Mexico_City`). Antes la plataforma cortaba el
  día a la medianoche UTC (las 18:00 en México): la venta de la tarde quedaba
  en el día siguiente.

Antes de 2026-12-15 cada pantalla de plataforma tenía su propia definición
(«todo lo que no está cancelado», que sumaba cotizaciones y pedidos), así que
el tablero, la salud de las tiendas y las alertas no cuadraban con el reporte
que ve el dueño. Si una pantalla de plataforma necesita ventas, sale de aquí.

Los filtros de fecha van como rango UTC sobre `created_at` (usa el índice); el
agrupado por día o por hora usa la hora de México (`mx`/`dia_mx`).
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from typing import Dict, Optional, Tuple

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models import SaleReturn, SalesDocument
from app.services.cash_reconciliation import filtro_venta_reconocida
from app.services.metricas_ventas import MX, Periodo, dia_mx, hoy_mx, mx, total_original

RANGOS = ("7d", "30d", "90d", "ytd")
_DIAS = {"7d": 7, "30d": 30, "90d": 90}

__all__ = [
    "RANGOS", "Periodo", "hoy_mx", "mx", "dia_mx",
    "rango_valido", "periodo_de_rango", "periodo_ultimos", "limites_utc",
    "filtros_venta", "filtros_devolucion",
    "neta_por_dia", "neta_por_org", "neta_por_sucursal", "neta_total",
]


def rango_valido(clave: Optional[str]) -> str:
    return clave if clave in RANGOS else "30d"


def periodo_de_rango(clave: Optional[str], hoy: Optional[date] = None) -> Periodo:
    """'7d' = hoy y los 6 días anteriores (7 días de México), 'ytd' = desde el 1 de enero."""
    hoy = hoy or hoy_mx()
    clave = rango_valido(clave)
    if clave == "ytd":
        return Periodo(date(hoy.year, 1, 1), hoy)
    return Periodo(hoy - timedelta(days=_DIAS[clave] - 1), hoy)


def periodo_ultimos(dias: int, hoy: Optional[date] = None) -> Periodo:
    hoy = hoy or hoy_mx()
    return Periodo(hoy - timedelta(days=max(1, dias) - 1), hoy)


def limites_utc(periodo: Periodo) -> Tuple[datetime, datetime]:
    """[inicio, fin) en UTC: medianoche de México del primer día y del día siguiente al último."""
    a = datetime.combine(periodo.inicio, time.min, tzinfo=MX).astimezone(timezone.utc)
    b = datetime.combine(periodo.fin + timedelta(days=1), time.min, tzinfo=MX).astimezone(timezone.utc)
    return a, b


def filtros_venta(periodo: Optional[Periodo] = None) -> list:
    f = [filtro_venta_reconocida()]
    if periodo is not None:
        a, b = limites_utc(periodo)
        f += [SalesDocument.created_at >= a, SalesDocument.created_at < b]
    return f


def filtros_devolucion(periodo: Optional[Periodo] = None) -> list:
    f = [SaleReturn.status == "APPROVED"]
    if periodo is not None:
        a, b = limites_utc(periodo)
        f += [SaleReturn.created_at >= a, SaleReturn.created_at < b]
    return f


def _d(v) -> date:
    """`date(...)` llega como date en Postgres y como texto en SQLite."""
    return v if isinstance(v, date) else date.fromisoformat(str(v)[:10])


def _neta_agrupada(db: Session, periodo: Optional[Periodo], col_venta, col_dev, conv=lambda x: x,
                   extra_venta=(), extra_dev=()) -> Dict:
    ventas = {
        conv(r.k): (float(r.total or 0), int(r.n or 0))
        for r in db.query(col_venta.label("k"),
                          func.coalesce(func.sum(total_original()), 0).label("total"),
                          func.count(SalesDocument.id).label("n"))
        .filter(*filtros_venta(periodo), *extra_venta).group_by(col_venta).all()
    }
    devs = {
        conv(r.k): float(r.total or 0)
        for r in db.query(col_dev.label("k"),
                          func.coalesce(func.sum(SaleReturn.total_refunded), 0).label("total"))
        .filter(*filtros_devolucion(periodo), *extra_dev).group_by(col_dev).all()
    }
    salida = {}
    for k in set(ventas) | set(devs):
        bruta, n = ventas.get(k, (0.0, 0))
        salida[k] = (round(bruta - devs.get(k, 0.0), 2), n)
    return salida


def neta_por_dia(db: Session, periodo: Periodo, org_id: Optional[int] = None) -> Dict[date, Tuple[float, int]]:
    """{día de México: (venta neta, tickets)}; los días sin movimiento no aparecen."""
    ev = (SalesDocument.organization_id == org_id,) if org_id is not None else ()
    ed = (SaleReturn.organization_id == org_id,) if org_id is not None else ()
    return _neta_agrupada(db, periodo, dia_mx(SalesDocument.created_at), dia_mx(SaleReturn.created_at),
                          conv=_d, extra_venta=ev, extra_dev=ed)


def neta_por_org(db: Session, periodo: Optional[Periodo]) -> Dict[int, Tuple[float, int]]:
    """{organization_id: (venta neta, tickets)}. Sin periodo = toda la historia."""
    return _neta_agrupada(db, periodo, SalesDocument.organization_id, SaleReturn.organization_id)


def neta_por_sucursal(db: Session, periodo: Optional[Periodo]) -> Dict[int, Tuple[float, int]]:
    return _neta_agrupada(db, periodo, SalesDocument.branch_id, SaleReturn.branch_id)


def neta_total(db: Session, periodo: Periodo) -> Tuple[float, int]:
    por_org = neta_por_org(db, periodo)
    return (round(sum(v[0] for v in por_org.values()), 2), sum(v[1] for v in por_org.values()))


def neta_por_org_y_dia(db: Session, periodo: Periodo) -> Dict[Tuple[int, date], float]:
    """{(organization_id, día de México): venta neta}; sin movimiento, no aparece."""
    dv, dd = dia_mx(SalesDocument.created_at), dia_mx(SaleReturn.created_at)
    salida: Dict[Tuple[int, date], float] = {}
    for r in (db.query(SalesDocument.organization_id.label("o"), dv.label("d"),
                       func.coalesce(func.sum(total_original()), 0).label("importe"))
              .filter(*filtros_venta(periodo)).group_by(SalesDocument.organization_id, dv).all()):
        salida[(r.o, _d(r.d))] = float(r.importe or 0)
    for r in (db.query(SaleReturn.organization_id.label("o"), dd.label("d"),
                       func.coalesce(func.sum(SaleReturn.total_refunded), 0).label("importe"))
              .filter(*filtros_devolucion(periodo)).group_by(SaleReturn.organization_id, dd).all()):
        k = (r.o, _d(r.d))
        salida[k] = round(salida.get(k, 0.0) - float(r.importe or 0), 2)
    return salida
