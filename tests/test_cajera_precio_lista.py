"""La cajera cambia el precio de lista si su tienda lo permite (2026-12-14).

La auditoría A3 (2026-12-09) dejó el precio de lista solo a ADMINISTRADOR,
DUEÑO y GERENTE. En Kaory, Coqueta, America y Andy la cajera es quien pone los
precios y se quedó sin poder editarlos. `organization.cajera_cambia_precio_lista`
(apagado por omisión, lo enciende el administrador desde Empresa) se lo devuelve
en la ficha, la talla y la importación. Regla: `precio_sucursal.cambia_precio_de_lista`.
"""
import csv
import io
from decimal import Decimal

import pytest
from conftest import _make_product

from app.models.products import ProductVariant


def _h(auth, org):
    return {**auth, "X-Organization-ID": str(org.id)}


@pytest.fixture()
def carton(db, org, branch_a, catalog_module_enabled):
    p, v = _make_product(db, org, "Carton", "CRT-1", 5, [(branch_a.id, True)])
    db.commit()
    return p, v


def _permitir(db, org, valor=True):
    org.cajera_cambia_precio_lista = valor
    db.commit()


def _precio(db, v):
    db.expire_all()
    return db.get(ProductVariant, v.id).price


def _csv(filas):
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=list(filas[0].keys()))
    w.writeheader()
    w.writerows(filas)
    return buf.getvalue().encode()


def test_apagado_por_omision_la_cajera_no_cambia_el_precio(client, db, org, carton, auth_cajero_a):
    p, v = carton
    assert org.cajera_cambia_precio_lista is False
    r = client.put(f"/api/products/{p.id}", json={"price": 7}, headers=_h(auth_cajero_a, org))
    assert r.status_code == 403, r.text
    assert _precio(db, v) == Decimal("5")


def test_encendido_la_cajera_cambia_el_precio_en_la_ficha(client, db, org, carton, auth_cajero_a):
    p, v = carton
    _permitir(db, org)
    r = client.put(f"/api/products/{p.id}", json={"price": 7}, headers=_h(auth_cajero_a, org))
    assert r.status_code == 200, r.text
    assert _precio(db, v) == Decimal("7")


def test_encendido_la_cajera_cambia_el_precio_de_una_talla(client, db, org, carton, auth_cajero_a):
    from app.models.modules import Module, OrganizationModule
    if db.query(Module).filter(Module.key == "variants").first() is None:
        db.add(Module(key="variants", name="variants"))
        db.flush()
    db.add(OrganizationModule(organization_id=org.id, module_key="variants", is_enabled=True))
    _, v = carton
    _permitir(db, org)
    r = client.put(f"/api/products/variants/{v.id}", json={"price": 8}, headers=_h(auth_cajero_a, org))
    assert r.status_code == 200, r.text
    assert _precio(db, v) == Decimal("8")


def test_la_importacion_sigue_el_mismo_ajuste(client, db, org, carton, auth_cajero_a):
    _, v = carton
    contenido = _csv([{"SKU": "CRT-1", "Nombre": "Carton", "Precio Base": "9"}])
    client.post("/api/products/upload", headers=_h(auth_cajero_a, org),
                files={"file": ("cat.csv", contenido, "text/csv")})
    assert _precio(db, v) == Decimal("5")

    _permitir(db, org)
    r = client.post("/api/products/upload", headers=_h(auth_cajero_a, org),
                    files={"file": ("cat.csv", contenido, "text/csv")})
    assert r.status_code == 200, r.text
    assert _precio(db, v) == Decimal("9")


def test_encendido_no_alcanza_al_vendedor(client, db, org, carton, auth_vendedor_sin_sucursal):
    # Solo la cajera: el vendedor sigue sin editar productos.
    p, v = carton
    _permitir(db, org)
    r = client.put(f"/api/products/{p.id}", json={"price": 7}, headers=_h(auth_vendedor_sin_sucursal, org))
    assert r.status_code == 403, r.text
    assert _precio(db, v) == Decimal("5")


def test_solo_el_admin_lo_enciende(client, db, org, auth_admin, auth_cajero_a, admin_user, cajero_a):
    r = client.put("/api/organization/", json={"cajera_cambia_precio_lista": True}, headers=_h(auth_cajero_a, org))
    assert r.status_code == 403, r.text
    db.refresh(org)
    assert org.cajera_cambia_precio_lista is False
    r = client.put("/api/organization/", json={"cajera_cambia_precio_lista": True}, headers=_h(auth_admin, org))
    assert r.status_code == 200, r.text
    assert r.json()["cajera_cambia_precio_lista"] is True
    # `null` es "no tocar" (la columna es NOT NULL).
    r = client.put("/api/organization/", json={"cajera_cambia_precio_lista": None}, headers=_h(auth_admin, org))
    assert r.status_code == 200, r.text
    assert r.json()["cajera_cambia_precio_lista"] is True
