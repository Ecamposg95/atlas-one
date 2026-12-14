"""Carga de los tenis de Chetumal (Eleven Fashion) desde su FORMATO_INVENTARIO.

La sucursal Chetumal vende OTROS productos con OTROS precios que el resto de
Eleven. Cada modelo se crea con una variante por color y talla, habilitado SOLO
en Chetumal (sin registro de sucursal en las demás: la cajera de otra tienda no
lo ve), con la existencia del conteo físico por talla y su foto. Al final se
apagan en Chetumal los productos que heredó del catálogo general.

Entrada: el FORMATO contado (hoja 1; fila 2 = cabeceras PZAS, MODELO, MARCA,
COLOR, PRECIO, TALLAS y las columnas de talla 36..45 por POSICIÓN — la
cabecera original repite "41") y, opcional, `fotos.json` {"MARCA|MODELO|COLOR|TALLAS": archivo}
con las fotos extraídas de los Excel viejos.

Cada renglón pasa por `services.importacion.importar_fila` (las mismas
reglas que el upload de la pantalla: SKU, código interno, variantes hermanas,
existencia, kardex). Todo va en UNA transacción: ensayo por omisión,
`--ejecutar` confirma. Las fotos se suben después del commit.

Uso (dentro de atlas-one-prod, PYTHONPATH=/app):
    python cargar_tenis.py FORMATO.xlsx --org 17 --sucursal 53 --usuario 34 [--fotos fotos.json --dir-fotos DIR] [--ejecutar]
"""
from __future__ import annotations

import argparse
import json
import re
import unicodedata
from collections import OrderedDict, defaultdict
from decimal import Decimal
from pathlib import Path

from openpyxl import load_workbook

from app.core.database import SessionLocal
from app.models import *  # noqa: F401,F403 — registra todos los modelos
from app.models import Brand, Department, Product, ProductVariant, User
from app.models.products import ProductBranchStatus
from app.models.inventory import StockOnHand
from app.modules.products.router.import_export import _procesar_filas
from app.modules.products.services.importacion import ContextoImportacion
from app.modules.tenants.models import Branch
from app.services.barcodes import AsignadorDeCodigos

TALLAS = list(range(36, 46))
COL_TALLA0 = 6          # columna G (0-based) = talla 36
MARCAS = {
    "DQ": "On Cloud", "LV": "Louis Vuitton", "NIKE": "Nike", "PUMA": "Puma",
    "VEJA": "Veja", "GOLDEN COOSE": "Golden Goose", "GGDB": "Golden Goose",
    "NEW B": "New Balance", "ASICS": "Asics", "ALO": "Alo", "SAMBA": "Adidas",
    "ADIDAS": "Adidas", "UQ": "On Cloud",   # 2026-12-11: UQ es On Cloud, igual que DQ
}
# Renglones sin código de modelo: la tienda pidió generarlo (solo New Balance).
GENERAR_MODELO = {"New Balance": "NB-S"}
DEPARTAMENTO = "Tenis"
PREFIJO_SKU = "CHT"


def _norm(v) -> str:
    return re.sub(r"\s+", " ", str(v or "")).strip().upper()


def _clave(modelo: str) -> str:
    m = modelo.replace("24-12-", "").replace("2412-", "").strip()
    return re.sub(r"^([A-Z])-?(\d+)$", r"\1-\2", m)


def _slug(t: str, n: int | None = None) -> str:
    t = unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode()
    t = re.sub(r"[^A-Z0-9]+", "", t.upper())
    return t[:n] if n else t


def _rango(tallas: str) -> list[int]:
    m = re.fullmatch(r"(\d{2})-(\d{2})", tallas)
    if m and int(m.group(1)) <= int(m.group(2)):
        return [t for t in TALLAS if int(m.group(1)) <= t <= int(m.group(2))]
    if re.fullmatch(r"\d{2}", tallas):
        return [int(tallas)]
    return []


def leer_formato(ruta: str):
    ws = load_workbook(ruta, data_only=True).worksheets[0]
    renglones, incid = [], []
    for nfila, row in enumerate(ws.iter_rows(min_row=3, values_only=True), 3):
        row = list(row) + [None] * 16
        modelo, marca_raw, color, tallas = _norm(row[1]), _norm(row[2]), _norm(row[3]), re.sub(r"-+", "-", _norm(row[5]))
        if not any([row[0], modelo, marca_raw]):
            continue
        conteo = {}
        for i, t in enumerate(TALLAS):
            v = row[COL_TALLA0 + i]
            if v in (None, ""):
                continue
            try:
                q = Decimal(str(v))
            except Exception:
                incid.append(f"Fila {nfila}: talla {t} con valor no numérico «{v}» — se ignora")
                continue
            if q < 0 or q != q.to_integral_value():
                incid.append(f"Fila {nfila}: talla {t} = {v}: debe ser entero ≥ 0 — se ignora")
                continue
            conteo[t] = int(q)
        renglones.append(dict(fila=nfila, pzas=row[0], modelo=modelo, clave=_clave(modelo), marca_raw=marca_raw,
                              color=color, tallas=tallas, precio=row[4], conteo=conteo))
    return renglones, incid


