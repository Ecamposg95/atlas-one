"""Branches CRUD + lifecycle (archive/unarchive/delete)."""

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from typing import List, Optional
import json as _json

from app.core.database import get_db
from app.models.organization import Organization
from app.models.users import User
from app.schemas.branches import BranchCreate, BranchUpdate, BranchRead
from app.modules.platform.dependencies import require_platform_admin, require_superadmin

from ._shared import _BRANCH_UPDATE_FIELDS, _audit, fallo_de_borrado

router = APIRouter()


# --- Branches CRUD ---

@router.get("/branches", response_model=List[BranchRead])
def list_branches(
    organization_id: Optional[int] = None,
    include_archived: bool = False,
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=1000),
    db: Session = Depends(get_db)
):
    from app.models.organization import Branch
    query = db.query(Branch)
    if organization_id:
        query = query.filter(Branch.organization_id == organization_id)
    if not include_archived:
        query = query.filter(Branch.is_active.is_(True))
    return query.order_by(Branch.id.desc()).offset(skip).limit(limit).all()

@router.get("/branches/{branch_id}/dependencies")
def branch_dependencies(branch_id: int, db: Session = Depends(get_db)):
    """Report counts of records that block a hard delete of this branch."""
    from app.models.organization import Branch
    from app.models.sales import SalesDocument
    from app.models.cash import CashSession
    br = db.query(Branch).filter(Branch.id == branch_id).first()
    if not br:
        raise HTTPException(status_code=404, detail="Branch not found")
    return {
        "users": db.query(User).filter(User.branch_id == branch_id).count(),
        "sales": db.query(SalesDocument).filter(SalesDocument.branch_id == branch_id).count(),
        "cash_sessions": db.query(CashSession).filter(CashSession.branch_id == branch_id).count(),
    }

@router.post("/branches/{branch_id}/archive")
def archive_branch(branch_id: int, db: Session = Depends(get_db), current_user: User = Depends(require_platform_admin)):
    from app.models.organization import Branch
    br = db.query(Branch).filter(Branch.id == branch_id).first()
    if not br:
        raise HTTPException(status_code=404, detail="Branch not found")
    br.is_active = False
    _audit(db, current_user.id, "ARCHIVE_BRANCH", "BRANCH", branch_id,
           _json.dumps({"name": br.name, "org_id": br.organization_id}))
    db.commit()
    return {"message": "Branch archived", "is_active": False}

@router.post("/branches/{branch_id}/unarchive")
def unarchive_branch(branch_id: int, db: Session = Depends(get_db), current_user: User = Depends(require_platform_admin)):
    from app.models.organization import Branch
    br = db.query(Branch).filter(Branch.id == branch_id).first()
    if not br:
        raise HTTPException(status_code=404, detail="Branch not found")
    br.is_active = True
    _audit(db, current_user.id, "UNARCHIVE_BRANCH", "BRANCH", branch_id,
           _json.dumps({"name": br.name, "org_id": br.organization_id}))
    db.commit()
    return {"message": "Branch restored", "is_active": True}

@router.post("/branches", response_model=BranchRead)
def create_branch(
    branch_in: BranchCreate,
    organization_id: Optional[int] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_platform_admin),
):
    from app.models.organization import Branch
    org_id = organization_id or branch_in.organization_id
    if not org_id:
        raise HTTPException(status_code=422, detail="organization_id requerido (en body o query)")
    if not db.query(Organization.id).filter(Organization.id == org_id).first():
        raise HTTPException(status_code=404, detail="Organization not found")

    branch_data = branch_in.dict(exclude={"inherit_catalog"})
    branch_data["organization_id"] = org_id
    db_branch = Branch(**branch_data)
    db.add(db_branch)
    db.flush()
    _audit(db, current_user.id, "CREATE_BRANCH", "BRANCH", db_branch.id,
           _json.dumps({"name": db_branch.name, "org_id": org_id}))
    db.commit()
    db.refresh(db_branch)
    return db_branch

@router.put("/branches/{branch_id}", response_model=BranchRead)
def update_branch(branch_id: int, branch_in: BranchUpdate, db: Session = Depends(get_db), current_user: User = Depends(require_platform_admin)):
    from app.models.organization import Branch
    db_branch = db.query(Branch).filter(Branch.id == branch_id).first()
    if not db_branch:
        raise HTTPException(status_code=404, detail="Branch not found")

    update_data = branch_in.dict(exclude_unset=True)
    for field, value in update_data.items():
        if field in _BRANCH_UPDATE_FIELDS:
            setattr(db_branch, field, value)

    _audit(db, current_user.id, "UPDATE_BRANCH", "BRANCH", branch_id,
           _json.dumps({"name": db_branch.name}))
    db.add(db_branch)
    db.commit()
    db.refresh(db_branch)
    return db_branch

@router.delete("/branches/{branch_id}")
def delete_branch(
    branch_id: int,
    force: bool = False,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_superadmin),
):
    from app.models.organization import Branch
    from app.models.sales import SalesDocument, SalesLineItem, Payment
    from app.models.cash import CashSession, CashMovement

    db_branch = db.query(Branch).filter(Branch.id == branch_id).first()
    if not db_branch:
        raise HTTPException(status_code=404, detail="Branch not found")

    if not force:
        detached_users = db.query(User).filter(User.branch_id == branch_id).update(
            {"branch_id": None}, synchronize_session=False
        )

        sales_count = db.query(SalesDocument).filter(SalesDocument.branch_id == branch_id).count()
        if sales_count > 0:
            raise HTTPException(status_code=400, detail=f"No se puede eliminar: {sales_count} venta(s) registrada(s) en esta sucursal.")
        cash_count = db.query(CashSession).filter(CashSession.branch_id == branch_id).count()
        if cash_count > 0:
            raise HTTPException(status_code=400, detail=f"No se puede eliminar: {cash_count} sesión(es) de caja en esta sucursal.")

        _audit(db, current_user.id, "DELETE_BRANCH", "BRANCH", branch_id,
               _json.dumps({"name": db_branch.name, "org_id": db_branch.organization_id, "detached_users": detached_users}))
        db.delete(db_branch)
        db.commit()
        return {"message": "Branch deleted successfully", "detached_users": detached_users}

    # Con ventas NO se borra: llevarse ventas, pagos y devoluciones descuadra
    # saldos de clientes, vales y reportes de la organización. Se archiva.
    ventas = db.query(SalesDocument).filter(SalesDocument.branch_id == branch_id).count()
    if ventas:
        raise HTTPException(
            status_code=409,
            detail=(f"La sucursal tiene {ventas} venta(s): borrarla descuadraría saldos de clientes, "
                    "vales y reportes. Archívala en su lugar."),
        )

    from app.services.borrado_en_cascada import BorradoBloqueado, borrar_sucursal

    nombre, org_de_la_sucursal = db_branch.name, db_branch.organization_id
    try:
        deleted = borrar_sucursal(db, branch_id, org_de_la_sucursal)
        _audit(db, current_user.id, "HARD_DELETE_BRANCH", "BRANCH", branch_id,
               _json.dumps({"name": nombre, "org_id": org_de_la_sucursal, "deleted": deleted}, default=str))
        db.commit()
        return {
            "message": f"Sucursal {nombre} eliminada definitivamente",
            "deleted": deleted,
        }
    except BorradoBloqueado as e:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(e))
    except HTTPException:
        db.rollback()
        raise
    except Exception as e:
        db.rollback()
        raise fallo_de_borrado("la sucursal", e)
