# Atlas One — Mapa de Vistas del Frontend

> Referencia de las **76 vistas** de `frontend/src/pages/`. Pensada para ubicar rápido "¿qué archivo es esta pantalla, quién la ve, de dónde saca los datos y con qué se relaciona?".
> Generada por auditoría de código (julio 2026). Los `file:line` y conteos de líneas son puntos de entrada, no exhaustivos — verifica contra el código antes de asumir.

## Cómo leer este documento

- **§1 Arquitectura global** — el andamiaje que comparten todas las vistas: routing, layouts, gating (rol + módulo), tema, stores y componentes base. **Léelo primero.**
- **§2–§9** — una ficha por vista, agrupadas por dominio. Cada ficha: propósito, quién la ve, datos/API, componentes clave, estado & notas.
- **§10 Hallazgos transversales** — duplicaciones, migraciones a medias y deuda que cruzan varios dominios. Útil antes de refactorizar.

---

## 1. Arquitectura global

### Routing (`App.tsx`)
Tres árboles bajo `<BrowserRouter>`:
1. **`/login`** — público (`Login.tsx`). **`/cuenta-suspendida`** (`CuentaSuspendida.tsx`, 2026-12-21) — lo único que ve una tienda suspendida: `api/client.ts` trae aquí a quien reciba el 403 con `X-Atlas-Bloqueo`; lee `GET /auth/estado-cuenta` (motivo, desde cuándo), ofrece WhatsApp, «Ya pagué, volver a intentar» y cerrar sesión. Siempre en Niebla. En plataforma se suspende/reactiva desde el menú ⋮ de `/platform/organizations` y el botón de la ficha (`pages/platform/suspenderOrg.ts`). `/platform/suscripciones` abre con el panel «Corte por adeudo» (`PanelCorte.tsx`): regla vigente, tiendas en gracia / por suspender / suspendidas en tarjetas, «Suspender» o «Reactivar» con un toque y «Revisar ahora». En la tienda, `components/layout/AvisoCobro.tsx` (en `Layout` y `MobileLayout`) pinta la franja de cobro. **Cobranza (2026-12-22):** `pages/platform/PanelCorte.tsx` (arriba de `/platform/suscripciones`) muestra el resumen (vence esta semana, vencido, suspendidas, cobrado en el mes), la lista «Vence esta semana» y, por tienda con adeudo, Suspender/Reactivar y «Prórroga» (fecha en línea); `pages/platform/AvisoCorte.tsx` es la franja de todo `PlatformLayout` (menos Suscripciones) cuando hay tiendas por suspender o que proceden mañana.
2. **`/` (App shell)** — envuelto en `Layout` (sidebar; en teléfono, una barra delgada que abre el menú) tras auth. Aquí viven casi todas las vistas operativas. Incluye `/hq/*`, `/mobile/*`, y el resto de rutas planas.
3. **`/platform/*`** — panel super-admin, envuelto en `PlatformLayout` (sidebar propia), gate SUPERADMIN.

`RoleHomeRedirect` (index de `/`) decide el landing por rol/preset: gastro → `/home`; sin preset Atlas One → `/hq/operations`. El **login** enruta directamente: SUPERADMIN→`/platform/metrics`, SOPORTE→`/mobile/dashboard`, CAJERO/GERENTE/VENDEDOR→`/atlas-pos`, CLIENTE→`/portal`, Admin/Dueño→`/`; el BODEGUERO también cae en `/`, que lo manda a `/bodega` (`utils/rutaInicio.ts`; `/atlas-pos` lo rebota ahí mismo).

### Gating en dos capas (defensa en profundidad; el backend siempre revalida)
1. **Por rol** — `ROLE_ROUTES` en `components/layout/navConfig.ts` (`rolesConAcceso` deriva de la misma lista que dibuja el menú; `RutaPorRol` lo aplica) lista las URLs permitidas por rol tenant. El guard `RequireRole` (`components/layout/RequireRole.tsx`) protege rutas puntuales; es **solo UX** (evita redirecciones confusas), no seguridad. SUPERADMIN/SUPPORT saltan el RBAC tenant.
   **Solo móvil (2026-11-24):** un ítem con `soloMovil` (hoy solo Consultar, `/mobile/query`) no sale en el menú de escritorio (≥ 1024 px, el corte del armazón; la tablet cuenta como móvil), y su ruta envuelta en `components/layout/SoloMovil.tsx` redirige en escritorio a `/products` conservando `?…` si el rol tiene esa pantalla (soporte operativo no la tiene y se queda en Consultar). `/scanner` sigue redirigiendo a Consultar.
2. **Por módulo** — cada ítem de nav declara `module: 'pos'|'catalog'|...`; solo aparece si `enabledModulesStore.enabledModules` lo incluye (fail-open: si la lista está vacía porque `/me/context` no cargó, se muestran todos los permitidos por rol). El preset de la org define qué módulos están activos.

**Roles tenant:** `ADMINISTRADOR`, `DUEÑO` (HQ, ven todo), `GERENTE`, `CAJERO` (sucursal), `VENDEDOR` (mostrador con menú corto desde 2026-11-20: Mi día, Cobrar, Ventas, Corte de caja, Clientes y Productos en solo consulta, más Fotos; misma regla de ventas que la cajera, `utils/rolesCaja.ts` y `app/services/ventas_cajero.py`), `BODEGUERO` (desde 2026-12-03: solo `/bodega`; el servidor le responde 403 en ventas, caja, reportes y clientes), `SOPORTE_OPERATIVO` (móvil), `CLIENTE` (portal). **Platform:** `SUPERADMIN`, `SUPPORT` (via `platform_role`).

### Tema
Tokens CSS `--dax-*` + clases `.dax-*` en `index.css`, modo claro/oscuro por `.light`/`.dark` en `<html>`. La app arranca en oscuro y el oscuro es **full black** (tokens en `index.css`, barra lateral y superior en negro puro; lo guarda `__tests__/temaFullBlack.test.ts`); un shim `html.light` con `!important` remapea las clases `slate/white` hardcodeadas. **La mayoría de vistas son dark-first**; las que respetan el tema de verdad son pocas: desde la Fase 2 del admin (2026-10-24) el Inicio, Reportes y el kit `components/graficas` se pintan solo con tokens `dax-*` (guardia `src/__tests__/coloresPorTokens.test.ts`), más MobileOwnerDashboard; desde la Fase 3 (2026-10-25) también Ventas (`sales/SalesHistory`), Devoluciones (`sales/Returns`) e Inventario (`inventory/Inventory`), reescritas solo con tokens al fusionar sus pares HQ. El panel Platform usa su propio tema (`platform-v2.css`, tokens `--p-*`).

### Stores (Zustand, `store/`)
- `authStore` — user, token, org, branch, `hydrated`, `platform_role`.
- `enabledModulesStore` — módulos habilitados + preset activo (pinta `data-preset` en `<html>`).
- `posStore` — carrito, sesión de caja, `printerName`, cliente, propina, descuento global.
- `impersonationStore` — modo auditoría (super-admin actuando como org).
- `toastStore` — toasts globales (varias vistas viejas aún usan `alert()`/`confirm()` nativos).

### Componentes base compartidos
`DaxCard` (tarjeta tokenizada), `StatusChip`/`Badge` (estados), botones: las clases `dax-btn-primary` / `dax-btn-secondary` / `dax-btn-danger` / `dax-btn-ghost` (+ `dax-btn-icon` para solo-icono en teléfono) son la API oficial y `ui/Button` es solo un envoltorio de esas clases (lo usa gastro); guardia `src/__tests__/botonesDelKit.test.ts`, `Spinner`, `.dax-input`, `.dax-table`. Gráficas: `components/atlas-one/*` (BarChart, Sparkline, Donut, LineChart) y Chart.js en varias vistas HQ/reportes.

Las vistas marcadas 📱 se adaptan a teléfono con el kit de `components/ui/` (`TarjetaFila`, `ListaTarjetas`, `BarraFiltros`, `CabeceraPagina`, `Modal` con `.dax-modal`); patrón en `docs/superpowers/specs/2026-09-30-responsivo-admin-design.md §4` y guardia en `src/pages/__tests__/responsivoOla2.test.ts` (catálogo y personas), `src/pages/__tests__/responsivoOla3.test.ts` (gastos, compras, RR.HH., cajas, logística, cotizaciones, pedidos) y `src/__tests__/overlaysFueraDelKit.test.ts`.

### Índice maestro (ruta → archivo → quién)
| Ruta | Archivo | Roles | Módulo |
|---|---|---|---|
| `/login` | `Login.tsx` | público | — |
| `/` (index) | `RoleHomeRedirect` | todos | — |
| `/home` | `home/PresetHome` | Admin, Dueño (gastro) | — |
| `/atlas-pos` | `pos/AtlasPOS` | Gerente, Cajero | pos |
| `/pos` | `pos/POS` | Cajero, Gerente | pos |
| `/configuracion` | `pos/Configuracion` | Todos los roles de tienda | pos |
| `/sales` | `sales/SalesHistory` (Ventas: cajera y gerente ven su sucursal; admin y dueño toda la org, con selector si hay más de una sucursal que vende) | Todos | pos |
| `/quotes`, `/quotes/new` | `sales/Quotes`, `QuoteMaker` | Admin, Dueño | quotes |
| `/returns` | `sales/Returns` (cajera: `ReturnsBranchView`; gerente, admin y dueño: bandeja con periodo; admin y dueño con selector de sucursal) | Todos | returns |
| `/vales` | `sales/Vales` (lista de vales de tienda; cancelar solo admin y dueño) | Admin, Dueño, Gerente | returns |
| `/seguimiento` | `sales/Seguimiento` | Admin, Dueño | quotes |
| `/hq/operations` | `hq/Inicio` (básico y completo: misma pantalla; en completo monta las cuatro gráficas de `hq/InicioGraficas` con `lazy()`) | Admin, Dueño | pos |
| `/hq/reports-hub` | `reports/Reportes` (con selector de sucursal; básico y completo) | Admin, Dueño | pos |
| `/hq/sales`, `/hq/returns`, `/hq/inventory`, `/admin/catalog` | redirigen (`RedirigirConQuery`, conserva `?…`) a `/sales`, `/returns`, `/inventory`, `/products` — Fase 3, 2026-10-25 | — | — |
| `/hq/valor-inventario` | `hq/HQValorInventario` | Admin, Dueño, Gerente | reports |
| `/hq/branches`, `/:branchId`, `/organization`, `/scanner` | Redirigen: Sucursales y Empresa a `/configuracion?tab=…`; el escáner a `/mobile/query` | — | — |
| `/labels` | `labels/Labels` | Admin, Dueño, Gerente, Cajero | labels |
| `/fotos` | `products/FotosProductos` | Admin, Dueño, Gerente, Cajero, Vendedor | tienda_en_linea (menú) — buscar producto, tomar foto con la cámara del teléfono (`capture="environment"`), subir a la galería (`POST /products/{id}/images`, filtro `sin_foto`) y publicar/quitar de la tienda (admin/dueño; el vendedor también, producto por producto). Las fotos se reducen en el teléfono a ≤1600 px JPEG (`utils/comprimirImagen.ts`) antes de subir. |
| `/products`, `/new`, `/:id/edit` | `inventory/Products` (Productos; para admin y dueño en perfil completo trae las cifras, aprobación y archivado del Catálogo viejo), `products/ProductForm` | Admin, Dueño, Gerente, Cajero | catalog |
| `/inventory` | `inventory/Inventory` (Inventario: kardex y ajuste para todos; costo e importes solo admin y dueño) | Admin, Dueño (menú); gerente y cajera llegan desde «Ajustar» del editor de variantes | inventory |
| `/inventory/conteos`, `/:id`, `/:id/reporte` | `inventory/conteos/Conteos`, `ConteoSesion`, `ConteoReporte` | Admin, Dueño | inventory |
| `/bodega`, `/bodega/movimientos/:id` | `bodega/Bodega`, `DocumentoBodega` | Admin, Dueño, Gerente, Bodeguero (su pantalla de inicio y la única de su menú) | logistics |
| `/logistics`, `/boxes` | `inventory/Logistics`, `Boxes` | — | logistics |
| `/departments`, `/brands` | `core/Departments`, `Brands` | Admin | catalog (hideForGastro) |
| `/cash-history` | `finance/CashHistory` | Gerente, Cajero | cash_management |
| `/expenses`, `/purchases` | `finance/Expenses`, `Purchases` | Admin, Dueño | payments |
| `/reports` | `reports/Reportes` (fijado a la sucursal del usuario; el CAJERO no tiene la ruta en `ROLE_ROUTES` y, si entrara por API, el backend fija su sucursal) | Gerente | — |
| `/customers` | `crm/Customers` (ficha 360 `crm/FichaCliente`, campos propios `crm/CamposPropiosModal`, seguimiento `crm/SeguimientoModal`; la caja da de alta con nombre y teléfono) | Admin, Dueño, Gerente, Cajero, Vendedor | crm |
| `/customers/cobranza` | `crm/Cobranza` | Admin, Dueño, Gerente | crm |
| `/hr`, `/hr/me` | `hr/HR`, `HRMe` | Admin / todos | — |
| `/portal` | `portal/Portal` | Cliente | — |
| `/users`, `/startup` | `core/Users`, `Startup` | Admin | — |
| `/home`, `/tables`, `/kitchen`, `/meseros`, `/bar/bottles`, `/menu`, `/recipes` | ver §2 Gastro | según preset | tables/kitchen/bar/menu/recipes |
| `/mobile/*` | `mobile/*` | Vendedor (owner: Dueño/Admin) | — |
| `/appointments`, `/commissions`, `/memberships`, `/ai` | — (`<Navigate to="/">`) | módulo sin construir | redirigen al inicio del rol |
| `/purchasing` | — (`RedirigirConQuery` → `/purchases`) | — | relleno retirado; Compras es `/purchases` |
| `/platform/*` | `platform/*` | SUPERADMIN | — |
| `/__dev__/atlas-one-preview` | `__dev__/AtlasOnePreview` | solo dev | — |
| `*` | `NotFound` | todos | — |

