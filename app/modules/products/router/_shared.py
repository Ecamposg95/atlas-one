"""Shared imports, helpers, schemas and constants used across the
``app.routers.products`` sub-package.

Created by the Sprint 5b split of the original 3.4k-line ``products.py``.
Single source of truth for helpers that two or more sub-modules need
(role gate, ProductRead enrichment, Excel-row coercers).
"""
from __future__ import annotations
import logging

from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form
from pydantic import BaseModel
from sqlalchemy.orm import Session, joinedload, contains_eager, selectinload
from typing import List, Literal, Optional
from decimal import Decimal
from sqlalchemy import or_, and_, func
import io
import csv
import math
from datetime import datetime, timedelta

from app.core.database import get_db
from app.models import (
    Product, ProductVariant, StockOnHand, User,
    InventoryMovement, MovementType, Department, ProductPrice,
    PackagingUnit, Brand, ProductBranchStatus
)
from app.models.organization import Branch, BranchType
from app.crud.products import (
    query_visible_products,
    get_product_if_visible,
    get_variant_if_visible,
    _is_admin,
    resolve_pbs_target_branch,
    update_branch_override,
    assert_variants_belong_to_org,
    assert_branches_belong_to_org,
    log_pbs_change,
)
from app.modules.products.sale_name import sale_name, variant_sale_name
from app.modules.products.services.precio_sucursal import edita_precio_base, precio_por_sucursal_activo
from app.modules.products.schemas import (
    ProductCreate, ProductRead, ProductUpdate,
    DepartmentRead, StockLevel, BatchActionRequest, ProductListResponse,
    BranchStatusUpdate, PBSResponse,
    BulkToggleBranchStatusRequest, BranchStatusFlagsUpdate, PackagingUpdate,
    PbsCloneRequest, PbsCloneResponse,
)
from app.schemas.departments import (
    DepartmentCreate, DepartmentUpdate, DepartmentResponse,
)
from app.schemas.brands import BrandCreate, BrandUpdate, BrandResponse
from app.core.security import get_current_user
from app.core.tenant_context import get_current_active_organization
from app.services.metricas_ventas import ve_costos

logger = logging.getLogger(__name__)

# Fuente única: `services/comun.py` (los servicios no pueden importar de aquí).
# Se conservan los nombres históricos para los sub-routers que ya los usan.
from app.modules.products.services.comun import (  # noqa: E402
    MANAGER_ROLES as _MANAGER_ROLES,
    PRODUCT_ADVANCED_ROLES as _PRODUCT_ADVANCED_ROLES,
    ROLES_FOTOS as _ROLES_FOTOS,
    celda_decimal as _safe_decimal,
    celda_texto as _safe_str,
    celda_vacia as _is_na,
    variante_principal,
    variantes_vivas,
)


def exigir_rol_de_catalogo(current_user: User, accion: str) -> None:
    """403 si el rol no da de alta ni edita catálogo (hueco 22 de docs/RBAC.md).

    Mismo conjunto que borrar/editar producto (`PRODUCT_ADVANCED_ROLES`). El
    VENDEDOR consulta productos (su pantalla es de solo lectura) y solo sube
    fotos (`ROLES_FOTOS`); SOPORTE_OPERATIVO, solo consulta."""
    if current_user.role not in _PRODUCT_ADVANCED_ROLES:
        raise HTTPException(status_code=403, detail=f"Tu rol no puede {accion}.")



def aplanar_sale_name(p_read: ProductRead, p: Product) -> None:
    """Llena `sale_name` en el producto y en cada variante leida.

    Unica fuente para todas las rutas de lectura (`_compute_product_read` y
    `GET /products/search`): si una lo calculara aparte, el POS y la ficha
    podrian llamar distinto a la misma prenda.

    `p.brand` solo se toca si hay `brand_id`: sin marca no vale una consulta
    perezosa por producto en un listado.
    """
    marca = p.brand.name if (p.brand_id and p.brand) else None
    p_read.sale_name = sale_name(marca, p.name or "", p.model)
    for vr in p_read.variants:
        vr.sale_name = variant_sale_name(
            marca, p.name or "", p.model, vr.color, vr.size, vr.variant_name,
        )


def ocultar_costo(p_read: ProductRead, current_user: User) -> ProductRead:
    """El costo solo viaja a quien lo ve (dueño, administrador, superadmin;
    misma regla que reportes y valuación, `ve_costos`). A la cajera, al gerente
    y al vendedor les llega `None`: la pantalla ya no lo pintaba, pero la
    respuesta lo traía y bastaba abrir las herramientas del navegador.
    Lo capturan al dar de alta; al editar, su guardado no lo toca."""
    if not ve_costos(current_user):
        p_read.cost = None
        for vr in p_read.variants:
            vr.cost = None
    return p_read


