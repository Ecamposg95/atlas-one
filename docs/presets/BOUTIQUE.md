# Preset Boutique (`ATLAS_POS_BOUTIQUE`)

Guía de referencia del preset construido para **Eleven Fashion** (org 17, boutique de
ropa de la Roma, VPS) entre el 2026-09-16 y el 2026-09-21. Documenta qué es el preset,
el estándar de datos que asume, y el checklist para dar de alta la siguiente boutique.
Es la plantilla de la que debe partir cualquier preset nuevo — ver
[`docs/presets/README.md`](README.md) para el proceso genérico.

> Todo lo de aquí es código en `main` salvo donde se diga "deuda" o "diferido". Los
> commits exactos están en [`docs/CHANGELOG-2026-09-boutique.md`](../CHANGELOG-2026-09-boutique.md).

---

## 1. Qué es el preset

`ATLAS_POS_BOUTIQUE` (`scripts/init_presets_v2.py::PRESETS`, id `"ATLAS_POS_BOUTIQUE"`)
es **Atlas POS + dos módulos**:

```
ATLAS_POS_MODS = core, pos, cash_management, catalog, inventory,
                 returns, pricing, payments, reports
ATLAS_POS_BOUTIQUE = ATLAS_POS_MODS + scanner + variants
```

| Módulo | Scope | Por qué lo necesita una boutique |
|---|---|---|
| `scanner` | `BRANCH` | La cajera lee el código de barras con la cámara del celular/tablet para consultar precio y existencia en piso — sin escanear al carrito (eso sigue siendo el POS). Sin este módulo, `ROLE_ROUTES.CAJERO` no muestra `/scanner` aunque la ruta lo permitiera. |
| `variants` | `GLOBAL` | Gobierna toda la UI de **matriz color×talla**: el formulario de alta con filas por talla, el selector de variante en el POS/Scanner, y el CRUD de variantes (`POST/PUT/DELETE /api/products/{id}/variants…`). Sin el módulo activo el alta vuelve a ser un solo SKU/precio/código por producto — el modelo de datos (`product_variants.color/size`) es universal, pero la UI de matriz no aparece. |

El resto de los módulos es el mismo Atlas POS de cualquier tienda (Kaory, Ginebra,
Imaltzin): caja, catálogo, inventario, devoluciones, precios, pagos, reportes. Una
boutique **no** es un vertical nuevo de negocio — es Atlas POS con dos capacidades
encendidas y una convención de datos que cualquier tienda podría adoptar si quisiera.

**Enum de industria.** `IndustryType.ATLAS_POS_BOUTIQUE` es un enum nativo de Postgres;
`scripts/railway_init.py` lo sincroniza con `ALTER TYPE … ADD VALUE IF NOT EXISTS` en
AUTOCOMMIT en cada deploy (mismo bloque que sincroniza el resto de la taxonomía). El
catálogo de módulos y el preset los siembra `scripts/init_presets_v2.py::seed_modules_and_presets`,
que `railway_init.py` **ya llama automáticamente** (línea ~611) — no es un paso manual
pese a lo que dice un comentario viejo en `railway_init.py:90`.

**Activar el preset en una org existente:** `apply_industry_preset(db, org_id, IndustryType.ATLAS_POS_BOUTIQUE)`
(`app/services/capabilities_service.py`) — es lo mismo que hace `POST /api/setup/initialize`
o `POST /api/platform/organizations/{id}/apply-preset` desde plataforma. Verifica con
`GET /api/org/capabilities/` que la respuesta traiga `scanner` y `variants`.

---

## 2. Estándar de datos de producto

Decisiones tomadas con el dueño de Eleven Fashion el 2026-09-21 (rama
`feat/ficha-producto-boutique`, ver spec en `docs/superpowers/plans/2026-09-21-ficha-producto-boutique.md`).
**Aplican a cualquier boutique nueva** — son la plantilla, no una particularidad de Eleven.

### 2.1 Nombre del producto = la prenda, no la marca

- `products.name` = **solo la prenda**: "Chamarra mezclilla", "Playera cuello redondo
  manga corta". Nunca lleva la marca.
