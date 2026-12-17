"""Platform-level stats endpoints (`/stats/*`).

Toda cifra de ventas sale de `app/services/metricas_plataforma.py` (misma regla
que los reportes de la tienda: venta reconocida, neta de devoluciones, día de
México). Fase 4 de plataforma, 2026-12-15.
"""

import logging
import time
from typing import Any, Callable
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session
from datetime import datetime, timedelta, timezone

from sqlalchemy import func

from app.core.database import get_db
from app.models.organization import Organization
from app.services.metricas_plataforma import (
    Periodo,
    dia_mx,
    filtros_venta,
    limites_utc,
    mx,
    neta_por_dia,
    neta_por_org,
    neta_por_sucursal,
    neta_total,
    periodo_de_rango,
    periodo_ultimos,
    rango_valido,
)
from app.services.metricas_plataforma import _d as _dia

logger = logging.getLogger(__name__)

router = APIRouter()


# --- Module-level TTL cache for read-only stats endpoints ---

_cache: dict[str, tuple[float, Any]] = {}


def _cached(key: str, fn: Callable[[], Any], ttl_seconds: int) -> Any:
    """In-process TTL cache for read-only stats endpoints."""
    now = time.time()
    cached = _cache.get(key)
    if cached and (now - cached[0]) < ttl_seconds:
        return cached[1]
    result = fn()
    _cache[key] = (now, result)
    return result


def _periodo(range_param: str) -> Periodo:
    return periodo_de_rango(range_param)


def _pct_delta(current: float, prior: float) -> float | None:
    if prior == 0:
        return None
    return round((current - prior) / prior * 100.0, 2)


@router.get("/stats/top-tenants")
def get_top_tenants(db: Session = Depends(get_db), limit: int = Query(5, ge=1, le=100)):
    """Organizaciones con más venta neta en toda su historia (regla de `metricas_plataforma`)."""

    def compute():
        por_org = neta_por_org(db, None)
        nombres = dict(db.query(Organization.id, Organization.name)
                       .filter(Organization.id.in_(list(por_org) or [-1])).all())
        filas = sorted(por_org.items(), key=lambda kv: kv[1][0], reverse=True)[:limit]
        return [
            {"id": oid, "name": nombres.get(oid, f"#{oid}"), "revenue": neta, "transactions": n}
            for oid, (neta, n) in filas if oid in nombres
        ]

    return _cached(f"top_tenants:{limit}", compute, 300)


# --- Extended KPIs / sparklines / multi-series / breakdowns / leaderboards ---

