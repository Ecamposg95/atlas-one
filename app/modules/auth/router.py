from fastapi import APIRouter, Depends, HTTPException, status, Request, Response
from app.core.security.cookies import cookie_segura
from fastapi.security import OAuth2PasswordRequestForm
from jose import JWTError, jwt
from pydantic import BaseModel
from sqlalchemy.orm import Session
from typing import List, Optional, Union
from app.core.database import get_db
from app.core.security import verify_pin, ACCESS_TOKEN_EXPIRE_MINUTES, get_current_user
from app.core.security import totp
from app.core.security.config import ALGORITHM, SECRET_KEY
from app.core.security.intentos_login import (
    exigir_que_pueda_intentar,
    ip_de,
    registrar_acierto,
    registrar_fallo,
)
from app.core.security.sesiones import cerrar_sesiones, token_de_sesion
from app.schemas.auth import Desafio2FA, Token, TokenWithUser
from app.crud.users import get_user_by_username
from app.models.users import User, Role, PlatformRole, UserOrganization
from app.models.organization import Branch, Organization, BranchType
from app.services.audit_service import write_audit

router = APIRouter()

_INCORRECTO = "Usuario o contraseña incorrectos."
_senuelo: Optional[str] = None


def _hash_senuelo() -> str:
    """Hash de relleno: un usuario que no existe cuesta lo mismo que uno que sí."""
    global _senuelo
    if _senuelo is None:
        from app.core.security import get_password_hash
        _senuelo = get_password_hash("atlas-senuelo-no-es-una-clave")
    return _senuelo


def _incorrecto(detail: str = _INCORRECTO) -> HTTPException:
    return HTTPException(status_code=401, detail=detail,
                         headers={"WWW-Authenticate": "Bearer"})


def _abrir_sesion(request: Request, response: Response, db: Session, user: User) -> dict:
    """Token + cookie + datos de arranque: lo que devuelve un login completo."""
    # Contexto inicial: Admins/Dueños/SUPERADMIN entran a HQ aunque tengan sucursal.
    if user.role in [Role.ADMINISTRADOR, Role.DUEÑO] or user.platform_role == PlatformRole.SUPERADMIN:
        ctx_id = None
        ctx_type = "HQ"
    else:
        ctx_id = user.branch_id
        ctx_type = "HQ" if ctx_id is None else "BRANCH"

    access_token = token_de_sesion(user, ctx_id=ctx_id, ctx_type=ctx_type)

    # Cookie para las comprobaciones del lado del servidor.
    response.set_cookie(
        key="access_token",
        value=f"Bearer {access_token}",
        httponly=True,
        max_age=ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        samesite="lax",
        secure=cookie_segura(request),  # COOKIE_SECURE: auto = solo por https
    )

    # Organización del usuario: solo membresías activas, en orden fijo
    # (misma regla que el contexto).
    from app.core.tenant_context import membresia_principal
    user_org = membresia_principal(db, user.id)
    org = None
    org_id = None
    if user_org:
        org_id = user_org.organization_id
        org = db.query(Organization).filter(Organization.id == org_id).first()

    branch_obj = None
    if user.branch_id:
        branch_obj = db.query(Branch).filter(Branch.id == user.branch_id).first()

    return {
        "access_token": access_token,
        "token_type": "bearer",
        "user": {
            "id": user.id,
            "username": user.username,
            "email": user.email,
            "full_name": user.full_name,
            "role": user.role.value if user.role else "CAJERO",
            "platform_role": user.platform_role.value if user.platform_role else "NONE",
            "branch_id": user.branch_id,
            "organization_id": org_id,
            "is_active": user.is_active,
        },
        "organization": {
            "id": org.id,
            "name": org.name,
            "industry_type": org.industry_type.value if org.industry_type else None,
            "hq_branch_id": org.hq_branch_id,
        } if org else None,
        "branch": {
            "id": branch_obj.id,
            "name": branch_obj.name,
            "branch_type": branch_obj.branch_type.value,
            "is_headquarters": branch_obj.branch_type == BranchType.HQ,
        } if branch_obj else None,
    }