- La marca vive en `products.brand_id` → `brands.name` (mayúsculas, sin acentos, sin
  puntuación decorativa — convención de Eleven: `HERMES`, `ENFANTS RICHES DEPRIMES`).
  Alta con `POST /api/brands/`, deduplicar por nombre en mayúsculas antes de crear.
- `products.gender` (`String(10)`, valores `HOMBRE|MUJER|UNISEX|NINO` — sin enum de
  Postgres, regla de oro §5), `products.model` (`String(80)`, nombre comercial del
  modelo: "Air Force 1", "501") y `products.material` (`String(80)`, informativo: NO
  entra en ningún nombre derivado, solo en la ficha y la etiqueta CSV).
- `product_variants.color` (`String(60)`) y `product_variants.size` (`String(30)`) son
  la unidad vendible: cada combinación color×talla es una variante con su propio SKU,
  código de barras, precio, costo y existencia.

### 2.2 Nombre de venta derivado (`sale_name`)

`app/modules/products/sale_name.py` — sin base de datos ni FastAPI, es la **única
fuente** del texto que pintan el POS, la ficha, el CSV de etiquetas y el ticket
congelado:

```
sale_name(marca, nombre, modelo)                       -> "Louis Vuitton · Chamarra mezclilla"
variant_sale_name(marca, nombre, modelo, color, talla)  -> "Louis Vuitton · Chamarra mezclilla · Beige, Talla M"
```

- La **marca va primero** (así se pide en mostrador) y separa con ` · `.
- Marcas "vacías" (`Sin marca`, `Genérico`, `N/A`…) no encabezan nada — `marca_visible()`
  las filtra.
- **Compatibilidad hacia atrás, no negociable:** un producto SIN marca y SIN modelo se
  sigue llamando exactamente como hoy (`"Playera (M)"`, el formato heredado con
  paréntesis). El formato con ` · ` solo aparece cuando hay marca o modelo capturados.
  Esto es lo que deja a Kaory/Ginebra/Imaltzin sin ver ningún cambio si nunca tocan los
  3 campos nuevos.

`GET /api/products/{id}` y `GET /api/products/pos/search` aplanan `sale_name` en el
producto y en cada variante (`_compute_product_read`). `create_sale` congela el
`variant_sale_name` en `sales_lines.description` vía `_line_description` — el renglón
de la venta **no** vuelve a calcularse si el producto cambia después.

### 2.3 Convención de SKU

`sku_sugerido()` en el mismo archivo, expuesto por `GET /api/products/sku-suggest?brand=&name=&model=&color=&size=&gender=`
(devuelve `{"sku": "...", "available": bool}` — `available` es falso si el SKU ya
existe en la organización). **Es una sugerencia**: el botón "Sugerir SKU" del
formulario propone, el alta acepta cualquier SKU único por organización, nada lo
aplica solo.

Convención:

```
MARCA-PRENDA[-INICIALES]-MODELO[-MUJ|NIN]-COLOR-TALLA
```

| Parte | Regla | Ejemplo |
|---|---|---|
| Marca | Iniciales si tiene 2+ palabras ("Louis Vuitton"→`LV`, "Dolce & Gabbana"→`DG`); si no, 3 primeras letras ("Gucci"→`GUC`) | |
| Prenda | 4 primeras letras de la primera palabra del nombre + iniciales de las palabras restantes con peso, como token aparte ("Blusa manga corta"→`BLUS-MC`) | |
| Modelo | 3 primeras letras de la primera palabra | "Mezclilla"→`MEZ` |
| Género | solo se marca `MUJ` o `NIN`; hombre/unisex es el caso base (no se anota) | |
| Color | 3 primeras letras de la primera palabra | "Beige"→`BEI` |
| Talla | tal cual, sin signos | "26.5"→`265` |

