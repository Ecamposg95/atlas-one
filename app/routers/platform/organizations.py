"""Organizations CRUD + admin assign + lifecycle (archive/suspend/etc)
+ industry/preset toggling + per-org module flags."""

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session
from typing import List, Optional
import json as _json

from pydantic import BaseModel, Field

from app.core.database import get_db
from app.models.organization import Organization
from app.models.users import User, UserOrganization, PlatformRole, Role as AppRole
from app.schemas.organization import OrganizationCreate, OrganizationRead, OrganizationUpdate
from app.core.security import get_password_hash
from app.services import plans
from app.services.estado_modulos import esta_disponible, estado_de
from app.modules.platform.dependencies import require_platform_admin, require_superadmin

from ._shared import (
    AdminAssign,
    _ORG_UPDATE_FIELDS,
    _audit,
    fallo_de_borrado,
)

router = APIRouter()

# Toda escritura de este archivo exige SUPERADMIN (hueco 10 de docs/RBAC.md
# §5, 2026-12-11); SUPPORT solo lee. Antes SUPPORT editaba la ficha salvo el
# plan; ahora no edita nada.


# --- Organizations CRUD ---

@router.post("/organizations", response_model=OrganizationRead)
def create_organization(org: OrganizationCreate, db: Session = Depends(get_db), _su: User = Depends(require_superadmin)):
    import logging
    log = logging.getLogger(__name__)
    payload = org.model_dump()
    db_org = Organization(**payload)
    db.add(db_org)
    db.flush()
    _audit(db, _su.id, "CREATE_ORGANIZATION", "ORGANIZATION", db_org.id,
           _json.dumps({"name": db_org.name, "industry_type": db_org.industry_type,
                        "plan": db_org.plan}, default=str))
    db.commit()
    db.refresh(db_org)

    # Auto-apply el preset por industria para que la org nazca lista para operar.
    # Tolerante a errores: si Module rows no están seedeadas en este env, log y sigue.
    if db_org.industry_type:
        try:
            from app.services.capabilities_service import apply_industry_preset
            apply_industry_preset(db, db_org.id, db_org.industry_type)
        except Exception:
            # rollback de la sub-transacción del preset para dejar la session limpia
            # antes de serializar la respuesta.
            try:
                db.rollback()
            except Exception:
                pass
            try:
                db.refresh(db_org)
            except Exception:
                pass
            log.warning(
                "apply_industry_preset failed for org %s (%s) — la org se creó, "
                "el SUPERADMIN puede aplicar el preset manualmente más tarde.",
                db_org.id, db_org.industry_type, exc_info=True,
            )

    try:
        return OrganizationRead.model_validate(db_org)
    except Exception:
        log.exception("OrganizationRead serialization failed for org %s", db_org.id)
        raise

@router.get("/organizations", response_model=List[OrganizationRead])
def list_organizations(
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=1000),
    include_archived: bool = False,
    db: Session = Depends(get_db),
):
    q = db.query(Organization)
    if not include_archived:
        q = q.filter(Organization.is_active.is_(True))
    return q.order_by(Organization.id.desc()).offset(skip).limit(limit).all()

@router.get("/organizations/{org_id}", response_model=OrganizationRead)
def read_organization(org_id: int, db: Session = Depends(get_db)):
    org = db.query(Organization).filter(Organization.id == org_id).first()
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")
    return org

@router.put("/organizations/{org_id}", response_model=OrganizationRead)
def update_organization(org_id: int, org_in: OrganizationUpdate, db: Session = Depends(get_db), current_user: User = Depends(require_superadmin)):
    import logging
    log = logging.getLogger(__name__)
    db_org = db.query(Organization).filter(Organization.id == org_id).first()
    if not db_org:
        raise HTTPException(status_code=404, detail="Organization not found")

    update_data = org_in.model_dump(exclude_unset=True)
    applied = {k: v for k, v in update_data.items() if k in _ORG_UPDATE_FIELDS}
    if "plan" in applied:
        try:
            plans.asignar_plan(db_org, applied["plan"])
        except plans.PlanDesconocido as e:
            raise HTTPException(status_code=400, detail=str(e))
    for field, value in applied.items():
        setattr(db_org, field, value)
    if "plan" in applied:
        # La suscripción (megaplan F3) guarda un espejo del plan: que lo siga.
        from app.modules.suscripciones.services import reflejar_plan_de_org
        reflejar_plan_de_org(db, db_org)

    _audit(db, current_user.id, "UPDATE_ORGANIZATION", "ORGANIZATION", org_id,
           _json.dumps({k: str(v) for k, v in applied.items()}))
    db.add(db_org)
    db.commit()
    db.refresh(db_org)
    try:
        return OrganizationRead.model_validate(db_org)
    except Exception:
        log.exception("OrganizationRead serialization failed for org %s", db_org.id)
        raise

