"""``/api/labels/*`` — etiquetas de mostrador para la Zebra.

El backend compone el ZPL y lo entrega en base64; **no imprime**. El navegador
se lo pasa al agente local (`POST https://localhost:9100/print` con
`{printer_name, content_base64}`), el mismo transporte que el ticket de venta.

Diseño: `docs/superpowers/specs/2026-09-22-etiquetas-en-atlas-one-design.md`.
"""
from __future__ import annotations

import base64
from datetime import datetime
from typing import List, Optional

from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.permissions import require_module
from app.core.security import get_current_user
from app.core.tenant_context import get_current_active_organization
from app.models import User
from app.modules.labels import services
from app.modules.labels.schemas import (
    MAX_ETIQUETAS,
    BarcodeElement,
    CalibracionRequest,
    CandidatesResponse,
    Formato,
    JobRequest,
    JobResponse,
    PreviewRequest,
    PreviewResponse,
    TestLabelResponse,
    TextElement,
)
from app.modules.products.sale_name import normalizar_genero
from app.modules.impresion.schemas import PapelEtiqueta
from app.modules.impresion.services import papel_etiquetas_de
from app.services.labels import (
    Bars,
    DatosEtiqueta,
    EspecPapel,
    EtiquetaNoCabe,
    alineacion_papel,
    detect,
    guardar_en_impresora,
    layout_papel,
    lote_papel,
    papel_de_formato,
    parse_price,
    prueba_papel,
    zpl_papel,
)

# El módulo entero está gateado: sin `labels` habilitado no hay ni vista previa.
router = APIRouter(dependencies=[Depends(require_module("labels"))])


def _papel(
    db: Session, org_id: int, device_id: Optional[str],
    explicito: Optional[PapelEtiqueta], formato: Optional[str],
) -> EspecPapel:
    """De dónde sale el papel, en orden: el que manda la pantalla, el de la
    impresora de etiquetas de ESTA computadora, el `formato` de los clientes
    anteriores, y 51 x 25."""
    if explicito is not None:
        return explicito.espec()
    propio = papel_etiquetas_de(db, org_id, device_id)
    if propio is not None:
        return propio
    return papel_de_formato(formato or "51x25")


def _papel_out(papel: EspecPapel) -> dict:
    return PapelEtiqueta(
        ancho_mm=papel.ancho_mm, alto_mm=papel.alto_mm, dpi=papel.dpi, medio=papel.medio,
        dx=papel.dx, dy=papel.dy, tono=papel.tono, velocidad=papel.velocidad,
    ).model_dump()


def _b64(zpl: str) -> str:
    """ZPL a base64. UTF-8 porque la etiqueta manda `^CI28` (acentos)."""
    return base64.b64encode(zpl.encode("utf-8")).decode("ascii")


def _serializar(elementos) -> List[dict]:
    """`layout()` tal cual, para que el frontend lo dibuje en SVG."""
    salida: List[dict] = []
    for el in elementos:
        if isinstance(el, Bars):
            salida.append(BarcodeElement(
                x=el.x, y=el.y, height=el.height, bits=el.bits,
                module_width=el.module_width, kind=el.kind, data=el.data,
                interpretation=el.interpretation,
            ).model_dump())
        else:
            salida.append(TextElement(
                x=el.x, y=el.y, height=el.height, text=el.text,
                width=el.width, align=el.align,
            ).model_dump())
    return salida


@router.get("/candidates", response_model=CandidatesResponse)
def listar_candidatos(
    search: Optional[str] = None,
    department_id: Optional[str] = None,
    brand_id: Optional[str] = None,
    gender: Optional[str] = None,
    only_with_stock: bool = False,
    product_id: Optional[str] = None,
    created_after: Optional[datetime] = None,
    carga_id: Optional[str] = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: int = Depends(get_current_active_organization),
):
    """Variantes vivas que este usuario puede etiquetar.

    `created_after` (ISO 8601) deja solo las tallas dadas de alta desde ese
    momento: es como la tienda etiqueta el lote que acaba de capturar sin
    pescar entre el catálogo viejo.

    `carga_id` deja solo las variantes que recibieron piezas de esa carga y
    trae en `piezas_carga` lo que entró.

    Las que no se pueden imprimir vienen con `printable=false` y su `reason`:
    esconderlas dejaría a la tienda buscando una prenda que nunca aparece.
    """
    try:
        genero = normalizar_genero(gender)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=f"gender {exc}")

    filas = services.candidatos(
        db, current_user, org_id,
        search=(search or None), product_id=product_id,
        department_id=department_id, brand_id=brand_id, gender=genero,
        only_with_stock=only_with_stock, created_after=created_after,
        carga_id=(carga_id or None),
    )
    return {"items": filas, "total": len(filas)}