@router.get("/stats/kpis-extended")
def get_kpis_extended(
    range_filter: str = Query("30d", alias="range"),
    db: Session = Depends(get_db),
):
    """8 KPIs con delta (segunda mitad del rango vs primera) y serie diaria.

    Venta = regla de `metricas_plataforma` (neta, día de México). El parámetro
    se llama `range_filter` con alias `range` para no tapar el builtin `range()`.
    """
    from app.models.sales import SalesDocument

    range_param = rango_valido(range_filter)

    def compute():
        periodo = _periodo(range_param)
        fechas = periodo.fechas()
        days = len(fechas)
        mitad = fechas[days // 2] if days >= 2 else fechas[0]

        por_dia = neta_por_dia(db, periodo)
        revenue_spark = [por_dia.get(d, (0.0, 0))[0] for d in fechas]
        sales_spark = [float(por_dia.get(d, (0.0, 0))[1]) for d in fechas]
        revenue_total = round(sum(revenue_spark), 2)
        sales_count_total = int(sum(sales_spark))
        cur_half_rev = sum(v for d, v in zip(fechas, revenue_spark) if d >= mitad)
        prior_half_rev = sum(v for d, v in zip(fechas, revenue_spark) if d < mitad)
        cur_half_cnt = sum(v for d, v in zip(fechas, sales_spark) if d >= mitad)
        prior_half_cnt = sum(v for d, v in zip(fechas, sales_spark) if d < mitad)
        aov_spark = [(r / c) if c > 0 else 0.0 for r, c in zip(revenue_spark, sales_spark)]
        aov_value = (revenue_total / sales_count_total) if sales_count_total else 0.0
        anterior = periodo.anterior()
        rev_prior, cnt_prior = neta_total(db, anterior)
        aov_prior = (rev_prior / cnt_prior) if cnt_prior else 0.0

        # Organizaciones y sucursales con al menos una venta (por día y en el rango).
        def distintos(col, p):
            return int(db.query(func.count(func.distinct(col)))
                       .filter(*filtros_venta(p)).scalar() or 0)

        def distintos_por_dia(col):
            filas = (db.query(dia_mx(SalesDocument.created_at).label("d"),
                              func.count(func.distinct(col)).label("n"))
                     .filter(*filtros_venta(periodo)).group_by("d").all())
            m = {_dia(r.d): int(r.n or 0) for r in filas}
            return [float(m.get(d, 0)) for d in fechas]

        active_tenants_spark = distintos_por_dia(SalesDocument.organization_id)
        active_tenants_value = distintos(SalesDocument.organization_id, periodo)
        active_tenants_prior = distintos(SalesDocument.organization_id, anterior)
        active_branches_spark = distintos_por_dia(SalesDocument.branch_id)
        active_branches_value = distintos(SalesDocument.branch_id, periodo)
        active_branches_prior = distintos(SalesDocument.branch_id, anterior)

        # "MRR" aproximado: venta neta de los últimos 30 días (sin importar el rango).
        mrr_periodo = periodo_ultimos(30)
        mrr_dia = neta_por_dia(db, mrr_periodo) if mrr_periodo != periodo else por_dia
        mrr_spark = [mrr_dia.get(d, (0.0, 0))[0] for d in mrr_periodo.fechas()]
        mrr_value = round(sum(mrr_spark), 2)
        mrr_prior_value = neta_total(db, mrr_periodo.anterior())[0]

        total_active_orgs = db.query(Organization).filter(Organization.status == "ACTIVE").count()
        activation_rate_value = (active_tenants_value / total_active_orgs * 100.0) if total_active_orgs else 0.0
        activation_spark = [(v / total_active_orgs * 100.0) if total_active_orgs else 0.0
                            for v in active_tenants_spark]
        activation_prior = (active_tenants_prior / total_active_orgs * 100.0) if total_active_orgs else 0.0

        total_orgs = db.query(Organization).count()
        suspended_orgs = db.query(Organization).filter(Organization.status != "ACTIVE").count()
        suspension_rate_value = (suspended_orgs / total_orgs * 100.0) if total_orgs else 0.0

        return {
            "range": range_param,
            "revenue": {"total": float(revenue_total),
                        "delta_pct": _pct_delta(cur_half_rev, prior_half_rev), "spark": revenue_spark},
            "sales_count": {"total": sales_count_total,
                            "delta_pct": _pct_delta(cur_half_cnt, prior_half_cnt), "spark": sales_spark},
            "aov": {"value": float(aov_value), "delta_pct": _pct_delta(aov_value, aov_prior), "spark": aov_spark},
            "active_tenants": {"value": active_tenants_value,
                               "delta_pct": _pct_delta(active_tenants_value, active_tenants_prior),
                               "spark": active_tenants_spark},
            "active_branches": {"value": active_branches_value,
                                "delta_pct": _pct_delta(active_branches_value, active_branches_prior),
                                "spark": active_branches_spark},
            "mrr_proxy": {"value": float(mrr_value), "delta_pct": _pct_delta(mrr_value, mrr_prior_value),
                          "spark": mrr_spark},
            "activation_rate": {"value": round(activation_rate_value, 2),
                                "delta_pct": _pct_delta(activation_rate_value, activation_prior),
                                "spark": activation_spark},
            # Sin historia de suspensiones: serie plana y sin delta.
            "suspension_rate": {"value": round(suspension_rate_value, 2), "delta_pct": None,
                                "spark": [suspension_rate_value] * days},
        }

    return _cached(f"kpis_extended:{range_param}", compute, 600)


@router.get("/stats/trends-multi")
def get_trends_multi(
    range_filter: str = Query("30d", alias="range"),
    series: str = Query("revenue,sales,signups"),
    db: Session = Depends(get_db),
):
    """Serie diaria (día de México) de venta neta, tickets y altas de organizaciones."""
    range_param = rango_valido(range_filter)
    series_set = {s.strip() for s in series.split(",") if s.strip()} or {"revenue", "sales", "signups"}
    series_csv = ",".join(sorted(series_set))

    def compute():
        periodo = _periodo(range_param)
        por_dia = neta_por_dia(db, periodo)
        a, b = limites_utc(periodo)
        altas = {
            _dia(r.d): int(r.n or 0)
            for r in db.query(dia_mx(Organization.created_at).label("d"), func.count(Organization.id).label("n"))
            .filter(Organization.created_at >= a, Organization.created_at < b).group_by("d").all()
        }
        points = []
        for d in periodo.fechas():
            neta, n = por_dia.get(d, (0.0, 0))
            point = {"date": d.isoformat(), "label": d.strftime("%d/%m")}
            if "revenue" in series_set:
                point["revenue"] = float(neta)
            if "sales" in series_set:
                point["sales"] = int(n)
            if "signups" in series_set:
                point["signups"] = altas.get(d, 0)
            points.append(point)
        return {"range": range_param, "points": points}

    return _cached(f"trends_multi:{range_param}:{series_csv}", compute, 600)


def _sucursales_top(db: Session, periodo: Periodo, limit: int):
    """[(branch_id, nombre, org_id, org, neta, tickets)] de las sucursales con más venta neta."""
    from app.models.organization import Branch

    por_suc = neta_por_sucursal(db, periodo)
    top = sorted(por_suc.items(), key=lambda kv: kv[1][0], reverse=True)[:limit]
    ids = [bid for bid, _ in top if bid is not None]
    info = {
        r.bid: r for r in db.query(Branch.id.label("bid"), Branch.name.label("bname"),
                                   Organization.id.label("oid"), Organization.name.label("oname"))
        .join(Organization, Organization.id == Branch.organization_id)
        .filter(Branch.id.in_(ids or [-1])).all()
    }
    return [(bid, info[bid].bname, info[bid].oid, info[bid].oname, neta, n)
            for bid, (neta, n) in top if bid in info]


@router.get("/stats/top-branches")
def get_top_branches(
    limit: int = Query(10, ge=1, le=100),
    db: Session = Depends(get_db),
):
    """Sucursales con más venta neta en los últimos 30 días (todas las organizaciones)."""
    limit = min(limit, 25)

    def compute():
        return [
            {"branch_id": bid, "branch_name": bname, "org_id": oid, "org_name": oname,
             "revenue_30d": neta, "sales_count_30d": n}
            for bid, bname, oid, oname, neta, n in _sucursales_top(db, periodo_ultimos(30), limit)
        ]

    return _cached(f"top_branches:{limit}", compute, 300)


@router.get("/stats/branch-comparison")
def get_branch_comparison(
    limit: int = Query(5, ge=1, le=100),
    range_filter: str = Query("30d", alias="range"),
    db: Session = Depends(get_db),
):
    """Las N sucursales con más venta neta: venta, tickets, ticket promedio y hora pico (de México)."""
    from sqlalchemy import extract
    from app.models.sales import SalesDocument

    limit = min(limit, 20)
    range_param = rango_valido(range_filter)

    def compute():
        periodo = _periodo(range_param)
        top = _sucursales_top(db, periodo, limit)
        if not top:
            return {"range": range_param, "items": []}
        hora = extract("hour", mx(SalesDocument.created_at))
        pico: dict[int, tuple[int, int]] = {}
        for r in (db.query(SalesDocument.branch_id.label("bid"), hora.label("hr"),
                           func.count(SalesDocument.id).label("cnt"))
                  .filter(SalesDocument.branch_id.in_([t[0] for t in top]), *filtros_venta(periodo))
                  .group_by(SalesDocument.branch_id, hora).all()):
            actual = pico.get(r.bid)
            if actual is None or r.cnt > actual[1]:
                pico[r.bid] = (int(r.hr), int(r.cnt))
        items = []
        for bid, bname, oid, oname, neta, n in top:
            p = pico.get(bid)
            items.append({
                "branch_id": bid, "branch_name": bname, "org_id": oid, "org_name": oname,
                "revenue": neta, "sales_count": n, "aov": (neta / n) if n else 0.0,
                "peak_hour": p[0] if p else None, "peak_hour_count": p[1] if p else 0,
            })
        return {"range": range_param, "items": items}

    return _cached(f"branch_comparison:{limit}:{range_param}", compute, 600)


@router.get("/stats/top-products")
def get_top_products(
    limit: int = Query(10, ge=1, le=100),
    range_filter: str = Query("30d", alias="range"),
    db: Session = Depends(get_db),
):
    """SKUs más vendidos (piezas) en ventas reconocidas, todas las organizaciones."""
    from app.models.sales import SalesDocument, SalesLineItem
    from app.models.products import Product, ProductVariant

    limit = min(limit, 25)
    range_param = rango_valido(range_filter)

    def compute():
        rows = db.query(
            Product.id.label("pid"),
            Product.name.label("pname"),
            ProductVariant.id.label("vid"),
            ProductVariant.variant_name.label("vname"),
            ProductVariant.sku.label("sku"),
            func.coalesce(func.sum(SalesLineItem.quantity), 0).label("qty"),
            func.coalesce(func.sum(SalesLineItem.total_line), 0).label("rev"),
            func.count(func.distinct(SalesDocument.organization_id)).label("orgs"),
        ).join(
            SalesDocument, SalesDocument.id == SalesLineItem.document_id
        ).join(
            ProductVariant, ProductVariant.id == SalesLineItem.variant_id
        ).join(
            Product, Product.id == ProductVariant.product_id
        ).filter(
            *filtros_venta(_periodo(range_param)),
        ).group_by(
            Product.id, Product.name, ProductVariant.id,
            ProductVariant.variant_name, ProductVariant.sku,
        ).order_by(
            func.sum(SalesLineItem.quantity).desc()
        ).limit(limit).all()

        return [
            {
                "product_id": r.pid,
                "product_name": r.pname,
                "variant_description": r.vname,
                "sku": r.sku,
                "quantity_sold": float(r.qty or 0),
                "revenue": float(r.rev or 0),
                "org_count": int(r.orgs or 0),
            }
            for r in rows
        ]

    return _cached(f"top_products:{limit}:{range_param}", compute, 300)


_PAYMENT_METHOD_LABELS = {
    "CASH": "Efectivo",
    "CARD": "Tarjeta",
    "TRANSFER": "Transferencia",
    "STORE_CREDIT": "Crédito tienda",
    "CHECK": "Cheque",
    "OTHER": "Otro",
}


@router.get("/stats/payment-methods")
def get_payment_methods_breakdown(
    range_filter: str = Query("30d", alias="range"),
    db: Session = Depends(get_db),
):
    """Cross-tenant breakdown of payments by method.

    Aggregates payments on non-cancelled sales within range. We do NOT filter
    by is_deposit: the column was added to the model but never reached prod DB
    via a migration, and the few legacy refund rows are absorbed in the totals.
    """
    from app.models.sales import SalesDocument
    # NOTE: import from app.models.sales (the LIVE Payment), NOT app.models.payments
    # — the latter is a legacy module with stale relationships (Branch unresolved)
    # that, once imported, breaks every Payment-touching query in the whole app
    # (create_sale, print, reprint). This is what took beta down on 2026-05-01.
    from app.models.sales import Payment

    range_param = rango_valido(range_filter)

    def compute():
        periodo = _periodo(range_param)
        # Use SalesDocument.created_at (always present, indexed) instead of
        # Payment.created_at — Payment has columns added late (is_deposit,
        # created_by_id) that may not exist in older deployments.
        try:
            rows = db.query(
                Payment.method.label("method"),
                func.coalesce(func.sum(Payment.amount), 0).label("revenue"),
                func.count(Payment.id).label("count"),
            ).join(
                SalesDocument, SalesDocument.id == Payment.sales_document_id
            ).filter(
                *filtros_venta(periodo),
            ).group_by(Payment.method).all()
        except Exception:
            logger.exception("payment-methods query failed for range=%s", range_param)
            db.rollback()
            return {"range": range_param, "total_revenue": 0.0, "total_count": 0, "items": []}

        items = []
        total_revenue = sum(float(r.revenue or 0) for r in rows)
        for r in rows:
            method_str = r.method.value if hasattr(r.method, "value") else str(r.method)
            rev = float(r.revenue or 0)
            items.append({
                "method": method_str,
                "label": _PAYMENT_METHOD_LABELS.get(method_str, method_str),
                "count": int(r.count or 0),
                "revenue": rev,
                "pct": (rev / total_revenue * 100) if total_revenue > 0 else 0.0,
            })
        items.sort(key=lambda x: x["revenue"], reverse=True)

        return {
            "range": range_param,
            "total_revenue": total_revenue,
            "total_count": sum(it["count"] for it in items),
            "items": items,
        }

    return _cached(f"payment_methods_v2:{range_param}", compute, 300)


@router.get("/stats/cohort-retention")
def get_cohort_retention(
    cohort_period: str = Query("month"),
    db: Session = Depends(get_db),
):
    """% retained at 30/60/90/180 days for orgs by signup month (last 12 months)."""
    from app.models.sales import SalesDocument

    def compute():
        now = datetime.now(timezone.utc)
        # Compute 12 months back, anchored to first-of-month
        first_of_this_month = datetime(now.year, now.month, 1, tzinfo=timezone.utc)

        # Build the 12 cohort windows up front
        windows = []  # (cohort_start, cohort_end, key, label)
        for offset in range(11, -1, -1):
            year = first_of_this_month.year
            month = first_of_this_month.month - offset
            while month <= 0:
                month += 12
                year -= 1
            cohort_start = datetime(year, month, 1, tzinfo=timezone.utc)
            ny, nm = (year + 1, 1) if month == 12 else (year, month + 1)
            cohort_end = datetime(ny, nm, 1, tzinfo=timezone.utc)
            windows.append((
                cohort_start,
                cohort_end,
                cohort_start.strftime("%Y-%m"),
                cohort_start.strftime("%b %Y"),
            ))

        # 1 query: all orgs signed up across the 12-month span
        oldest_start = windows[0][0]
        newest_end = windows[-1][1]
        signup_rows = db.query(
            Organization.id, Organization.created_at
        ).filter(
            Organization.created_at >= oldest_start,
            Organization.created_at < newest_end,
        ).all()

        # Bucket orgs by cohort key
        cohort_orgs: dict[str, list[int]] = {w[2]: [] for w in windows}
        for org_id, created_at in signup_rows:
            for cs, ce, key, _label in windows:
                if cs <= created_at < ce:
                    cohort_orgs[key].append(org_id)
                    break

        all_org_ids = [oid for oid, _ in signup_rows]

        # 1 query: earliest non-cancelled sale per org (across all 12 cohorts)
        first_sale: dict[int, datetime] = {}
        if all_org_ids:
            sale_rows = db.query(
                SalesDocument.organization_id,
                func.min(SalesDocument.created_at).label("first_sale"),
            ).filter(
                SalesDocument.organization_id.in_(all_org_ids),
                *filtros_venta(),
            ).group_by(SalesDocument.organization_id).all()
            first_sale = {r.organization_id: r.first_sale for r in sale_rows}

        cohorts: list[dict] = []
        for cohort_start, cohort_end, key, label in windows:
            org_ids = cohort_orgs[key]
            size = len(org_ids)
            row = {
                "cohort": key,
                "cohort_label": label,
                "size": size,
                "ret_30d": None,
                "ret_60d": None,
                "ret_90d": None,
                "ret_180d": None,
            }
            if size == 0:
                cohorts.append(row)
                continue

            for n_days, slot in ((30, "ret_30d"), (60, "ret_60d"), (90, "ret_90d"), (180, "ret_180d")):
                # Window must have fully elapsed for the entire cohort
                if cohort_end + timedelta(days=n_days) > now:
                    row[slot] = None
                    continue
                cutoff = cohort_end + timedelta(days=n_days)
                retained = sum(
                    1 for oid in org_ids
                    if first_sale.get(oid) is not None and first_sale[oid] <= cutoff
                )
                row[slot] = round(float(retained) / size * 100.0, 2)

            cohorts.append(row)

        return cohorts

    return _cached("cohort_retention:month", compute, 600)


@router.get("/stats/activity-heatmap")
def get_activity_heatmap(
    range_filter: str = Query("30d", alias="range"),
    db: Session = Depends(get_db),
):
    """Tickets por (día de la semana, hora) en hora de México; 0 = domingo."""
    from app.models.sales import SalesDocument

    range_param = rango_valido(range_filter)

    def compute():
        local = mx(SalesDocument.created_at)
        dow = func.extract("dow", local)
        hora = func.extract("hour", local)
        rows = db.query(
            dow.label("dow"),
            hora.label("hour"),
            func.count(SalesDocument.id).label("cnt"),
        ).filter(
            *filtros_venta(_periodo(range_param)),
        ).group_by(dow, hora).all()

        cells = []
        max_count = 0
        for r in rows:
            c = int(r.cnt or 0)
            if c > max_count:
                max_count = c
            cells.append({"dow": int(r.dow or 0), "hour": int(r.hour or 0), "count": c})

        return {"cells": cells, "max_count": max_count}

    return _cached(f"activity_heatmap:{range_param}", compute, 300)
