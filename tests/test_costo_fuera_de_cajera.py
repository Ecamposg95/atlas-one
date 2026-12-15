"""El costo del producto solo viaja a quien lo ve (dueño, administrador).

La cajera, el gerente y el vendedor lo capturan al dar de alta, pero las
lecturas de producto les llegan con `cost = None` y sus ediciones no lo tocan
(regla de `app.services.metricas_ventas.ve_costos`, la misma de reportes).
"""
import csv
import io
from decimal import Decimal

import pytest
from conftest import _make_product

from app.models.products import ProductVariant

# require_module es candado también para el admin (hueco 7, RBAC.md §5).
pytestmark = pytest.mark.usefixtures("modulos_de_tienda")


def _h(auth, org):
    return {**auth, "X-Organization-ID": str(org.id)}


@pytest.fixture()
def playera(db, org, branch_a):
    p, v = _make_product(db, org, "Playera costo", "PLY-COSTO", 100, [(branch_a.id, True)])
    hermana = ProductVariant(
        product_id=p.id, sku="PLY-COSTO-M", price=Decimal("100"), cost=Decimal("55"),
        size="M", variant_name="M", organization_id=org.id,
    )
    db.add(hermana)
    db.commit()
    return p, v, hermana


def _encender(db, org, clave):
    from app.models.modules import Module, OrganizationModule
    if db.query(Module).filter(Module.key == clave).first() is None:
        db.add(Module(key=clave, name=clave))
        db.flush()
    if db.query(OrganizationModule).filter_by(organization_id=org.id, module_key=clave).first() is None:
        db.add(OrganizationModule(organization_id=org.id, module_key=clave, is_enabled=True))
    db.commit()


def _costos(producto: dict) -> list:
    return [producto.get("cost")] + [vr.get("cost") for vr in producto.get("variants", [])]


@pytest.mark.parametrize("ruta", ["/api/products/pos/search", "/api/products/search"])
def test_busquedas_sin_costo_para_la_cajera(client, org, auth_cajero_a, playera, ruta):
    r = client.get(ruta, params={"q": "Playera costo"}, headers=_h(auth_cajero_a, org))
    assert r.status_code == 200, r.text
    hallados = [p for p in r.json() if p["name"] == "Playera costo"]
    assert hallados, r.json()
    assert all(c is None for c in _costos(hallados[0]))


def test_ficha_sin_costo_para_gerente(client, org, auth_gerente_a, playera):
    p, _, _ = playera
    r = client.get(f"/api/products/{p.id}", headers=_h(auth_gerente_a, org))
    assert r.status_code == 200, r.text
    assert all(c is None for c in _costos(r.json()))


def test_admin_si_ve_el_costo(client, org, auth_admin_a, playera):
    r = client.get("/api/products/pos/search", params={"q": "Playera costo"}, headers=_h(auth_admin_a, org))
    assert r.status_code == 200, r.text
    hallado = next(p for p in r.json() if p["name"] == "Playera costo")
    assert float(hallado["cost"]) == 60.0
    assert sorted(float(vr["cost"]) for vr in hallado["variants"]) == [55.0, 60.0]


def test_editar_como_cajera_no_toca_el_costo(client, db, org, auth_cajero_a, catalog_module_enabled, playera):
    p, v, hermana = playera
    r = client.put(f"/api/products/{p.id}", json={"name": "Playera costo", "price": 100, "cost": 0},
                   headers=_h(auth_cajero_a, org))
    assert r.status_code == 200, r.text
    _encender(db, org, "variants")
    r = client.put(f"/api/products/variants/{hermana.id}", json={"cost": 1}, headers=_h(auth_cajero_a, org))
    assert r.status_code == 200, r.text
    db.expire_all()
    assert db.get(ProductVariant, v.id).cost == Decimal("60")
    assert db.get(ProductVariant, hermana.id).cost == Decimal("55")


def test_editar_como_admin_si_cambia_el_costo(client, db, org, auth_admin_a, playera):
    p, v, _ = playera
    r = client.put(f"/api/products/{p.id}", json={"name": "Playera costo", "cost": 42},
                   headers=_h(auth_admin_a, org))
    assert r.status_code == 200, r.text
    db.expire_all()
    assert db.get(ProductVariant, v.id).cost == Decimal("42")


def _cabeceras_export(client, org, auth):
    from openpyxl import load_workbook
    r = client.get("/api/products/export/excel", headers=_h(auth, org))
    assert r.status_code == 200, r.text
    return [c.value for c in load_workbook(io.BytesIO(r.content)).active[1]]


def test_export_de_cajera_sin_columna_costo(client, org, auth_cajero_a, auth_admin_a, playera):
    assert "Costo" not in _cabeceras_export(client, org, auth_cajero_a)
    assert "Costo" in _cabeceras_export(client, org, auth_admin_a)


def _csv(filas):
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=list(filas[0]))
    w.writeheader()
    w.writerows(filas)
    return buf.getvalue().encode()


def test_reimportar_export_de_cajera_conserva_el_costo(client, db, org, auth_cajero_a, catalog_module_enabled, playera):
    _, v, _ = playera
    # El precio va igual: la cajera no cambia el precio de lista (auditoría A3).
    contenido = _csv([{"SKU": "PLY-COSTO", "Nombre": "Playera costo", "Precio Base": "100", "Stock": "3"}])
    r = client.post("/api/products/upload", headers=_h(auth_cajero_a, org),
                    files={"file": ("cat.csv", contenido, "text/csv")})
    assert r.status_code == 200, r.text
    db.expire_all()
    fila = db.get(ProductVariant, v.id)
    assert fila.price == Decimal("100")
    assert fila.cost == Decimal("60")


def test_cajera_si_captura_costo_al_dar_de_alta(client, db, org, branch_a, auth_cajero_a, catalog_module_enabled):
    r = client.post("/api/products/", headers=_h(auth_cajero_a, org), json={
        "name": "Alta con costo", "sku": "ALTA-COSTO", "price": 90, "cost": 35, "unit": "pza",
    })
    assert r.status_code in (200, 201), r.text
    assert r.json().get("cost") is None, "la respuesta tampoco se lo devuelve"
    v = db.query(ProductVariant).filter(ProductVariant.sku == "ALTA-COSTO").one()
    assert v.cost == Decimal("35")
