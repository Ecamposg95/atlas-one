"""Atlas BOS modules/customers/router — CRM REST API.

DOMAIN: Customer Relationship Management
STATUS: Stable

Phase 2 / S2: moved from app/routers/customers.py. Imports point to the
local module (models, schemas) instead of the legacy global namespace.
"""
import logging
import uuid

from fastapi import APIRouter, Depends, HTTPException, status, Query
from sqlalchemy.orm import Session
from sqlalchemy import desc, func, and_
from typing import List, Optional
from decimal import Decimal

from app.core.database import get_db
from app.modules.customers.models import Customer, CustomerLedgerEntry
from app.modules.customers.schemas import (
    CustomerCreate,
    CustomerRead,
    CustomerUpdate,
    LedgerEntryResponse,
    CustomerPaymentCreate,
    AbonoResponse,
    AbonoAplicado,
    CobranzaResponse,
    ClienteCobranzaOut,
    ResumenCobranza,
    DeudaAnteriorCreate,
    DeudaAnteriorResponse,
)
from app.core.security import get_current_user
from app.core.security.guards import require_admin_or_owner
from app.core.permissions import require_module
from app.models import User
from app.core.tenant_context import get_current_active_organization

logger = logging.getLogger(__name__)

# El CRM se abre por módulo, no por defecto: hasta 2026-09-22 este router no
# tenía NINGÚN candado y cualquier sesión válida hacía el CRUD completo de
# clientes —incluido borrar— en cualquier organización a la que perteneciera.
# `crm` entró a los presets ATLAS_POS y ATLAS_POS_BOUTIQUE en el mismo cambio
# (scripts/init_presets_v2.py + su backfill), así que las tiendas de mostrador
# lo tienen encendido; las que no lo tengan ven 403 en toda la pantalla.
router = APIRouter(dependencies=[Depends(require_module("crm"))])


def _vincular_portal_a_org(db: Session, portal_user: User, org_id: int) -> None:
    """Da de alta (idempotente) la membresía del usuario de portal en la org.

    `get_current_active_organization` resuelve el tenant únicamente por
    `user_organizations`: un cliente con portal pero sin esa fila no puede
    usar NINGÚN endpoint org-scoped (403). Solo aplica a cuentas CLIENTE —
    nunca se le agrega una organización a una cuenta de personal que resulte
    compartir el correo. Auditoría A-7.
    """
    from app.models.users import Role, UserOrganization

    rol = getattr(portal_user.role, "value", portal_user.role)
    if str(rol) != Role.CLIENTE.value:
        return
    ya = db.query(UserOrganization).filter(
        UserOrganization.user_id == portal_user.id,
        UserOrganization.organization_id == org_id,
    ).first()
    if ya is not None:
        if not ya.is_active:
            ya.is_active = True
        return
    db.add(UserOrganization(
        user_id=portal_user.id,
        organization_id=org_id,
        org_role="MEMBER",
        is_active=True,
    ))


# --------------------------------------------------------------------------
# 0. STATS (KPIs)
# --------------------------------------------------------------------------
@router.get("/stats")
def get_customer_stats(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: int = Depends(get_current_active_organization),
):
    base = db.query(Customer).filter(
        Customer.is_active == True,
        Customer.organization_id == org_id,
    )
    total = base.count()
    total_debt = db.query(func.coalesce(func.sum(Customer.current_balance), 0)).filter(
        Customer.is_active == True,
        Customer.organization_id == org_id,
        Customer.current_balance > 0,
    ).scalar()
    total_credit = db.query(func.coalesce(func.sum(Customer.current_balance), 0)).filter(
        Customer.is_active == True,
        Customer.organization_id == org_id,
        Customer.current_balance < 0,
    ).scalar()
    return {
        "total": total,
        "total_debt": round(float(total_debt), 2),
        "total_credit": round(abs(float(total_credit)), 2),
        "with_debt": base.filter(Customer.current_balance > 0).count(),
        "with_credit": base.filter(Customer.current_balance < 0).count(),
    }


