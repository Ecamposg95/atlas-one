"""Ventas de tenis de Chetumal (Eleven Fashion) del 3 al 10 dic 2026, de las
hojas en papel, como historial.

Cada renglón de la hoja es un ticket cobrado en EFECTIVO, a nombre de la cajera
y con su fecha real. NO descuenta existencia: el inventario se cargó del
conteo físico (posterior a estas ventas) el 2026-12-11; restarlas otra vez las
contaría doble. No toca caja (sin cash_session): es historia, no efectivo en
cajón hoy.

Lo que no trae la hoja se resuelve así (confirmado con la tienda 2026-12-11):
  · «DQ» = On Cloud · «New Ba 9060», «VW 7099», «NB 7099» = NEW B 7099 BLANCO/A
  · «Puma D10» = PUMA T-10 B/N · «Puma T-2/T-20» = PUMA T-2 ROJO
  · «DQ 3631» = On Cloud M-9639 N/B · «DQ D-6» = On Cloud E-6 B/N (los más parecidos)
  · Sin talla: la talla con más existencia del modelo y color.

Idempotente: cada ticket lleva client_uuid «hist-cht-<fecha>-<n>»; lo que ya
existe se salta. Ensayo por omisión; --ejecutar confirma.

Uso (dentro de atlas-one-prod, PYTHONPATH=/app):
    python ventas_historial.py --org 17 --sucursal 53 --cajera 88 [--ejecutar]
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from sqlalchemy import func

from app.core.database import SessionLocal
from app.models import *  # noqa: F401,F403
from app.models import Product, ProductVariant
from app.models.inventory import StockOnHand
from app.models.sales import DocumentStatus, DocumentType, Payment, PaymentMethod, SalesDocument, SalesLineItem
from app.models.organization import Organization
from app.modules.tenants.models import Branch
from app.routers.sales import _line_description
from app.services.desglose_fiscal import aplicar_desglose, iva_efectivo_de_variante
from app.services.tax import compute_line_tax, quantize_totals, resolve_org_tax_mode
from app.utils.folios import get_next_folio

# (fecha, producto, color, talla|None, pares, precio unitario)
VENTAS = [
    ("2026-12-03", "Tenis Nike 6607", "Negro", None, 1, 650),
    ("2026-12-03", "Tenis Veja P-6", "Beige", None, 2, 250),
    ("2026-12-03", "Tenis Alo C-3", "Café", None, 1, 650),
    ("2026-12-03", "Tenis On Cloud E-3", "Blanco", None, 2, 650),
    ("2026-12-03", "Tenis Louis Vuitton A-4LV", "B/N", None, 1, 650),
    ("2026-12-04", "Tenis New Balance 7099", "Blanco/A", None, 1, 650),
    ("2026-12-04", "Tenis On Cloud F-27", "Blanco", None, 1, 650),
    ("2026-12-04", "Tenis Puma T-10", "B/N", None, 1, 600),
    ("2026-12-04", "Tenis Puma T-10", "B/N", None, 1, 600),
    ("2026-12-05", "Tenis On Cloud E-7", "B/N", None, 1, 650),
    ("2026-12-05", "Tenis On Cloud E-4", "Blanco", None, 1, 650),
    ("2026-12-05", "Tenis Adidas SAMBA-7099", "Blanco", None, 1, 650),
    ("2026-12-05", "Tenis On Cloud E-4", "Blanco", None, 1, 650),
    ("2026-12-06", "Tenis On Cloud F-20", "Gris", None, 1, 650),
    ("2026-12-06", "Tenis New Balance 7099", "Blanco/A", None, 1, 650),
    ("2026-12-06", "Tenis Puma T-2", "Rojo", None, 1, 580),
    ("2026-12-06", "Tenis Puma T-2", "Rojo", None, 1, 580),
    ("2026-12-06", "Tenis On Cloud F-4", "Blanco", None, 1, 630),
    ("2026-12-06", "Tenis On Cloud E-6", "B/N", None, 1, 630),
    ("2026-12-06", "Tenis Louis Vuitton A-1LV", "Negro", None, 1, 650),
    ("2026-12-06", "Tenis New Balance 7099", "Blanco/A", None, 1, 650),
    ("2026-12-06", "Tenis New Balance 7099", "Blanco/A", None, 1, 650),
    ("2026-12-06", "Tenis On Cloud M-9639", "N/B", None, 1, 650),
    ("2026-12-06", "Tenis Louis Vuitton A-3", "Azul", None, 1, 650),
    ("2026-12-06", "Tenis On Cloud D3- 6607", "Negro", None, 1, 630),
    ("2026-12-06", "Tenis On Cloud F-13", "Gris", None, 1, 630),
    ("2026-12-08", "Tenis New Balance 7099", "Blanco/A", None, 1, 650),
    ("2026-12-10", "Tenis Golden Goose B-1", "Negro", "40", 1, 300),
    ("2026-12-10", "Tenis Veja P-4", "Negro", "39", 1, 300),
    ("2026-12-10", "Tenis On Cloud F-17", "Azul", "44", 1, 630),
    ("2026-12-10", "Tenis On Cloud F-21", "Gris", "43", 1, 630),
]
TOTALES_HOJA = {"2026-12-03": 3750, "2026-12-04": 2500, "2026-12-05": 2600,
                "2026-12-06": 8230, "2026-12-08": 650, "2026-12-10": 1860}


def variante(db, org, suc, producto, color, talla):
    vs = (db.query(ProductVariant).join(Product, Product.id == ProductVariant.product_id)
          .filter(Product.organization_id == org, Product.name == producto,
                  func.lower(ProductVariant.color) == color.lower(),
                  ProductVariant.sku.like("CHT-%")).all())
    if not vs:
        raise SystemExit(f"NO EXISTE: {producto} {color}")
    if talla:
        exacta = [v for v in vs if str(v.size) == talla]
        if exacta:
            return exacta[0], ""
        nota = f"talla {talla} no existe en el catálogo; se usa la de más existencia"
    else:
        nota = ""
    stock = {s.variant_id: s.qty_on_hand for s in db.query(StockOnHand).filter(
        StockOnHand.branch_id == suc, StockOnHand.variant_id.in_([v.id for v in vs]))}
    return max(vs, key=lambda v: (stock.get(v.id, 0), str(v.size))), nota


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--org", type=int, required=True)
    ap.add_argument("--sucursal", type=int, required=True)
    ap.add_argument("--cajera", type=int, required=True)
    ap.add_argument("--ejecutar", action="store_true")
    a = ap.parse_args()
    db = SessionLocal()
    org = db.get(Organization, a.org)
    suc = db.get(Branch, a.sucursal)
    assert suc.organization_id == a.org, "la sucursal no es de la organización"
    con_iva = resolve_org_tax_mode(org)

    por_dia, n_dia, creadas, saltadas = {}, {}, 0, 0
    for fecha, producto, color, talla, pares, precio in VENTAS:
        n_dia[fecha] = n_dia.get(fecha, 0) + 1
        uuid = f"hist-cht-{fecha}-{n_dia[fecha]:02d}"
        v, nota = variante(db, a.org, a.sucursal, producto, color, talla)
        por_dia[fecha] = por_dia.get(fecha, 0) + pares * precio
        print(f"{fecha} #{n_dia[fecha]:02d} {pares} × {v.sku} @ ${precio}" + (f"  ⚠ {nota}" if nota else ""))
        if db.query(SalesDocument.id).filter(SalesDocument.organization_id == a.org,
                                             SalesDocument.client_uuid == uuid).first():
            saltadas += 1
            continue
        # 13:00 de Chetumal (UTC-5), un minuto aparte por ticket: mismo día en cualquier reporte.
        cuando = datetime.fromisoformat(fecha).replace(hour=18, tzinfo=timezone.utc) + timedelta(minutes=n_dia[fecha])
        bruto = Decimal(precio) * pares
        iva = iva_efectivo_de_variante(v)
        d = compute_line_tax(line_gross=bruto, tax_rate=iva.tasa_pct, has_iva=iva.cobra_iva,
                             price_includes_tax=con_iva, requires_invoice=False, quantize=False)
        tot = quantize_totals(d.subtotal, d.tax)
        doc = SalesDocument(
            doc_type=DocumentType.INVOICE, status=DocumentStatus.PAID, branch_id=a.sucursal,
            seller_id=a.cajera, series="A", folio=get_next_folio(db, branch_id=a.sucursal, series="A"),
            subtotal=tot.subtotal, tax_amount=tot.tax, total_amount=bruto, change_given=Decimal("0"),
            requires_invoice=False, client_uuid=uuid, organization_id=a.org,
            notes=f"Historial: hoja de ventas en papel del {fecha} (capturada 2026-12-11)",
            created_at=cuando, updated_at=cuando,
        )
        db.add(doc)
        db.flush()
        linea = SalesLineItem(document_id=doc.id, variant_id=v.id, description=_line_description(v),
                              quantity=pares, unit_price=Decimal(precio), unit_cost=v.cost,
                              discount_percent=Decimal("0"), total_line=bruto, organization_id=a.org,
                              created_at=cuando, updated_at=cuando)
        db.add(linea)
        aplicar_desglose(doc, [(linea, v, bruto)], branch=suc, organization=org)
        db.add(Payment(sales_document_id=doc.id, created_by_id=a.cajera, amount=bruto,
                       method=PaymentMethod.CASH, organization_id=a.org, created_at=cuando, updated_at=cuando))
        db.flush()
        creadas += 1

    print()
    for f, t in por_dia.items():
        marca = "OK" if t == TOTALES_HOJA[f] else f"≠ hoja {TOTALES_HOJA[f]}"
        print(f"{f}: ${t:,}  {marca}")
    print(f"Pares: {sum(x[4] for x in VENTAS)} · total ${sum(por_dia.values()):,} · tickets nuevos {creadas} · ya existían {saltadas}")
    if a.ejecutar:
        db.commit(); print("CONFIRMADO.")
    else:
        db.rollback(); print("ENSAYO: no se guardó nada. Repite con --ejecutar.")


if __name__ == "__main__":
    main()