def _compute_product_read(
    p: Product,
    db: Session,
    current_user: User,
    stock_cache: dict[str, Decimal] = None,
    target_branch_id: int = None,
    branch_statuses_cache: dict[str, list] = None,
    primary_variant_id: Optional[str] = None,
) -> ProductRead:
    """
    Convierte ORM Product -> ProductRead y agrega:
    - prices (de la variante principal)
    - stock_total / stock_levels
    - branch_statuses (usa cache batch si está disponible para evitar N+1)
    """
    p_read = ProductRead.model_validate(p)

    # Las variantes retiradas (soft-delete, `DELETE /variants/{id}`) ya no se
    # pueden vender ni editar -- no viajan al frontend, o el POS/la matriz
    # las mostraria como si siguieran vivas.
    p_read.variants = [
        vr for vr, orm in zip(p_read.variants, p.variants) if orm.deleted_at is None
    ]

    # ATS-12: Campos aplanados que el template POS consume directamente
    p_read.department_name = p.department.name if p.department else None
    p_read.brand_id = p.brand_id
    p_read.brand_name = p.brand.name if p.brand else None

    aplanar_sale_name(p_read, p)

    # Determinar qué sucursal mostrar: La solicitada o la del usuario
    real_branch_id = target_branch_id if target_branch_id is not None else current_user.branch_id

    # Multi-tenancy: todo lo que se consulte por variante se acota ademas a la
    # org del producto (los `variant_id` son UUID, pero el filtro es la regla).
    org_de_p = p.organization_id

    vivas = variantes_vivas(p)
    if vivas:
        # La variante "principal" es la pedida (p. ej. la que empato un
        # escaneo) o, si no, la primera viva en orden de creacion.
        v = next((x for x in vivas if x.id == primary_variant_id), vivas[0])
        # `matched_variant_id` SOLO cuando hubo empate real: el POS lo usa como
        # senal de "ya se que talla es" (`needsPicker`). Si lo fijamos siempre,
        # el selector de talla nunca abre y se vende `variants[0]`.
        p_read.matched_variant_id = (
            v.id if (primary_variant_id and v.id == primary_variant_id) else None
        )
        p_read.sku = v.sku
        p_read.barcode = v.barcode
        p_read.price = v.price
        p_read.cost = v.cost
        p_read.has_iva = v.has_iva
        p_read.tax_rate = v.tax_rate

        # Precios escalonados de la variante principal
        p_read.prices = list(v.prices or [])

        # Empaques de la variante principal
        p_read.packaging_units = list(v.packaging_units or [])

        # Cache de stock: puede traer Decimal o Tupla (qty, is_active)
        # segun el caller. Un solo lugar para desempacarlo.
        def _qty(val):
            if isinstance(val, tuple):
                return val[0] or Decimal(0)
            return val or Decimal(0)

        # Stock por sucursal objetivo
        qty = Decimal(0)
        is_active = True # Default en código, aunque en BD es True

        if stock_cache is not None:
             val = stock_cache.get(v.id)
             qty = _qty(val)
             if isinstance(val, tuple):
                 is_active = val[1] if val[1] is not None else True
        else:
            # Fallback a query individual (si no se usa cache)
            # Solo consultamos si hay un ID de sucursal válido (puede ser None para usuarios globales sin sucursal)
            if real_branch_id:
                q_stock = db.query(StockOnHand).filter(
                    StockOnHand.variant_id == v.id,
                    StockOnHand.branch_id == real_branch_id,
                )
                if org_de_p is not None:
                    q_stock = q_stock.filter(StockOnHand.organization_id == org_de_p)
                stock = q_stock.first()
                qty = stock.qty_on_hand if stock else Decimal(0)
                is_active = stock.is_active if (stock and stock.is_active is not None) else True

        p_read.stock_total = qty
        # [FIX] NO sobreescribir p_read.is_active con el flag de stock tracking.
        # p_read.is_active ya viene del producto ORM (Product.is_active) via model_validate.
        p_read.stock_levels = []
        if real_branch_id:
            pbs = (
                db.query(ProductBranchStatus)
                .filter(
                    ProductBranchStatus.variant_id == v.id,
                    ProductBranchStatus.branch_id == real_branch_id
                )
                .first()
            )
            p_read.stock_levels.append(
                StockLevel(
                    branch_id=real_branch_id,
                    qty_on_hand=qty,
                    is_active=is_active,
                    is_active_pos=pbs.is_active_pos if pbs else None
                )
            )

        # Determinar "Caja" principal para UI
        box = None
        if p_read.packaging_units:
            # Buscar explícitamente "Caja"
            box = next((pkg for pkg in p_read.packaging_units if pkg.name and "caja" in pkg.name.lower()), None)
            # Si no hay "Caja", usar el de mayor capacidad
            if not box:
                 box = max(p_read.packaging_units, key=lambda x: x.units_per_package or 0)

        if box:
            p_read.main_packaging_name = box.name
            p_read.main_packaging_units = box.units_per_package
            p_read.main_packaging_price = box.package_price

        # [FIX] Load Branch Statuses para la Matriz Comercial.
        # Si viene un cache batch (precargado en read_products) lo usamos directamente.
        # Si no, hacemos la query individual (fallback para read_product y otros callers).
        if branch_statuses_cache is not None:
            p_read.branch_statuses = branch_statuses_cache.get(v.id, [])
        else:
            p_read.branch_statuses = db.query(ProductBranchStatus).filter(
                ProductBranchStatus.variant_id == v.id
            ).all()

        # Precio por sucursal: la FICHA de ADMINISTRADOR/DUEÑO (lectura sin
        # sucursal pedida) muestra el precio BASE, que es el que su guardado
        # edita; si viera el de su sucursal lo copiaría al base al guardar.
        ficha_base = (
            target_branch_id is None
            and edita_precio_base(current_user)
            and precio_por_sucursal_activo(db, org_de_p)
        )

        # [PRICE OVERRIDE] Aplicar precio fijo de sucursal si está configurado.
        # Tiene precedencia sobre el precio base y anula los precios escalonados.
        if real_branch_id and not ficha_base:
            bs_for_branch = next(
                (bs for bs in p_read.branch_statuses if bs.branch_id == real_branch_id),
                None
            )
            if bs_for_branch and bs_for_branch.price_override is not None:
                p_read.price = bs_for_branch.price_override
                p_read.prices = []  # Tier prices don't apply when override is active

        # [PRECIO POR SUCURSAL EN CADA TALLA] El POS pinta `variants[*].price`
        # (el precio BASE), pero `create_sale` cobra el `price_override` de la
        # sucursal: con varias tallas el cajero veia un precio y el ticket
        # salia con otro. `effective_price` es lo que se cobra; `price` no se
        # toca porque es el que edita la ficha de variantes.
        pbs_por_variante: dict[str, list] = {}
        if real_branch_id:
            if branch_statuses_cache is not None:
                # list/search ya precargaron TODAS las variantes de la pagina.
                for vr in p_read.variants:
                    pbs_por_variante[vr.id] = branch_statuses_cache.get(vr.id, [])
            else:
                # Un solo producto (read_product y demas): una query cubre
                # todas sus tallas. Multi-tenancy: acotada a la org del producto.
                q_pbs = db.query(ProductBranchStatus).filter(
                    ProductBranchStatus.variant_id.in_([vr.id for vr in p_read.variants]),
                    ProductBranchStatus.branch_id == real_branch_id,
                )
                if org_de_p is not None:
                    q_pbs = q_pbs.filter(ProductBranchStatus.organization_id == org_de_p)
                for bs in q_pbs.all():
                    pbs_por_variante.setdefault(bs.variant_id, []).append(bs)

        for vr in p_read.variants:
            override = next(
                (
                    bs.price_override
                    for bs in pbs_por_variante.get(vr.id, [])
                    if bs.branch_id == real_branch_id and bs.price_override is not None
                ),
                None,
            )
            vr.effective_price = override if override is not None else vr.price
            vr.precio_fijo = override is not None

        # Precio por sucursal (org con el ajuste encendido): cada sucursal ve y
        # edita SU precio, así que la talla muestra el de la sucursal también en
        # `price` (el que pinta y guarda el editor de tallas).
        if real_branch_id and not ficha_base and precio_por_sucursal_activo(db, org_de_p):
            for vr in p_read.variants:
                vr.price = vr.effective_price

        # Existencia por variante en la sucursal objetivo. Con una sola
        # variante coincide con stock_total; con varias es lo que permite al
        # POS mostrar cuantas piezas hay de cada talla.
        if stock_cache is not None:
            # El caller ya precargo el batch (core.py/search.py/reports.py
            # cachean TODAS las variantes de la pagina). Si una variante no
            # aparece ahi es porque no tiene stock en la sucursal objetivo:
            # NO disparamos una query por variante (evitaria el N+1 que el
            # cache batch existe para prevenir).
            for vr in p_read.variants:
                vr.stock_total = _qty(stock_cache.get(vr.id))
        elif real_branch_id:
            # Sin cache (callers de un solo producto, p. ej. read_product):
            # una sola query cubre todas las variantes de este producto.
            directo: dict[str, Decimal] = {}
            q_directo = db.query(StockOnHand.variant_id, StockOnHand.qty_on_hand).filter(
                StockOnHand.variant_id.in_([vr.id for vr in p_read.variants]),
                StockOnHand.branch_id == real_branch_id,
            )
            if org_de_p is not None:
                q_directo = q_directo.filter(StockOnHand.organization_id == org_de_p)
            for row in q_directo.all():
                directo[row.variant_id] = row.qty_on_hand
            for vr in p_read.variants:
                vr.stock_total = directo.get(vr.id, Decimal(0))

    return ocultar_costo(p_read, current_user)
