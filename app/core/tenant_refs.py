"""Atlas BOS core/tenant_refs — ids foráneos que llegan del cliente.

Hueco 6 de docs/RBAC.md: `get_tenant_scoped` protege el id de la RUTA, pero
los ids del CUERPO o de la query (customer_id, branch_id, variant_id, user_id,
area_id…) se guardaban tal cual. Como los ids enteros son globales, un id de
otra organización es un valor válido: la fila nueva quedaba apuntando a datos
ajenos y la respuesta (o una pantalla posterior) los enseñaba.

Estos helpers validan la pertenencia antes de guardar. Responden 404, igual
que `get_tenant_scoped`, para no confirmar que el id existe en otra tienda.
`None` pasa sin consulta: el campo es opcional en casi todos los esquemas.
"""
from typing import Iterable, Optional, Type, TypeVar

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.tenant_query import _tenant_column

T = TypeVar("T")


def exigir_de_la_org(
    db: Session,
    model: Type[T],
    item_id,
    org_id: int,
    *,
    detalle: Optional[str] = None,
) -> Optional[T]:
    """La fila `item_id` de `model` si es de `org_id`; 404 si no. None → None."""
    if item_id is None:
        return None
    col = _tenant_column(model)
    if col is None:
        raise ValueError(f"{model.__name__} no tiene organization_id")
    obj = db.query(model).filter(model.id == item_id, col == org_id).first()
    if obj is None:
        raise HTTPException(status_code=404, detail=detalle or f"{model.__name__} no encontrado")
    return obj


def exigir_varios_de_la_org(
    db: Session,
    model: Type[T],
    ids: Iterable,
    org_id: int,
    *,
    detalle: Optional[str] = None,
) -> None:
    """Todos los `ids` (sin None) deben ser de `org_id`; 404 si falta alguno."""
    unicos = {i for i in ids if i is not None}
    if not unicos:
        return
    col = _tenant_column(model)
    if col is None:
        raise ValueError(f"{model.__name__} no tiene organization_id")
    encontrados = {
        r[0] for r in db.query(model.id).filter(model.id.in_(unicos), col == org_id).all()
    }
    if len(encontrados) != len(unicos):
        raise HTTPException(status_code=404, detail=detalle or f"{model.__name__} no encontrado")


def exigir_usuario_de_la_org(
    db: Session,
    user_id: Optional[int],
    org_id: int,
    *,
    detalle: str = "Usuario no encontrado",
) -> None:
    """`users` no tiene organization_id: la pertenencia es la membresía."""
    if user_id is None:
        return
    from app.models.users import UserOrganization

    ok = db.query(UserOrganization.user_id).filter(
        UserOrganization.user_id == user_id,
        UserOrganization.organization_id == org_id,
        UserOrganization.is_active == True,  # noqa: E712 — un exmiembro no cuenta
    ).first()
    if ok is None:
        raise HTTPException(status_code=404, detail=detalle)
