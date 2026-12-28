"""
MOONSHOT_ENGINE: Nucleus
DOMAIN: Identity & Access Management
STATUS: Stable
"""
import logging

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from typing import List, Optional

# Importaciones de tu proyecto
from app.core.database import get_db
from app.models import User
from app.models.organization import Organization, Branch
from app.models.users import UserOrganization
from app.schemas.users import UserCreate, UserRead, UserUpdate
from app.core.security.sesiones import cerrar_sesiones
from app.core.security import get_current_user, get_password_hash
from app.core.security.guards import require_admin_or_owner
from app.core.tenant_context import get_current_active_organization
from app.services import plans

router = APIRouter()
logger = logging.getLogger(__name__)

# --- 0. CONTEXTO COMPLETO (NEW) ---
@router.get("/me/context")
def read_user_context(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: Optional[int] = Depends(get_current_active_organization) # Can be None if platform admin with no header
):
    """
    Returns the resolved context for the frontend application.
    - User Info
    - Active Organization (with preset info)
    - Active Branch (explicit or derived)
    - Permissions/Roles
    - Context Type (HQ/BRANCH/MOBILE)
    """
    from app.core.role_permissions import get_allowed_templates, get_required_context

    ctx = {
        "user": {
            "id": current_user.id,
            "username": current_user.username,
            "full_name": current_user.full_name,
            "role": current_user.role.value if current_user.role else None,
            "platform_role": current_user.platform_role.value if current_user.platform_role else None,
            "branch_id": current_user.branch_id
        },
        "organization": None,
        "branch": None,
        "preset": None,
        "context_type": "HQ",  # Default
        "allowed_templates": [],
        "plan": None,
        # Modo básico: qué tan larga es la interfaz. Sin org activa, completa.
        "perfil_ui": "completo",
        # Conteo ciego del corte: encendido salvo que la tienda lo apague.
        "conteo_ciego": True,
        # Caja: días de ventas pasadas que consulta y monto que devuelve sola.
        "dias_ventas_caja": 30,
        "devolucion_libre_hasta": 0.0,
    }

    # 1. Resolve Organization
    if org_id:
        org = db.query(Organization).filter(Organization.id == org_id).first()
        if org:
            ctx["organization"] = {
                "id": org.id,
                "name": org.name,
                "logo_url": org.logo_url
            }

            # Plan comercial: la interfaz recorta el menú con la clave y muestra
            # el nombre en la tarjeta de inicio. Sin org activa queda None.
            from app.services.capabilities_service import resumen_plan
            ctx["plan"] = resumen_plan(org)
            from app.services.perfil_ui import perfil_efectivo
            ctx["perfil_ui"] = perfil_efectivo(org)
            ctx["conteo_ciego"] = getattr(org, "conteo_ciego", True) is not False
            _dias = getattr(org, "dias_ventas_caja", None)
            ctx["dias_ventas_caja"] = 30 if _dias is None else int(_dias)
            ctx["devolucion_libre_hasta"] = float(getattr(org, "devolucion_libre_hasta", 0) or 0)

            # Preset info
            if org.industry_type:
                ctx["preset"] = org.industry_type.value

            # 2. Resolve Branch
            if current_user.branch_id:
                branch = db.query(Branch).filter(Branch.id == current_user.branch_id).first()
                if branch and branch.organization_id == org_id:
                     ctx["branch"] = {
                         "id": branch.id,
                         "name": branch.name,
                         "branch_type": branch.branch_type.value if hasattr(branch.branch_type, 'value') else str(branch.branch_type),
                         "city": branch.city or None,
                         "latitude": float(branch.latitude) if branch.latitude is not None else None,
                         "longitude": float(branch.longitude) if branch.longitude is not None else None,
                     }

    # Flat aliases for frontend convenience
    ctx["branch_name"] = ctx["branch"]["name"] if ctx["branch"] else None
    ctx["org_name"] = ctx["organization"]["name"] if ctx["organization"] else None

    # 3. Determine Context Type
    if current_user.role:
        required_ctx = get_required_context(current_user.role)
        ctx["context_type"] = required_ctx

        # Override if user has branch assigned
        if current_user.branch_id and required_ctx != "MOBILE":
            ctx["context_type"] = "BRANCH"
        elif not current_user.branch_id and required_ctx != "MOBILE":
            ctx["context_type"] = "HQ"

    # 4. Get Allowed Templates
    if current_user.role:
        ctx["allowed_templates"] = get_allowed_templates(current_user.role)

    # 5. Enabled modules for the active org (E-gating, 2026-05-14)
    # Used by the frontend Sidebar to gate Atlas One stub items.
    # `core` is always considered enabled; other modules respect
    # OrganizationModule.is_enabled.
    ctx["enabled_modules"] = ["core"]
    if org_id:
        from app.models.modules import OrganizationModule
        enabled = (
            db.query(OrganizationModule.module_key)
            .filter(
                OrganizationModule.organization_id == org_id,
                OrganizationModule.is_enabled == True,  # noqa: E712
            )
            .all()
        )
        ctx["enabled_modules"] = sorted({"core", *(row[0] for row in enabled)})

    # Capacidades resueltas: la pantalla pregunta `puede('propina')` y no hace
    # cuentas de módulos. Si mañana una función exige dos módulos o un permiso,
    # cambia `resolver()` y ningún componente se entera.
    from app.capacidades import resolver
    ctx["capacidades"] = resolver(ctx["enabled_modules"])

    # Módulos que la interfaz no debe mostrar aunque estén encendidos: no están
    # construidos (decisión 2026-11-24). `enabled_modules` no se recorta: el
    # servidor sigue permitiendo lo mismo; esto solo esconde menú y tarjetas.
    from app.services.estado_modulos import no_disponibles
    ctx["modulos_no_disponibles"] = no_disponibles()

    # Campos del formulario de producto según el giro (mega plan, principio 3).
    from app.modules.products.campos import campos_producto
    ctx["campos_producto"] = campos_producto(ctx["preset"], ctx["enabled_modules"], ctx["perfil_ui"])

    return ctx