---

## 2. Home & Gastro (RESTAURANT / CAFE / BAR)

> Los 3 presets gastro comparten motor. Restaurant = superset (cocina+mesas+bar+comisiones); Café = Restaurant sin {mesas, bar, comisiones}; Bar = Restaurant sin {cocina}. Ver `docs/audits/` para el detalle de robustez.

### `/home` — Home por preset (router)
- **Archivo:** `pages/home/PresetHome.tsx` (377 líneas)
- **Propósito:** Switch por `preset` que renderiza el home correcto. Los 3 gastro (`RestaurantHome`/`CafeHome`/`BarHome`) delegan al mismo `GastroHomeDay` variando title/subtitle/accent/topLabel/acciones; los verticales no-gastro (Barber/Beauty/Retail…) usan un `HomeShell` local con **otro** sistema de tokens (`--p-*` inline). Default no-Atlas-One → `Navigate /hq/operations`.
- **Quién la ve:** Admin/Dueño de una org con preset Atlas One (gastro landea aquí desde login).
- **Datos/API:** ninguno directo (delega). Accent por preset: restaurant `#e2531b`, café `#8b4a2b`, bar `#7c3aed`.
- **Notas:** **Inconsistencia arquitectónica** — PresetHome (tokens `--p-*` inline) y su hijo GastroHomeDay (tokens `--dax-*` + Tailwind) hablan idiomas distintos. Fugas: BarHome enlaza "Inventario líquido" a `/inventory` genérico, no a `/bar/bottles`; Comisiones se ofrece como CTA "beta" pero es un ComingSoon; ningún home expone `/menu` ni `/meseros`.

### `/home` (cuerpo) — Home del día
- **Archivo:** `pages/home/GastroHomeDay.tsx` (213 líneas)
- **Propósito:** Dashboard del día para gastro: KPIs (ventas, órdenes, ticket promedio, cuentas abiertas), gráfica top del día, ritmo por hora y grid de accesos rápidos.
- **Quién la ve:** presets RESTAURANT/CAFE/BAR (via PresetHome).
- **Datos/API:** `reportsApi.dashboard({start,end,branch_id})` del día. Store `useAuthStore` (branch).
- **Componentes clave:** `DaxCard`, `BarChart`, `Sparkline`. Deltas emerald/rose.
- **Notas:** Skeleton parcial (solo KPIs, con texto "Cargando…" dentro de la tarjeta); `money()` redefinido local (dup de `utils/currency`); accesos rápidos siempre visibles aunque el reporte falle. Dark-first.

### `/tables` — Mesas (plano de salón)
- **Archivo:** `pages/tables/FloorPlan.tsx` (222 líneas)
- **Propósito:** Plano por áreas con estado de cada mesa (libre/ocupada/…), KPIs (ocupadas/libres/cuentas abiertas/tiempo prom.), abrir/liberar mesa y crear áreas/mesas.
- **Quién la ve:** Admin, Dueño, Gerente, Cajero — módulo `tables` (RESTAURANT y BAR).
- **Datos/API:** `tablesApi.listAreas/listTables/createArea/createTable/open/free`, `parkedTicketsApi.get` (total de cuenta), `kitchenApi.feed` (comandas en cocina por mesa).
- **Componentes clave:** `StatusChip` + `toneBorder/toneBg`, `TableFormModal`, `DaxCard`.
- **Notas:** **6 hues decorativos** en los KPIs (arcoíris sin significado — el peor caso de ruido de color). Loading = Spinner full-screen (layout shift). Punto de entrada natural a la Comanda.

### `/kitchen` — Cocina (KDS)
- **Archivo:** `pages/kitchen/KDS.tsx` (156 líneas)
- **Propósito:** Tablero kanban de comandas activas por estación: avanzar (bump) ítem o comanda completa, crear estaciones. Auto-refresco cada 8s.
- **Quién la ve:** Admin, Dueño, Gerente, Cajero — módulo `kitchen` (RESTAURANT y CAFE; **no** BAR).
- **Datos/API:** `kitchenApi.feed/listStations/createStation/bumpItem/bumpTicket`.
- **Componentes clave:** `StatusChip` (KDS_STATUS/ITEM_STATUS), `Button`, `DaxCard`.
- **Notas:** `window.prompt()` crudo para crear estación. Sin SLA/timing (solo `age` en minutos). Botón bump sin `aria-label` real. Auto-refresh silencioso (parpadeo). Bug backend conocido: "avanzar comanda" avanza ítems de todas las estaciones.

### `/recipes` — Recetas
- **Archivo:** `pages/recipes/Recipes.tsx` (102 líneas)
- **Propósito:** Lista de recetas (nombre, rinde, nº insumos); crear/editar/borrar. Costea platillos y descuenta insumos automáticamente en cada venta.
- **Quién la ve:** Admin, Dueño, Gerente — módulo `recipes` (los 3 presets). Marcada "beta" en los homes.
- **Datos/API:** `recipesApi.list/remove`.
- **Componentes clave:** `DaxCard`, `confirm()` dialog (buen patrón, no `window.confirm`).
- **Notas:** La más flaca en UX (solo lista). Falta el desglose costo→margen + panel de insumos/merma que el backend ya soporta. Mejor manejada que otras (empty/loading presentes).

### `/recipes/new`, `/recipes/:id/edit` — Formulario de receta
- **Archivo:** `pages/recipes/RecipeForm.tsx` (241 líneas)
- **Propósito:** Alta/edición de receta: platillo (variante), rinde, e ingredientes con cantidad y % merma; muestra costeo/margen.
- **Datos/API:** `recipesApi.get/create/update`, catálogo de variantes.
- **Notas:** **6 inputs con clases oscuras hardcodeadas** (no usan `.dax-input`, sin ring de foco). Botón quitar-fila sin `aria-label`. Margen emerald (semántico OK).

### `/menu` — Menú visual
- **Archivo:** `pages/menu/MenuVisual.tsx` (122 líneas)
- **Propósito:** El catálogo como carta visual agrupada por categoría, con precio; pensado para la barra/mostrador.
- **Quién la ve:** los 3 presets — módulo `menu`. (No expuesto en ningún Home.)
- **Datos/API:** `productsApi.list({is_active:true})`.
- **Notas:** **Rotura de contraste #1 en claro**: chip inactivo `color:'#cbd5e1'` inline (casi invisible). `presetAccent()` via `getComputedStyle` (default `#8b4a2b`, divergente del de Meseros). La card de producto ≈ el tile de ComandaOrder (dup).

### `/meseros` — Ventas por mesero
- **Archivo:** `pages/reports/Meseros.tsx` (160 líneas)
- **Propósito:** Desempeño y propinas por colaborador: KPIs, gráfica y tabla por mesero, con rango Hoy/7d/30d.
- **Quién la ve:** Admin, Dueño, Gerente — módulo `tables`. (No expuesto en ningún Home.)
- **Datos/API:** `reportsApi.byWaiter({start,end,branch_id})`.
- **Componentes clave:** `DaxCard`, `BarChart`. `presetAccent()` via `getComputedStyle` (default `#7c3aed`).
- **Notas:** Tab de rango inactiva `color:'#94a3b8'` inline (bajo contraste en claro). Los 3 estados (loading/empty/error) presentes — modelo a seguir.

### `/bar/bottles` — Botellas (inventario líquido)
- **Archivo:** `pages/bar/Botellas.tsx` (168 líneas)
- **Propósito:** Botellas abiertas con % de volumen; servir (pour), registrar merma y ajustar por conteo físico; resalta las de reponer.
- **Quién la ve:** Admin, Dueño, Gerente, Cajero — módulo `bar` (RESTAURANT y BAR).
- **Datos/API:** `barApi.list/open/pour/waste/refill`.
- **Notas:** **La más cruda.** Dos `window.prompt()` para merma y ajuste (la operación más sensible con el peor input). Botones 100% ad-hoc (no usan `<Button>`), `ACCENT='#7c3aed'` hardcodeado (ignora preset). Backend sin ledger → cortes de turno imposibles.

### `/mobile/comanda` — Comanda (selección de mesa)
- **Archivo:** `pages/mobile/ComandaTables.tsx` (77 líneas)
- **Propósito:** Lista táctil de mesas para que el mesero elija una y tome la orden.
- **Quién la ve:** roles con módulo `tables`, experiencia móvil.
- **Datos/API:** `tablesApi.listTables`.
- **Notas:** Chips `bg-amber-500` (otra variante de chip). `StatusChip dotOnly` con `scale` inline.

### `/mobile/comanda/:tableId` — Comanda (toma de orden)
- **Archivo:** `pages/mobile/ComandaOrder.tsx` (177 líneas)
- **Propósito:** Toma de orden por mesa: menú por categoría, arma "por enviar", dispara a cocina (fire) y persiste en la cuenta; pedir cuenta.
- **Datos/API:** `tablesApi.listTables/setStatus`, `parkedTicketsApi.get/update`, `kitchenApi.fire`, `productsApi.list`.
- **Notas:** **Mejor manejo de error del set** (caso "disparó a cocina pero falló la cuenta" es accionable). Falta enviar modificadores (KDS los soporta). Botones ± y back sin `aria-label`.

---

## 3. POS & Ventas

### `/pos` — Punto de Venta (POS principal)
- **Archivo:** `pages/pos/POS.tsx` (724 líneas)
- **Propósito:** Caja operativa: busca productos, arma carrito, cobra (efectivo/tarjeta/transferencia/mixto), pausa/reanuda tickets, devoluciones, movimientos de efectivo e impresión.
- **Quién la ve:** Cajero, Gerente — módulo `pos`.
- **Datos/API:** `cashApi.getStatus/close`, `salesApi.create/getMyLast`, `parkedTicketsApi.list/park/resume/remove`, `printerApi.*` (agente local), `utils/offlineQueue` (IndexedDB). Store `usePOSStore`.
- **Componentes clave:** `ProductSearch`, `CartPanel`, `PendingOrders`; modales `SessionModal`, `Cash/Card/Transfer/MixedPaymentModal`, `ReturnModal`, `CashMovementModal`, `CloseSessionModal`, `ProductDetailModal` (ficha de solo consulta: existencia y precio por talla, escalones, agregar al carrito, entrada rápida de existencia); alta y edición con el formulario único vía `AltaRapidaProducto` y `EditarProductoPos` (chunks `lazy()` precargados, dentro de `LimiteDeError`).
- **Abonar (2026-10-31):** el botón **Cliente** del carrito (`components/pos/modals/CustomerModal.tsx`) muestra **Abonar** cuando el cliente con ficha tiene saldo; abre `AbonoModal` (carga perezosa) y al registrar imprime el recibo `RECIBO DE ABONO` por `printerApi` (casilla marcada por defecto) (`POST /printer/print-abono/{payment_id}`); sin impresora configurada en el POS avisa con un toast («Sin impresora configurada; el abono quedó registrado») y no pide el recibo.
- **Notas:** Sin turno de caja abierto → carrito bloqueado. Layout 40/60. Polling de pausados 10s + flush offline 30s. Una venta sin red solo sale de la cola cuando el servidor la confirma: con sesión vencida, tienda suspendida, turno sin abrir o error del servidor se reintenta sola; con otro rechazo queda marcada en «Ventas pendientes de enviar» para reintentarla o quitarla. Ítems "caja" se expanden a piezas; descuento global se distribuye al unit_price. Auto-imprime ticket/corte. Toast inline propio (debería usar `toastStore`).

