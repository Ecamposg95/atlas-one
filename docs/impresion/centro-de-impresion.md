# Centro de impresión

> Estado: **fase 1 en producción** (2026-12-11). Origen: la Zebra ZP 550e de Chetumal, que tardó una
> mañana de terminal en imprimir porque Atlas solo conocía un rollo (51 × 25 mm) y no tenía cómo
> configurarse desde la pantalla. Principio: **Atlas se adapta al hardware de la tienda, no al revés.**

## 1. Modelo

```
Organización ─┬─ Sucursal ─┬─ Estación de impresión (una por computadora, X-Device-ID)
              │            │     ├─ impresora rol=etiquetas: cola del agente + PapelEtiqueta
              │            │     └─ impresora rol=tickets:   cola del agente + PapelTicket
```

* **Estación** (`estaciones_impresion`): una computadora de tienda. La identifica el UUID que el navegador
  genera una vez (`frontend/src/utils/device.ts`) y manda en `X-Device-ID`. Única por `(organization_id,
  device_id)`. Guarda `impresoras` como JSON **validado al escribir y al leer** (`ImpresoraEstacion`): lo que
  no valide se descarta y se registra, nunca tumba la caja.
* **PapelEtiqueta**: `ancho_mm` (20–120), `alto_mm` (10–300), `dpi` (203 | 300), `medio` (gap | marca |
  continuo), `dx`/`dy` (±200 dots, `^LH`), `tono` (−30..30, `^MD`, opcional), `velocidad` (1–14 ips, `^PR`,
  opcional).
* **PapelTicket**: `ancho_mm` (58 | 80). Solo se modela lo que el motor de tickets aplica hoy.

## 2. Motor de etiquetas (`app/services/labels/papel.py`)

| Papel | Diseño | Garantía |
|---|---|---|
| 51 × 25 y 51 × 51 a 203 dpi | Plantillas escritas a mano (`zpl.layout`) | Byte por byte igual al motor anterior con ajustes por omisión (`tests/test_labels_papel.py`) |
| Cualquier otro | `_layout_flexible`: renglones que escalan letra y barras al lienzo; si no cabe todo suelta, en orden, 2º renglón del nombre, SKU, marca, 1er renglón del nombre, talla/color | Nunca dibuja fuera del papel; si ni código + precio caben → `EtiquetaNoCabe` (422 en vista previa, `skipped` en el lote) |

`^MN`, `^MD` y `^PR` solo se emiten si el ajuste no es el de omisión: una Zebra ya calibrada no recibe
cambios que nadie pidió. La prueba de rejilla recorre 13 anchos × 13 altos × 2 resoluciones × 3 productos.

**Herramientas de calibración** (`POST /api/labels/calibracion`): `prueba`, `alineacion` (marco al borde,
cruz al centro, medidas escritas) y `guardar_en_impresora` (`^PW ^LL ^MN ^LH … ^JUS`: deja el rollo guardado
en la Zebra; es lo que resolvió Chetumal).

## 3. De dónde sale el papel de una etiqueta

En `/api/labels/preview`, `/jobs` y `/test`, en este orden:

1. `papel` en el cuerpo (la pantalla de configuración, antes de guardar; la pantalla de Etiquetas lo manda
   siempre, así lo que se ve es lo que se imprime);
2. la impresora de etiquetas de la estación del `X-Device-ID`;
3. `formato` (`51x25` | `51x51`, clientes anteriores);
4. 51 × 25.

## 4. API `/api/impresion`

| Método | Ruta | Quién | Qué |
|---|---|---|---|
| GET | `/estacion` | cualquiera | La de esta computadora o `null` |
| PUT | `/estacion` | cualquiera | Crea o reemplaza la de esta computadora (sucursal = la de quien guarda) |
| GET | `/estaciones` | admin/dueño: toda la org · gerente: su sucursal | Lista |
| PUT/DELETE | `/estaciones/{id}` | igual | Configurar a distancia / borrar. Gerente fuera de su sucursal → 404 |

`X-Device-ID` debe ser un UUID; si no (p. ej. `no-storage`), 422 con mensaje accionable.

## 5. Frontend

* `components/labels/useEtiquetadora.ts`: servidor como fuente de verdad, con dos respaldos (última
  configuración del servidor en `atlas_estacion_cache`, y las llaves viejas `atlas_labels_printer` /
  `atlas_labels_formato`). Si el servidor no tiene nada y el navegador sí, la sube **una vez** sola: las cajas
  que ya imprimían migran sin que nadie haga nada. Sin red imprime con lo último conocido y lo avisa.
* `components/labels/ConfigEtiquetadora.tsx`: cola, rollo (atajos comerciales + medidas libres), ajuste fino,
  vista previa en vivo con datos de ejemplo, herramientas de calibración y avisos del agente (`/diagnostics`):
  cola con driver (`is_raw: false`), pausada, o duplicada (mismo `device_uri`). Es la petición 8 de
  Atlas-Print-Agent, puntos 2 y 3.

## 6. Siguientes fases

| Fase | Qué |
|---|---|
| 2 | Tickets en la estación: mover la elección de impresora y el ancho (hoy en `localStorage` + `X-Paper-Width`) a `/api/impresion`; pantalla de oficina con todas las computadoras de la org |
| 3 | Motor de tickets por columnas calculadas (anchos distintos de 58/80, fuente, cortador, cajón) |
| 4 | Rollos de varias etiquetas a lo ancho; editor visual de plantilla; impresora de cocina |
| Agente | Peticiones (no se toca su repo desde aquí): perfiles de `/printers/detect` para Zebra (`0a5f`) con rol etiquetas; rol en `/printers`; EPL para Zebras que no hablen ZPL |