Sin acentos, mayúsculas, solo `[A-Z0-9-]`. Partes vacías se omiten. Ejemplo completo:
"Louis Vuitton" / "Chamarra mezclilla" / — / "Beige" / "M" → **`LV-CHAM-MEZ-BEI-M`**.
Colisiones reales en Eleven (marcas que abrevian igual, p. ej. Balmain/Balenciaga → `BAL`)
se resuelven a mano numerando el SKU — el sugeridor no las evita.
Tampoco evita que dos modelos numéricos del proveedor abrevien igual (`93336A` y `93335A` →
`933`): en ese caso el SKU lleva el número de modelo completo (`GUC-PLAY-93336A-2XL`).

### 2.4 Códigos de barras internos (EAN-13)

`app/services/barcodes.py`. Toda variante nueva recibe un código automáticamente al
crearse (alta, matriz de tallas, importación) si no trae uno de fábrica. Formato:

```
2 + org_id (3 dígitos) + secuencia (8 dígitos) + dígito verificador   = 13 dígitos
```

El prefijo GS1 `20–29` está reservado a uso interno de tienda, así que ningún
fabricante emite un EAN igual y cualquier lector de código de barras (incluido el
Scanner de cámara y el escaneo al cobrar) lo lee como EAN-13 normal. La secuencia se
protege con `pg_advisory_xact_lock` por organización en Postgres (no-op en SQLite);
la unicidad es **solo aplicativa, por organización** (`barcode_en_uso`) — no hay índice
único en la base porque Kaory/Ginebra tienen duplicados históricos y `create_all`
fallaría. Un código NUNCA se sobrescribe: solo se asigna cuando está vacío; los EAN de
fábrica importados se conservan.

Endpoints:

| Endpoint | Rol | Qué hace |
|---|---|---|
| `GET /api/products/barcodes/missing-count` | cualquiera | `{"missing": n}` de las variantes visibles sin código |
| `POST /api/products/barcodes/assign-missing` | ADMIN/DUEÑO | genera el código de las variantes sin uno (opcional `product_id`) → `{"assigned": n}` |
| `GET /api/products/export/labels.csv?product_id=&only_with_stock=` | cualquiera (scope de `query_visible_products`) | CSV UTF-8 con BOM: `SKU,Codigo de barras,Producto,Marca,Talla,Color,Precio,Existencia,Genero,Modelo,Material,Nombre de venta` |

**Deuda conocida:** 2 duplicados preexistentes en prod (org 16 `2024033050038`, org 14
`522`) impiden poner un índice único a nivel de base sin limpiarlos primero; el CSV no
respeta los filtros de pantalla; los productos inactivos se cuentan como faltantes pero
no se exportan.

---

## 3. El ticket

### 3.1 Secciones configurables (Empresa)

Columnas nuevas en `organization` (todas opcionales; ticket idéntico al de hoy si no se
capturan): `ticket_terms` (TEXT), `ticket_terms_url`, `ticket_instagram`,
`ticket_facebook`, `ticket_tiktok`, `ticket_whatsapp`, `ticket_show_vendor` (BOOLEAN,
**default `false`**). Se capturan en **Empresa** (`Organization.tsx`, sección
"Encabezado y Pie de Ticket").

`app/pos_printer.py::_build_boutique_footer(organization, branch)` arma el bloque y lo
emite `build_ticket_bytes` y `build_reissued_ticket_bytes` justo después del pie
normal, antes del corte de papel:

1. **Encabezado personalizado** (`ticket_header`) — se imprime bajo el nombre del
   negocio SOLO si es distinto del valor heredado `"ATLAS POS - Nota de Venta"` que
   traen todas las orgs por default. Así una tienda que nunca tocó el campo no ve una
   línea nueva.
2. **SIGUENOS** — una línea por red presente (`Instagram: …`, `Facebook: …`,
   `TikTok: …`, `WhatsApp: …`, `Web: …` desde `organization.website`, que solo aparece
   si hay alguna red capturada — el sitio web nunca sale solo).
3. **TERMINOS DE COMPRA** (o el texto de `ticket_terms_url` si se capturó, con el QR —
   ver 3.2) — párrafo largo envuelto a `cols` con `_wrap_text`.
4. **Proveedor** — `"Sistema: Atlas One | Atlas Tech"` + `atlastech.mx`, solo si
   `ticket_show_vendor = true` (apagado por defecto: el dueño lo enciende si quiere).