@router.get("/cobranza", response_model=CobranzaResponse)
def cuentas_por_cobrar_endpoint(
    branch_id: Optional[int] = None,
    bucket: Optional[str] = None,
    search: Optional[str] = None,
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    order: str = Query("saldo", pattern="^(saldo|antiguedad)$"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: int = Depends(get_current_active_organization),
):
    """Cuentas por cobrar (spec 2026-10-29 §3.1): quién debe, cuánto, desde
    cuándo. Solo roles de oficina. Va antes de `GET /{customer_id}` para que
    "cobranza" no se intente leer como id."""
    from app.models.users import PlatformRole
    from app.services.metricas_ventas import HQ_ROLES
    from app.modules.customers.services import BUCKETS, cuentas_por_cobrar

    rol = str(getattr(current_user.role, "value", current_user.role))
    if rol not in HQ_ROLES and getattr(current_user, "platform_role", None) != PlatformRole.SUPERADMIN:
        raise HTTPException(status_code=403, detail="Solo administración puede ver las cuentas por cobrar")
    if bucket and bucket not in BUCKETS:
        raise HTTPException(status_code=422, detail=f"bucket debe ser uno de: {', '.join(BUCKETS)}")
    # Mismo criterio que el Inicio (`reports_inicio._sucursal_del_inicio`): el
    # GERENTE solo ve su sucursal y el `branch_id` que mande se ignora, para
    # que la tarjeta "Por cobrar" y esta pantalla den las mismas cifras.
    if rol == "GERENTE" and getattr(current_user, "platform_role", None) != PlatformRole.SUPERADMIN:
        if not current_user.branch_id:
            raise HTTPException(status_code=403, detail="Tu usuario no tiene una sucursal asignada")
        branch_id = current_user.branch_id

    resumen, filas = cuentas_por_cobrar(
        db, org_id=org_id, branch_id=branch_id, bucket=bucket, search=search, order=order)
    pagina = filas[skip: skip + limit]
    return CobranzaResponse(
        resumen=ResumenCobranza(**resumen),
        total=len(filas),
        items=[
            ClienteCobranzaOut(
                id=f.customer.id, name=f.customer.name, phone=f.customer.phone, balance=f.balance,
                cargo_mas_viejo=f.cargo_mas_viejo, dias=f.dias, ultimo_abono=f.ultimo_abono,
                branch_id=f.branch_id, branch_name=f.branch_name,
                tickets_abiertos=f.tickets_abiertos, antiguedad=f.antiguedad,
            )
            for f in pagina
        ],
    )


# --------------------------------------------------------------------------
# 1. LISTAR CLIENTES
# --------------------------------------------------------------------------
@router.get("/")
def get_customers(
    skip: int = 0,
    limit: int = 100,
    search: str = None,
    balance_filter: Optional[str] = Query(None),  # 'debt' | 'credit' | None
    paginate: bool = Query(False),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: int = Depends(get_current_active_organization)
):
    query = db.query(Customer).filter(
        Customer.is_active == True,
        Customer.organization_id == org_id
    )
    
    if search:
        # Búsqueda multi-campo insensible a mayúsculas
        search_fmt = f"%{search}%"
        from sqlalchemy import or_
        query = query.filter(
            or_(
                Customer.name.ilike(search_fmt),
                Customer.tax_id.ilike(search_fmt),
                Customer.email.ilike(search_fmt),
                Customer.phone.ilike(search_fmt)
            )
        )
        
    if balance_filter == 'debt':
        query = query.filter(Customer.current_balance > 0)
    elif balance_filter == 'credit':
        query = query.filter(Customer.current_balance < 0)

    total = query.count()
    customers = query.order_by(Customer.name).offset(skip).limit(limit).all()

    # Enrich with Portal Status
    # Optimization: We could do a join, but for <100 customers, a list of emails check is fine or just check one by one.
    # Let's do a bulk check for emails that exist in User table.
    if customers:
        customer_emails = [c.email for c in customers if c.email]
        if customer_emails:
            from app.models.users import User, Role
            portal_users = db.query(User.username).filter(
                User.username.in_(customer_emails),
                User.role == Role.CLIENTE
            ).all()
            active_emails = {u.username for u in portal_users}
            
            for c in customers:
                if c.email and c.email in active_emails:
                    c.portal_active = True
                else:
                    c.portal_active = False
                    
    serialized = [CustomerRead.model_validate(c) for c in customers]
    if paginate:
        return {"items": serialized, "total": total, "skip": skip, "limit": limit}
    return serialized

# --------------------------------------------------------------------------
# 2. OBTENER DETALLE (INDIVIDUAL)
# --------------------------------------------------------------------------
@router.get("/{customer_id}", response_model=CustomerRead)
def get_customer(
    customer_id: int, 
    db: Session = Depends(get_db),
    org_id: int = Depends(get_current_active_organization)
):
    customer = db.query(Customer).filter(Customer.id == customer_id, Customer.organization_id == org_id).first()
    if not customer:
        raise HTTPException(status_code=404, detail="Cliente no encontrado")
        
    # Check Portal Status
    if customer.email:
        from app.models.users import User, Role
        user_exists = db.query(User).filter(User.username == customer.email, User.role == Role.CLIENTE).first()
        customer.portal_active = bool(user_exists)
    else:
        customer.portal_active = False
        
    return customer

# --------------------------------------------------------------------------
# 3. CREAR CLIENTE
# --------------------------------------------------------------------------
@router.post("", response_model=CustomerRead, include_in_schema=False)
@router.post("/", response_model=CustomerRead)
def create_customer(
    customer_in: CustomerCreate, 
    db: Session = Depends(get_db), 
    current_user: User = Depends(get_current_user),
    org_id: int = Depends(get_current_active_organization)
):
    from app.modules.customers import crm
    from app.services.ventas_cajero import es_cajero
    if es_cajero(current_user):
        # Alta rápida del mostrador: nombre y teléfono (más correo y nota). El
        # crédito, lo fiscal, el tipo y los campos propios son de la gerencia.
        customer_in = CustomerCreate(**{k: getattr(customer_in, k) for k in crm.CAMPOS_DE_CAJA})
    tipo_cliente = crm.normalizar_tipo(customer_in.tipo)
    campos_propios = crm.limpiar_valores(db, org_id, customer_in.campos)

    # Validar RFC único (si no es nulo y no es el genérico XAXX010101000)
    if customer_in.tax_id and len(customer_in.tax_id) > 10: 
        exists = db.query(Customer).filter(
            Customer.tax_id == customer_in.tax_id, 
            Customer.tax_id != "XAXX010101000", # Excepción para Público General
            Customer.organization_id == org_id
        ).first()
        if exists:
            raise HTTPException(status_code=400, detail=f"El RFC {customer_in.tax_id} ya está registrado.")

    # Validar Correo Electrónico único (si no es nulo)
    if customer_in.email:
        email_exists = db.query(Customer).filter(
            Customer.email == customer_in.email,
            Customer.is_active == True, # Solo checar activos
            Customer.organization_id == org_id
        ).first()
        if email_exists:
            raise HTTPException(status_code=400, detail=f"El correo electrónico {customer_in.email} ya está registrado.")

    # Validar Teléfono único (si no es nulo)
    if customer_in.phone:
        phone_exists = db.query(Customer).filter(
            Customer.phone == customer_in.phone,
            Customer.is_active == True, # Solo checar activos
            Customer.organization_id == org_id
        ).first()
        if phone_exists:
            raise HTTPException(status_code=400, detail=f"El teléfono {customer_in.phone} ya está registrado.")

    new_customer = Customer(
        name=customer_in.name,
        tax_id=customer_in.tax_id,
        tax_system=customer_in.tax_system,
        email=customer_in.email,
        phone=customer_in.phone,
        address=customer_in.address,
        zip_code=customer_in.zip_code,
        has_credit=customer_in.has_credit,
        credit_limit=customer_in.credit_limit,
        credit_days=customer_in.credit_days,
        notes=customer_in.notes,
        tipo=tipo_cliente,
        birthday=customer_in.birthday,
        company=customer_in.company,
        campos=campos_propios or None,
        current_balance=0, # Empieza en cero
        organization_id=org_id
    )
    
    db.add(new_customer)
    db.commit()
    db.refresh(new_customer)

    # PORTAL ACCESS LOGIC
    if customer_in.enable_portal and customer_in.email and customer_in.password:
        from app.models.users import User, Role
        from app.core.security import get_password_hash
        
        # Check if user exists
        existing_user = db.query(User).filter(User.username == customer_in.email).first()
        
        if not existing_user:
            # Create new CLIENT user
            new_user = User(
                username=customer_in.email,
                full_name=customer_in.name,
                email=customer_in.email,
                password_hash=get_password_hash(customer_in.password),
                role=Role.CLIENTE,
                is_active=True
            )
            db.add(new_user)
            db.flush()
            # Sin esta fila el portal nace inservible: `get_current_active_
            # organization` resuelve el tenant EXCLUSIVAMENTE por
            # `user_organizations`, así que el cliente recién creado recibía
            # 403 ("User belongs to no active organizations") en todos los
            # endpoints org-scoped, con o sin header. Auditoría A-7.
            _vincular_portal_a_org(db, new_user, org_id)
            db.commit()
        else:
            # Optionally update existing user role if not ADMIN/STAFF?
            # For now, we assume if user exists, they are linked.
            # We might want to ensure they have CLIENTE role capability or just assume email link is enough.
            pass
    return new_customer

# --------------------------------------------------------------------------
# 4. ACTUALIZAR CLIENTE (PUT)
# --------------------------------------------------------------------------
@router.put("/{customer_id}", response_model=CustomerRead)
def update_customer(
    customer_id: int, 
    customer_in: CustomerUpdate, 
    db: Session = Depends(get_db), 
    current_user: User = Depends(get_current_user),
    org_id: int = Depends(get_current_active_organization)
):
    customer = db.query(Customer).filter(
        Customer.id == customer_id,
        Customer.organization_id == org_id
    ).first()
    if not customer:
        raise HTTPException(status_code=404, detail="Cliente no encontrado")
    
    # Actualizamos campos dinámicamente
    update_data = customer_in.dict(exclude_unset=True)
    from app.modules.customers import crm
    from app.services.ventas_cajero import es_cajero
    if es_cajero(current_user):
        # La caja corrige nombre, teléfono, correo y nota; lo demás (crédito,
        # fiscal, tipo, campos propios, portal) es de la gerencia.
        fuera = [k for k in update_data if k not in crm.CAMPOS_DE_CAJA]
        if fuera:
            raise HTTPException(
                status_code=403,
                detail="Desde la caja solo se corrigen nombre, teléfono, correo y nota. Lo demás lo edita el gerente.",
            )
    if "tipo" in update_data:
        update_data["tipo"] = crm.normalizar_tipo(update_data["tipo"])
    if "campos" in update_data:
        # Se mezclan sobre lo guardado: un campo retirado conserva su valor.
        update_data["campos"] = {**(customer.campos or {}), **crm.limpiar_valores(db, org_id, update_data["campos"])}
    for field, value in update_data.items():
        if hasattr(customer, field):
            setattr(customer, field, value)
            
    db.commit()
    db.refresh(customer)

    # PORTAL ACCESS LOGIC (Update/Enable)
    if (customer_in.enable_portal or customer_in.password) and customer.email and not es_cajero(current_user):
        from app.models.users import User, Role
        from app.core.security import get_password_hash
        
        user = db.query(User).filter(User.username == customer.email).first()
        
        if not user:
            # Create if explicitly requested via enable_portal or password provided
            if customer_in.password:
                new_user = User(
                    username=customer.email,
                    full_name=customer.name,
                    email=customer.email,
                    password_hash=get_password_hash(customer_in.password),
                    role=Role.CLIENTE,
                    is_active=True
                )
                db.add(new_user)
                db.flush()
                _vincular_portal_a_org(db, new_user, org_id)
                db.commit()
        else:
            # Update password if provided
            if customer_in.password:
                user.password_hash = get_password_hash(customer_in.password)
                from app.core.security.sesiones import cerrar_sesiones
                cerrar_sesiones(user)
            # Alta vieja (o portal habilitado después): si el usuario del
            # portal quedó sin membresía, se la damos ahora. Solo para
            # usuarios CLIENTE: jamás se le agrega una organización a una
            # cuenta de personal que resulte tener el mismo correo. A-7.
            _vincular_portal_a_org(db, user, org_id)
            db.commit()

    return customer

# --------------------------------------------------------------------------
# 5. ELIMINAR (SOFT DELETE)
# --------------------------------------------------------------------------
@router.delete("/{customer_id}", response_model=CustomerRead)
def delete_customer(
    customer_id: int, 
    db: Session = Depends(get_db), 
    current_user: User = Depends(require_admin_or_owner),
    org_id: int = Depends(get_current_active_organization)
):
    """Baja lógica del cliente. Solo administrador/dueño: la cajera consulta y
    edita su cartera, pero dar de baja a un cliente (con su historial de
    crédito colgando) es decisión de quien responde por el negocio."""
    customer = db.query(Customer).filter(
        Customer.id == customer_id,
        Customer.organization_id == org_id
    ).first()
    if not customer:
        raise HTTPException(status_code=404, detail="Cliente no encontrado")
        
    # No eliminar si tiene deuda
    if customer.current_balance > 0:
        raise HTTPException(
            status_code=400, 
            detail=f"No se puede eliminar. El cliente tiene una deuda pendiente de ${customer.current_balance}"
        )

    customer.is_active = False # Soft Delete
    db.commit()
    return customer

# --------------------------------------------------------------------------
# 6. ESTADO DE CUENTA (MOVIMIENTOS)
# --------------------------------------------------------------------------
@router.get("/{customer_id}/statement", response_model=List[LedgerEntryResponse])
def get_customer_statement(
    customer_id: int, 
    limit: int = 50,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: int = Depends(get_current_active_organization)
):
    """
    Obtiene el historial de cargos y abonos del cliente.
    """
    # Verificar que el cliente exista
    customer = db.query(Customer).filter(Customer.id == customer_id, Customer.organization_id == org_id).first()
    if not customer:
        raise HTTPException(status_code=404, detail="Cliente no encontrado")
        
    query = db.query(CustomerLedgerEntry).filter(
            CustomerLedgerEntry.customer_id == customer_id,
            CustomerLedgerEntry.organization_id == org_id
        )
    
    if start_date:
        query = query.filter(CustomerLedgerEntry.created_at >= f"{start_date} 00:00:00")
    if end_date:
        query = query.filter(CustomerLedgerEntry.created_at <= f"{end_date} 23:59:59")
        
    entries = query.order_by(desc(CustomerLedgerEntry.created_at)).limit(limit).all()
        
    return entries

@router.get("/{customer_id}/unpaid-documents")
def get_customer_unpaid_documents(
    customer_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: int = Depends(get_current_active_organization)
):
    """Tickets del cliente que todavía deben algo, del más viejo al más nuevo.

    El saldo de cada ticket sale del ledger (`services.saldo_documento`): lo
    que cargó menos lo abonado, incluido lo que un abono libre le repartió.
    Antes se calculaba `total − pagos` sobre cualquier documento, así que un
    ticket cancelado o un pedido que nunca cargó nada seguían apareciendo
    "por cobrar". Útil para elegir a qué ticket aplicar un abono.
    """
    from app.modules.customers.services import documentos_abiertos

    customer = db.query(Customer).filter(Customer.id == customer_id, Customer.organization_id == org_id).first()
    if not customer:
        raise HTTPException(404, "Cliente no encontrado")

    results = []
    for abierto in documentos_abiertos(db, org_id=org_id, customer=customer):
        doc = abierto.documento
        total = Decimal(str(doc.total_amount or 0))
        results.append({
            "id": doc.id,
            "folio": abierto.folio,
            "created_at": doc.created_at.isoformat() if doc.created_at else None,
            "total_amount": float(total),
            "paid_amount": float(max(Decimal("0.00"), total - abierto.saldo)),
            "balance": float(abierto.saldo),
            "doc_type": getattr(doc.doc_type, "value", doc.doc_type),
        })
    return results

# Recibir un abono es cobrar en el mostrador, y cobrar es de la cajera: este
# endpoint exige caja abierta a QUIEN cobra cuando el abono es en efectivo
# (misma regla que el checkout). Dejarlo solo en manos del administrador lo
# dejaba inservible: desde el 2026-09-22 el admin ya no tiene punto de venta
# ni turno de caja, asi que un abono en efectivo le respondia 409 y nadie
# podia recibirlo. Lo que SI es de administracion —borrar un cliente— sigue
# con `require_admin_or_owner`.
@router.post("/{customer_id}/pay", response_model=AbonoResponse)
def register_customer_payment(
    customer_id: int,
    payment_in: CustomerPaymentCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: int = Depends(get_current_active_organization)
):
    """
    Registra un abono/pago de un cliente y actualiza su saldo.
    Si se proporciona sales_document_id, vincula el pago a ese documento específico.

    Cualquier rol con el módulo `crm` puede abonar; el efectivo exige caja
    abierta de quien cobra (y sucursal). Devuelve qué tickets cubrió y el saldo
    antes/después (spec 2026-10-29 §4.2).
    """
    from app.models import SalesDocument
    from app.models.sales import DocumentStatus
    
    customer = db.query(Customer).filter(Customer.id == customer_id, Customer.organization_id == org_id).first()
    if not customer:
        raise HTTPException(404, "Cliente no encontrado")

    if payment_in.amount <= 0:
        raise HTTPException(400, "El monto del pago debe ser mayor a cero")

    from app.modules.customers.services import aplicar_abono, cliente_con_candado, saldo_documento

    # Candados (auditoría 2026-09-22, M12). Sin ellos, dos abonos simultáneos
    # al mismo ticket leían el mismo saldo, pasaban los dos el guard de
    # sobrepago y el ticket se cobraba dos veces. Se toman en el orden global
    # (documento de venta → cliente, el mismo de cobrar y cancelar una venta)
    # para no interbloquearse con esas rutas. No-op en SQLite.
    # Validate document if provided
    doc = None
    if payment_in.sales_document_id:
        doc = db.query(SalesDocument).filter(
            SalesDocument.id == payment_in.sales_document_id,
            SalesDocument.customer_id == customer_id,
            SalesDocument.organization_id == org_id
        ).with_for_update(of=SalesDocument).first()

        if not doc:
            raise HTTPException(404, "Documento de venta no encontrado o no pertenece al cliente")
    else:
        # Abono libre: se reparte entre los tickets PENDING del cliente y los
        # va cerrando; se bloquean todos, en orden de id, antes que al cliente.
        db.query(SalesDocument.id).filter(
            SalesDocument.customer_id == customer_id,
            SalesDocument.organization_id == org_id,
            SalesDocument.status == DocumentStatus.PENDING,
        ).order_by(SalesDocument.id).with_for_update().all()

    # La fila del cliente: a partir de aquí el saldo y el ledger que se leen
    # ya no los puede mover otra petición hasta el commit. El segundo abono
    # espera aquí y, al entrar, ve lo que asentó el primero.
    customer = cliente_con_candado(db, org_id=org_id, customer_id=customer_id)
    if customer is None:
        raise HTTPException(404, "Cliente no encontrado")

    if doc is not None:
        # ATS-37: el abono a un ticket no puede exceder lo que ESE ticket debe.
        # Antes se comparaba contra el saldo total del cliente, así que con dos
        # tickets fiados se podía "abonar" a uno más de lo que valía. Los
        # abonos libres (sin documento) se permiten siempre: lo que sobre queda
        # como saldo a favor.
        saldo_doc = saldo_documento(db, org_id=org_id, documento=doc, customer_id=customer.id)
        if payment_in.amount > saldo_doc + Decimal("0.01"):
            raise HTTPException(
                status_code=422,
                detail=f"El monto del abono (${payment_in.amount}) excede lo que debe el ticket (${saldo_doc})."
            )

    from app.models.sales import Payment as SalesPayment, DocumentStatus, PaymentMethod as SalesPaymentMethod
    try:
        method_enum = SalesPaymentMethod(payment_in.method.upper())
    except (ValueError, AttributeError):
        method_enum = SalesPaymentMethod.CASH

    # --- Caja que recibe el abono (y guard de efectivo) ---
    # El abono debe acreditarse a la caja de QUIEN LO COBRA hoy, no a la del
    # documento de venta original (que puede llevar semanas cerrada). Mismo
    # criterio que el checkout (app/routers/sales.py ~linea 783): sesion OPEN
    # de current_user por user_id + branch_id.
    from app.models.cash import CashSession, CashSessionStatus
    active_cash = db.query(CashSession.id).filter(
        CashSession.user_id == current_user.id,
        CashSession.branch_id == current_user.branch_id,
        CashSession.status == CashSessionStatus.OPEN,
    ).first()
    cash_session_id_value = active_cash[0] if active_cash else None

    # Replica del guard H-5 del checkout (app/routers/sales.py:419-450): el
    # efectivo es fisico y no admite excepciones de rol — si estos billetes
    # entran a un cajon de sucursal, tiene que haber una caja abierta que
    # responda por ellos. Sin este guard el pago nacia con cash_session_id en
    # NULL, caia a la rama de respaldo por documento de
    # `session_payments_filter` y se sumaba al esperado de la sesion de la
    # venta original —cerrada y cuadrada dias antes—, que pasaba a mostrar un
    # faltante por el monto del abono.
    #
    # Una diferencia deliberada con el checkout: solo el efectivo exige turno;
    # tarjeta y transferencia se siguen registrando sin caja (no tocan el
    # cajon) y se atribuyen cuando hay una abierta.
    cobra_efectivo = method_enum == SalesPaymentMethod.CASH
    # Spec 2026-10-29 §6.1: sin sucursal no hay cajón que responda por los
    # billetes. Antes el rol de oficina quedaba exento y el efectivo nacía
    # sin caja (caía al respaldo por documento del corte original); ahora
    # solo tarjeta y transferencia pasan sin sucursal.
    if cobra_efectivo and not current_user.branch_id:
        raise HTTPException(
            status_code=422,
            detail="Para recibir efectivo elige una sucursal con caja abierta; tarjeta y transferencia sí se pueden registrar",
        )
    requiere_caja = cobra_efectivo
    if requiere_caja and cash_session_id_value is None:
        logger.warning(
            "BLOCKED_CUSTOMER_PAYMENT: user_id=%s branch_id=%s customer_id=%s "
            "sales_document_id=%s reason=no_open_cash_session_cash_payment",
            current_user.id, current_user.branch_id, customer_id,
            payment_in.sales_document_id,
        )
        raise HTTPException(
            status_code=409,
            detail="Debes abrir caja antes de cobrar en efectivo",
        )

    # 1 y 2. Bajar el saldo y asentarlo en el ledger, ticket por ticket.
    # Con documento, todo va a ese ticket; sin documento (abono libre) se
    # reparte del ticket más viejo al más nuevo y cada ticket que se cubre
    # pasa a PAID. Antes el abono libre bajaba el saldo y dejaba todos los
    # tickets PENDING para siempre, y el ticket solo se marcaba PAID cuando
    # el saldo TOTAL del cliente llegaba a cero (con dos tickets fiados,
    # liquidar el primero no lo cerraba).
    saldo_antes = Decimal(str(customer.current_balance or 0))
    # El id del Payment se fija ya (el default del modelo corre al flush): su
    # folio AB-… marca los asientos y así el recibo los reconoce sin ambigüedad.
    payment_id = str(uuid.uuid4())
    asientos = aplicar_abono(
        db,
        org_id=org_id,
        customer=customer,
        amount=payment_in.amount,
        documento=doc,
        referencia=payment_in.reference or payment_in.method,
        recibo=f"AB-{payment_id[:8].upper()}",
    )

    # ATS-37: Create a Payment record linked to the SalesDocument
    # (`method_enum` y `cash_session_id_value` se resolvieron arriba, antes de
    # tocar el saldo, porque el guard de efectivo depende de ambos.)
    payment_record = SalesPayment(
        id=payment_id,
        sales_document_id=payment_in.sales_document_id,
        customer_id=customer.id,
        created_by_id=current_user.id,
        amount=payment_in.amount,
        method=method_enum,
        reference=payment_in.reference,
        organization_id=org_id,
        cash_session_id=cash_session_id_value,
    )
    db.add(payment_record)
    db.flush()

    # Qué tickets cubrió el abono (un asiento por ticket; el asiento sin
    # documento es lo que quedó a favor del cliente).
    from app.modules.customers.services import CENTAVO, CERO, DocumentoAbierto
    ids = [a.sales_document_id for a in asientos if a.sales_document_id]
    docs = {d.id: d for d in db.query(SalesDocument).filter(SalesDocument.id.in_(ids)).all()} if ids else {}
    applied = [
        AbonoAplicado(
            sales_document_id=a.sales_document_id,
            folio=DocumentoAbierto(documento=docs[a.sales_document_id], saldo=CERO).folio,
            amount=-Decimal(str(a.amount)),
            # Por la deuda que queda, no por el estatus: un ticket que no está
            # PENDING (p. ej. REFUNDED_PARTIAL) no se marca PAID aunque ya no deba.
            paid_in_full=saldo_documento(
                db, org_id=org_id, documento=docs[a.sales_document_id], customer_id=customer.id,
            ) <= CENTAVO / 2,
        )
        for a in asientos if a.sales_document_id in docs
    ]
    from app.modules.customers.services import es_abono_a_deuda_anterior
    deuda_anterior = sum((-Decimal(str(a.amount)) for a in asientos if es_abono_a_deuda_anterior(a)), Decimal("0"))
    unapplied = sum((-Decimal(str(a.amount)) for a in asientos
                     if not a.sales_document_id and not es_abono_a_deuda_anterior(a)), Decimal("0"))

    db.commit()
    for a in asientos:
        db.refresh(a)
    db.refresh(payment_record)
    return AbonoResponse(
        entries=[LedgerEntryResponse.model_validate(a) for a in asientos],
        customer_balance_before=saldo_antes,
        customer_balance_after=Decimal(str(customer.current_balance)),
        applied=applied,
        unapplied=unapplied,
        deuda_anterior=deuda_anterior,
        payment_id=payment_record.id,
        method=method_enum.value,
        reference=payment_in.reference,
        received_at=payment_record.created_at,
    )

# --------------------------------------------------------------------------
# DEUDA ANTERIOR (lo que ya se debía antes del sistema: la libreta)
# --------------------------------------------------------------------------
# Cargarla o quitarla es de dueño/administrador: sube una deuda sin ticket que
# nadie cobró en el mostrador. Abonarla sigue siendo de quien tiene la caja
# (POST /pay), y el abono libre la cubre antes que los tickets.
@router.post("/{customer_id}/deuda-anterior", response_model=DeudaAnteriorResponse)
def cargar_deuda_anterior_endpoint(
    customer_id: int,
    datos: DeudaAnteriorCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin_or_owner),
    org_id: int = Depends(get_current_active_organization),
):
    from app.modules.customers.services import DeudaAnteriorInvalida, cargar_deuda_anterior
    from app.services.audit_service import write_audit

    from app.modules.customers.services import cliente_con_candado
    customer = cliente_con_candado(db, org_id=org_id, customer_id=customer_id)
    if not customer:
        raise HTTPException(404, "Cliente no encontrado")
    try:
        entry = cargar_deuda_anterior(db, org_id=org_id, customer=customer, amount=datos.amount,
                                      fecha=datos.fecha, nota=datos.nota)
    except DeudaAnteriorInvalida as e:
        raise HTTPException(status_code=422, detail=str(e))
    write_audit(db, actor_user_id=current_user.id, action="CUSTOMER_DEUDA_ANTERIOR_CREATE",
                entity_type="CustomerLedgerEntry", entity_id=entry.id, organization_id=org_id,
                meta={"customer_id": customer.id, "amount": str(datos.amount),
                      "fecha": datos.fecha.isoformat(), "nota": datos.nota})
    db.commit()
    db.refresh(entry)
    db.refresh(customer)
    return DeudaAnteriorResponse(entry=LedgerEntryResponse.model_validate(entry),
                                 customer_balance=Decimal(str(customer.current_balance)))