### `/atlas-pos` — Mi día (AtlasPOS)
- **Archivo:** `pages/pos/AtlasPOS.tsx` (173 líneas)
- **Propósito:** Panel de bienvenida del cajero: saludo, reloj, KPIs del día, accesos rápidos y últimas operaciones. Puerta al POS.
- **Quién la ve:** Gerente, Cajero (via `AtlasPOSGate`). Si es usuario de sucursal renderiza `Cockpit`.
- **Datos/API:** `salesApi.list` (hoy, limit 5).
- **Notas:** Errores silenciados; reloj cada 10s. **Gotcha:** hooks tras early-return (`useIsBranchUser` antes del return) — patrón frágil.

### `/configuracion` — Configuración
- **Disposición (2026-11-24):** en escritorio (≥ 1024 px) las pestañas van en una columna lateral fija y el contenido ocupa el resto, en dos columnas desde 1400 px (`REJILLA_AJUSTES` de `utils/vistaDeConfiguracion.ts`); teléfono y tablet conservan las pestañas horizontales.
- **Archivo:** `pages/pos/Configuracion.tsx` elige por rol (`utils/vistaDeConfiguracion.ts`): administrador y dueño ven el **centro de ajustes** (`esCentroDeAjustes`), el gerente `PrinterSettings.tsx` y la caja `PrinterSettingsCajera.tsx`. `/printer-settings` redirige a `?tab=impresoras`; `/organization` y `/hq/branches` redirigen aquí.
- **Centro de ajustes (admin/dueño), pestañas en `?tab=`:** `empresa` (datos y logo), `sucursales` (`core/Sucursales.tsx`), `ventas` (tipo de cambio, comisión de tarjeta, conteo ciego, precio por sucursal, aviso de poca existencia en básico), `ticket` (encabezado, pie, términos, redes), `impresoras` (`PrinterSettings incrustada`), `tienda` (si el canal está encendido), `plan` (`core/MiPlanYPagos.tsx`, «Mi plan y pagos») y `mas``impresoras` (`PrinterSettings incrustada`), `tienda` (si el canal está encendido) y `mas` (accesos a Usuarios, Departamentos y Marcas). Las de empresa/ventas/ticket son `core/Organization.tsx` con `seccion`.
- **Propósito:** impresoras, cajón de dinero y ticket. Gerente, admin y dueño tienen pestañas **Impresoras** (agente por sistema, Bluetooth, instalar impresora), **Cajón** (`components/pos/CajonCard`: abrir ahora y si abre solo al cobrar, guarda al momento) y **Ticket** (papel, logo, editor con vista previa). La cajera elige la impresora de su PC, prueba y abre el cajón; nada de su pantalla escribe en la sucursal, y en teléfono solo se explica que eso se hace desde la PC.
- **Quién la ve:** todos los roles de tienda — módulo `pos`.
- **Datos/API:** `client.get/put('/branches/:id')`, logo `post/delete`, `client.get('/organization/')`, `printerApi.*` (`abrirCajonManual` abre por el agente y registra `DRAWER_OPENED_MANUAL` con `POST /printer/drawer-opened`), Web Bluetooth API.
- **Componentes clave:** `AgentDiagnosticsPanel`, `PrinterInstallWizard`, `CajonCard`, `TicketPreview` (interno).
- **Notas:** el cajón abre dentro de los bytes del ticket; sin ticket (efectivo sin imprimir, venta sin red) el POS lo pide aparte respetando `open_drawer_on_print`, y al cerrar turno el corte lo abre (`open_drawer`); reimprimir no. CUPS server-side deprecado (solo agente local). Datos de muestra hardcodeados en el preview.

### `/sales` — Ventas 📱
- **Archivo:** `pages/sales/SalesHistory.tsx`. Sustituye también a `hq/HQSalesLog.tsx` (borrada 2026-10-25, Fase 3 del admin; `/hq/sales` redirige con su consulta).
- **Propósito:** ventas por periodo (`Hoy · Ayer · 7 días · 30 días · Este mes` + rango, `pages/reports/presetsReportes.ts`; arranca en **Hoy**) con cifras (`KpiCard`), buscador de folio/cliente, filtro **«Producto»** (`pages/sales/FiltroProducto.tsx`: busca con `productsApi.posSearch`, producto completo o una talla; manda `product_id`/`variant_id` y la oficina ve piezas, importe, tickets y devueltas de ese producto), detalle en `ui/Modal`, reimprimir (PIN de supervisor si el backend lo pide) y devolver.
- **Quién la ve:** todos. Cajera y gerente ven su sucursal (el backend la impone); admin y dueño toda la organización y, con más de una sucursal que vende (`useSucursalesVendibles`), un selector y la columna «Sucursal». `branch_id` solo viaja cuando eligen una.
- **Datos/API:** `salesApi.list/getStats`, `printerApi.getTicketBase64/printViaAgent`, `organizationApi.getBranches` (solo HQ).
- **Versión cajera:** título «Ventas de hoy», sin KPIs, filtros ni selector de periodo (el backend solo le entrega las de hoy de su sucursal); lista vacía = «Sin ventas hoy»; `ReturnModal` le avisa que solo devuelve ventas de hoy y que lo anterior lo hace el gerente.
- **Notas:** la casilla «Incluir abiertas/borradores» arranca **encendida para admin y dueño** (como la bitácora HQ que sustituye) y apagada para cajera y gerente: sin ella solo PAID/REFUNDED_*/CANCELLED. Paginación de 100. Solo tokens `dax-*`.

### `/quotes` — Cotizaciones 📱
- **Archivo:** `pages/sales/Quotes.tsx` (233 líneas)
- **Responsivo:** kit `ui/`; tabla en escritorio y `TarjetaFila` bajo 768 (`useEsTelefono`); diálogos en `ui/Modal`. Está en `PAGINAS_OLA3` de `responsivoOla3.test.ts`.
- **Propósito:** Listar cotizaciones con KPIs, ver detalle, convertir a venta (efectivo) o eliminar.
- **Quién la ve:** Admin, Dueño — módulo `quotes`.
- **Datos/API:** `quotesApi.list/getStats/convertToSale/delete`.
- **Notas:** Convertir/eliminar solo en PENDING. Usa `confirm()`/`alert()` nativos.

### `/quotes/new` — Nueva cotización (QuoteMaker)
- **Archivo:** `pages/sales/QuoteMaker.tsx` (265 líneas)
- **Propósito:** Armar cotización: buscar productos, cantidad/descuento por línea, cliente, notas, guardar.
- **Quién la ve:** Admin, Dueño — módulo `quotes`.
- **Datos/API:** `productsApi.search`, `customersApi.search`, `quotesApi.create`.
- **Notas:** Carrito/dropdowns inline (debounce 300ms). **Gotcha:** `notes` se captura pero NO se envía; el payload solo manda `{sku, quantity}`.

### `/returns` — Devoluciones 📱
- **Vale y cambio (2026-11-24):** `ReturnModal` pregunta qué recibe el cliente: dinero, vale de tienda o cambio de producto. Con cambio, el vale queda cargado en el cobro (`store/valeStore.ts`) y el POS lo aplica como pago (`repartoConVale`); el botón «Vale» del POS (`components/pos/modals/ValeModal`) carga uno por código.
- **Archivo:** `pages/sales/Returns.tsx`. Sustituye también a `hq/HQReturns.tsx` (borrada 2026-10-25; `/hq/returns` redirige).
- **Propósito:** cajera y vendedor → `ReturnsBranchView` (2026-11-24): buscador que acepta el folio escaneado o texto libre (cliente, producto) sobre las ventas de su sucursal dentro del plazo de la tienda, la lista «Esperan autorización», y la devolución en sí en `ReturnModal` (el mismo del POS y de Ventas): piezas que quedan por devolver (`GET /returns/sale/{id}/piezas`), motivo de catálogo, stock o merma por pieza, reembolso por el método del ticket, PIN del gerente en la misma caja si rebasa el monto libre, y comprobante impreso. Gerente, admin y dueño → bandeja: Pendientes (siempre completos) e Historial acotado por periodo (`presetsReportes`, arranca en 30 días; ambas listas con `limit` 200); detalle en `ui/Modal` con Aprobar/Rechazar (motivo opcional); reembolso en efectivo alto confirmado con `confirm()` y `force=true` (R-3).
- **Quién la ve:** todos — módulo `returns`. `CAN_APPROVE` = Admin/Dueño/Gerente. Admin y dueño con más de una sucursal que vende ven el selector y la columna «Sucursal». El gerente no tiene selector pero sí la columna: `GET /returns/` lo trata como rol de oficina (`HQ_ROLES` de `metricas_ventas.py`) y le devuelve toda la organización, como antes de la fusión. El ítem de menú no lleva `module:` a propósito: un solo ítem para todos los roles.
- **Datos/API:** `returnsApi.list/approve/reject`, `organizationApi.getBranches` (solo HQ).
- **Notas:** estados con `estadoDevolucion` («Por aprobar», «Aprobada», «Rechazada»). **Gotcha:** hooks tras early-return (`Returns` → `ReturnsAdminView`).

### `/vales` — Vales de tienda 📱
- **Archivo:** `pages/sales/Vales.tsx` (2026-11-29). Está en `PAGINAS` de `responsivoOla2.test.ts` y en `LIMPIOS` de `coloresPorTokens`.
- **Propósito:** lista de los vales que emiten las devoluciones (código, cliente, monto original, saldo, estado, sucursal que lo emitió, fecha). Filtros: estado (arranca en «Con saldo»; se aplica al elegirlo), texto (código con o sin `VALE:`, o nombre del cliente), periodo de emisión (día de México) y, para admin y dueño con más de una sucursal que vende, la sucursal que lo emitió; texto y fechas con «Buscar». Páginas de 200 con «Cargar más». Detalle en `ui/Modal` con los movimientos (`GET /vales/{código}`: emisión, cobro, regreso por venta cancelada, cancelación). Cancelar abre un `ui/Modal` de confirmación (el endpoint no pide motivo) y enseña el `detail` del backend si falla.
- **Quién la ve:** Admin, Dueño y Gerente — módulo `returns`; escondida del menú en modo básico (la URL abre). La caja no la tiene: `GET /vales/` le da 403 y consulta el vale por código en el POS. Solo admin y dueño ven «Cancelar» (`require_admin_or_owner`), y solo en vales con saldo. El gerente ve la columna «Sucursal» porque recibe toda la organización (el vale se cobra en cualquier sucursal).
- **Datos/API:** `valesApi.listar/consultar/cancelar`, `organizationApi.getBranches` (solo admin y dueño).

### `/seguimiento` — Pedidos abiertos 📱
- **Archivo:** `pages/sales/Seguimiento.tsx` (155 líneas)
- **Responsivo:** kit `ui/`; tabla en escritorio y `TarjetaFila` bajo 768 (`useEsTelefono`); diálogos en `ui/Modal`. Está en `PAGINAS_OLA3` de `responsivoOla3.test.ts`.
- **Propósito:** Ventas en estado PENDING (crédito/sin cerrar) por sucursal, con detalle.
- **Quién la ve:** Admin, Dueño.
- **Datos/API:** `salesApi.list({status:'PENDING'})`. Solo lectura.

---

## 4. HQ (multisucursal)

> **SP6 (2026-10-21, `docs/superpowers/specs/2026-10-21-sp6-vista-dueno-design.md`):** el grupo HQ se rediseñó a partir de las 8 preguntas del dueño; cada pantalla responde a una. Las pantallas Operaciones, Control y Detalle de sucursal desaparecieron. Guardias: `pages/__tests__/hqSinEstilosInline.test.ts` (sin `style={{` en `pages/hq`, salvo líneas `estilo dinámico`), `responsivoOla2.test.ts` (todo HQ con `useEsTelefono`, `CabeceraPagina`, `TarjetaFila`), `overlaysFueraDelKit.test.ts` (cero overlays a mano en HQ).