@router.post("/login", response_model=Union[TokenWithUser, Desafio2FA])
async def login_for_access_token(
    request: Request,
    response: Response,
    form_data: OAuth2PasswordRequestForm = Depends(),
    db: Session = Depends(get_db)
):
    """Usuario + contraseña (o PIN; OAuth2 lo manda en `password`).

    Mismo 401 para usuario inexistente, inactivo o contraseña mala: el mensaje
    no confirma qué usuarios existen. Los fallos cuentan para el freno de
    `intentos_login` (429 al pasar el tope). Con verificación en dos pasos
    activa, la contraseña correcta no abre sesión: devuelve un `challenge` de
    5 minutos que se canjea en `/login/2fa` con el código de la app.
    """
    usuario = form_data.username
    exigir_que_pueda_intentar(request, usuario)

    user = get_user_by_username(db, username=usuario)
    if user is None:
        verify_pin(form_data.password, _hash_senuelo())
    if user is None or not verify_pin(form_data.password, user.password_hash):
        registrar_fallo(request, usuario)
        raise _incorrecto()
    registrar_acierto(request, usuario)

    if user.totp_activo and totp.descifrar(user.totp_secret):
        return {
            "requires_2fa": True,
            "challenge": token_de_sesion(user, minutos=5, uso="2fa"),
        }
    return _abrir_sesion(request, response, db, user)


class SegundoPaso(BaseModel):
    challenge: str
    code: str


@router.post("/login/2fa", response_model=TokenWithUser)
async def login_segundo_paso(
    request: Request,
    response: Response,
    body: SegundoPaso,
    db: Session = Depends(get_db),
):
    """Canjea el `challenge` del login + el código de 6 dígitos por la sesión."""
    vencido = _incorrecto("El paso de verificación venció. Vuelve a iniciar sesión.")
    try:
        payload = jwt.decode(body.challenge, SECRET_KEY, algorithms=[ALGORITHM])
    except JWTError:
        raise vencido
    if payload.get("uso") != "2fa" or not payload.get("sub"):
        raise vencido
    user = get_user_by_username(db, username=payload["sub"])
    if user is None or int(payload.get("tv") or 0) != int(user.token_version or 0):
        raise vencido
    secreto = totp.descifrar(user.totp_secret) if user.totp_activo else None
    if not secreto:
        raise vencido

    exigir_que_pueda_intentar(request, user.username)
    paso = totp.verificar(secreto, body.code, user.totp_ultimo_paso)
    if paso is None:
        registrar_fallo(request, user.username)
        raise _incorrecto("Código incorrecto. Revisa tu app de autenticación.")
    registrar_acierto(request, user.username)
    user.totp_ultimo_paso = paso
    db.commit()
    return _abrir_sesion(request, response, db, user)


# --- Verificación en dos pasos de la propia cuenta ---------------------------

class ConClave(BaseModel):
    password: str


class ConCodigo(BaseModel):
    code: str


class ConClaveYCodigo(BaseModel):
    password: str
    code: str


def _exigir_clave(request: Request, user: User, password: str) -> None:
    exigir_que_pueda_intentar(request, user.username)
    if not verify_pin(password, user.password_hash):
        registrar_fallo(request, user.username)
        raise HTTPException(status_code=400, detail="La contraseña no es correcta.")


@router.get("/2fa")
def estado_2fa(current_user: User = Depends(get_current_user)):
    return {
        "activo": bool(current_user.totp_activo),
        "pendiente": bool(current_user.totp_secret) and not current_user.totp_activo,
    }