@router.delete("/organizations/{org_id}")
def delete_organization(
    org_id: int,
    force: bool = False,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_superadmin),
):
    from app.models.organization import Branch
    org = db.query(Organization).filter(Organization.id == org_id).first()
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")

    if not force:
        branch_count = db.query(Branch).filter(Branch.organization_id == org_id).count()
        if branch_count > 0:
            raise HTTPException(status_code=400, detail=f"No se puede eliminar: la organización tiene {branch_count} sucursal(es). Elimínelas primero.")
        user_count = db.query(UserOrganization).filter(UserOrganization.organization_id == org_id).count()
        if user_count > 0:
            raise HTTPException(status_code=400, detail=f"No se puede eliminar: la organización tiene {user_count} usuario(s) asociado(s). Desasócielos primero.")

        _audit(db, current_user.id, "DELETE_ORGANIZATION", "ORGANIZATION", org_id,
               _json.dumps({"name": org.name}))
        db.delete(org)
        db.commit()
        return {"message": "Organization deleted"}

    # Cascada guiada por el esquema real (app/services/borrado_en_cascada.py):
    # cubre sola cualquier tabla con `organization_id`, nunca borra filas de
    # otra organización y suelta (NULL) lo que las tablas protegidas apuntan.
    from sqlalchemy.exc import IntegrityError
    from app.services.borrado_en_cascada import BorradoBloqueado, borrar_organizacion

    nombre = org.name
    try:
        miembros = [r[0] for r in db.query(UserOrganization.user_id).filter(
            UserOrganization.organization_id == org_id
        ).all()]
        deleted = borrar_organizacion(db, org_id)

        # Usuarios que se quedaron sin organización. Nunca los de plataforma
        # (SUPERADMIN/SUPPORT dados de alta como dueños de prueba): solo se
        # desligan. Si un usuario aún tiene historia en otra parte, se desactiva
        # en vez de borrarse.
        borrados = desactivados = 0
        for uid in miembros:
            sigue = db.query(UserOrganization.user_id).filter(UserOrganization.user_id == uid).first()
            usuario = db.query(User).filter(User.id == uid).first()
            if sigue or usuario is None or usuario.platform_role != PlatformRole.NONE:
                continue
            punto = db.begin_nested()
            try:
                db.query(User).filter(User.id == uid).delete(synchronize_session=False)
                punto.commit()
                borrados += 1
            except IntegrityError:
                punto.rollback()
                db.query(User).filter(User.id == uid).update({"is_active": False}, synchronize_session=False)
                desactivados += 1
        deleted["users"] = borrados
        if desactivados:
            deleted["users_desactivados"] = desactivados

        _audit(db, current_user.id, "HARD_DELETE_ORGANIZATION", "ORGANIZATION", org_id,
               _json.dumps({"name": nombre, "deleted": deleted}, default=str))
        db.commit()
        return {"message": f"Organization {nombre} hard-deleted with cascade", "deleted": deleted}
    except BorradoBloqueado as e:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(e))
    except HTTPException:
        db.rollback()
        raise
    except Exception as e:
        db.rollback()
        raise fallo_de_borrado("la organización", e)