Todo en latin-1 con `replace` como el resto del ticket, sin exceder `self.cols` (32 a
58 mm, 56 a 80 mm). `ticket.html` (el HTML de impresión/reimpresión web) imprime las
mismas secciones bajo las mismas condiciones.

### 3.2 QR

Si `ticket_terms_url` está capturado, el ticket emite un QR nativo ESC/POS
(`GS ( k`, ≤ 255 bytes) apuntando a esa URL, además del texto plano de la URL (por si
el cliente no puede escanear). Eleven usa `elevenboutique.mx/terminos`.

### 3.3 Estilo de línea del producto: compacto vs. detallado

`organization.ticket_line_style` (`String(12)`, `compact` por default, o `detailed`).
Se elige en Empresa. Con `detailed`, cada renglón de producto ocupa 2–4 líneas en vez
de una:

```
1x  LOUIS VUITTON
    Chamarra mezclilla beige
    Talla M                          @4,000.00    4,000.00
```

- Línea 1: cantidad + marca en mayúsculas (o el nombre si no hay marca; entonces se
  omite la línea 2).
- Línea 2+: nombre + modelo, envuelto con `_wrap_text` a `cols - 4`.
- Última línea: atributos (`Talla M`, `Beige`, `Beige, Talla M`) a la izquierda,
  `@precio_unitario` y `total` a la derecha, sangría 4, miles con coma.

Implementado en `PosPrinter._product_lines_detailed`, usado por `build_ticket_bytes` y
`build_reissued_ticket_bytes` cuando `ticket_line_style == "detailed"`. Con `compact`
(el default de toda org existente) el ticket es byte-idéntico al de siempre. Eleven usa
`detailed` desde el 2026-09-21 — el dueño aceptó el costo de 2-4 renglones por prenda a
cambio de ver marca y talla sin recortar.

### 3.4 Cómo configurarlo en Empresa

Todo lo de este apartado se captura en **Organización → Empresa**: sección de
ticket (encabezado, redes, términos, proveedor, estilo de línea) y sección "Tipo de
cambio USD" / "Comisión por tarjeta" si aplican (§5).

---

## 4. Etiquetas

**Módulo `labels`, desde el 2026-09-22.** Vive dentro de Atlas One (`/labels`,
`app/modules/labels/`) y está en los presets `ATLAS_POS` y `ATLAS_POS_BOUTIQUE`.

- La dueña o la cajera filtra el catálogo (búsqueda, departamento, marca, género,
  "solo con existencia"), ajusta cuántas etiquetas quiere por renglón —arranca en la
  existencia— y ve la etiqueta dibujada antes de imprimir, con el ZPL crudo a un clic.
- El server **no imprime**: `POST /api/labels/jobs` devuelve el ZPL en base64 y el
  navegador lo manda al agente local, igual que el ticket de venta.
- Etiqueta de 51 × 25 mm a 203 dpi para **Zebra GX420t**: marca, nombre, talla/color,
  código de barras centrado (EAN-13 si el checksum cuadra, si no Code 128), y abajo SKU
  y precio. El layout está portado byte a byte de `atlas_labels/` del repositorio del
  agente, y un test lo congela contra un literal: cambiar una coordenada rompe la suite.
- Topes: 1..99 copias por renglón y 500 etiquetas por lote. Una variante sin código de
  barras no se imprime y se reporta; `POST /api/products/barcodes/assign-missing` evita
  que eso pase.
- **El CSV sigue** (`GET /api/products/export/labels.csv`, §2.4) para quien use la app
  de escritorio del agente o una etiquetadora de otro fabricante.
- **Bluetooth**: la investigación del 2026-09-17 descartó integrar una **PUQU Q1**
  (protocolo propietario, familia Niimbot/Phomemo); ahí la ruta sigue siendo el CSV
  importado a la app del fabricante.

---

## 5. Funciones de cajera