@router.delete("/{customer_id}/deuda-anterior/{entry_id}", response_model=DeudaAnteriorResponse)
def quitar_deuda_anterior_endpoint(
    customer_id: int,
    entry_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_admin_or_owner),
    org_id: int = Depends(get_current_active_organization),
):
    from app.modules.customers.services import DeudaAnteriorConAbonos, quitar_deuda_anterior
    from app.services.audit_service import write_audit

    from app.modules.customers.services import cliente_con_candado
    customer = cliente_con_candado(db, org_id=org_id, customer_id=customer_id)
    if not customer:
        raise HTTPException(404, "Cliente no encontrado")
    try:
        monto = quitar_deuda_anterior(db, org_id=org_id, customer=customer, entry_id=entry_id)
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except DeudaAnteriorConAbonos as e:
        raise HTTPException(status_code=409, detail=str(e))
    write_audit(db, actor_user_id=current_user.id, action="CUSTOMER_DEUDA_ANTERIOR_DELETE",
                entity_type="CustomerLedgerEntry", entity_id=entry_id, organization_id=org_id,
                meta={"customer_id": customer.id, "amount": str(monto)})
    db.commit()
    db.refresh(customer)
    return DeudaAnteriorResponse(entry=None, customer_balance=Decimal(str(customer.current_balance)))