@router.post("/organizations/{org_id}/admins")
def assign_org_admin(org_id: int, user_data: AdminAssign, db: Session = Depends(get_db), current_user: User = Depends(require_superadmin)):
    org = db.query(Organization).filter(Organization.id == org_id).first()
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")

    user = db.query(User).filter(User.username == user_data.username).first()
    if not user:
        if not user_data.password:
            raise HTTPException(status_code=400, detail="Password required for new user")

        user = User(
            username=user_data.username,
            full_name=user_data.full_name,
            email=user_data.email,
            password_hash=get_password_hash(user_data.password),
            role=AppRole.DUEÑO,
            is_active=True
        )
        db.add(user)
        db.commit()
        db.refresh(user)

    assoc = db.query(UserOrganization).filter(
        UserOrganization.user_id == user.id,
        UserOrganization.organization_id == org.id
    ).first()

    if assoc:
        assoc.org_role = "OWNER"
        assoc.is_active = True
    else:
        assoc = UserOrganization(
            user_id=user.id,
            organization_id=org.id,
            org_role="OWNER",
            is_active=True
        )
        db.add(assoc)

    # [HARDENING] Assign a default branch context
    from app.models.organization import Branch, BranchType
    hq = db.query(Branch).filter(Branch.organization_id == org.id, Branch.branch_type == BranchType.HQ).first()
    if hq and not user.branch_id:
        user.branch_id = hq.id
        db.add(user)

    _audit(db, current_user.id, "ASSIGN_ORG_ADMIN", "ORGANIZATION", org_id,
           _json.dumps({"username": user.username}))
    db.commit()
    return {"message": f"User {user.username} assigned as OWNER to {org.name}"}

@router.get("/organizations/{org_id}/dependencies")
def org_dependencies(org_id: int, db: Session = Depends(get_db)):
    """Report counts of records that block a hard delete of this org."""
    from app.models.organization import Branch
    org = db.query(Organization).filter(Organization.id == org_id).first()
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")
    return {
        "branches": db.query(Branch).filter(Branch.organization_id == org_id).count(),
        "users": db.query(UserOrganization).filter(UserOrganization.organization_id == org_id).count(),
    }

@router.post("/organizations/{org_id}/archive")
def archive_organization(org_id: int, db: Session = Depends(get_db), current_user: User = Depends(require_superadmin)):
    org = db.query(Organization).filter(Organization.id == org_id).first()
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")
    org.is_active = False
    org.status = "ARCHIVED"
    _audit(db, current_user.id, "ARCHIVE_ORGANIZATION", "ORGANIZATION", org_id,
           _json.dumps({"name": org.name}))
    db.commit()
    return {"message": "Organization archived", "is_active": False, "status": "ARCHIVED"}

@router.post("/organizations/{org_id}/unarchive")
def unarchive_organization(org_id: int, db: Session = Depends(get_db), current_user: User = Depends(require_superadmin)):
    org = db.query(Organization).filter(Organization.id == org_id).first()
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")
    org.is_active = True
    org.status = "ACTIVE"
    _audit(db, current_user.id, "UNARCHIVE_ORGANIZATION", "ORGANIZATION", org_id,
           _json.dumps({"name": org.name}))
    db.commit()
    return {"message": "Organization restored", "is_active": True, "status": "ACTIVE"}

class SuspensionIn(BaseModel):
    # Lo ve la tienda en su pantalla «Cuenta suspendida».
    motivo: Optional[str] = Field(None, max_length=300)


@router.post("/organizations/{org_id}/suspend")
def suspend_organization(
    org_id: int,
    datos: Optional[SuspensionIn] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_superadmin),
):
    """Suspende la tienda completa: desde este momento nadie de la tienda
    puede operar (app/services/suspension.py). El personal de plataforma sí."""
    from app.services import suspension
    org = db.query(Organization).filter(Organization.id == org_id).first()
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")
    if not org.is_active:
        raise HTTPException(status_code=409, detail="La organización está archivada; restáurala antes de suspenderla.")
    # Si la tienda debe la mensualidad, la suspensión es "por adeudo": se
    # reactiva sola cuando se registre el pago que la pone al corriente.
    from app.modules.suscripciones import corte
    fila = corte.fila_de(db, org)
    origen = suspension.ORIGEN_ADEUDO if fila is not None and fila.vencido_desde else suspension.ORIGEN_MANUAL
    suspension.suspender(org, datos.motivo if datos else None, origen=origen)
    _audit(db, current_user.id, "SUSPEND_ORGANIZATION", "ORGANIZATION", org_id,
           _json.dumps({"name": org.name, "motivo": org.suspension_motivo, "origen": origen}))
    db.commit()
    return {"message": "Organization suspended", "status": org.status,
            "suspension_motivo": org.suspension_motivo, "suspension_origen": org.suspension_origen}

