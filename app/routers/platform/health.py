"""Cross-tenant health matrix (Sprint 1 · A2)."""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from typing import List
from datetime import datetime, timezone

from app.core.database import get_db
from app.models.organization import Organization
from app.models.users import UserOrganization
from app.routers.platform.stats import _cached
from app.services.metricas_plataforma import filtros_venta, hoy_mx, neta_por_org, periodo_ultimos
from app.services.metricas_ventas import MX

router = APIRouter()


# --- 14. HEALTH MATRIX (Sprint 1 · A2) ---

@router.get("/health/matrix")
def get_health_matrix(db: Session = Depends(get_db)):
    """Cross-tenant health snapshot, one row per active organization.

    All aggregates are computed with GROUP BY queries to avoid N+1 — each
    metric touches the DB at most once regardless of how many orgs exist.
    Ventas con la regla de `metricas_plataforma`; se guarda 60 s en memoria.
    """
    return _cached("health_matrix", lambda: _matriz(db), 60)


def _matriz(db: Session) -> List[dict]:
    from sqlalchemy import func, distinct
    from app.models.organization import Branch
    from app.models.sales import SalesDocument
    from app.models.modules import Module, OrganizationModule

    now = datetime.now(timezone.utc)
    hoy = hoy_mx()

    # Active orgs (is_active=True)
    orgs = (
        db.query(Organization)
        .filter(Organization.is_active.is_(True))
        .order_by(Organization.id.asc())
        .all()
    )
    if not orgs:
        return []

    org_ids = [o.id for o in orgs]

    # Ventas: misma regla que los reportes (metricas_plataforma). 7 y 30 días
    # de México, netas de devoluciones.
    p7, p30 = periodo_ultimos(7, hoy), periodo_ultimos(30, hoy)
    ventas_7d = neta_por_org(db, p7)
    ventas_30d = neta_por_org(db, p30)
    ultima_venta = dict(
        db.query(SalesDocument.organization_id, func.max(SalesDocument.created_at))
        .filter(SalesDocument.organization_id.in_(org_ids), *filtros_venta())
        .group_by(SalesDocument.organization_id)
        .all()
    )
    active_users_map = {
        r.organization_id: int(r.n or 0)
        for r in db.query(SalesDocument.organization_id.label("organization_id"),
                          func.count(distinct(SalesDocument.seller_id)).label("n"))
        .filter(SalesDocument.organization_id.in_(org_ids), *filtros_venta(p7))
        .group_by(SalesDocument.organization_id)
        .all()
    }

    # Total users per org (via UserOrganization)
    users_rows = (
        db.query(
            UserOrganization.organization_id.label("organization_id"),
            func.count(UserOrganization.user_id).label("total_users"),
        )
        .filter(UserOrganization.organization_id.in_(org_ids))
        .group_by(UserOrganization.organization_id)
        .all()
    )
    users_map = {r.organization_id: int(r.total_users or 0) for r in users_rows}

    # Total branches per org
    branches_rows = (
        db.query(
            Branch.organization_id.label("organization_id"),
            func.count(Branch.id).label("total_branches"),
        )
        .filter(
            Branch.organization_id.in_(org_ids),
            Branch.is_active.is_(True),
        )
        .group_by(Branch.organization_id)
        .all()
    )
    branches_map = {r.organization_id: int(r.total_branches or 0) for r in branches_rows}

    # Modules enabled per org
    modules_rows = (
        db.query(
            OrganizationModule.organization_id.label("organization_id"),
            func.count(OrganizationModule.module_key).label("modules_enabled"),
        )
        .filter(
            OrganizationModule.organization_id.in_(org_ids),
            OrganizationModule.is_enabled.is_(True),
        )
        .group_by(OrganizationModule.organization_id)
        .all()
    )
    modules_map = {r.organization_id: int(r.modules_enabled or 0) for r in modules_rows}

    # Global module catalog size (same for every org)
    modules_total = db.query(func.count(Module.key)).scalar() or 0

    # --- Build response rows ---
    out: List[dict] = []
    for org in orgs:
        last_sale_at = ultima_venta.get(org.id)
        count_7d = ventas_7d.get(org.id, (0.0, 0))[1]
        count_30d = ventas_30d.get(org.id, (0.0, 0))[1]
        revenue_7d = ventas_7d.get(org.id, (0.0, 0))[0]
        revenue_30d = ventas_30d.get(org.id, (0.0, 0))[0]

        if last_sale_at is not None:
            if last_sale_at.tzinfo is None:
                last_sale_at = last_sale_at.replace(tzinfo=timezone.utc)
            # Días de calendario de México: la venta de anoche es "hace 1 día".
            days_since_last_sale = max(0, (hoy - last_sale_at.astimezone(MX).date()).days)
        else:
            days_since_last_sale = None

        active_users_7d = active_users_map.get(org.id, 0)
        total_users = users_map.get(org.id, 0)
        total_branches = branches_map.get(org.id, 0)
        modules_enabled = modules_map.get(org.id, 0)
        modules_ratio = (modules_enabled / modules_total) if modules_total > 0 else 0

        # --- Health score heuristic ---
        score = 0
        if days_since_last_sale is not None and days_since_last_sale < 2:
            score += 40
        elif days_since_last_sale is not None and days_since_last_sale < 7:
            score += 20
        elif days_since_last_sale is not None and days_since_last_sale < 30:
            score += 10
        if count_7d > 0:
            score += 20
        if active_users_7d >= 2:
            score += 20
        elif active_users_7d >= 1:
            score += 10
        if modules_ratio >= 0.3:
            score += 10
        if org.is_active:
            score += 10
        score = max(0, min(100, score))

        industry_value = org.industry_type.value if hasattr(org.industry_type, "value") else (org.industry_type or None)

        # Last-sale ISO string with UTC hint for frontend parsing.
        last_sale_iso = last_sale_at.astimezone(timezone.utc).isoformat() if last_sale_at else None

        out.append({
            "organization_id": org.id,
            "name": org.name,
            "industry_type": industry_value,
            "is_active": bool(org.is_active),
            "last_sale_at": last_sale_iso,
            "days_since_last_sale": days_since_last_sale,
            "sales_count_7d": count_7d,
            "sales_count_30d": count_30d,
            "revenue_7d": revenue_7d,
            "revenue_30d": revenue_30d,
            "active_users_7d": active_users_7d,
            "total_users": total_users,
            "total_branches": total_branches,
            "modules_enabled": modules_enabled,
            "modules_total": int(modules_total),
            "errors_24h": 0,
            "health_score": score,
        })

    return out
