"""Alta de sucursales: las reglas son las mismas venga la orden de un usuario
(`POST /api/branches/`) o de una llave de agente (`POST /api/agente/v1/sucursales`).
"""
from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.models.inventory import StockOnHand
from app.models.organization import Branch, BranchType, Organization
from app.models.products import ProductBranchStatus, ProductVariant
from app.schemas.branches import BranchCreate
from app.services import plans


def validar_alta_sucursal(db: Session, org_id: int, branch: BranchCreate) -> BranchCreate:
    """Ajusta `branch` según su tipo y verifica matriz única y tope del plan.

    Modifica y devuelve el mismo objeto. No escribe en la base.
    """
    # Regla: Si es HQ, validar que no exista ya una para la organización
    # El índice único en DB lo previene, pero lo validamos aquí para error amigable
    if branch.branch_type == BranchType.HQ:
        existing_hq = db.query(Branch).filter(
            Branch.organization_id == org_id,
            Branch.branch_type == BranchType.HQ
        ).first()
        if existing_hq:
            raise HTTPException(status_code=400, detail="Esta organización ya tiene una oficina central (HQ).")
        
        # HQ por defecto no vende, salvo que el caller lo pida explícitamente:
        # un negocio de una sola sucursal (Ginebra, Imaltzin) tiene su matriz
        # como único punto de venta. Forzarlo a False dejaba el POS sin
        # catálogo (visto en producción el 2026-09-13).
        if "can_sell" not in branch.model_fields_set:
            branch.can_sell = False
        branch.is_headquarters = True # Keep in sync
    elif branch.branch_type in [BranchType.WAREHOUSE, BranchType.OFFICE]:
        branch.can_sell = False
        branch.is_headquarters = False
    else:
        branch.is_headquarters = False

    # Tope del plan: solo cuentan las sucursales activas que venden.
    if branch.can_sell and branch.is_active:
        org = db.query(Organization).filter(Organization.id == org_id).first()
        if not org:
            raise HTTPException(status_code=404, detail="Organización no encontrada")
        try:
            plans.verificar_alta_sucursal(db, org)
        except plans.LimitePlanAlcanzado as e:
            raise HTTPException(status_code=403, detail=str(e))
    return branch


def crear_sucursal(db: Session, org_id: int, branch: BranchCreate, *, commit: bool = True) -> Branch:
    """Valida y crea la sucursal. Con `commit=False` deja la transacción abierta
    (la sucursal ya tiene id) para que quien llama guarde más cosas con ella."""
    validar_alta_sucursal(db, org_id, branch)

    # Force org_id; strip inherit_catalog (not a DB column)
    branch_data = branch.dict(exclude_unset=True)
    inherit_catalog = branch_data.pop('inherit_catalog', False)
    branch_data['organization_id'] = org_id

    new_branch = Branch(**branch_data)
    db.add(new_branch)
    try:
        db.flush()  # get new_branch.id without committing

        if inherit_catalog:
            variants = db.query(ProductVariant).filter(
                ProductVariant.organization_id == org_id,
                ProductVariant.deleted_at == None
            ).all()
            if variants:
                # Si la sucursal no puede vender, los productos se crean deshabilitados
                pos_active = bool(new_branch.can_sell)

                stock_records = []
                status_records = []
                for v in variants:
                    stock_records.append(StockOnHand(
                        branch_id=new_branch.id,
                        variant_id=v.id,
                        organization_id=org_id,
                        qty_on_hand=0
                    ))
                    status_records.append(ProductBranchStatus(
                        branch_id=new_branch.id,
                        variant_id=v.id,
                        organization_id=org_id,
                        is_active_pos=pos_active,
                        is_active_hq=False,
                        is_visible=pos_active,
                    ))

                db.add_all(stock_records)
                db.add_all(status_records)

        if commit:
            db.commit()
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e))

    if commit:
        db.refresh(new_branch)
    return new_branch