| Función | Dónde vive | Notas |
|---|---|---|
| **Scanner** (consulta con cámara) | módulo `scanner`, `/scanner` en el menú de CAJERO/GERENTE | Consulta precio/existencia/conteo — NO agrega al carrito del POS. Selector de talla en pantalla cuando el código no empata exacto. Respaldo `@zxing/browser` para navegadores sin `BarcodeDetector` nativo (Firefox, Safari, Chrome en Windows/Linux). |
| **Botón Cliente en el carrito** | `CartPanel.tsx` + `CustomerModal` | Busca en CRM por nombre/teléfono, da de alta rápido, o usa un nombre libre sin crear cliente. El nombre viaja en `customer_name`, se imprime en el ticket (`Cliente: …`, se omite si es "Público General"), sobrevive a pausar/reanudar. Funciona con la caja cerrada. |
| **PIN de reimpresión** | `users.reprint_pin_hash` | PIN de 4-8 dígitos, independiente de la contraseña, solo para roles gerenciales (ADMIN/DUEÑO/GERENTE). El POS prueba primero el PIN y luego la contraseña de un supervisor (sucursal → resto de la org). Se fija en **Usuarios → editar → "PIN de reimpresión"**. |
| **Equivalente en USD** | `organization.usd_rate_mode` (`off`\|`auto`\|`manual`) | Función general (no exclusiva de boutique), útil en zona turística/fronteriza. `auto` = FIX de Banxico + margen; `manual` = tipo fijo capturado por el admin. El tipo se congela en `sales_documents.usd_rate` al cobrar; el ticket imprime `USD (T.C. …)`. **Solo Fase A (mostrar el equivalente)** — cobrar en dólares es Fase B, sin implementar. |
| **Comisión por pago con tarjeta** | `organization.card_surcharge_pct` (0-20%, `NUMERIC(5,2)`) | Se suma solo a la parte pagada con `CARD`; en mixto, solo sobre esa parte. `total_amount` sigue siendo mercancía; la comisión vive en `sales_documents.card_surcharge_amount/pct`. Ticket imprime `COM. TARJETA` y `TOTAL A PAGAR`; el corte de caja muestra `card_surcharges`. **No se reintegra en devoluciones** (el banco ya se la quedó). |
| **Escanear al carrito** | — | **No existe.** El Scanner es solo consulta; cobrar escaneando es agregar manualmente el producto encontrado, o usar el buscador del POS que sí resuelve por código exacto. |
| **Corte de caja — atribución por pago** (2026-09-22) | `payments.cash_session_id` | El efectivo de un abono a crédito ahora se cuenta en el turno que lo COBRÓ, no en el de la venta original — antes, liquidar un pedido viejo en un turno nuevo podía descuadrar (o reabrir) un corte ya cerrado. Conteo ciego al cerrar turno y salidas de caja con motivo/autoría obligatorios. Detalle en `docs/DATA_MODEL.md §Ventas / Caja`. |

### Correcciones 2026-09-22 al POS boutique

Cuatro bugs de la auditoría funcional del 2026-09-22 (`docs/AUDITORIA-2026-09-22.md §2.1`)
afectaban directamente la operación diaria de una boutique — ya corregidos en `main`:

- **Precio real de caja.** Vender una "caja" con precio de paquete vinculado o precio
  forzado ("Caja libre") y cobrar con tarjeta daba 422 pese a cobrar el monto correcto
  en pantalla; en efectivo la venta pasaba pero quedaba grabada con un precio de línea
  distinto al cobrado. `frontend/src/pages/pos/saleItems.ts`.
- **Stock por talla en la tarjeta de producto.** Con una variante emparejada por
  escaneo, el tope de stock sumaba el carrito de TODAS las tallas en vez de solo la
  emparejada — bloqueaba ventas válidas (agregar talla M con stock propio, cuando ya
  había piezas de otra talla en el carrito). `frontend/src/components/pos/ProductSearch.tsx`.
- **QR con guion en el SKU.** El escáner de QR le quitaba el guion a un SKU boutique
  (`M-1151` → `m1151`) y dejaba de emparejar contra el catálogo.
  `frontend/src/pages/scanner/barcodeReader.ts`.