### `/hq/operations` — Inicio ("¿Cómo voy?") 📱
- **Archivo:** `pages/hq/Inicio.tsx` (chunk propio, sin chart.js) + `pages/hq/InicioGraficas.tsx` (las cuatro gráficas, cargado con `lazy()` solo en perfil completo). Es la misma pantalla en básico y en completo: espera `enabledModulesStore.loaded` y decide con `perfilUi`.
- **Propósito:** responder las preguntas del dueño al entrar. Orden en escritorio (rejilla de 12 columnas, apilado en teléfono): 1 cifras Hoy / Ayer / 7 días / Utilidad bruta de hoy con variación (▲/▼ vs ayer, vs antier, vs semana anterior; `components/ui/KpiCard`) · 2 tendencia de 7 días (línea, la semana anterior en gris) y cómo te pagaron (dona con el total al centro + lista) · 3 ventas por hora de hoy (barras, la hora actual en acento) y caja · 4 pendientes (y, con el módulo `crm` y perfil completo para roles de oficina, la tarjeta **Por cobrar**: total, vencido a más de 30 días y enlace a `/customers/cobranza`; solo si hay deuda) · 5 se está acabando y lo más vendido · 6 no se mueve · 7 sucursales (barras horizontales + tarjetas; solo con más de una que vende) · valor de la tienda (`ValorTiendaCard`). En básico: cifras (solo Hoy con variación), lista de métodos, caja, se acaba, lo más vendido y valor de la tienda; **sin gráficas y sin bajar el chunk `charts`**.
- **Datos/API:** `reportsApi.inicio({ completo: !modoBasico })` (`GET /reports/inicio`: con `completo`, `tendencia`, `por_hora_hoy`, `utilidad_bruta_ayer`) y `reportsApi.valorInventario`.
- **Responsivo:** kit `ui/`; tablas en escritorio y `TarjetaFila` bajo 768. Filas de "se acaba"/"no se mueve" enlazan a `/inventory?q=<sku>&variant=<id>`.
- **Tema:** solo tokens `dax-*` (`coloresPorTokens.test.ts`); las gráficas leen los tokens con `useTemaGrafica` y se repintan al cambiar de tema.

### `/hq/reports-hub` — Reportes 📱
- **Archivo:** `pages/reports/Reportes.tsx` (`<Reportes conSucursales />`; la misma pantalla que `/reports`). Sustituye a `hq/HQReportsHub.tsx` y `finance/Reports.tsx` (borrados 2026-10-24).
- **Propósito:** periodos y comparativos (lo de hoy vive en el Inicio). Barra `Hoy · Ayer · 7 días · 30 días · Este mes` + rango a mano (`pages/reports/presetsReportes.ts`, mismos tramos que `metricas_ventas.periodo_preset`); sucursal (solo con más de una); Exportar CSV. Cifras con variación vs el periodo anterior: venta neta, tickets, ticket promedio, devoluciones (al alza en rojo), utilidad bruta (solo si algo de lo vendido tiene costo). ¿Cómo fue cada día? (línea con el periodo anterior en gris) · ¿Cómo me pagaron? (dona + lista) · ¿A qué hora vendo más? (barras, promedio por hora del periodo) · ¿Qué días y a qué horas? (`components/reports/Heatmap`, tokens) · ¿Cómo va cada sucursal? (barras horizontales, solo con selector y más de una) · ¿Qué se vendió más? (tabla con barra de proporción del importe; `TarjetaFila` en teléfono).
- **Datos/API:** `reportsApi.dashboard` (una llamada) y, solo con selector, `reportsApi.commandCenterStats` y `organizationApi.getBranches`; `reportsApi.exportCsv`.
- **Notas:** sin velocímetro, conteo animado ni sondeo cada 30 s. Gráficas del kit `components/graficas` (chart.js en el chunk `charts`, fuera de la ruta crítica del POS).

> **Fase 3 del admin (2026-10-25):** Ventas, Devoluciones y Existencias de HQ se fusionaron en `/sales`, `/returns` e `/inventory` (§3 y §5); el Catálogo del admin, en `/products`. Las URL `/hq/sales`, `/hq/returns`, `/hq/inventory` y `/admin/catalog` redirigen conservando la consulta (`components/layout/RedirigirConQuery.tsx`, en `App.tsx`). Guardia: `src/__tests__/fusionesAdmin.test.ts`.

### `/hq/valor-inventario` — Valor de la tienda
- **Archivo:** `pages/hq/HQValorInventario.tsx`
- **Propósito:** ¿Cuánto vale la existencia de hoy y cómo se reparte? Totales a precio de venta y a costo con piezas/SKUs sin costo; debajo, dos paneles a la vez (**por departamento** y **por marca**) con % del valor y barra (`components/reports/DistribucionValor.tsx`); tocar un departamento acota las marcas a ese departamento (`department_id`); con más de una sucursal que vende y sin filtro, un tercer panel por sucursal. Filtro por sucursal; CSV por panel con columna "% del valor" (`utils/valuacionCsv.ts`).
- **Quién la ve:** Admin, Dueño y Gerente — módulo `reports` (base). El gerente llega limitado a su sucursal por el backend (`ve_costo=false`): la página no le ofrece selector de sucursal ni columna de costo.
- **Datos/API:** `reportsApi.valorInventario` ×2-3 (departamento, marca[, sucursal]), `organizationApi.getBranches`.
- **Notas:** La tarjeta `components/reports/ValorTiendaCard.tsx` del Inicio muestra el mismo dato; cuando hay piezas sin costo la cifra grande es la de venta y el costo baja a secundaria con el aviso "N piezas sin costo".

### `/configuracion?tab=sucursales` — Sucursales 📱
- **Archivo:** `pages/core/Sucursales.tsx` (une el tablero que era `/hq/branches` y el alta/edición que vivía en Empresa).
- **Propósito:** rejilla de tarjetas (abierta/cerrada por `status === 'ONLINE'` del backend, ventas hoy, turnos abiertos, se está acabando) con lápiz y bote por sucursal y «Nueva sucursal»; al tocar una (o con `&sucursal=ID`), su detalle de hoy debajo. El modal de edición también cambia **Vende** y **Activa**; solo manda lo que cambió (`cambiosDeSucursal`): mandar el tipo de la matriz sin `can_sell` le apagaba la venta.
- **Datos/API:** `organizationApi.getBranches/createBranch/updateBranch/deleteBranch`, `reportsApi.commandCenterStats`, `reportsApi.dashboard({ branch_id })`. Si las cifras de hoy fallan, la lista se sigue pudiendo administrar.

### `/configuracion?tab=plan` — Mi plan y pagos 📱
- **Archivo:** `pages/core/MiPlanYPagos.tsx` (pestaña del centro de ajustes; solo administrador y dueño).
- **Propósito:** solo lectura de lo que Atlas le cobra a la tienda: plan, precio pactado, próxima renovación, estado (al corriente, por vencer, vencida, suspendida, cortesía), uso contra los topes del plan (usuarios activos, sucursales que venden), datos de facturación si los hay, e historial de cargos con sus pagos. No tiene botones ni campos. No es Cobranza (`/crm/cobranza`).
- **Datos/API:** `suscripcionesApi.mia()` → `GET /api/suscripcion/mia`. Importes como cadena: `num()` de `api/suscripciones.ts`.
- **Responsivo:** `useEsTelefono()` → `ListaTarjetas`/`TarjetaFila` en teléfono, `dax-table` en escritorio. Solo tokens `dax-*`.

---

## 5. Inventario, Productos & Catálogo

> **Formulario de producto unificado (SP1).** `components/products/FormularioProducto.tsx` es el único formulario de alta/edición; la página `ProductForm` lo monta como página, las listas de HQ (`Products.tsx`) y de sucursal (`ProductsBranchView.tsx`) lo abren dentro de un `Modal` (sin cerrar con Escape ni con el fondo), y `AdminProductCreate`, `ProductModal` y `ProductFormModal` ya no existen. Excepción anotada: `pages/scanner/StoreScanner.tsx` (ediciones parciales). **SP1-c (2026-10-21):** la ficha del POS (`components/pos/modals/ProductDetailModal.tsx`) ya no crea ni edita: "Editar" abre `EditarProductoPos` y "Nuevo producto" abre `AltaRapidaProducto`, ambos `FormularioProducto` en el `Modal` del kit, en todos los perfiles. Las reglas de alta propias del POS (costo, código de barras y existencia inicial obligatorios) ceden a `validarProducto`/`campos_producto`; la foto se sube desde el formulario.

### `/products` — Productos 📱
- **Archivo:** `pages/inventory/Products.tsx`. Desde la Fase 3 (2026-10-25) absorbe `core/AdminCatalog.tsx` (borrado; `/admin/catalog` redirige).
- **Tarjetas (2026-11-24):** rejilla de tarjetas a todo el ancho por omisión (2 a 6 columnas; `inventory/TarjetaProducto`, `REJILLA_PRODUCTOS`), también en la vista de sucursal (`components/branch/ProductsBranchView`); el conmutador a lista (`inventory/ConmutadorVista`) se recuerda por usuario (`atlas:productos:vista:<userId>`, `inventory/useVistaProductos`). La tarjeta y la ficha de la caja (cajera, vendedor) no pintan costo. En escritorio la búsqueda toma el foco al entrar (lector USB). En modo básico la vista de oficina sigue en lista.
- **Propósito:** vista central del catálogo: buscar/filtrar, lista o cuadrícula, crear/editar (`FormularioProducto` en `Modal`), importar Excel/CSV, etiquetas CSV, códigos de barras. Para admin y dueño **en perfil completo** (`catalogo = isHQ && !modoBasico`): cifras (`components/catalog/CatalogKpis`), filtro por marca y por aprobación, «Incluir archivados», «Exportar» (Excel con los filtros), distintivo de aprobación por fila y acciones por producto (`pages/core/catalogActions.ts`: matriz de sucursales —**siempre** para HQ en completo, sin importar cuántas sucursales haya: es la única vía para reactivar las filas de sucursal tras archivar/restaurar—, aprobar/rechazar pendientes, historial, editar, duplicar, archivar/restaurar).
- **«Más filtros» (2026-11-26):** botón en la barra (con el número de ejes puestos) que abre un panel plegable (`components/products/FiltrosAvanzadosProductos.tsx`, helpers puros en `filtrosAvanzadosProductos.ts`): género (`GENEROS`), talla, color, «Solo con existencia» y «Dados de alta desde» (fecha local → medianoche en ISO). Fuera del catálogo (perfil básico) el panel también trae la marca. Todo se filtra **en el servidor** (`GET /products/` con `gender/size/color/only_with_stock/created_after`; ver `API_REFERENCE.md`), igual que las cifras y «Exportar». Las opciones de talla/color salen de `GET /products/facets` al abrir el panel por primera vez. Cambiar un eje vuelve a la página 1 y limpia la selección; con algún eje puesto se apaga «Publicar todo lo filtrado» (el `filtro` del servidor solo entiende búsqueda, marca y departamento). «Solo con existencia» usa la misma sucursal cuya existencia pinta la lista (la del usuario o la elegida; sin sucursal, la org entera).
- **Quién la ve:** Admin, Dueño, Gerente, Cajero — módulo `catalog`. Roles de sucursal ven `ProductsBranchView`.
- **Datos/API:** `productsApi.list/search/getDepartments/getBrands/catalogKpis/facets/approve/reject/duplicate/archive/restore/downloadTemplate/uploadProducts/barcodesMissingCount/assignMissingBarcodes/downloadLabelsCsv`.
- **Componentes clave:** `ImportModal`, `FormularioProducto`, `CatalogKpis`, `ProductBranchMatrix`, `ProductAuditDrawer`, `FiltrosAvanzadosProductos`.
- **Notas:** en básico no se pinta ni consulta nada del catálogo viejo (`docs/modo-basico.md`). Refetch por `location.key`. Pendiente de tokens (`coloresPorTokens.test.ts`, `PENDIENTES`).