# --- 1. LEER TODOS (READ) ---
# El listado trae username, rol, sucursal y `has_reprint_pin` de todo el
# personal: es informacion de administracion, no de mostrador. Antes solo el
# POST/PUT estaba gateado y cualquier sesion valida podia leerlo entero
# (audit-funcional #13).
@router.get("/", response_model=List[UserRead], dependencies=[Depends(require_admin_or_owner)])
def read_users(
    skip: int = 0,
    limit: int = 100,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: int = Depends(get_current_active_organization) # [HARDENING] Required Context
):
    # Retrieve users belonging to the active organization
    users = db.query(User).join(UserOrganization).filter(
        UserOrganization.organization_id == org_id,
        UserOrganization.is_active == True,
    ).offset(skip).limit(limit).all()

    return users

# --- 2. LEER USUARIO ACTUAL (ME) ---
@router.get("/me", response_model=UserRead)
def read_user_me(current_user: User = Depends(get_current_user)):
    return current_user

# --- 3. LEER POR ID ---
# Mismo criterio que el listado. `/users/me` sigue abierto: cada quien puede
# leer su propia ficha.
@router.get("/{user_id}", response_model=UserRead, dependencies=[Depends(require_admin_or_owner)])
def read_user_by_id(
    user_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: int = Depends(get_current_active_organization) # Ensure access within Org
):
    # Validar que el usuario buscado pertenezca a la misma organización
    user = db.query(User).join(UserOrganization).filter(
        User.id == user_id,
        UserOrganization.organization_id == org_id
    ).first()

    if not user:
        raise HTTPException(status_code=404, detail="Usuario no encontrado en esta organización")
    return user

# --- 4. CREAR USUARIO (CREATE) ---
@router.post("/", response_model=UserRead, dependencies=[Depends(require_admin_or_owner)])
def create_user(
    user: UserCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: int = Depends(get_current_active_organization)
):
    # Validar duplicados (globalmente por username?? O por org? Username suele ser único global en SaaS simple)
    db_user = db.query(User).filter(User.username == user.username).first()
    if db_user:
        raise HTTPException(status_code=400, detail="El nombre de usuario ya existe")

    # Tope del plan: cuenta usuarios activos de la organizacion (ver app/services/plans.py).
    # Un alta inactiva no consume tope; se cobra cuando se reactive (update_user).
    if user.is_active:
        org = db.query(Organization).filter(Organization.id == org_id).first()
        if not org:
            raise HTTPException(status_code=404, detail="Organización no encontrada")
        try:
            plans.verificar_alta_usuario(db, org)
        except plans.LimitePlanAlcanzado as e:
            raise HTTPException(status_code=403, detail=str(e))

    # Hashear password
    hashed_password = get_password_hash(user.password)

    # Branch validation
    effective_branch_id = user.branch_id
    if effective_branch_id:
        # verify branch belongs to org
        br = db.query(Branch).filter(Branch.id == effective_branch_id, Branch.organization_id == org_id).first()
        if not br:
             raise HTTPException(status_code=400, detail="La sucursal no pertenece a la organización activa")

    new_user = User(
        username=user.username,
        full_name=user.full_name,
        role=user.role,
        is_active=user.is_active,
        precio_libre_pos=user.precio_libre_pos,
        password_hash=hashed_password,
        branch_id=effective_branch_id,
        # El PIN de reimpresión se hashea igual que la contraseña y nunca se
        # guarda en claro. Sin PIN en el alta queda NULL.
        reprint_pin_hash=get_password_hash(user.reprint_pin) if user.reprint_pin else None,
    )

    db.add(new_user)
    db.commit()
    db.refresh(new_user)

    # [HARDENING] Link to Organization
    user_org = UserOrganization(
        user_id=new_user.id,
        organization_id=org_id,
        org_role="MEMBER", # Default
        is_active=True
    )
    db.add(user_org)
    db.commit()

    return new_user