@router.post("/organizations/{org_id}/activate")
def activate_organization(org_id: int, db: Session = Depends(get_db), current_user: User = Depends(require_superadmin)):
    from app.services import suspension
    org = db.query(Organization).filter(Organization.id == org_id).first()
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")
    suspension.reactivar(org)
    _audit(db, current_user.id, "ACTIVATE_ORGANIZATION", "ORGANIZATION", org_id,
           _json.dumps({"name": org.name}))
    db.commit()
    return {"message": "Organization activated", "status": org.status}

@router.post("/organizations/{org_id}/bootstrap")
def bootstrap_organization(org_id: int, db: Session = Depends(get_db), current_user: User = Depends(require_superadmin)):
    from app.models.organization import Branch, BranchType
    org = db.query(Organization).filter(Organization.id == org_id).first()
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")

    created = []
    # 1. HQ
    hq = db.query(Branch).filter(Branch.organization_id == org_id, Branch.branch_type == BranchType.HQ).first()
    if not hq:
        hq = Branch(
            name=f"HQ - {org.name}",
            branch_type=BranchType.HQ,
            can_sell=False,
            is_active=True,
            is_headquarters=True,
            organization_id=org_id
        )
        db.add(hq)
        created.append("HQ")

    # 2. STORE
    store = db.query(Branch).filter(Branch.organization_id == org_id, Branch.branch_type == BranchType.STORE).first()
    if not store:
        store = Branch(
            name=f"Sucursal Principal - {org.name}",
            branch_type=BranchType.STORE,
            can_sell=True,
            is_active=True,
            is_headquarters=False,
            organization_id=org_id
        )
        db.add(store)
        created.append("STORE")

    _audit(db, current_user.id, "BOOTSTRAP_ORGANIZATION", "ORGANIZATION", org_id,
           _json.dumps({"created_branches": created}))
    db.commit()
    return {
        "message": f"Bootstrap completed for {org.name}",
        "created_branches": created
    }

@router.get("/organizations/{org_id}/export")
def export_organization_data(org_id: int, db: Session = Depends(get_db), current_user: User = Depends(require_superadmin)):
    """
    Generates a JSON dump of the organization's critical data.
    Focuses on Customers (Clients) as requested for backup.
    """
    org = db.query(Organization).filter(Organization.id == org_id).first()
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")

    # Fetch Customers
    from app.models.crm import Customer
    customers = db.query(Customer).filter(Customer.organization_id == org_id).all()
    # Exporta datos personales de clientes: queda en la bitácora quién y cuándo.
    _audit(db, current_user.id, "EXPORT_ORGANIZATION", "ORGANIZATION", org_id,
           _json.dumps({"customers": len(customers)}))
    db.commit()

    customers_data = []
    for c in customers:
        customers_data.append({
            "id": c.id,
            "name": c.name,
            "tax_id": c.tax_id,
            "email": c.email,
            "phone": c.phone,
            "address": c.address,
            "has_credit": c.has_credit,
            "current_balance": float(c.current_balance or 0),
            "notes": c.notes,
            "is_active": c.is_active
        })

    export_payload = {
        "metadata": {
            "organization_id": org.id,
            "organization_name": org.name,
            "export_date": "NOW", # Frontend can handle specific formatting or use server time
            "version": "1.0"
        },
        "customers": customers_data,
        "customer_count": len(customers_data)
    }

    return export_payload


# --- 4. INDUSTRY & PRESETS (MdM) ---

@router.patch("/organizations/{org_id}/industry")
def update_org_industry(org_id: int, industry_type: str, db: Session = Depends(get_db), current_user: User = Depends(require_superadmin)):
    from app.models.organization import IndustryType
    from app.models.platform import PlatformAuditLog
    import json

    org = db.query(Organization).filter(Organization.id == org_id).first()
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")

    try:
        enum_val = IndustryType(industry_type)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid industry type")

    old_val = org.industry_type.value if org.industry_type else None
    org.industry_type = enum_val

    # Audit
    db.add(PlatformAuditLog(
        actor_user_id=current_user.id,
        action="UPDATE_ORG_INDUSTRY",
        entity_type="ORGANIZATION",
        entity_id=str(org_id),
        payload=json.dumps({"old": old_val, "new": industry_type})
    ))

    db.commit()
    return {"message": "Industry updated", "industry_type": org.industry_type}