### `/inventory` — Inventario 📱
- **Archivo:** `pages/inventory/Inventory.tsx`. Desde la Fase 3 (2026-10-25) absorbe `hq/HQInventory.tsx` (borrada; `/hq/inventory` redirige con su consulta).
- **Propósito:** buscar por nombre/SKU → un renglón por variante con precio, existencia e importe a venta; kardex (con quién lo movió) y ajuste por sucursal (`ui/Modal`). Para admin y dueño (`esRolHq`): costo, importe a costo, totales de lo listado y la casilla «Solo sin costo». Acepta `?q=&variant=` (el «Ajustar» del editor de variantes y los enlaces del Inicio abren esa talla).
- **Quién la ve:** admin y dueño desde el menú (grupo Inventario; el ítem no lleva `hideForGastro`, a diferencia del «Existencias» borrado: un solo ítem sirve a todos los giros); gerente y cajera llegan por enlace y ven lo mismo sin costos. La ruta no lleva `RutaPorRol` (comportamiento histórico).
- **Datos/API:** `productsApi.search`, `inventoryApi.getKardex/createAdjustment`, `organizationApi.getBranches`.
- **Notas:** **Gotcha:** la API espera variant UUID (`expandVariantRows`). Solo tokens `dax-*`.

### `/inventory/cargas` — Cargar mercancía 📱
- **Archivo:** `pages/inventory/cargas/Cargas.tsx` (+ `componentes/`, `formato.ts`)
- **Propósito:** Lista de cargas (folio, archivo, estado, piezas, quién y cuándo) y subida de un PDF/xlsx/csv con propósito (entrada o migración) y sucursal que recibe. Una carga en `leyendo` se consulta cada pocos segundos.
- **Quién la ve:** roles de oficina — módulo `ai` (gate estricto). Menú "Cargar mercancía" (grupo Inventario); **oculto en modo básico**.
- **Datos/API:** `POST/GET /api/cargas`. Guía: `docs/ai/cargar-mercancia.md`.

### `/inventory/cargas/:id` — Plan de la carga 📱
- **Archivo:** `pages/inventory/cargas/CargaPlan.tsx` (chunk propio, `lazy`)
- **Propósito:** Contadores por clase (EXISTE/SUMA/NUEVO/YA CARGADO/IGNORADO), dudas numeradas (botones con la recomendada primero; las `acepta_texto` también por escrito), caja de respuesta en texto libre, antes/después de cada tanda con "Deshacer esta tanda", plan agrupado por producto (tabla en PC, `ListaTarjetas` en teléfono), "Volver a intentar" si está en `error`, y "Autorizar" (solo ADMINISTRADOR/DUEÑO, sin dudas abiertas, con resumen y confirmación). Aplicada: tabla de etiquetas y botón a `/labels?carga=<id>`.
- **Datos/API:** `GET /api/cargas/{id}`, `/respuestas`, `/dudas/{n}`, `/cambios/{id}/deshacer`, `/reintentar`, `/autorizar`, `/descartar`, `/etiquetas`.
- **Notas:** `/labels` acepta `?carga=<id>` (y `?folio=N`) y filtra por esa carga. Las reglas de la org se editan en `/organization` → "Reglas de carga" (`pages/core/ReglasCarga.tsx`, solo con el módulo `ai`).

### `/inventory/conteos` — Conteos de inventario 📱
- **Archivo:** `pages/inventory/conteos/Conteos.tsx`
- **Propósito:** Lista de conteos físicos de la organización (abiertos, cerrados y cancelados) con su avance; un conteo "Cancelado" (gris, sin avance: "—") no abre nada al tocarlo; botón para iniciar uno (sucursal, recordada en el teléfono, + departamento opcional; vacío = toda la tienda). Un 409 del servidor avisa que ya hay uno abierto de esa sucursal y departamento.
- **Quién la ve:** Admin y Dueño — módulo `inventory`. Menú "Conteo" (grupo Inventario); **oculto en modo básico** (`OCULTAS_BASICO_HQ`).
- **Datos/API:** `conteosApi.listar/crear` (`GET`/`POST /api/inventory/counts/`), `organizationApi.getBranches`, `productsApi.getDepartments`. Cliente en `api/conteos.ts`.

### `/inventory/conteos/:id` — Sesión de conteo 📱
- **Archivo:** `pages/inventory/conteos/ConteoSesion.tsx`
- **Propósito:** Sesión "lista primero": el departamento completo aparece con su paloma (pendiente / revisado / con diferencia) y cada lectura palomea la fila, la resalta, la trae a la vista y muestra la tarjeta de la pieza con "Ver ficha" y +1. La pistola USB teclea el código + Enter en el campo siempre enfocado (se reenfoca tras cada lectura y al cerrar modales; un `keydown` global devuelve el foco al campo si quedó en un botón; las lecturas rápidas se encolan en orden), así que no necesita "Siguiente"; la cámara es opcional ("Usar cámara") y solo ella se pausa tras cada lectura. También buscador por nombre y "ligar código" para desconocidos. Cantidades editables por fila (PATCH; 0 borra). La lista se relee del servidor: recargar o cambiar de dispositivo no pierde nada. Cada fila enseña lo que se coteja con la etiqueta: nombre, marca · modelo · color, SKU · código, talla, departamento, precio, sistema y contado. **En escritorio (≥ 1024, `useIsMobile()` falso)** la pantalla va a dos columnas: lista a todo lo ancho y, a la derecha, un panel fijo con la última lectura y la ficha de la pieza, que se abre sola con cada lectura (salvo que se esté corrigiendo otra) y no es un modal, así que la pistola sigue palomeando. En teléfono y tablet todo se apila y la ficha es un modal.
- **Datos/API:** `conteosApi.ver/lista/escanear/agregarLinea/patchLinea/borrarLinea/ajustarLinea/cerrar/cancelar`; `productsApi.getById/getBrands/getDepartments/update/updateVariant/uploadImage` para la ficha, el buscador y para ligar un código a una variante.
- **Componentes clave:** `useLectorCodigos.ts` (**reutiliza** `pages/scanner/barcodeReader.ts`: detector nativo con respaldo ZXing, mismo módulo que usa Consultar, `/mobile/query`), `BuscadorVariante.tsx`, `ListaDepartamento.tsx` (filas/tarjetas con palomas), `FichaProducto.tsx` (ver y corregir la ficha completa: del producto nombre, marca, modelo, descripción, departamento y foto por `PUT /products/{id}` + `POST /products/{id}/image`; de la talla talla, color, código, precio y costo por `PUT /products/variants/{id}`; solo viaja lo que cambió, `ficha.ts::cambiosFicha`; marca `corregida`; si el cambio de departamento saca la pieza de la lista, la ficha se cierra y avisa), helpers `avance.ts`, `lista.ts`, `sesion.ts` y `ficha.ts`.
- **Notas:** Un código con varias variantes devuelve `ambiguo` y se elige de la lista; una pieza fuera del departamento se cuenta pero marca `fuera_de_alcance`. Cerrar congela el conteo y lleva al reporte. **"Cancelar conteo"** (`dax-btn-danger`, junto a "Cerrar conteo", con `ConfirmDialog`) descarta lo contado sin congelar reporte ni tocar existencias (`POST /api/inventory/counts/{id}/cancel`; los ajustes ya hechos en piso se conservan) y vuelve a la lista; abrir por URL la sesión de un conteo cancelado regresa a la lista con un aviso.

### `/inventory/conteos/:id/reporte` — Reporte del conteo 📱
- **Archivo:** `pages/inventory/conteos/ConteoReporte.tsx`
- **Propósito:** Reporte en pantalla: totales, faltantes, sobrantes, fuera de departamento y códigos desconocidos. Abierto se recalcula en vivo; cerrado muestra el JSON congelado. Cerrado, cada fila de faltantes/sobrantes/fuera de departamento lleva una casilla (marcadas de origen las escaneadas con diferencia y los sobrantes; las ya ajustadas, deshabilitadas) y una barra `sticky bottom-0` "Ajustar existencias · N tallas · −X / +Y piezas" con confirmación; tras aplicar muestra "Ajustes aplicados el … · …", la tarjeta "Ajustadas" y la nota "recortado a 0". En la sesión de conteo, "Ajustar ahora" ajusta una fila en piso. Marca con un lápiz las tallas cuya ficha se corrigió y totaliza "Fichas corregidas".
- **Datos/API:** `conteosApi.reporte` (`GET /api/inventory/counts/{id}/report`), `conteosApi.aplicar` (`POST .../apply`).

### `/bodega` — Bodega 📱
- **También en `wms.atlasone.com.mx`:** segunda entrada del frontend (`frontend/wms/index.html` → `src/wms/WmsApp.tsx`) con su login y solo estas dos rutas; se publica aparte (`docs/infra/README.md`).
- **Archivo:** `pages/bodega/Bodega.tsx`; reglas puras (etiquetas, botones por estado y rol, validación de renglones) en `pages/bodega/documento.ts` con pruebas en `pages/bodega/__tests__/documento.test.ts`.
- **Responsivo:** kit `ui/` (`CabeceraPagina`, `BarraFiltros`, `Modal`); tabla en escritorio y `TarjetaFila` bajo 768 (`useEsTelefono`). Solo tokens `dax-*`. Está en `PAGINAS` de `responsivoOla2.test.ts`.
- **Propósito:** Lo que hay en una ubicación y sus entradas y salidas. Pestañas (en la URL, `?tab=`): **Existencias** (buscador por nombre, SKU o código de barras; existencia, apartado y disponible; sin costos ni precios), **Movimientos** (filtros por tipo, estado y fechas; la fila abre el documento) y, solo administrador, dueño y gerente, **Autorizaciones** (salidas pendientes, con contador). «Entrada» crea un borrador de entrada de proveedor; «Salida» pregunta el tipo (merma, devolución a proveedor, uso interno) y crea el borrador.
- **Quién la ve:** módulo `logistics`; Admin, Dueño, Gerente y Bodeguero. Bodeguero y gerente operan solo su sucursal (lo impone el servidor); administrador y dueño eligen ubicación con un selector que solo sale si hay más de una y se recuerda en el dispositivo (`localStorage`, `atlas_bodega_ubicacion`). En modo básico el menú no la enseña (`OCULTAS_BASICO_*`); la URL abre.
- **Traspasos y bitácora (2026-12-06):** botón «Traspaso» (borrador con destino); pestaña **Por recibir** (traspasos en camino hacia la sucursal, con contador; para todos los roles), pestaña **Bitácora** (la hoja de papel de la bodega: por día, una tarjeta por tienda con la que hubo traspaso y una por persona de bodega, con entradas y salidas y sus totales; cada renglón abre su documento) y **Autorizaciones** suma los traspasos con diferencia.
- **Datos/API:** `bodegasApi.ubicaciones/existencias/movimientos/pendientes/bitacora/crear` (`/api/bodegas/*`). Cliente en `api/bodegas.ts`.

### `/bodega/movimientos/:id` — Documento de bodega 📱
- **Archivo:** `pages/bodega/DocumentoBodega.tsx`
- **Propósito:** Una entrada de proveedor o una salida. Cabecera con folio, estado, tipo, ubicación, quién y cuándo; motivo (salidas), proveedor (entrada y devolución) y notas, editables solo en borrador. Buscador de producto (entrada: todo el catálogo, `todas=true`; salida: solo lo que hay en la ubicación): Enter —o un escáner de teclado— agrega si queda un solo producto y deja el cursor en el buscador; repetir el mismo código suma una pieza; tocar un resultado lo agrega y enfoca su cantidad. Renglones con cantidad editable, lo que hay hoy y quitar. Pendiente de autorización: muestra lo pedido junto a lo que hay hoy y marca lo que ya no alcanza.
- **Botones** (`accionesPermitidas`): borrador → Guardar borrador, Cancelar documento y Aplicar entrada (entrada) o Pedir autorización (salida; exige motivo); pendiente → Autorizar y Rechazar para administrador, dueño y gerente (el gerente no autoriza lo que él capturó; rechazar pide la nota en `ui/Modal`). Aplicar y pedir autorización guardan primero lo capturado. El `detail` del servidor se muestra tal cual en el toast; un 409/404 vuelve a leer el documento.
- **Costos:** el campo «Costo por pieza» solo sale a administrador, dueño y gerente y solo en entradas; al bodeguero el servidor le manda `costo_unitario: null`.
- **Traspaso:** el borrador pide destino (`bodegasApi.destinos`); «Enviar traspaso» lo saca del origen (en tránsito). Quien opera el destino ve una caja «Llegaron» por producto (por omisión lo enviado) y «Confirmar recepción»; si algo no cuadra queda «Con diferencia» y oficina elige por renglón qué pasó (merma, regresa al origen, error de conteo; o, si sobró, reconocerlo o rechazarlo) con «Resolver diferencias».
- **Datos/API:** `bodegasApi.ver/editar/cancelar/aplicar/solicitar/aprobar/rechazar/enviar/recibir/resolver/destinos/existencias`.