@router.post("/2fa/iniciar")
def iniciar_2fa(body: ConClave, request: Request,
                current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Genera un secreto nuevo (aún sin efecto) y lo entrega para la app."""
    _exigir_clave(request, current_user, body.password)
    if current_user.totp_activo:
        raise HTTPException(status_code=409, detail="La verificación en dos pasos ya está activa.")
    secreto = totp.nuevo_secreto()
    current_user.totp_secret = totp.cifrar(secreto)
    current_user.totp_ultimo_paso = None
    db.commit()
    return {"secreto": secreto, "uri": totp.uri_de_alta(secreto, current_user.username)}


@router.post("/2fa/activar")
def activar_2fa(body: ConCodigo, request: Request,
                current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Enciende la verificación tras comprobar un código del secreto pendiente."""
    if current_user.totp_activo:
        raise HTTPException(status_code=409, detail="La verificación en dos pasos ya está activa.")
    secreto = totp.descifrar(current_user.totp_secret)
    if not secreto:
        raise HTTPException(status_code=409, detail="Primero genera el código para tu app.")
    exigir_que_pueda_intentar(request, current_user.username)
    paso = totp.verificar(secreto, body.code)
    if paso is None:
        registrar_fallo(request, current_user.username)
        raise HTTPException(status_code=400, detail="Código incorrecto. Revisa la hora del teléfono y vuelve a intentar.")
    current_user.totp_activo = True
    current_user.totp_ultimo_paso = paso
    write_audit(db, actor_user_id=current_user.id, action="ENABLE_2FA",
                entity_type="USER", entity_id=str(current_user.id), ip=ip_de(request))
    db.commit()
    return {"activo": True}


@router.post("/2fa/desactivar")
def desactivar_2fa(body: ConClaveYCodigo, request: Request,
                   current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Apaga la verificación: pide la contraseña y un código vigente."""
    if not current_user.totp_activo:
        raise HTTPException(status_code=409, detail="La verificación en dos pasos no está activa.")
    _exigir_clave(request, current_user, body.password)
    secreto = totp.descifrar(current_user.totp_secret)
    paso = totp.verificar(secreto, body.code, current_user.totp_ultimo_paso) if secreto else None
    if paso is None:
        registrar_fallo(request, current_user.username)
        raise HTTPException(status_code=400, detail="Código incorrecto.")
    current_user.totp_activo = False
    current_user.totp_secret = None
    current_user.totp_ultimo_paso = None
    write_audit(db, actor_user_id=current_user.id, action="DISABLE_2FA",
                entity_type="USER", entity_id=str(current_user.id), ip=ip_de(request))
    db.commit()
    return {"activo": False}


@router.post("/logout-all")
def cerrar_todas_mis_sesiones(request: Request, response: Response,
                              current_user: User = Depends(get_current_user),
                              db: Session = Depends(get_db)):
    """Cierra todas las sesiones de la cuenta, esta incluida."""
    cerrar_sesiones(current_user)
    write_audit(db, actor_user_id=current_user.id, action="LOGOUT_ALL",
                entity_type="USER", entity_id=str(current_user.id), ip=ip_de(request))
    db.commit()
    response.delete_cookie("access_token")
    response.delete_cookie("support_org_id")
    return {"message": "Se cerraron todas tus sesiones."}


@router.post("/context/switch")
async def switch_context(
    request: Request,
    response: Response,
    branch_id: Optional[int] = None, # None means HQ
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Enables context switching (Impersonation).
    Only Admins or Superadmins can switch.
    """
    from app.models.users import Role, PlatformRole, UserOrganization

    # 1. Permission Check
    if current_user.role != Role.ADMINISTRADOR and current_user.platform_role != PlatformRole.SUPERADMIN:
        # Check if user has explicit Admin role in an org
        is_org_admin = db.query(UserOrganization).filter(
            UserOrganization.user_id == current_user.id,
            UserOrganization.org_role == "ADMIN",
            UserOrganization.is_active == True,  # noqa: E712
        ).first()
        if not is_org_admin:
            raise HTTPException(status_code=403, detail="No tienes permisos para cambiar de contexto")

    # 2. Verify Branch exists and belongs to organization (if branch_id provided)
    ctx_type = "HQ"
    ctx_id = None

    if branch_id:
        branch = db.query(Branch).filter(Branch.id == branch_id).first()
        if not branch:
            raise HTTPException(status_code=404, detail="Sucursal no encontrada")
        # La sucursal debe ser de una organización donde el usuario tiene
        # membresía activa (el SUPERADMIN entra a cualquiera). Se responde 404,
        # igual que si no existiera, para no confirmar ids de otras empresas.
        if current_user.platform_role != PlatformRole.SUPERADMIN:
            tiene_acceso = db.query(UserOrganization).filter(
                UserOrganization.user_id == current_user.id,
                UserOrganization.organization_id == branch.organization_id,
                UserOrganization.is_active == True,  # noqa: E712
            ).first()
            if not tiene_acceso:
                raise HTTPException(status_code=404, detail="Sucursal no encontrada")
        ctx_id = branch.id
        ctx_type = branch.branch_type.value if hasattr(branch.branch_type, 'value') else str(branch.branch_type)

    # 3. Issue New Token
    access_token = token_de_sesion(current_user, ctx_id=ctx_id, ctx_type=ctx_type)

    # 4. Update Cookie
    response.set_cookie(
        key="access_token",
        value=f"Bearer {access_token}",
        httponly=True,
        max_age=ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        samesite="lax",
        secure=cookie_segura(request),
    )

    return {"message": "Context switched successfully", "ctx_id": ctx_id, "ctx_type": ctx_type, "access_token": access_token}

@router.get("/estado-cuenta")
def estado_cuenta(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """¿Está suspendida la tienda de quien pregunta? Es la única ruta que una
    tienda suspendida puede llamar: la pantalla «Cuenta suspendida» la usa
    para pintar el motivo y para saber cuándo ya la reactivaron."""
    from app.services.suspension import estado_de_cuenta
    return estado_de_cuenta(db, current_user, request)


@router.post("/logout")
async def logout(response: Response):
    response.delete_cookie("access_token")
    response.delete_cookie("support_org_id")
    return {"message": "Logged out successfully"}