@router.post("/organizations/{org_id}/apply-preset")
def apply_org_preset(org_id: int, db: Session = Depends(get_db), current_user: User = Depends(require_superadmin)):
    """
    Applies the module preset corresponding to the organization's industry type.
    """
    from app.services.capabilities_service import apply_industry_preset
    from app.models.platform import PlatformAuditLog

    org = db.query(Organization).filter(Organization.id == org_id).first()
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")

    if not org.industry_type:
        raise HTTPException(status_code=400, detail="Organization has no industry type set")

    apply_industry_preset(db, org.id, org.industry_type)

    # Audit
    db.add(PlatformAuditLog(
        actor_user_id=current_user.id,
        action="APPLY_PRESET",
        entity_type="ORGANIZATION",
        entity_id=str(org_id),
        payload=f"Applied preset for {org.industry_type.value}"
    ))
    db.commit()

    return {"message": f"Preset applied for {org.industry_type.value}"}

# --- 5. MODULE MANGEMENT (Feature Flags) ---

@router.get("/organizations/{org_id}/modules")
def get_org_module_status(org_id: int, db: Session = Depends(get_db)):
    """Returning Matrix of All vs Enabled"""
    from app.models.modules import Module, OrganizationModule

    all_modules = db.query(Module).all()
    # Marcas de plan: se calculan una vez por organizacion.
    org = db.query(Organization).filter(Organization.id == org_id).first()
    permitidos = plans.modulos_permitidos(db, org) if org is not None else set()
    enabled_map = {
        m.module_key: m
        for m in db.query(OrganizationModule).filter(OrganizationModule.organization_id == org_id).all()
    }

    result = []
    for mod in all_modules:
        is_enabled = False
        if mod.key in enabled_map and enabled_map[mod.key].is_enabled:
            is_enabled = True

        minimo = plans.plan_minimo_para(mod.key)
        result.append({
            "key": mod.key,
            "name": mod.name,
            "scope": mod.scope,
            "status": mod.status,
            "is_enabled": is_enabled,
            "plan_minimo": minimo.clave if minimo else None,
            "permitido_por_plan": mod.key in permitidos,
            # disponible | en_construccion | oculto: la plataforma sí lo ve y lo
            # puede encender, pero marcado (app/services/estado_modulos.py).
            "estado": estado_de(mod.key),
        })
    return result

@router.patch("/organizations/{org_id}/modules/{module_key}")
def toggle_org_module(
    org_id: int,
    module_key: str,
    enable: bool,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_superadmin)
):
    from app.models.modules import OrganizationModule
    from app.models.platform import PlatformAuditLog
    import json

    # Check org exists
    org = db.query(Organization).filter(Organization.id == org_id).first()
    if not org:
        raise HTTPException(404, "Org not found")

    if module_key == "core" and not enable:
         raise HTTPException(400, "Cannot disable CORE module")

    # Gating por plan: solo al encender; apagar siempre se permite.
    if enable:
        from app.models.modules import Module
        mod = db.query(Module).filter(Module.key == module_key).first()
        # Una clave que no esta en el catalogo no se puede encender: sin esto
        # quedaria un OrganizationModule huerfano que ningun gate reconoce.
        if mod is None:
            raise HTTPException(status_code=404, detail="Módulo desconocido")
        try:
            plans.verificar_activar_modulo(db, org, module_key, mod.name)
        except plans.ModuloFueraDePlan as e:
            raise HTTPException(status_code=403, detail=str(e))

    org_mod = db.query(OrganizationModule).filter(
        OrganizationModule.organization_id == org_id,
        OrganizationModule.module_key == module_key
    ).first()

    if org_mod:
        org_mod.is_enabled = enable
    else:
        if enable:
            db.add(OrganizationModule(organization_id=org_id, module_key=module_key, is_enabled=True))

    # Audit
    db.add(PlatformAuditLog(
        actor_user_id=current_user.id,
        action="TOGGLE_MODULE",
        entity_type="ORGANIZATION",
        entity_id=str(org_id),
        payload=json.dumps({"module": module_key, "enabled": enable})
    ))
    from app.core.security.channel_keys import MODULO_CANAL, invalidar_cache_canal
    if module_key == MODULO_CANAL and enable:
        # Al encender la tienda en línea se materializa la disponibilidad
        # de toda la org en la misma transacción.
        from app.services.canal_disponibilidad import recalcular_disponibilidad
        recalcular_disponibilidad(db, org_id)
    db.commit()
    if module_key == MODULO_CANAL:
        invalidar_cache_canal(org_id)
    return {"message": f"Module {module_key} set to {enable}"}