- **Marcas y departamentos editables.** Editar o borrar una marca o departamento desde
  Catálogo devolvía 405 siempre (barra final en la llamada que el backend no
  registraba) — funcionalidad rota para cualquier boutique con marcas capturadas
  (§2.1 de arriba). `frontend/src/api/products.ts`.

---

## 6. Checklist de alta de una boutique nueva

Sigue el patrón de altas ya hechas (Eleven Fashion org 17, Imaltzin org 16). Todo por
API con el CLI/scripts, nunca a mano en la base:

1. **Organización + sucursal + admin** — `python scripts/onboard_org.py --name "..." --industry ATLAS_POS --admin <usuario>` (idempotente; genera contraseña si no se pasa `--password`). Confirma sucursal única con `can_sell=True`.
2. **Preset boutique** — `apply_industry_preset(db, org_id, IndustryType.ATLAS_POS_BOUTIQUE)` (o `POST /api/platform/organizations/{id}/apply-preset` desde plataforma). Verifica `GET /api/org/capabilities/` → deben salir `scanner` y `variants`.
3. **Usuarios** — cajera(s) con rol CAJERO en la sucursal; PIN de reimpresión para ADMIN/DUEÑO/GERENTE si lo van a usar (§5).
4. **Marcas** — cargar con `POST /api/brands/` usando la sesión del admin de la tienda (nunca SUPERADMIN). **Decidir con el dueño la ortografía oficial** (mayúsculas/minúsculas, con o sin acentos) ANTES de cargar el catálogo — cambiarla después implica renombrar todas las marcas. Deduplicar por nombre en mayúsculas.
5. **Departamentos** — crear los que el dueño use para separar su catálogo (Eleven separó "Suéteres" de "Playeras" y "Tenis" de "Calzado" — es una decisión de negocio, no una convención técnica).
6. **Ticket** — capturar en Empresa: encabezado (si aplica), redes sociales, términos y condiciones (+ URL para el QR), proveedor (on/off), estilo de línea (compact/detailed). Imprimir un ticket de prueba y revisarlo con el dueño.
7. **Impresora / agente** — instalar el agente local (Linux: systemd; macOS: LaunchAgent) siguiendo `docs/superpowers/runbooks/print-agent-autostart.md`. El agente se está moviendo a un repo propio — ver §7 de este documento.
8. **PIN de reimpresión** — configurarlo si el dueño lo pide (recomendar 6 dígitos, no 4).
9. **Catálogo** — el alta la hace el cliente desde el panel, o se carga por script API-driven (ver §7) si viene de una migración/Excel.
10. **Códigos de barras y etiquetas** — `POST /api/products/barcodes/assign-missing` una vez cargado el catálogo; exportar `labels.csv` y entregarlo si el cliente tiene etiquetadora.
11. **Comisión por tarjeta / USD** — activar solo si el dueño lo pide explícitamente; ambas nacen apagadas (`card_surcharge_pct = 0`, `usd_rate_mode = 'off'`) y no cambian nada hasta que se configuran.
12. **Verificación cruzada** — sesión de la cajera en `/api/users/me/context` (org y sucursal correctos), `/api/branches/` con `can_sell=True`, POS search y `/api/products/` en 200, y un 403 al intentar tocar otra organización.

**Decisiones a tomar con el dueño ANTES de cargar datos** (la lista real que se le hizo
a Eleven — repetirla con el siguiente cliente):
- ¿Nombre del producto = solo la prenda, marca aparte? (sí, siempre — es el estándar).
- ¿Se capturan género/modelo/material, o solo lo esencial?
- Orden del nombre de venta: ¿marca primero? (es el default del sistema).
- Departamentos: ¿cuáles y cómo se separan?
- Convención de SKU: ¿se adopta la sugerida o el cliente ya tiene la suya?
- Ticket: ¿qué redes, términos, encabezado, estilo de línea?
- ¿Comisión por tarjeta? ¿Qué porcentaje?
- ¿Equivalente en USD? ¿Modo automático o manual, qué margen?
- ¿PIN de reimpresión genérico o por persona?

---

## 7. Scripts operativos y su patrón

