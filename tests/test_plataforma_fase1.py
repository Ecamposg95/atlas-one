"""Plataforma, fase 1 (2026-12-14): índices de llaves hacia la venta, topes de
`limit` y 500 de borrado sin el error crudo de la base."""
import pathlib

import pytest
from fastapi import HTTPException
from sqlalchemy import inspect

from app.routers.platform._shared import fallo_de_borrado


@pytest.mark.parametrize("tabla,columna,indice", [
    ("sales_lines", "document_id", "ix_sales_lines_document_id"),
    ("payments", "sales_document_id", "ix_payments_sales_document_id"),
    ("sale_returns", "sale_id", "ix_sale_returns_sale_id"),
    # Fase 2: medidas al ensayar el borrado de organizaciones en una copia.
    ("inventory_movements", "variant_id", "ix_inventory_movements_variant_id"),
    ("sales_lines", "variant_id", "ix_sales_lines_variant_id"),
    ("product_variants", "product_id", "ix_product_variants_product_id"),
    ("sales_documents", "customer_id", "ix_sales_documents_customer_id"),
    ("payments", "customer_id", "ix_payments_customer_id"),
])
def test_llaves_hacia_la_venta_tienen_indice(db, tabla, columna, indice):
    # Medido en producción: sin estos índices, sales_lines llevaba 8,500
    # millones de filas leídas en scans completos. El nombre del modelo y el de
    # railway_init deben coincidir para no crear dos índices iguales.
    indices = {i["name"]: i["column_names"] for i in inspect(db.get_bind()).get_indexes(tabla)}
    assert indices.get(indice) == [columna]
    init = pathlib.Path("scripts/railway_init.py").read_text()
    assert f"CREATE INDEX IF NOT EXISTS {indice} ON {tabla} ({columna});" in init


@pytest.mark.parametrize("ruta", [
    "/api/platform/users", "/api/platform/organizations", "/api/platform/branches",
    "/api/platform/audit/logs", "/api/platform/alerts",
])
def test_limit_tiene_tope(client, auth_superadmin, ruta):
    assert client.get(ruta, params={"limit": 1001}, headers=auth_superadmin).status_code == 422
    assert client.get(ruta, params={"limit": 0}, headers=auth_superadmin).status_code == 422
    # El panel pide hasta 1000 (bitácora) y 500 (alertas): eso sigue pasando.
    assert client.get(ruta, params={"limit": 1000}, headers=auth_superadmin).status_code == 200


def test_borrado_fallido_no_manda_el_error_de_la_base(caplog):
    crudo = Exception('update or delete on table "organization" violates foreign key constraint "x_fkey"')
    with caplog.at_level("ERROR"):
        exc = fallo_de_borrado("la organización", crudo)
    assert isinstance(exc, HTTPException) and exc.status_code == 500
    assert "foreign key" not in exc.detail and "x_fkey" not in exc.detail
    assert "Nada se borró" in exc.detail
    ref = exc.detail.rsplit("Referencia para soporte: ", 1)[1].rstrip(".")
    assert ref in caplog.text  # el detalle completo queda en el log con la misma referencia


def test_ningun_router_de_plataforma_manda_str_e_en_un_500():
    for f in pathlib.Path("app/routers/platform").glob("*.py"):
        assert 'detail=f"Hard delete failed: {str(e)}"' not in f.read_text(), f.name