from fastapi import Response
from app.modules.customers.statement_pdf import (
    build_statement_context,
    generate_account_statement_pdf,
)

@router.get("/{customer_id}/pdf-statement")
def get_customer_statement_pdf(
    customer_id: int,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: int = Depends(get_current_active_organization)
):
    from app.modules.tenants.models import Organization

    customer = db.query(Customer).filter(
        Customer.id == customer_id,
        Customer.organization_id == org_id
    ).first()
    if not customer:
        raise HTTPException(404, "Cliente no encontrado")

    query = db.query(CustomerLedgerEntry).filter(
        CustomerLedgerEntry.customer_id == customer_id,
        CustomerLedgerEntry.organization_id == org_id
    )

    # 1. Calcular Saldo Anterior (si hay start_date)
    previous_balance = Decimal("0.00")
    if start_date:
        # Sumar todo lo anterior a start_date
        prev_sum = db.query(func.sum(CustomerLedgerEntry.amount)).filter(
            CustomerLedgerEntry.customer_id == customer_id,
            CustomerLedgerEntry.organization_id == org_id,
            CustomerLedgerEntry.created_at < f"{start_date} 00:00:00"
        ).scalar()
        if prev_sum:
            previous_balance = prev_sum

    # 2. Filtrar entradas del periodo
    if start_date:
        query = query.filter(CustomerLedgerEntry.created_at >= f"{start_date} 00:00:00")
    if end_date:
        query = query.filter(CustomerLedgerEntry.created_at <= f"{end_date} 23:59:59")

    # Ordenar por fecha ASCENDENTE para el estado de cuenta (linea de tiempo)
    entries = query.order_by(CustomerLedgerEntry.created_at.asc()).all()

    # Recuperar Organization del tenant
    organization = db.query(Organization).filter(Organization.id == org_id).first()

    context = build_statement_context(
        customer,
        entries,
        organization=organization,
        start_date=start_date,
        end_date=end_date,
        previous_balance=previous_balance,
    )
    pdf_content = generate_account_statement_pdf(context)

    return Response(
        content=pdf_content,
        media_type="application/pdf",
        headers={"Content-Disposition": f"attachment; filename=EdoCuenta_{customer.tax_id or 'Cliente'}.pdf"}
    )