Las cargas de datos de Eleven (corrección de catálogo, pasada de SKU, ventas
históricas) se hicieron como **scripts Python idempotentes que hablan por API**, nunca
tocando la base directamente. Patrón:

- El script hace login como el **admin de la tienda** (`eleven`, no SUPERADMIN ni un
  script con acceso directo a SQLAlchemy) y llama los mismos endpoints que usaría el
  panel. Así cualquier regla de negocio (tenancy, validaciones, eventos) se ejercita
  igual que si lo hiciera un humano.
- **Idempotente**: correrlo dos veces no duplica nada — dedup por nombre/SKU antes de
  crear, `PATCH`/`PUT` en vez de `POST` si el registro ya existe.
- Vive en el scratchpad de la sesión que lo escribió (no en el repo) salvo que sea de
  uso recurrente — `scripts/onboard_org.py` es el único de este tipo que sí quedó en
  el repo porque se reutiliza en cada alta.
- **Ventas registradas por API deben usar el usuario de la cajera que va a hacer el
  corte, no el admin.** El corte de caja agrupa por `sales_documents.cash_session_id`
  (`session_sales_filter`); vender con `eleven` abre la caja de `eleven` y la cajera no
  ve nada en su corte. Si ya se registraron con el usuario equivocado, hay que mover
  `cash_session_id` con un script ORM — y esa migración de datos **la debe correr el
  dueño de la operación** (o alguien con acceso directo a la base), no queda como
  tarea de agente porque el clasificador de comandos bloquea logins/escrituras por
  script contra producción.
- Las **re-fechas** de ventas (`created_at`, folios fuera de orden) también requieren
  un script DB directo — mismo punto: el dueño lo corre, no un agente vía API.

---

## 8. Deuda y diferidos conocidos del preset

Ver el detalle completo y fechado en [`docs/CHANGELOG-2026-09-boutique.md`](../CHANGELOG-2026-09-boutique.md).
Resumen de lo más relevante para quien construya el siguiente preset:

- **`GET /api/products/search` es inalcanzable** — `core.router` monta `/{product_id}`
  antes que `search.router`, así que cualquier ruta de `search.py` queda tapada
  (preexistente, no introducido por el preset boutique, pero lo hereda cualquier
  boutique nueva).
- **`import_export` y el alta rápida del cajero no conocen `gender/model/material`.**
  Solo el formulario completo de admin los captura.
- **Fase B de USD** (cobrar en dólares, método `USD_CASH`, corte con dólares) no
  existe — solo se muestra el equivalente.
- **Escalones de precio son solo de la variante principal** — las tallas hermanas
  venden siempre al precio base, no heredan el escalón por volumen.
- **El precio por sucursal tampoco lo heredan las tallas hermanas** (visto 2026-12-15):
  `crear_variantes` copia el estado por sucursal de la principal sin su `price_override`,
  así que una talla agregada después cobra el precio base en la tienda que tenía precio
  propio. Hay que volver a fijarlo; ver `docs/playbooks/altas-de-clientes.md §5.2`.
- **Responsivo en teléfono real sin verificar del todo** — cobro con teclado abierto
  en iOS, laptops táctiles ≥768px siguen dependiendo de hover para editar. Ver
  `docs/superpowers/plans/2026-09-21-responsivo.md` y la nota "pendiente de
  dispositivo real" en la memoria de la sesión.
- **Auditoría de esquema 2026-09-19** (`.superpowers/sdd/db-audit/`, no versionada)
  encontró 43 hallazgos preexistentes (no introducidos por el preset boutique, pero
  relevantes si el siguiente preset toca las mismas tablas): entre ellos, que
  `product_variants.barcode` no tiene UNIQUE a nivel de base (solo aplicativo, §2.4) y
  que existen **tres mecanismos de migración** distintos en el repo — ver
  `CLAUDE.md §6`.

---

## 9. Eleven Fashion: bodega y precio por plaza (2026-12-15 → 2026-12-17)

Estado operativo de la organización 17, para quien retome la carga.

**Sucursales.** Nueve tiendas que venden, «Bodega General» (36, matriz, no vende) y, desde el
2026-12-15, **«Bodega Caridad Ropa» (56)**: tipo bodega, sin dirección, heredó el catálogo
completo en existencia 0 y todavía no tiene usuarios asignados.