### `/logistics` — Logística / transferencias 📱
- **Archivo:** `pages/inventory/Logistics.tsx` (275 líneas)
- **Responsivo:** kit `ui/`; tabla en escritorio y `TarjetaFila` bajo 768 (`useEsTelefono`); diálogos en `ui/Modal`. Está en `PAGINAS_OLA3` de `responsivoOla3.test.ts`.
- **Propósito:** Listar y crear solicitudes de transferencia de inventario entre sucursales.
- **Quién la ve:** módulo `logistics`.
- **Datos/API:** `client.get/post('/transfers/')`, `organizationApi.getBranches`, `productsApi.search`.
- **Notas:** Estados DRAFT/REQUESTED/PARTIALLY_FULFILLED/COMPLETED/CANCELLED. Solo lista + creación (sin detalle ni cambio de estado).

### `/boxes` — Cajas y contenedores 📱
- **Archivo:** `pages/inventory/Boxes.tsx` (294 líneas)
- **Responsivo:** kit `ui/`; tabla en escritorio y `TarjetaFila` bajo 768 (`useEsTelefono`); diálogos en `ui/Modal`. Está en `PAGINAS_OLA3` de `responsivoOla3.test.ts`.
- **Propósito:** Catálogo de tipos de contenedor (dim. internas) y de caja (dim. externas) para empaque/logística.
- **Quién la ve:** módulo `logistics`.
- **Datos/API:** `client.get/post('/logistics/containers' | '/logistics/boxes')`.
- **Notas:** 2 tabs; solo crear + listar. Contenedores `inner_*`, cajas `outer_*`.