def armar_filas(renglones, fotos: dict):
    """Renglones del FORMATO -> filas del upload (una por color+talla)."""
    filas, incid, foto_por_producto = OrderedDict(), [], {}
    generados: dict[str, int] = defaultdict(int)
    for r in renglones:
        et = f"Fila {r['fila']} ({r['marca_raw']} {r['modelo'] or '(sin modelo)'} {r['color']} {r['tallas']})"
        marca = MARCAS.get(r["marca_raw"])
        if not marca:
            incid.append(f"{et}: marca «{r['marca_raw']}» desconocida — NO se carga"); continue
        if (not r["clave"] or r["clave"] == r["marca_raw"]) and marca in GENERAR_MODELO:
            generados[marca] += 1
            r["clave"] = f"{GENERAR_MODELO[marca]}{generados[marca]:02d}"
            incid.append(f"{et}: sin código de modelo — se genera {r['clave']}")
        if not r["clave"] or r["clave"] == r["marca_raw"]:
            incid.append(f"{et}: sin código de modelo — NO se carga"); continue
        try:
            precio = Decimal(str(r["precio"]))
            assert precio > 0
        except Exception:
            incid.append(f"{et}: precio inválido «{r['precio']}» — NO se carga"); continue
        rango = _rango(r["tallas"])
        if not rango:
            incid.append(f"{et}: rango de tallas «{r['tallas']}» no reconocido; solo entran las tallas contadas")
        fuera = sorted(t for t in r["conteo"] if t not in rango)
        if fuera and rango:
            incid.append(f"{et}: hay conteo en tallas fuera del rango ({', '.join(map(str, fuera))}); se crean igual")
        tallas = sorted(set(rango) | set(r["conteo"]))
        if not tallas:
            incid.append(f"{et}: sin rango ni conteo por talla — NO se carga"); continue
        contados = sum(r["conteo"].values())
        if not r["conteo"]:
            incid.append(f"{et}: SIN CONTEO POR TALLA — se crea con existencia 0")
        elif isinstance(r["pzas"], (int, float)) and contados != r["pzas"]:
            incid.append(f"{et}: contaron {contados} pares y la columna PZAS dice {r['pzas']}")
        nombre = f"Tenis {marca} {r['clave']}"
        color = r["color"].title()
        for t in tallas:
            sku = "-".join([PREFIJO_SKU, _slug(marca, 3), _slug(r["clave"]), _slug(r["color"], 8) or "SC", str(t)])
            if sku in filas:
                filas[sku]["stock"] += r["conteo"].get(t, 0)
                incid.append(f"{et}: talla {t} repetida con otro renglón del mismo modelo y color — se suman")
                continue
            filas[sku] = {"sku": sku, "nombre": nombre, "departamento": DEPARTAMENTO, "marca": marca,
                          "color": color, "talla": str(t), "precio": precio, "costo": Decimal("0"),
                          "stock": r["conteo"].get(t, 0), "_clave": r["clave"]}
        foto = fotos.get(f"{r['marca_raw']}|{r['clave']}|{r['color']}|{r['tallas']}")
        if foto and nombre not in foto_por_producto:
            foto_por_producto[nombre] = foto
    return list(filas.values()), incid, foto_por_producto


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("formato")
    p.add_argument("--org", type=int, required=True)
    p.add_argument("--sucursal", type=int, required=True)
    p.add_argument("--usuario", type=int, required=True, help="administrador de la org que firma el kardex")
    p.add_argument("--fotos", help="fotos.json {MARCA|MODELO|COLOR|TALLAS: archivo}")
    p.add_argument("--dir-fotos", default=".")
    p.add_argument("--ejecutar", action="store_true")
    a = p.parse_args()

    renglones, incid = leer_formato(a.formato)
    fotos = json.load(open(a.fotos)) if a.fotos else {}
    filas, incid2, foto_por_producto = armar_filas(renglones, fotos)
    incid += incid2

    db = SessionLocal()
    try:
        suc = db.query(Branch).filter(Branch.id == a.sucursal, Branch.organization_id == a.org).one()
        user = db.query(User).filter(User.id == a.usuario).one()
        assert str(getattr(user.role, "value", user.role)) in ("ADMINISTRADOR", "DUEÑO"), "el usuario debe ser admin"
        # `resolver_sucursales_destino` siempre suma la sucursal FIJA del
        # usuario: con el admin de Roma, cada tenis quedaría también en Roma.
        # Se firma como oficina central (sin sucursal) sobre una copia
        # desligada de la sesión: el usuario real no se toca.
        _ = (user.id, user.username, user.role, user.branch_id, user.full_name)
        db.expunge(user)
        user.branch_id = None
        ya = db.query(ProductVariant).filter(ProductVariant.organization_id == a.org,
                                             ProductVariant.sku.ilike(f"{PREFIJO_SKU}-%"),
                                             ProductVariant.deleted_at.is_(None)).count()
        # El contexto se arma a mano: `_contexto_de_carga` mandaría todo a la
        # sucursal FIJA del admin (Roma). Aquí destino y habilitación = Chetumal.
        ctx = ContextoImportacion(
            org_id=a.org, user=user, target_branch_id=suc.id, sucursales=[suc.id],
            dept_map={(d.name or "").lower(): d.id for d in db.query(Department).filter(Department.organization_id == a.org) if d.name},
            brand_map={(b.name or "").lower(): b.id for b in db.query(Brand).filter(Brand.organization_id == a.org) if b.name},
            has_pkg_cols=False, has_tier_cols=False, asignador=AsignadorDeCodigos(db, a.org),
        )
        # dry_run=True: sin commits por lote; confirmamos todo junto abajo.
        r = _procesar_filas(db, a.org, ctx, [{k: v for k, v in f.items() if not k.startswith("_")} for f in filas], True)
        db.flush()

        nuevas = {v.sku: v for v in db.query(ProductVariant).filter(
            ProductVariant.organization_id == a.org, ProductVariant.sku.in_([f["sku"] for f in filas]),
            ProductVariant.deleted_at.is_(None))}
        clave_de = {f["nombre"]: f["_clave"] for f in filas}
        productos = {v.product_id: v.product for v in nuevas.values()}
        for prod in productos.values():
            prod.model = clave_de.get(prod.name)

        # Aislamiento: ninguna variante nueva puede quedar habilitada fuera de Chetumal.
        ids = [v.id for v in nuevas.values()]
        fuera = db.query(ProductBranchStatus).filter(ProductBranchStatus.variant_id.in_(ids),
                                                     ProductBranchStatus.branch_id != suc.id).count() if ids else 0
        assert fuera == 0, f"{fuera} registros de sucursal fuera de Chetumal"

        # Apagar en Chetumal lo heredado del catálogo general (sin existencia allí).
        heredados = (db.query(ProductBranchStatus)
                     .join(StockOnHand, (StockOnHand.variant_id == ProductBranchStatus.variant_id)
                           & (StockOnHand.branch_id == ProductBranchStatus.branch_id), isouter=True)
                     .filter(ProductBranchStatus.branch_id == suc.id,
                             ProductBranchStatus.organization_id == a.org,
                             ~ProductBranchStatus.variant_id.in_(ids) if ids else True,
                             ProductBranchStatus.is_active_pos.is_(True),
                             (StockOnHand.qty_on_hand.is_(None)) | (StockOnHand.qty_on_hand == 0))
                     .all())
        for pbs in heredados:
            pbs.is_active_pos = False
            pbs.is_visible = False

        pares = sum(f["stock"] for f in filas)
        print(f"Sucursal: {suc.name} (id {suc.id}) · org {a.org} · firma kardex: {user.username}")
        print(f"Variantes CHT- que ya existían: {ya}")
        print(f"Productos (modelos): {len(productos)} · variantes color/talla: {len(filas)} · pares a existencia: {pares}")
        print(f"Importador: nuevas {r['creadas']} · actualizadas {r['actualizadas']} · fallidas {r['fallidas']}")
        for d in r["detalles"]:
            print("  ERROR fila", d["row"], d["sku"], d["error"])
        print(f"Con foto: {sum(1 for n in clave_de if n in foto_por_producto)} de {len(clave_de)} productos")
        print(f"Heredados que se apagan en {suc.name}: {len(heredados)}")
        print(f"Incidencias ({len(incid)}):")
        for i in incid:
            print("  -", i)

        if not a.ejecutar:
            db.rollback()
            print("\nENSAYO: no se guardó nada. Repite con --ejecutar para confirmar.")
            return
        if r["fallidas"]:
            db.rollback()
            raise SystemExit("Hay filas fallidas: no se confirma nada.")
        db.commit()
        print("\nCONFIRMADO.")

        from app.utils import image_storage
        subidas = 0
        for prod in productos.values():
            archivo = foto_por_producto.get(prod.name)
            if not archivo:
                continue
            ruta = Path(a.dir_fotos) / archivo
            ext = ruta.suffix.lower().lstrip(".")
            prod.image_url = image_storage.upload_image(
                ruta.read_bytes(), public_id=str(prod.id), folder=image_storage.PRODUCTS_FOLDER,
                content_type={"jpg": "image/jpeg", "jpeg": "image/jpeg", "webp": "image/webp"}.get(ext, "image/png"))
            subidas += 1
        db.commit()
        print(f"Fotos subidas: {subidas}")
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


if __name__ == "__main__":
    main()
