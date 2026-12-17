"""Platform audit logs endpoint."""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session
from typing import Optional
from datetime import datetime

from app.core.database import get_db
from app.models.users import User
from app.modules.platform.dependencies import require_superadmin

router = APIRouter()


# --- 7. AUDIT LOGS ---

@router.get("/audit/logs")
def get_audit_logs(
    start_date: Optional[datetime] = None,
    end_date: Optional[datetime] = None,
    actor_user_id: Optional[int] = None,
    action: Optional[str] = None,
    entity_type: Optional[str] = None,
    limit: int = Query(100, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    # Solo SUPERADMIN: el log trae motivos de impersonación y la huella de
    # todo lo que hizo el personal de plataforma (hueco 10, 2026-12-11).
    _su: User = Depends(require_superadmin),
):
    """List platform audit logs with optional filters."""
    from app.models.platform import PlatformAuditLog
    q = db.query(PlatformAuditLog)
    if start_date:
        q = q.filter(PlatformAuditLog.created_at >= start_date)
    if end_date:
        q = q.filter(PlatformAuditLog.created_at <= end_date)
    if actor_user_id:
        q = q.filter(PlatformAuditLog.actor_user_id == actor_user_id)
    if action:
        q = q.filter(PlatformAuditLog.action == action)
    if entity_type:
        q = q.filter(PlatformAuditLog.entity_type == entity_type)
    total = q.count()
    # `id` desempata: varias filas del mismo instante no se repiten ni se
    # pierden entre páginas (la pantalla pagina con offset desde 2026-12-15).
    items = (q.order_by(PlatformAuditLog.created_at.desc(), PlatformAuditLog.id.desc())
             .offset(offset).limit(limit).all())
    return {"items": items, "total": total, "limit": limit, "offset": offset}