@router.post("/preview", response_model=PreviewResponse)
def vista_previa(
    body: PreviewRequest,
    x_device_id: Optional[str] = Header(None, alias="X-Device-ID"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: int = Depends(get_current_active_organization),
):
    """Elementos del layout + ZPL de UNA etiqueta.

    Con `variant_id` se arma desde el catálogo; sin él, desde los datos sueltos
    del cuerpo (sirve para ver cómo cae un texto antes de capturarlo).
    """
    if body.variant_id:
        encontradas = services.resolver_variantes(db, current_user, org_id, [body.variant_id])
        par = encontradas.get(body.variant_id)
        if par is None:
            raise HTTPException(status_code=404, detail="Variante no encontrada")
        precios = services.precios_de_sucursal(db, current_user, org_id, [body.variant_id])
        datos = services.datos_de_variante(*par, precios.get(body.variant_id))
    else:
        precio, precio_texto = parse_price(body.price or "")
        datos = DatosEtiqueta(
            sku=(body.sku or "").strip(), name=(body.name or "").strip(),
            brand=(body.brand or "").strip(), barcode=(body.barcode or "").strip(),
            price=precio, price_text=precio_texto,
            size=(body.size or "").strip(), color=(body.color or "").strip(),
        )

    motivo = services.motivo_no_imprimible(datos)
    if motivo:
        raise HTTPException(status_code=422, detail=f"{datos.sku or datos.name}: {motivo.lower()}")

    spec = detect(datos.barcode)
    papel = _papel(db, org_id, x_device_id, body.papel, body.formato)
    try:
        elementos = layout_papel(datos, papel, spec)
    except EtiquetaNoCabe as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    ancho, alto = papel.lienzo
    return {
        "formato": papel.plantilla,
        "papel": _papel_out(papel),
        "descripcion": papel.descripcion,
        "width": ancho,
        "height": alto,
        "kind": spec.kind,
        "warning": spec.warning,
        "elements": _serializar(elementos),
        "zpl": zpl_papel(datos, papel, 1, spec),
    }


@router.post("/jobs", response_model=JobResponse)
def crear_trabajo(
    body: JobRequest,
    x_device_id: Optional[str] = Header(None, alias="X-Device-ID"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: int = Depends(get_current_active_organization),
):
    """Compone el lote y lo devuelve en base64. No manda nada a la impresora.

    Los renglones que no se pueden imprimir no tumban el trabajo: salen en
    `skipped` con su motivo y el resto se imprime.
    """
    total = sum(item.copies for item in body.items)
    if total > MAX_ETIQUETAS:
        raise HTTPException(
            status_code=422,
            detail=(
                f"El lote suma {total} etiquetas y el máximo es {MAX_ETIQUETAS}. "
                "Quita renglones o baja las copias."
            ),
        )

    encontradas = services.resolver_variantes(
        db, current_user, org_id, [item.variant_id for item in body.items]
    )

    precios = services.precios_de_sucursal(db, current_user, org_id, list(encontradas))

    papel = _papel(db, org_id, x_device_id, body.papel, body.formato)
    lote: List[tuple] = []
    omitidas: List[dict] = []
    impresas = 0
    for item in body.items:
        par = encontradas.get(item.variant_id)
        if par is None:
            omitidas.append({
                "variant_id": item.variant_id, "sku": "", "reason": services.NO_VISIBLE,
            })
            continue
        datos = services.datos_de_variante(*par, precios.get(item.variant_id))
        motivo = services.motivo_no_imprimible(datos)
        if motivo:
            omitidas.append({
                "variant_id": item.variant_id, "sku": datos.sku, "reason": motivo,
            })
            continue
        # Que quepa en ESTE papel: si no, se omite con su motivo y el resto sale.
        try:
            layout_papel(datos, papel)
        except EtiquetaNoCabe as exc:
            omitidas.append({"variant_id": item.variant_id, "sku": datos.sku, "reason": str(exc)})
            continue
        lote.append((datos, item.copies))
        impresas += item.copies

    return {
        "content_base64": _b64(lote_papel(lote, papel)) if lote else "",
        "labels": impresas,
        "skipped": omitidas,
    }


@router.get("/test", response_model=TestLabelResponse)
def etiqueta_de_prueba(
    formato: Formato = "51x25",
    x_device_id: Optional[str] = Header(None, alias="X-Device-ID"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: int = Depends(get_current_active_organization),
):
    """Etiqueta de calibración en el papel de esta computadora (o `formato`)."""
    try:
        return {"content_base64": _b64(prueba_papel(_papel(db, org_id, x_device_id, None, formato)))}
    except EtiquetaNoCabe as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.post("/calibracion", response_model=TestLabelResponse)
def calibracion(
    body: CalibracionRequest,
    x_device_id: Optional[str] = Header(None, alias="X-Device-ID"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    org_id: int = Depends(get_current_active_organization),
):
    """ZPL para ajustar la Zebra desde la pantalla, sin terminal.

    * `prueba`: una etiqueta de ejemplo.
    * `alineacion`: marco al borde, cruz al centro y medidas; si sale cortado,
      se corrige el desplazamiento.
    * `guardar_en_impresora`: deja ancho, alto, tipo de rollo y desplazamiento
      guardados en la Zebra (`^JUS`). No imprime nada.
    """
    papel = _papel(db, org_id, x_device_id, body.papel, None)
    herramienta = {
        "prueba": prueba_papel,
        "alineacion": alineacion_papel,
        "guardar_en_impresora": guardar_en_impresora,
    }[body.herramienta]
    try:
        return {"content_base64": _b64(herramienta(papel))}
    except EtiquetaNoCabe as exc:
        raise HTTPException(status_code=422, detail=str(exc))