# --- 5. ACTUALIZAR USUARIO (UPDATE) ---
@router.put("/{user_id}", response_model=UserRead, dependencies=[Depends(require_admin_or_owner)])
def update_user(
    user_id: int,
    user_in: UserUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: int = Depends(get_current_active_organization)
):
    # 1. Buscar usuario en contexto de Org
    user_db = db.query(User).join(UserOrganization).filter(
        User.id == user_id,
        UserOrganization.organization_id == org_id
    ).first()

    if not user_db:
        raise HTTPException(status_code=404, detail="Usuario no encontrado o no pertenece a la organización")

    update_data = user_in.dict(exclude_unset=True)

    # Red de seguridad ante deriva del schema (C-5): el rol de PLATAFORMA
    # nunca se escribe desde una ruta de tenant, por más que el payload lo
    # traiga. `require_admin_or_owner` es de la organización, no de la
    # plataforma.
    if update_data.pop('platform_role', None) is not None:
        logger.warning(
            "PLATFORM_ROLE_IGNORED: user_id=%s actor_id=%s org_id=%s",
            user_id, getattr(current_user, "id", None), org_id,
        )

    if 'password' in update_data:
        password_raw = update_data.pop('password')
        if password_raw:
            user_db.password_hash = get_password_hash(password_raw)
            # Contraseña nueva = las sesiones abiertas con la vieja se cierran.
            cerrar_sesiones(user_db)

    # El PIN de reimpresión nunca pasa por el setattr genérico de abajo: el
    # modelo no tiene atributo `reprint_pin` (solo el hash), así que un setattr
    # crudo no persistiría nada. "" o null explícito borra el PIN; un valor
    # válido (ya filtrado por el schema) lo fija.
    if 'reprint_pin' in update_data:
        pin_raw = update_data.pop('reprint_pin')
        user_db.reprint_pin_hash = get_password_hash(pin_raw) if pin_raw else None

    # Reactivar a alguien es un alta para el tope del plan.
    if update_data.get("is_active") is True and not user_db.is_active:
        org = db.query(Organization).filter(Organization.id == org_id).first()
        if not org:
            raise HTTPException(status_code=404, detail="Organización no encontrada")
        try:
            plans.verificar_alta_usuario(db, org)
        except plans.LimitePlanAlcanzado as e:
            raise HTTPException(status_code=403, detail=str(e))

    # Auditoría A2 (2026-12-09): misma regla que el alta. Sin esto el admin de
    # una organización apuntaba a su empleado a una sucursal ajena y los
    # endpoints que filtran por `current_user.branch_id` (cortes, abrir caja)
    # cruzaban de tenant.
    if update_data.get("branch_id") is not None:
        br = db.query(Branch).filter(
            Branch.id == update_data["branch_id"], Branch.organization_id == org_id,
        ).first()
        if not br:
            raise HTTPException(status_code=400, detail="La sucursal no pertenece a la organización activa")

    if update_data.get("is_active") is False and user_db.is_active:
        cerrar_sesiones(user_db)

    for field, value in update_data.items():
        if hasattr(user_db, field):
            setattr(user_db, field, value)

    # Un PIN no se queda huérfano: si el usuario deja de ser gerencial, se
    # borra. Si algún día vuelve a serlo, tendrá que fijar uno nuevo.
    from app.services.reprint_auth import ROLES_GERENCIALES
    if user_db.reprint_pin_hash and user_db.role not in ROLES_GERENCIALES:
        user_db.reprint_pin_hash = None

    db.add(user_db)
    db.commit()
    db.refresh(user_db)
    return user_db

# --- 6. ELIMINAR/DESACTIVAR (SOFT DELETE) ---
@router.delete("/{user_id}", response_model=UserRead, dependencies=[Depends(require_admin_or_owner)])
def delete_user(
    user_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: int = Depends(get_current_active_organization)
):
    user_db = db.query(User).join(UserOrganization).filter(
        User.id == user_id,
        UserOrganization.organization_id == org_id
    ).first()

    if not user_db:
        raise HTTPException(status_code=404, detail="Usuario no encontrado")

    if not user_db.is_active:
        raise HTTPException(status_code=400, detail="Este usuario ya estaba desactivado")

    user_db.is_active = False
    cerrar_sesiones(user_db)

    db.commit()
    db.refresh(user_db)
    return user_db