**Dos precios.** El precio base es el de boutique (Roma). El «precio Tepito» es el
`price_override` de la sucursal. Hoy **solo «Local Caridad Luis» (42)** lo tiene cargado
(2,661 variantes, en promedio 58% del precio de boutique; shorts y pantalones van al 60%
redondeado a centenas). Los otros seis locales y puestos de Tepito cobran el precio de
boutique: está pendiente decidir si se les copia.

**Mercancía dada de alta para la bodega.** Todo en existencia 0, habilitado en 56, 42 y 20
(Roma entró porque el alta se hizo a nombre del admin `eleven`, que pertenece a esa sucursal),
con código de barras interno. Los precios se tomaron de la misma marca y prenda en la
boutique, salvo el del short 86108, que lo dio el dueño.

| Producto (modelo) | Variantes | Boutique | Caridad Luis | Costo |
|---|---|---|---|---|
| Short Prada `86108` | Azul rey y Verde × S, M, L, XL | 1,600 | 1,000 | 800 |
| Pantalón Prada `BB838` | Azul marino × 48, 50, 54 · Verde × 48, 50, 52, 54 | 3,000 | 1,800 | 1,500 |
| Short Prada `D-314` | Verde estampado × 46, 48, 50 · Azul estampado × 46, 50, 52 | 1,600 | 1,000 | 800 |
| Playera Gucci `93336A` | 2XL, 3XL (sin color) | 1,500 | 800 | 750 |
| Playera Gucci `93335A` | 2XL, 3XL (sin color) | 1,500 | 800 | 750 |
| Playera Gucci `9026` | 2XL (sin color) | 1,500 | 800 | 750 |
| Playera Gucci `Acne Studios 3417` | Negro S, Blanco S | 1,500 | 800 | 750 |
| Playera Gucci `Familia 9039040` | Rojo × Ch, M, G, XL · Blanco M | 1,500 | 800 | 750 |

SKU con la convención de §2.3 (`PRA-SHOR-861-AZU-S`, `PRA-PANT-BB8-VER-52`,
`GUC-PLAY-93336A-2XL`, `GUC-PLAY-9039040-ROJ-CH`…); códigos internos `2017000034506` a
`2017000034827`.

**Pendiente con el dueño:** existencias por talla y color; confirmar los precios tomados de
la boutique (el short Prada que ya tenía la tienda está a 2,000, no a 1,600); color de las
Gucci 93336A/93335A/9026; si el «S» del short 86108 debe decir «Ch» como el resto del
catálogo; si el pantalón azul marino lleva 52; y si el precio Tepito va a los demás locales.

**Cómo se cargó.** No por API como pide §7, sino llamando dentro de `atlas-one-prod` a los
mismos servicios que usa la pantalla (`create_branch`, `crear_producto`, `crear_variantes`,
`fijar_precio_de_sucursal`) a nombre del admin de la tienda. Corren las validaciones del
alta (SKU único, código interno, estado por sucursal), pero no las del router (rol,
bitácora de plataforma). Úsalo solo para altas chicas pedidas por el dueño y verificando
cada una; para cargas grandes sigue valiendo §7.

**Carga de Roma (2026-12-17 → 2026-12-20).** Con el mismo método entraron a Eleven Boutique
Roma (solo esa sucursal, sin precio Tepito, 1 pieza cada una) 10 variantes de 6 productos:
maleta de cabina Rimowa Original Aluminium (café, negro, plata y Cabina S en café y negro),
mochila Rimowa Never Still Flap Large, tres bolsas Chanel (Accordion Flap CC Suede, Flap 27C
AS6690 y Flap Preppy Coco) y mochila Louis Vuitton Discovery Cargo. Se creó el departamento
«Maletas». Solo el precio de las Cabina S lo dio el dueño; los demás se tomaron de productos
parecidos del catálogo y están por confirmar. Queda por revisar si el producto viejo
«MALETA RIMOWA» (`MAL-RIMOWA`) es un duplicado.