@router.get("/organizations/{org_id}/upsell-recommendations")
def get_upsell_recommendations(
    org_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_platform_admin),
):
    """Return modules NOT enabled for this org, with upsell metadata, grouped by recommended preset."""
    from app.models.modules import Module, OrganizationModule
    from app.schemas.modules import UpsellRecommendation, UpsellResponse

    org = db.query(Organization).filter(Organization.id == org_id).first()
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")

    active_modules = [
        om.module_key
        for om in db.query(OrganizationModule)
        .filter(
            OrganizationModule.organization_id == org_id,
            OrganizationModule.is_enabled == True,  # noqa: E712
        )
        .all()
    ]
    active_preset = org.industry_type.value if org.industry_type else None

    # Modules with metadata, not yet enabled
    candidates = (
        db.query(Module)
        .filter(Module.upsell_metadata.isnot(None))
        .all()
    )

    recommendations = []
    grouped: dict[str, list[str]] = {}

    for mod in candidates:
        if mod.key in active_modules:
            continue
        # Lo que no está construido no se recomienda (sí aparece, marcado, en
        # la matriz de módulos de arriba).
        if not esta_disponible(mod.key):
            continue
        meta = mod.upsell_metadata or {}
        recommended = meta.get("recommended_presets", []) or []

        rec = UpsellRecommendation(
            module_key=mod.key,
            module_name=mod.name,
            description=mod.description,
            category=meta.get("category"),
            status=mod.status.value if mod.status else "STABLE",
            in_recommended_preset=bool(active_preset and active_preset in recommended),
            recommended_presets=recommended,
            value_props=meta.get("value_props", []) or [],
            upgrade_prompt=meta.get("upgrade_prompt"),
            icon=meta.get("icon"),
            sort_hint=meta.get("sort_hint", 100),
            plan_minimo=(minimo.clave if (minimo := plans.plan_minimo_para(mod.key)) else None),
        )
        recommendations.append(rec)

        for preset_key in recommended:
            grouped.setdefault(preset_key, []).append(mod.key)

    recommendations.sort(key=lambda r: (r.sort_hint, r.module_key))

    return UpsellResponse(
        org_id=org_id,
        active_preset=active_preset,
        active_modules=active_modules,
        recommendations=recommendations,
        grouped_by_preset=grouped,
    )


@router.post("/organizations/{org_id}/reset-preset")
def reset_organization_preset(
    org_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_superadmin)
):
    """
    Resets an organization's preset configuration.
    Sets industry_type to None and clears all organization modules.
    This will trigger the welcome journey (/startup) for users.
    """
    from app.models.modules import OrganizationModule
    from app.models.platform import PlatformAuditLog
    import json

    # Check org exists
    org = db.query(Organization).filter(Organization.id == org_id).first()
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")

    # Store old values for audit
    old_industry = org.industry_type.value if org.industry_type else None

    # Reset industry type
    org.industry_type = None

    # Clear all organization modules
    deleted_count = db.query(OrganizationModule).filter(
        OrganizationModule.organization_id == org_id
    ).delete()

    # Audit log
    db.add(PlatformAuditLog(
        actor_user_id=current_user.id,
        action="RESET_PRESET",
        entity_type="ORGANIZATION",
        entity_id=str(org_id),
        payload=json.dumps({
            "old_industry": old_industry,
            "modules_cleared": deleted_count
        })
    ))

    db.commit()

    return {
        "status": "success",
        "message": f"Preset reset for {org.name}. Welcome journey will be triggered on next login.",
        "modules_cleared": deleted_count
    }