### `/products/new`, `/products/:id/edit` — Formulario de producto
- **Archivo:** `pages/products/ProductForm.tsx` → `components/products/FormularioProducto.tsx` (alta/edición para los 4 roles; API `POST /products/`, `PUT /products/{id}`, `PUT /products/variants/{id}`). `?volver=/ruta` interna (ver `pages/products/volver.ts`) decide a dónde regresa al guardar o cancelar; sin él vuelve a `/products`.
- **Propósito:** Formulario de página completa para crear/editar. Destino de Gerente/Cajero desde `/products`.
- **Quién la ve:** `RequireRole(Admin, Dueño, Gerente, Cajero)`.
- **Datos/API:** `FormularioProducto` llama `productsApi.getById/create/update/updateVariant/getDepartments/getBrands/skuSuggest`, `organizationApi.getBranches` (admin); campos por giro desde `useCamposProducto` (`/me/context`).
- **Componentes clave:** `FormularioProducto` con las secciones `ProductBasicsSection`, `ProductCommercialSection`, `ProductTieredPricesSection`, `ProductPackagingSection`, `ProductVariantsSection`/`ProductVariantsEditor`, `ProductBranchMatrixSection`, `ProductInitialStockSection`; lógica pura en `productoForm.ts`.
- **Notas:** Admin en create ve matriz + stock inicial; cajero tiene sucursal bloqueada. En edit no toca matriz/stock. Maneja 409/SKU duplicado. **`products/new` monta `<ProductForm key="new" />` y `products/:id/edit` monta un wrapper `ProductFormEditRoute` con `<ProductForm key={id} />`** (`App.tsx:44-50`) — fix 2026-09-22: sin el `key`, React Router reutilizaba la instancia y "Nuevo producto" heredaba los datos del producto que se estaba editando (auditoría #3, `docs/AUDITORIA-2026-09-22.md`).

### `/admin/catalog` y `/admin/products/new` — redirecciones
- **Archivo:** `App.tsx` (sin página propia). `/admin/catalog` → `/products` conservando la consulta (`RedirigirConQuery`); `/admin/products/new` → `/products/new`. `pages/core/AdminCatalog.tsx` se borró en la Fase 3 (2026-10-25): sus cifras, filtros y acciones viven en `/products`.

### `/departments` — Departamentos 📱
- **Archivo:** `pages/core/Departments.tsx` (112 líneas)
- **Propósito:** CRUD de departamentos (categorías). **Quién la ve:** Admin — módulo `catalog`, `hideForGastro`.
- **Datos/API:** `productsApi.get/create/update/deleteDepartment`. `confirm()`/`alert()`.
- **Notas:** Fix 2026-09-22 (`api/products.ts`): editar/borrar devolvía 405 siempre
  (barra final en la URL que el backend no registra) — auditoría #7, mismo fix que
  `/brands`.

### `/brands` — Marcas 📱
- **Archivo:** `pages/core/Brands.tsx` (143 líneas)
- **Propósito:** CRUD de marcas con logo opcional + búsqueda en cliente. **Quién la ve:** Admin — módulo `catalog`, `hideForGastro`.
- **Datos/API:** `productsApi.get/create/update/deleteBrand`.
- **Notas:** Fix 2026-09-22 (`api/products.ts`): editar/borrar devolvía 405 siempre —
  ver nota en `/departments` arriba (auditoría #7). Relevante para boutique: es donde
  se cargan las marcas del catálogo (`docs/presets/BOUTIQUE.md §6`).

---

## 6. Finanzas, CRM, RRHH, Portal & Core-admin

### `/cash-history` — Control de caja 📱
- **Archivo:** `pages/finance/CashHistory.tsx` (356 líneas)
- **Propósito:** Turno abierto: entradas/salidas manuales, KPIs por método, cerrar/arquear e imprimir/descargar cortes históricos.
- **Quién la ve:** Gerente, Cajero — módulo `cash_management`. Usuario de sucursal → `CashBranchView`.
- **Datos/API:** `cashApi.getStatus/getSummary/history/inflow/outflow/close/getPdf`, `printerApi.getCashCutBase64/printViaAgent`.
- **Componentes clave:** `MovementModal`, `CloseModal` (esperado vs contado).
- **Notas:** "Corte Parcial" deshabilitado (sin handler). **Gotcha:** hooks tras early-return.

### `/expenses` — Gastos 📱
- **Archivo:** `pages/finance/Expenses.tsx` (235 líneas)
- **Responsivo:** kit `ui/`; tabla en escritorio y `TarjetaFila` bajo 768 (`useEsTelefono`); diálogos en `ui/Modal`. Está en `PAGINAS_OLA3` de `responsivoOla3.test.ts`.
- **Propósito:** Registrar/consultar gastos con KPIs (mes/semana/prom. diario) y desglose por categoría.
- **Quién la ve:** Admin, Dueño — módulo `payments`.
- **Datos/API:** `expensesApi.list/getStats/getCategories/create/delete`. `alert()`/`confirm()`.

### `/purchases` — Órdenes de compra 📱
- **Archivo:** `pages/finance/Purchases.tsx` (298 líneas)
- **Responsivo:** kit `ui/`; tabla en escritorio y `TarjetaFila` bajo 768 (`useEsTelefono`); diálogos en `ui/Modal`. Está en `PAGINAS_OLA3` de `responsivoOla3.test.ts`.
- **Propósito:** Crear y dar seguimiento a OC (borrador→enviada→parcial/recibida→cancelada) + recepción (impacta inventario).
- **Quién la ve:** Admin, Dueño — módulo `payments`.
- **Datos/API:** `purchasesApi.list/getStats/create/updateStatus/getById/receive`.

### `/reports` — Reportes 📱
- **Archivo:** `pages/reports/Reportes.tsx` (`<Reportes />`, fijado a la sucursal del usuario: el backend la impone a cajera y gerente).
- **Propósito:** la misma pantalla que `/hq/reports-hub` sin selector de sucursal ni comparativa de sucursales (no llama a `/reports/command-center/stats`).
- **Quién la ve:** Gerente.
- **Datos/API:** `reportsApi.dashboard`, `reportsApi.exportCsv`.

### `/customers` — Clientes 📱
- **Archivo:** `pages/crm/Customers.tsx` (abono con método y referencia, filtro "Con deuda"; 2026-10-28)
- **Propósito:** Directorio con crédito/cuenta corriente: lista buscable con saldo, estado de cuenta (ledger) y registro de abonos.
- **Quién la ve:** Admin, Dueño — módulo `crm`.
- **Datos/API:** `customersApi.getAll/getStats/getStatement/pay`.
- **Notas:** Búsqueda debounce 400ms. Botón pago solo si `current_balance < 0` (deuda). El abono usa `components/crm/AbonoModal.tsx` (selector de ticket, método, referencia e impresión del recibo), el mismo que `/customers/cobranza` y el POS. Enlace «Cuentas por cobrar» en la cabecera hacia `/customers/cobranza`.

### `/customers/cobranza` — Cuentas por cobrar 📱
- **Archivo:** `pages/crm/Cobranza.tsx`
- **Propósito:** Quién debe, cuánto y desde cuándo: KPIs (por cobrar, vencido a más de 30 días, clientes con deuda), filtros (búsqueda, sucursal —solo Admin y Dueño; al Gerente el backend lo confina a la suya—, antigüedad, orden), detalle con tickets abiertos y movimientos, estado de cuenta en PDF, `Registrar abono` (`AbonoModal`) y recordatorio por WhatsApp (`wa.me`, texto fijo, deshabilitado sin teléfono marcable).
- **Quién la ve:** Admin, Dueño, Gerente (no en modo básico).
- **Datos/API:** `customersApi.cobranza/getUnpaidDocuments/getStatement/getStatementPdf`.

### `/hr` — Recursos Humanos 📱
- **Archivo:** `pages/hr/HR.tsx` (214 líneas)
- **Responsivo:** kit `ui/`; tabla en escritorio y `TarjetaFila` bajo 768 (`useEsTelefono`); diálogos en `ui/Modal`. Está en `PAGINAS_OLA3` de `responsivoOla3.test.ts`.
- **Propósito:** Alta/edición de empleados (nombre, tipo, sucursal base, ingreso, contacto).
- **Quién la ve:** Admin.
- **Datos/API:** `hrApi.getAll/create/update`, `organizationApi.getBranches`. Búsqueda en cliente.

### `/hr/me` — Mi expediente
- **Archivo:** `pages/hr/HRMe.tsx` (181 líneas)
- **Propósito:** Autoservicio del empleado: consulta su expediente y edita datos personales (identificadores oficiales solo lectura).
- **Quién la ve:** todos los autenticados con expediente.
- **Datos/API:** `hrApi.getMe/updateMe`.
- **Notas:** **Error + success banner completos** (raro en la app). **Gotcha:** "Sin sucursal asignada" hardcodeado.

### `/portal` — Mi portal (cliente externo)
- **Archivo:** `pages/portal/Portal.tsx` (258 líneas)
- **Propósito:** **Portal de cara al cliente externo** (no empleado): estado de cuenta consolidado a través de varias organizaciones vinculadas — saldo, cuentas, movimientos, cotizaciones.
- **Quién la ve:** rol CLIENTE (contexto multi-organización).
- **Datos/API:** `portalApi.getAccounts/getBalance/getTransactions/getQuotes` (`Promise.allSettled`).
- **Notas:** La vista más distinta: orientada a cliente final, no a operación interna.

### `/users` — Usuarios 📱
- **Archivo:** `pages/core/Users.tsx` (193 líneas)
- **Propósito:** Cuentas del sistema: alta/edición, rol, sucursal, activar/desactivar, cambiar contraseña.
- **Quién la ve:** Admin.
- **Datos/API:** `usersApi.getAll/create/update`, `organizationApi.getBranches`.
- **Notas:** Username no editable en edición. Sucursal vacía = "HQ / Global". Errores muestran el detalle real del backend.

### `/organization` — redirige a `/configuracion`
- **Archivo:** `pages/core/Organization.tsx` ya no es una ruta: es el componente de las pestañas Empresa, Ventas y caja y Ticket de `/configuracion` (prop `seccion`; sin ella pinta todo). Guarda con `organizationApi.updateOrg`; logo vía `client` (PNG/JPEG/WEBP ≤ 1 MB). Las sucursales están en `core/Sucursales.tsx`.

### `/startup` — Onboarding (asistente inicial)
- **Archivo:** `pages/core/Startup.tsx` (271 líneas)
- **Propósito:** **Bootstrap del tenant:** asistente cinemático donde se elige un preset de industria que inicializa los módulos de la org.
- **Quién la ve:** Admin (primera configuración).
- **Datos/API:** `platformApi.getPresets`, `client.post('/setup/initialize', {industry_type})` → redirige.
- **Notas:** **No usa el layout/tema estándar** (full-screen custom, `startup.css`). `FALLBACK_PRESETS` si el endpoint falla.

---

## 7. Móvil (vendedor de campo)

> Vistas de vendedor (dashboard/query/sales/profile) son dark-only; `MobileOwnerDashboard` es la excepción con tema claro. Comanda* están en §2 Gastro.

### `/mobile/dashboard` — Dashboard móvil (vendedor)
- **Archivo:** `pages/mobile/MobileDashboard.tsx` (106 líneas)
- **Propósito:** Inicio del vendedor: saludo, resumen de ventas de hoy, accesos rápidos.
- **Quién la ve:** Vendedor (y Soporte por el ruteo de login).
- **Datos/API:** `reportsApi.dailySummary(hoy)`. Errores silenciados. Reloj 60s.

### `/mobile/owner` — Dashboard móvil (dueño)
- **Archivo:** `pages/mobile/MobileOwnerDashboard.tsx` (155 líneas)
- **Propósito:** Vistazo de solo lectura del dueño: KPIs, top productos, ventas recientes. **Desde SP6 no está en ningún menú** (el Inicio cabe en teléfono); la ruta sigue abriendo por URL.
- **Quién la ve:** Dueño, Admin.
- **Datos/API:** `reportsApi.dashboard`. Fallback: si hoy=0 reconsulta 7 días.
- **Notas:** **Soporta tema claro/oscuro.** Footer "vista de solo lectura".

### `/mobile/profile` — Mi perfil móvil
- **Archivo:** `pages/mobile/MobileProfile.tsx` (156 líneas)
- **Propósito:** Perfil del empleado en móvil; edita teléfono y email personal.
- **Quién la ve:** Vendedor (única vista móvil con escritura).
- **Datos/API:** `hrApi.getMe/updateMe`. Estado `noProfile` si falla getMe.

### `/mobile/query` — Consultar (buscador de precios + escáner)
- **Archivo:** `pages/scanner/StoreScanner.tsx` (`/scanner` redirige aquí; `MobileQuery.tsx` se borró).
- **Propósito:** una sola pantalla para piso: teclear busca por nombre/SKU/código (`productsApi.search`, debounce 350 ms) y la cámara o «Buscar» hacen la búsqueda exacta (`productsApi.scanExact`). Muestra precio y existencia por talla.
- **Quién la ve:** todos (pestaña «Consultar» del armazón móvil y entrada «Consultar» del menú). Admin, dueño, gerente y cajero además corrigen precio y escalones, cuentan existencia (`POST /inventory/adjust`) y ligan un código a un producto; vendedor y soporte ven la ficha de solo lectura (`PUEDEN_EDITAR`).
- **Datos/API:** `productsApi.search/scanExact/getById/update/updateVariant/adjustStock`, `organizationApi.getBranches` (admin sin sucursal elige dónde cuenta).
- **Agente:** bajo el buscador, «Preguntar al agente» (`BotonAgente variante="texto"`) abre el panel del agente con lo escrito. Solo se pinta cuando `agenteVisible` lo permite (ver «Panel del agente»).

### Panel del agente (sin ruta: se abre encima de cualquier pantalla)
- **Archivos:** `components/ai/BotonAgente.tsx` (`BotonAgente`, `AnfitrionAgente`, `useAgenteVisible`), `components/ai/PanelAgente.tsx` (baja con `lazy()` al abrirse la primera vez: 5.9 kB fuera de la ruta crítica), `store/agenteStore.ts` (`abrirAgente(texto)`), `utils/agenteVisible.ts`, `api/ai.ts`.
- **Propósito:** chat de consultas (fase A1). Texto simple y, debajo de cada respuesta, las tablas que manda el servidor (en teléfono se pintan como lista, `useEsTelefono`). 429 y 503 se muestran con el texto del servidor y la pregunta vuelve a la caja. Vive sobre `ui/Modal` (hoja inferior en teléfono).
- **Dónde está el botón:** pie del menú lateral (abierto y contraído), barra del teléfono de `Layout`, cabecera de `MobileLayout` y Consultar. `AnfitrionAgente` se monta una vez en cada armazón.
- **Quién lo ve:** CAJERO, VENDEDOR, GERENTE, ADMINISTRADOR y DUEÑO con el módulo `ai` encendido **y** disponible. Hoy `ai` está `en_construccion`, así que **no se ve**. Vista previa para desarrollo y pruebas (salta solo esa última condición): `VITE_AGENTE_PREVIA=1` al compilar o al correr `npm run dev`, o, solo en `npm run dev`, `localStorage.setItem('atlas.agente.previa', '1')`.
- **Datos/API:** `/api/ai/conversaciones` (crear, leer, enviar mensaje). Lo que cada rol puede consultar lo decide el servidor (`docs/ai/README.md §9`).
- **Guardias:** `utils/__tests__/agenteVisible.test.ts`, `components/ai/__tests__/PanelAgente.test.tsx`, y el caso del agente en `pages/scanner/__tests__/Consultar.test.tsx`.

### `/mobile/sales` — Cotización móvil
- **Archivo:** `pages/mobile/MobileSales.tsx` (243 líneas)
- **Propósito:** Armar cotización desde el móvil: productos, carrito, cliente opcional, genera folio.
- **Quién la ve:** Vendedor.
- **Datos/API:** `productsApi.search`, `customersApi.search`, `quotesApi.create`.
- **Notas:** Pantalla de éxito con folio. **Gotcha:** `notes` capturado pero no enviado.

---

## 8. Platform — núcleo (super-admin SaaS)

> Todo bajo `/platform/*`, gate SUPERADMIN, dentro de `PlatformLayout`, tema `platform-v2.css` (`--p-*`). Dos generaciones conviven: **v2 "Editorial"** (Metrics/Health, `components/platform/v2/*`) y **v1 "PageShell"** (el resto: `PlatformPageShell` + `DataTable` + `SideDrawer` + `ConfirmModal`).
>
> Reglas de la fase 5 (2026-12-15): las listas (`getUsers/getOrgs/getBranches`) se traen enteras con `traerTodo` de `api/platform.ts` (página por página; antes se cortaban en 100 sin aviso); una pantalla que recarga al cambiar un filtro o la URL usa `hooks/usePeticionVigente.ts` para que la respuesta vieja no pise la nueva; rejillas con `p-rejilla-kpi` / `p-dividido` / `p-uno-dos` de `platform-v2.css` (una columna bajo 768 px), no `gridTemplateColumns` fijo en línea.

> **En teléfono (2026-12-21).** La plataforma no usa el kit `ui/` del admin: su responsivo vive en `DataTable` (tarjetas bajo 640 px) y `platform-v2.css`. Reglas: una columna con `enTarjeta: true` sale siempre en la tarjeta (`dataTableCards.ts`; úsala para el estado, que es lo que se consulta con el teléfono en la mano); las acciones de la tarjeta van a la derecha y miden 40 px; `SideDrawer` ocupa la pantalla completa; la barra inferior (≤480 px) lleva Dashboard, Tiendas, Cobros y Usuarios (`MOBILE_PRIMARY_PATHS`, rótulo corto en `corto`) y lo demás va en «Más». En Usuarios hay un botón de encendido por fila que activa o desactiva sin abrir el panel; en la ficha, los cargos de la suscripción son tarjetas con «Registrar pago» a la vista.

### `/platform` — Layout del panel
- **Archivo:** `pages/platform/PlatformLayout.tsx` (165 líneas)
- **Propósito:** Cascarón: sidebar (grupos **Platform** y **Admin**), buscador `⌘K` (`CommandPalette`), `ImpersonationBanner`, `Outlet`.
- **Datos/API:** solo `useAuthStore`. "Salir al App" → `/hq/operations`.

### `/platform/metrics` — Métricas globales (dashboard)
- **Archivo:** `pages/platform/PlatformMetrics.tsx` (570 líneas) — **ruta índice.**
- **Propósito:** Dashboard cross-tenant: KPIs, tendencias, mix de pago, comparativa de sucursales, heatmap, leaderboards.
- **Datos/API:** `platformApi.kpisExtended/trendsMulti/topTenants/topBranches/topProducts/paymentMethods/branchComparison/activityHeatmap` (`Promise.allSettled`); `cohortRetention` lazy.
- **Componentes clave:** `KPICardV2`, `TrendChart`, `ActivityHeatmap`, `Leaderboard`, `BranchComparisonTable`, `CohortTable` (Suspense). Tema v2.

### `/platform/health` — Health matrix
- **Archivo:** `pages/platform/PlatformHealth.tsx` (367 líneas)
- **Propósito:** Salud por tenant: score 0-100, última venta, ventas 7d, revenue 30d, módulos, estado.
- **Datos/API:** `platformApi.healthMatrix()`. `DataTable` + CSV. Verde ≥70 / ámbar ≥40 / rojo <40. Tema v2.

### `/platform/organizations` — Organizaciones
- **Archivo:** `pages/platform/PlatformOrganizations.tsx` (996 líneas)
- **Propósito:** CRUD/ciclo de vida de tenants: crear (con preset), editar, archivar, exportar, bootstrap, eliminar (protegido por deps).
- **Datos/API:** `getOrgs/createOrg/updateOrg/archiveOrg/unarchiveOrg/deleteOrg/exportOrg/bootstrapOrg/getOrgDependencies/getPresets`.
- **Componentes clave:** `PlatformPageShell`, `DataTable`, `RowMenu`, `SideDrawer`, `PlatformOrgWizard` (`?new=1`), `ConfirmModal` typed-name. Tema v1.

### `/platform/organizations/:orgId` — Detalle de organización
- **Archivo:** `pages/platform/PlatformOrgDetail.tsx` (~1040 líneas) + `pages/platform/org/`: `estilosDetalle.ts`, `ConfirmacionesOrg.tsx`, `PestanasSucursalesUsuarios.tsx`, `SeccionModulosDisponibles.tsx`, `SeccionSuscripcion.tsx` (partida en la fase 5, 2026-12-15)
- **Propósito:** Vista 360: editar, gestionar módulos (toggle), upsell, aplicar/resetear preset, sucursales/usuarios (tabs), impersonar, zona peligrosa.
- **Datos/API:** carga paralela `getOrg/getOrgModules/getUsers/getBranches/getPresets/getModulesCatalog/getUpsellRecommendations`; acciones `toggleModule/updateOrg/setIndustry/applyPreset/resetPreset/archiveOrg/deleteOrg/impersonate`. `useImpersonationStore`.
- **Notas:** Toggle de módulos optimista con rollback. Impersonación registra en AuditLog → `/hq/operations`. Cambiar de organización a media carga no pinta datos de la anterior (`usePeticionVigente`). Tema v1.

### `/platform/suscripciones` — Suscripciones
- **Archivo:** `pages/platform/PlatformSuscripciones.tsx`
- **Propósito:** cartera de lo que Atlas le cobra a cada tienda (megaplan F3). KPIs arriba (ingreso mensual recurrente, cartera vencida, por vencer, organizaciones sin suscripción), filtro por estado con conteos y tabla (`DataTable`, CSV); la fila abre la ficha de la organización.
- **Datos/API:** `suscripcionesApi.listar({ estado })` → `GET /api/platform/suscripciones`. Los totales son de toda la cartera aunque haya filtro.
- **En la ficha de la organización** (`/platform/organizations/:orgId`): `pages/platform/org/SeccionSuscripcion.tsx`, debajo de «Plan y uso». Alta/edición (plan, precio pactado, periodicidad, día de corte, fechas, estado manual, datos fiscales, notas), «Generar cargo», y por cargo «Registrar pago» y «Cancelar», en `ui/Modal`. Cambiar el plan ahí recarga la ficha (mueve `organization.plan`). Los botones solo salen para SUPERADMIN.

### `/platform/users` — Usuarios cross-tenant
- **Archivo:** `pages/platform/PlatformUsers.tsx` (910 líneas)
- **Propósito:** Usuarios de todas las orgs: crear/editar, reset password (temporal), cambio de rol, soft-delete.
- **Datos/API:** `getUsers/getOrgs/getBranches` + `createUser/updateUser/resetUserPassword/changeUserRole/deleteUser`.
- **Notas:** SUPPORT ve tabla con email enmascarado y acciones deshabilitadas. Delete = soft. Tema v1.

### `/platform/branches` — Sucursales cross-org
- **Archivo:** `pages/platform/PlatformBranches.tsx` (1086 líneas)
- **Propósito:** Sucursales de todas las orgs: crear/editar (datos + dirección + impresora/tickets), archivar, eliminar (cascade opcional), panel de alertas.
- **Datos/API:** `getBranches/getOrgs/createBranch/updateBranch/archiveBranch/unarchiveBranch/deleteBranch/getBranchDependencies`.
- **Notas:** Varios `TODO(backend)` (sesiones live, endpoint de alertas). Tema v1.

### `/platform/admins` — Administradores de plataforma
- **Archivo:** `pages/platform/PlatformAdmins.tsx` (1136 líneas)
- **Propósito:** Los propios admins: invitar (password temporal), crear manual, cambiar rol (SUPERADMIN/SUPPORT/NONE), revocar, audit trail por admin.
- **Quién la ve:** SUPERADMIN estricto — SUPPORT recibe panel 403.
- **Datos/API:** `listPlatformAdmins/invitePlatformAdmin/createPlatformAdminManual/changePlatformAdminRole/revokePlatformAdmin/getAuditLogs`.
- **Notas:** No permite auto-revocación. Password temporal no se re-muestra. Tema v1.

### `/platform/modules` — Catálogo de módulos
- **Archivo:** `pages/platform/PlatformModules.tsx` (981 líneas)
- **Propósito:** Catálogo global de módulos: crear/editar (key inmutable, scope, BETA/STABLE), dependencias (presets + orgs), eliminar (solo si ninguna org lo usa).
- **Datos/API:** `getModulesCatalog/getModulesCounts/getModuleDependencies/createModule/updateModule/deleteModule`.
- **Notas:** Counts iniciales agregados; detalle se hidrata al abrir panel. Eliminar bloqueado si `orgs>0`. Tema v1.

### `/platform/presets` — Industry presets
- **Archivo:** `pages/platform/PlatformPresets.tsx` (982 líneas)
- **Propósito:** Presets de industria (`industry_type` + set de módulos): crear, editar, duplicar, eliminar; system presets protegidos.
- **Datos/API:** `getPresets/getModulesCatalog/getOrgs` + `createPreset/updatePreset/deletePreset`.
- **Componentes clave:** grid de cards (no DataTable), multi-select de módulos con preview, warning typed-name para editar system preset (lista orgs afectadas). Tema v1.

---

## 9. Platform — operaciones / observabilidad

### `/platform/alerts` — Alertas
- **Archivo:** `pages/platform/PlatformAlerts.tsx` (777 líneas)
- **Propósito:** Anomalías (caída de ingresos, orgs sin ventas 24h, churn): escanear, ack, resolver.
- **Datos/API:** `alertsApi.listAlerts/alertCounts/scanAlerts/ackAlert/resolveAlert`. `KPICardV2`, filtros por severidad/tipo. Optimista.

### `/platform/reportes` — Reportes
- **Archivo:** `pages/platform/PlatformReports.tsx` (797 líneas)
- **Propósito:** Análisis cross-tenant: top productos/sucursales/vendedores/clientes por revenue, drill-down, CSV.
- **Datos/API:** `reportApi.getProducts/getBranches/getSellers/getCustomers` + `export*Csv`. Filtros en URL (`useSearchParams`).
- **Componentes clave:** `PlatformPageShell`, `ReportFilterBar`, `ReportDrillDownDrawer`, `TopChart` (Recharts), `useReportFetch` (timeout 15s).

### `/platform/announcements` — Comunicados
- **Archivo:** `pages/platform/PlatformAnnouncements.tsx` (915 líneas)
- **Propósito:** Banners/comunicados a tenants con targeting (industria/plan/orgs), Markdown, drafts, publicar.
- **Datos/API:** `announcementsApi.list/create/update/publish/unpublish/remove`, `platformApi.getPresets`.
- **Notas:** Renderer Markdown propio XSS-safe. Targeting vacío = universal.

### `/platform/flags` — Feature flags
- **Archivo:** `pages/platform/PlatformFlags.tsx` (1130 líneas)
- **Propósito:** Catálogo de flags con rollout % determinístico (hash org+key), overrides por org, kill-switch, preview de resolución.
- **Datos/API:** `flagsApi.list/create/update/remove/listOverrides/upsertOverride/removeOverride/preview`, `platformApi.getOrgs`.
- **Notas:** Kill-switch fuerza off e ignora overrides. Borrar flag gated a SUPERADMIN. Key `^[a-z][a-z0-9_]*$`.

### `/platform/incidents` — Incident mode
- **Archivo:** `pages/platform/PlatformIncidents.tsx` (1027 líneas)
- **Propósito:** Kill-switch temporal que suspende masivamente orgs (por industria/plan/orgs/todas), reversible por snapshot.
- **Datos/API:** `incidentsApi.list/create/resolve`, `platformApi.getPresets/getOrgs`.
- **Notas:** Scope "all" con warning; >100 orgs requiere `force`. Doble confirmación. Resolver restaura estado previo.

### `/platform/api-keys` — API keys
- **Archivo:** `pages/platform/PlatformApiKeys.tsx` (904 líneas)
- **Propósito:** Tokens server-to-server por org: crear (reveal único), listar, revocar.
- **Datos/API:** `apiKeysApi.list/create/revoke`, `platformApi.getOrgs`.
- **Notas:** Secreto se muestra UNA vez (solo se guarda hash SHA-256); cerrar deshabilitado hasta copiar. Scopes informativos por ahora.

### `/platform/audit` — Audit log
- **Archivo:** `pages/platform/PlatformAuditLog.tsx` (765 líneas)
- **Propósito:** Bitácora cross-tenant de acciones admin, timeline inverso agrupado por día, filtros, payload expandible.
- **Datos/API:** `platformApi.getAuditLogs`, `getUsers` (resolver actores). Acción/actor en cliente.
- **Notas:** IMPERSONATE resaltado (`--p-magenta`). Pide 500 por página al servidor (`offset`); «Cargar más» muestra de 50 en 50 y, al agotar lo cargado, trae la siguiente página (antes: 1000 una sola vez, lo más viejo nunca se veía). Los chips de acción y el actor filtran lo ya cargado. Solo lectura.

### `/platform/seguridad` — Mi seguridad
- **Archivo:** `pages/platform/PlatformSeguridad.tsx`
- **Propósito:** Verificación en dos pasos de la propia cuenta (activar con clave escrita o enlace `otpauth://`, desactivar con contraseña + código) y «Cerrar todas mis sesiones».
- **Datos/API:** `authApi.estado2fa/iniciar2fa/activar2fa/desactivar2fa/cerrarTodasLasSesiones`.
- **Notas:** Sin QR (no se sumó dependencia). En Usuarios, el menú de cada fila suma «Cerrar sesiones» y «Quitar 2 pasos» (SUPERADMIN). El login pide el código en un segundo formulario (`FormularioCodigo` de `pages/Login.tsx`).

### `/platform/cash-audit`, `/:sessionId` — Cash audit
- **Archivo:** `pages/platform/PlatformCashAudit.tsx` (219 líneas)
- **Propósito:** Forense de una sesión de caja: desglose esperado vs reportado vs diferencia + timeline de eventos.
- **Datos/API:** `cashAuditApi.getAuditLog/getSummary` (no `platformApi`).
- **Notas:** Timeline vacío = sesión anterior a F3. **Gotcha:** auto-load con `useState(() => …)` initializer.

### `/mobile/platform`, `/mobile/platform/org/:orgId` — retiradas
Redirigen a `/platform/metrics` (fase 4, 2026-12-15): la plataforma ya es responsiva y nadie las enlazaba. Eran la única pantalla abierta a SUPPORT, rol que hoy no tiene usuarios.

---

## Anexo — Entrada, dev & stubs

### `/login` — Login (Atlas One)
- **Archivo:** `pages/Login.tsx` + `login.css` — público. Una sola escena para los dos temas (`useTheme`; clases `login-*`, la raíz lleva `login--niebla` en claro, por omisión, o `login--horizon` en oscuro): el horizonte de la marca (la luz sale por detrás del borde de un planeta, con la marca encendida sobre la línea; CSS puro, decorativo), el lema «Tu negocio, al día.» en grande a la izquierda y el formulario siempre a la vista en una tarjeta de vidrio a la derecha (ya no hay portada ni «Iniciar sesión»). La barra lleva la fecha y la hora y el botón de sol/luna. Al entrar la escena amanece; con contraseña mala la tarjeta se sacude. En teléfono queda una columna y el formulario cabe sin desplazar. `login-niebla.css` (clases `ln-*`) quedó solo para `CuentaSuspendida.tsx`. Sin imágenes descargadas.
- **Datos/API:** `authApi.login` → `authStore.setAuth/setBranch`. Ruteo por rol/preset tras login (ver §1). Botones sociales aún no cableados (TODO OAuth).

### `*` — NotFound
- **Archivo:** `pages/NotFound.tsx` (15 líneas). 404 estático con botón a `/`.

### `/__dev__/atlas-one-preview` — Preview del design system
- **Archivo:** `pages/__dev__/AtlasOnePreview.tsx` (271 líneas). Solo dev. Renderiza todas las primitivas de `components/atlas-one` e itera por los 11 presets. Datos demo hardcodeados; único con `export default`.

### `/appointments`, `/commissions`, `/memberships`, `/ai` — módulos sin construir (ocultos)
- **Sin pantalla.** Desde el 2026-11-24 no existe la página «Próximamente» (`pages/coming-soon/` y `components/ComingSoon.tsx` se borraron): la ruta es `<Navigate to="/" replace />`, que cae en `RoleHomeRedirect` (el inicio de cada rol). `/purchasing` redirige a `/purchases` (Compras, la pantalla real).
- **Por qué no se ven:** el estado de cada módulo (`disponible` | `en_construccion` | `oculto`) vive en `app/services/estado_modulos.py` y llega en `/users/me/context.modulos_no_disponibles`; el espejo local es `utils/estadoModulos.ts`. `visibleNavItems` no pinta un ítem cuyo `module` no esté disponible (aunque la organización lo tenga encendido, y también mientras el contexto carga), y `PresetHome` no pinta sus widgets. La plataforma sí los ve, marcados «En construcción» / «No construido».
- **Guardia:** `__tests__/estadoModulos.test.ts` (espejo = Python; ningún rol ve un módulo no disponible; ninguna ruta sirve un `ComingSoon` para un módulo disponible). Evidencia y propuesta de planes/presets: `docs/presets/ESTADO-DE-MODULOS.md`. Receta para destapar: `CLAUDE.md` §5.

---

## 10. Hallazgos transversales (para antes de refactorizar)

1. ~~**Dashboards HQ duplicados.**~~ Resuelto en SP6 (2026-10-21): un solo Inicio, Reportes por preguntas, Control fuera; "sucursal abierta" sale siempre de `status === 'ONLINE'`.

2. **Superficies de producto.** `FormularioProducto` es el formulario único dentro y fuera del POS (SP1-c); `ProductDetailModal` es solo consulta y la única excepción es `StoreScanner` (ediciones parciales).

3. **Dos generaciones de UI en Platform.** v2 "Editorial" (Metrics/Health, `KPICardV2`, `SkeletonState`) vs v1 "PageShell" (el resto). Las Mobile* de platform son un tercer mundo (Tailwind + axios directo).

4. **Dos sistemas de tokens en Home.** `PresetHome` (`--p-*` inline) vs `GastroHomeDay` y el resto (`--dax-*` + Tailwind). `Startup` es full-screen custom aparte.

5. **Manejo de errores inconsistente.** Muchas vistas usan `alert()`/`confirm()` nativos y toasts inline propios (POS, PrinterSettings) en vez de `toastStore`. Solo HRMe y Sucursales (detalle) tienen estados de error/success completos.

6. **Componentes repetidos por extraer** (candidatos): `<PageHeader>` (~3 patrones), `<KpiCard>/<KpiGrid>` (copiado literal en varias), `<SegmentedControl>/<FilterChips>` (4 variantes de chip), `<DocumentDetailModal>`/`<LineItemsTable>` (SalesHistory/Quotes/Returns/Seguimiento), `<SalesTable>`, `<ProductTile>` (MenuVisual ≈ ComandaOrder), `useAccent()` (3 métodos con defaults divergentes), `<AsyncState>`/`<PageSkeleton>` (elimina el layout-shift del Spinner full-screen), `useReprintTicket()`.

7. **`window.prompt()`/`alert()` crudos** en operaciones sensibles: Botellas (merma/ajuste por conteo), KDS (crear estación). Recipes ya demuestra el patrón correcto con `confirm()` dialog.

8. **Gotcha de reglas de hooks:** varias vistas declaran hooks tras un `return` condicional (AtlasPOS, Returns, CashHistory, Products via `useIsBranchUser`). Funciona porque la rama es estable, pero es frágil.

9. **`notes` no se envía** en QuoteMaker y MobileSales (se captura en UI pero el payload lo omite).
</content>
</invoke>
