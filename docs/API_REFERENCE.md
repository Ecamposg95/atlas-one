# Referencia de API · Atlas BOS

Catálogo de endpoints por dominio. Todos bajo `/api`. Swagger vivo en `/docs`. Fuente: auditoría profunda (julio 2026).

**Convenciones de gating** (ver [`RBAC.md`](RBAC.md)):
- `auth` = requiere `get_current_user` (JWT). `org` = requiere org activa (`get_current_active_organization`).
- Rol entre corchetes = restricción de rol en el endpoint. `[module:x]` = requiere módulo habilitado (`require_module`).
- HQ = ADMINISTRADOR/DUEÑO (org-wide); branch = GERENTE/CAJERO (limitado a su sucursal).

> ⚠️ Qué routers exigen módulo: tabla de [`RBAC.md` §3.B](RBAC.md) (al 2026-12-09: pos, quotes, logistics/warehouse, crm, catalog, variants, inventory en conteos, labels, purchasing, finance, appointments y la gestión de hr). Caja, devoluciones, traspasos, inventario, reportes y todos los gastro solo piden auth + tenant scope. Desde 2026-12-11 el gating por módulo aplica también a ADMIN/DUEÑO; solo el SUPERADMIN de plataforma pasa.

---

## Auth · `/api/auth`
| Método | Ruta | Qué hace | Gating |
|---|---|---|---|
| POST | /login | Login PIN (OAuth2), emite JWT + cookie. Con verificación en dos pasos activa responde `{requires_2fa, challenge}` sin sesión. 401 único "Usuario o contraseña incorrectos."; 429 + `Retry-After` tras demasiados fallos | público |
| POST | /login/2fa | `{challenge, code}` → la sesión (mismo cuerpo que /login) | público (challenge de 5 min) |
| GET | /2fa | `{activo, pendiente}` de la propia cuenta | autenticado |
| POST | /2fa/iniciar · /2fa/activar · /2fa/desactivar | Alta (contraseña → secreto + `otpauth://`; código para confirmar) y baja (contraseña + código) | autenticado |
| POST | /logout-all | Cierra todas las sesiones de la cuenta | autenticado |
| POST | /context/switch | Reemite JWT con otra sucursal/contexto | [ADMIN/SUPERADMIN o org_role=ADMIN] |
| POST | /logout | Borra cookies | público |

## Users · `/api/users`
| Método | Ruta | Qué hace | Gating |
|---|---|---|---|
| GET | /me/context | **Contexto del frontend**: user, org, branch, preset, `enabled_modules`, `plan: {clave, nombre}` (null sin org activa), templates · `modulos_no_disponibles` (objeto `{clave_de_módulo: "en_construccion" | "oculto"}` con los módulos que la interfaz NO debe mostrar aunque estén en `enabled_modules`, porque no están construidos; sale de `app/services/estado_modulos.py::no_disponibles`; es global, igual para toda organización, y solo de interfaz: `enabled_modules` no se recorta y `require_module` sigue permitiendo lo mismo; el frontend guarda un espejo en `frontend/src/utils/estadoModulos.ts`) · `perfil_ui` (`basico`|`completo`; solo plan `FREE` explícito → básico, el resto completo; forzable por la plataforma; ver `docs/modo-basico.md`) · `campos_producto` `{visibles, ocultos}` (en básico además oculta `brand_id, description, unit, image_url, tax_rate, packaging_units, variants`): qué campos del formulario de producto muestra el giro (ficha boutique `gender/model/material` solo en `ATLAS_POS_BOUTIQUE`; `variants` solo con el módulo) | auth |
| GET | / · GET /me · GET /{id} | Lista / actual / detalle (`UserRead.has_reprint_pin`, derivado, nunca el hash) | auth+org |
| POST | / · PUT /{id} · DELETE /{id} | Crear / editar / soft-delete; acepta `reprint_pin` (4-8 dígitos, `""` borra, 422 fuera de formato) | [admin/dueño] **(2026-09-19)** — antes sin check de rol admin, cualquier cajero podía tocar `/api/users`; corregido junto con el PIN |

## Organización · `/api/organization` (+ `/api/org/capabilities`, `/api/departments`, `/api/brands`)
| Método | Ruta | Qué hace | Gating |
|---|---|---|---|
| GET/PUT | /organization/ | Org activa / update (no-admin solo campos de impresora, ticket y comisión — misma whitelist) | auth (admin p/ resto) |
| POST/DELETE | /organization/logo | Logo | [admin] |
| GET | /org/capabilities/ | enabled_modules + `plan: {clave, nombre}` + nav + default_routes por industria | auth |
| GET | /organization/exchange-rate **(2026-09-17)** | `{mode, rate, source, fix_rate, fix_date, margin, manual_rate}` — tipo de cambio USD resuelto; `rate: null` si `mode='off'` o no se puede resolver | auth (cualquier usuario de la org, lo consume la cajera) |
| POST | /organization/exchange-rate/refresh **(2026-09-17)** | Baja el FIX de Banxico bajo demanda (`{ok, rate_date, rate, source}` o 503 si falta `BANXICO_TOKEN`/falla Banxico) | [admin/dueño] |
| GET | /organization/card-surcharge **(2026-09-17)** | `{"pct": 3.50}` — % de comisión por pago con tarjeta configurado, `SELECT` barato sin red | auth |
| — | /departments, /brands | CRUD de departamentos y marcas. Escrituras: ADMINISTRADOR/DUEÑO/GERENTE/CAJERO (VENDEDOR y SOPORTE_OPERATIVO → 403, 2026-12-11) | auth+org |

## Setup · `/api/setup`
`POST /initialize` — aplica preset de industria a la org `[ADMINISTRADOR/DUEÑO]`. El giro se elige una vez: el mismo es idempotente, otro responde 409 (lo cambia la plataforma). `ATLAS_ONE_ENTERPRISE` → 403 salvo SUPERADMIN (2026-12-09).

---

## Ventas / POS · `/api/sales` `[module:pos]` — motor ATS-crítico
| Método | Ruta | Qué hace |
|---|---|---|
| GET | /stats | **CAJERO → 403** («Los totales del día no están disponibles para la cajera.»). KPIs de ventas: neto de devoluciones aprobadas, sin pendientes ni borradores; trae `gross_sales` (`app/services/metricas_ventas.py`). Una sola fecha = ese día; rango invertido = 422. Ámbito (`metricas_ventas.ambito_con_eleccion`): ADMINISTRADOR/DUEÑO/SUPERADMIN sin `branch_id` = toda la org y con `branch_id` de otra organización **404** (2026-12-11); GERENTE: siempre su sucursal (ignora `branch_id`, como la lista `GET /`); los demás roles, la suya |
| GET · POST | / | Lista paginada (**CAJERO**: solo las ventas de hoy, día de México, de su sucursal; ignora `start_date`/`end_date`/`branch_id`) · **create_sale** (checkout; exige rol de caja, `require_rol_de_caja`: SOPORTE_OPERATIVO → 403 desde 2026-12-11, igual que `DELETE /{id}`, las escrituras de `/api/cash` y `POST /api/quotes/{id}/convert-to-sale`). Filtros del GET: `search`, `folio_search`, `customer_id`, `status`, `doc_type` y, desde 2026-11-25, **`product_id`/`variant_id`** (solo tickets que llevan ese producto o esa talla; se combinan con fechas y sucursal). Con producto, la respuesta trae `resumen_producto` `{piezas, piezas_devueltas, importe, tickets}` —solo renglones del producto en tickets que son venta (`filtro_venta_reconocida`)—, salvo a CAJERO/VENDEDOR |
| GET | /by-folio/{series}/{folio} · /my-last · /{id} · /{id}/print-view | Detalle / última / ticket HTML (**CAJERO**: `/by-folio/...`, `/my-last`, `/{id}` y `/{id}/print-view` dan 404 si la venta no es de hoy y de su sucursal —`/by-folio` con «Venta no encontrada»—; regla en `app/services/ventas_cajero.py`) |
| DELETE | /{id} | **cancel_sale** (revierte stock + deuda) |
| POST | /{id}/refund | Stub (no-op) |
| GET | /export/csv | **CAJERO → 403** («La exportación de ventas no está disponible para la cajera.»). Export CSV — columnas 2026-09-17 **«Comisión tarjeta»** y **«Total cobrado»** después de «Total» |
| POST/GET/PATCH/DELETE | /parked[/{id}] | Tickets pausados / cuentas de mesa (park, resume, merge cart, soft-delete). `PATCH` acepta `cart_json` (shallow-merge, gana el último) o `append_items` (renglones que se agregan a `items` con la fila bloqueada: lo usa la comanda para que dos meseros no se borren platillos, 2026-12-15) |

**create_sale** (resumen): gate de caja abierta (branch users); resolución batch de variantes/stock/PBS; validación de stock + techo de descuento (50%); IVA; **propina** (`tip_amount` suma al total y se persiste para reporte por-mesero); validación de pagos + `change_given`; crédito a cliente (→PENDING); `server_user_id` copiado de la mesa; parked→CONVERTED; **`EventBus.enqueue(SalesDocumentCreated)` en la misma txn** + `drain_now`. Commit atómico. Ver [`ARCHITECTURE.md`](ARCHITECTURE.md) §3.

**Añadidos 2026-09-17, ambos con salida temprana neutra si no aplican (no tocan el resto del flujo si `pct=0`/modo `off`):**
- Si `customer_id` llega sin `customer_name`, lo rellena desde el cliente de la misma org (`[:255]`).
- Snapshot de `usd_rate` (envuelto en `try/except → None`: si Banxico o el servicio fallan, la venta se cobra igual) y de `card_surcharge_pct`/`card_surcharge_amount` (la comisión se suma a `cash_needed` y a la validación de cobertura de pagos — **no** a `total_amount` ni a `balance_diff`, que siguen siendo mercancía). `SaleRead` expone ambos snapshots en todas las lecturas (`GET /`, `/{id}`, `/by-folio/...`, `/my-last`).

## Caja · `/api/cash`
| Método | Ruta | Qué hace | Gating |
|---|---|---|---|
| GET | /status · /history · /summary | Sesión abierta / cortes / audit UI | auth |
| POST | /open · /close · /sessions/{id}/close-guided | Abrir / cerrar / cierre guiado (conteo ciego: el cajero declara lo contado antes de ver el esperado). El cierre toma candado del turno: un segundo cierre simultáneo recibe 409 | dueño de turno (guiado: +GERENTE/ADMIN/DUEÑO) |
| PATCH | /sessions/{id}/opening-balance | Corrige el fondo declarado al abrir — solo si la caja sigue limpia (sin ventas/movimientos); exige `reason` (≥10 caracteres) | dueño de turno o GERENTE/ADMIN/DUEÑO |
| POST | /movements · /inflow · /outflow | Movimientos de efectivo manuales (motivo obligatorio ≥10 caracteres; salidas >$2,000 exigen GERENTE+) | auth |
| GET | /{id}/audit-log · /branch-summary | Timeline / corte consolidado | [ADMIN/DUEÑO/GERENTE] |
| GET | /{id}/pdf · /{id}/ticket | Corte PDF / JSON ESC-POS | acceso a sesión (misma org; con sucursal asignada, solo cortes de ella; sin sucursal, solo ADMINISTRADOR/DUEÑO/SUPERADMIN, el resto **403** desde 2026-12-11; aplica también a `/{id}/audit-log`) |

> Cerrar bloquea si hay parked tickets sin convertir (409). Reconciliación vía `services/cash_reconciliation`.
> **Fiado y abonos en el corte (2026-10-31):** la auditoría del corte (`get_session_audit_data`, que consumen `/{id}/ticket` y la pantalla) trae `kpis.credit_sales` (lo fiado en las ventas del turno) y `kpis.customer_payments` (abonos a cuenta recibidos); el ticket imprime los renglones `Fiado` y `Abonos a cuenta` cuando son mayores que cero, y `expected.total_system` = ventas − fiado + fondo + entradas − salidas − reembolsos en efectivo; no suma los abonos del turno. `/branch-summary` repite `credit_sales`/`customer_payments` en `totals` y en cada `cashiers[]`. El efectivo esperado sigue sumando `Payment.amount` (lo que entró al cajón); la única corrección es que el **abono libre** (pago sin ticket) ya entra al esperado y al desglose por método (`filtro_pago_cobrado`).
> `get_session_audit_data` agrega `card_surcharges` (2026-09-17): suma de `card_surcharge_amount` de las ventas de la sesión, informativo, **no** entra en `Total cobrado` (la comisión ya viaja dentro del pago `CARD`). Lo consumen `/{id}/pdf`, `/{id}/ticket` y la UI del corte.
> **Atribución del efectivo por pago (2026-09-22):** un pago cuenta en el corte de la
> sesión que apunta en `payments.cash_session_id`, no (solo) en la del documento de
> venta — así un abono a crédito cobrado en un turno distinto al de la venta original
> ya no descuadra el corte que sí lo recibió. Regla e idempotencia en
> `app/services/cash_reconciliation.py::session_payments_filter`; detalle en
> `docs/DATA_MODEL.md §Ventas / Caja`. `register_customer_payment` (abono de cliente)
> ahora exige caja abierta para abonos en efectivo (409 si no la hay) — tarjeta y
> transferencia siguen sin exigirla.

## Inventario · `/api/inventory`
| Método | Ruta | Qué hace | Gating |
|---|---|---|---|
| POST | /adjust | Ajuste IN/OUT (merma = ADJUSTMENT_OUT) — `with_for_update` | non-admin forzado a su branch |
| POST | /transfer | Traspaso inmediato entre sucursales | non-admin solo desde su branch |
| GET | /kardex/{variant_id} | Historial (100 movs) | Solo ADMINISTRADOR/DUEÑO eligen `branch_id`; el GERENTE y los demás, siempre la suya (2026-12-11; antes el gerente miraba cualquiera) |

## Logística · `/api/logistics` `[module:warehouse]`
| Método | Ruta | Qué hace |
|---|---|---|
| POST/GET | /containers · /boxes | Tipos de contenedor/caja (⚠️ sin tenant scope; sin user) |
| POST | /calculate | Cálculo de carga + histórico |
| CRUD | /shipments[/{id}[/items]] | Entradas de mercancía |
| POST | /shipments/{id}/receive | Finaliza: StockOnHand + Movement(PURCHASE_IN). `branch_id` (o la del usuario) debe ser de la organización (**404**; sin ninguna, **422**) y, para quien no es ADMINISTRADOR/DUEÑO/SUPERADMIN, la suya (**403**) (2026-12-11) |

## Transferencias · `/api/transfers`
`POST /` crear · `GET /` listar · `POST /{id}/fulfill` · `POST /fulfillment/{id}/ship` (Movement TRANSFER_OUT) · `POST /fulfillment/{id}/receive` (TRANSFER_IN). Traspaso formal con fulfillment (distinto de `/inventory/transfer`). **Ámbito (2026-12-11):** ADMINISTRADOR/DUEÑO/SUPERADMIN operan cualquier sucursal de la organización; los demás solo piden para su sucursal, surten desde ella, envían lo que ella surte y reciben en ella (si no, **403**), y `GET /` les lista solo los traspasos que pidió su sucursal o que se surten desde ella. `source_branch_id` de otra organización: **404**.

## Productos / Catálogo · `/api/products` (11 sub-routers)
CRUD productos + aprobar/rechazar/restore/duplicate/imagen; `search` (variants/pos search — ⚠️ inalcanzable, ver gotchas); `stats` (catalog-kpis, branch-kpis); `packaging`; `branch_status` (habilitación de catálogo por sucursal); `bulk` (batch-action); `import_export` (excel upload/export, ⚠️ no conoce `gender/model/material`); `reports` (hq-inventory); `audit` ({id}/audit-log); `barcodes` (2026-09-19). Todo tenant-scoped.

**Roles de catálogo (2026-12-11, hueco 22):** el alta (`POST /`), la edición (`PUT /{id}`, duplicar, borrar, aprobar/rechazar/restaurar), las variantes y `PATCH /variants/{id}/branch-status` (precio y disponibilidad por sucursal) son de ADMINISTRADOR/DUEÑO/GERENTE/CAJERO (`PRODUCT_ADVANCED_ROLES`); VENDEDOR y SOPORTE_OPERATIVO → 403. El VENDEDOR sí sube fotos (`ROLES_FOTOS`).

**Stock por sucursal en el detalle (2026-12-15):** `GET /{product_id}?branch_id=` devuelve `stock_total`/`stock_levels` de esa sucursal; solo lo respeta para admins (sucursal de otra organización → 404); cajero/gerente reciben siempre la suya. Lo usa el scanner de tienda: un admin de HQ (`branch_id` NULL) veía 0 y el conteo se volvía una entrada por el total. Mismo criterio que `/pos/search?exact=true&branch_id=`.

**Variantes color/talla (módulo `variants`, 2026-09-17):**

| Método | Ruta | Qué hace | Gating |
|---|---|---|---|
| POST | /{product_id}/variants | Crea una o más variantes (matriz color×talla) del producto | [module:variants] |
| PUT | /variants/{variant_id} | Edita una variante existente | [module:variants] |
| DELETE | /variants/{variant_id} | Soft-delete de una variante | [module:variants] |
| GET | /sku-suggest?brand=&name=&model=&color=&size=&gender= **(2026-09-21)** | `{"sku": "...", "available": bool}` — SKU sugerido (`MARCA-PRENDA[-INICIALES]-MODELO[-MUJ\|NIN]-COLOR-TALLA`); es una sugerencia, no se aplica sola | auth+org |

**Códigos de barras y etiquetas (2026-09-19, ver [`presets/BOUTIQUE.md §2.4`](presets/BOUTIQUE.md)):**

| Método | Ruta | Qué hace | Gating |
|---|---|---|---|
| GET | /barcodes/missing-count | `{"missing": n}` de variantes visibles sin código | auth+org |
| POST | /barcodes/assign-missing | Genera EAN-13 interno (`2`+org+secuencia+verificador) a las variantes sin código; body opcional `{product_id}` | [admin/dueño] |
| GET | /revision-fiscal?branch_id=&problema=&limit=&offset= | Productos sin tasa de IVA del SAT (`SIN_CLASIFICACION`) o con discrepancia contra `has_iva`/`tax_rate` (`DISCREPANCIA`), por sucursal: `{resumen, items, total, limit, offset}`. Solo lectura | auth+org (admin/dueño: todas; resto: su sucursal) |
| GET | /export/revision-fiscal.csv?branch_id= | La misma lista completa en CSV (UTF-8 con BOM) | auth+org (mismo alcance) |
| GET | /export/labels.csv?product_id=&only_with_stock= | CSV de etiquetas (UTF-8 con BOM): `SKU,Codigo de barras,Producto,Marca,Talla,Color,Precio,Existencia,Genero,Modelo,Material,Nombre de venta` | auth+org (scope de `query_visible_products`) |

**Filtros avanzados de la lista (2026-11-26, pantalla `/products`):** `GET /`, `GET /stats/catalog-kpis` y `GET /export/excel` aceptan además, todos opcionales y combinables (lógica en `app/modules/products/filtros_avanzados.py`):

| Param | Qué filtra |
|---|---|
| `gender` | `products.gender` (HOMBRE\|MUJER\|UNISEX\|NINO; acepta "niño", "mujer"…); otro valor → 422 |
| `size` / `color` | Productos con al menos una variante viva con esa talla / ese color (sin distinguir mayúsculas ni espacios de los bordes). Con los dos, la MISMA variante cumple ambos |
| `only_with_stock` | Suma de existencias de sus variantes vivas > 0 en la sucursal cuya existencia pinta la lista (`branch_id` pedido o la del usuario); sin sucursal, la org entera |
| `created_after` | ISO 8601. El producto o alguna de sus variantes vivas se dio de alta desde esa fecha (sin zona = UTC) |

| Método | Ruta | Qué hace | Gating |
|---|---|---|---|
| GET | /facets | `{"sizes": [...], "colors": [...]}`: tallas (orden de escala: CH, M, G…, luego números) y colores de las variantes vivas del catálogo visible, cada uno una vez. Opciones de los filtros de `/products` | auth+org (scope de `query_visible_products`, con archivados para admin) |

---

## CRM / Clientes · `/api/customers`
`GET /stats · /cobranza · / · /{id}` · `POST / · PUT/DELETE /{id}` · `GET /{id}/statement · /{id}/unpaid-documents · /{id}/pdf-statement` · `POST /{id}/pay` · `POST /{id}/deuda-anterior · DELETE /{id}/deuda-anterior/{entry_id}`. Crédito + estado de cuenta. Tenant-scoped correcto.

Auditoría del crédito (2026-10-28, `docs/AUDITORIA-CRM-CREDITO-2026-10-28.md`): la regla de cuánto debe un ticket vive en `app/modules/customers/services.py`. `POST /{id}/pay` con `sales_document_id` aplica todo a ese ticket y responde 422 si excede lo que **ese ticket** debe; sin ticket (abono libre) reparte del más viejo al más nuevo, un asiento por ticket, cada ticket cubierto pasa a PAID y lo que sobra queda a favor (asiento sin ticket). `/{id}/unpaid-documents` lee el saldo del ledger y excluye cancelados y devueltos por completo. Fiar: `POST /api/sales/` con `customer_id` acepta pagos parciales (lo que falta se carga al cliente y `has_credit` se enciende solo); sin cliente, un pago parcial sigue siendo 422. `DELETE /api/sales/{id}` revierte lo que ese ticket cargó. Una devolución aprobada sobre una venta fiada baja primero la deuda y solo entrega el excedente.

**Cobranza (2026-10-31, spec `docs/superpowers/specs/2026-10-29-crm-cobranza-design.md`).**
- `GET /api/customers/cobranza` (solo `HQ_ROLES` de `metricas_ventas`: ADMINISTRADOR, GERENTE, DUEÑO, y SUPERADMIN; los demás 403) — cuentas por cobrar. Parámetros: `branch_id` (solo lo respetan ADMINISTRADOR, DUEÑO y SUPERADMIN; al GERENTE se le impone la suya —403 sin sucursal—, igual que `/inicio`, para que la tarjeta Por cobrar y esta lista cuadren), `bucket` (`current|31_60|61_90|91_plus`, otro valor 422), `search` (nombre/teléfono), `skip`, `limit` (1..200, default 50), `order` (`saldo` default | `antiguedad`). Responde `{resumen{por_cobrar, vencido_30, clientes, a_favor}, total, items[{id, name, phone, balance, cargo_mas_viejo, dias, ultimo_abono, branch_id, branch_name, tickets_abiertos, antiguedad{current, 31_60, 61_90, 91_plus}}]}`. Solo entran clientes con saldo deudor; el saldo a favor suma aparte en `a_favor` y no resta de `por_cobrar`; `total` es el número de clientes tras filtrar (antes de paginar). La antigüedad aplica los asientos ligados a un ticket (reversiones, `ABONO A TICKET`) al cargo de su propio documento y solo los abonos libres corren FIFO sobre lo que quede; esa misma regla alimenta también `/api/reports/aging-report`, cuyos cubos cambiaron en consecuencia.
- `POST /api/customers/{id}/pay` responde `AbonoResponse`: `entries[]` (asientos), `customer_balance_before/after`, `applied[{sales_document_id, folio, amount, paid_in_full}]` (`paid_in_full` sale de lo que el ticket todavía debe, no del estado del documento), `unapplied` (saldo a favor que quedó sin ticket), `payment_id`, `method`, `reference`, `received_at`. Un abono en efectivo sin sucursal (rol de oficina sin `branch_id`) se rechaza con 422 «Para recibir efectivo elige una sucursal con caja abierta; tarjeta y transferencia sí se pueden registrar»; con sucursal pero sin caja abierta sigue el 409 de siempre. Cada asiento que escribe `aplicar_abono` termina en ` [AB-XXXXXXXX]`, el folio del recibo.
- **Deuda anterior** (2026-11-04): `POST /api/customers/{id}/deuda-anterior` `{amount > 0, fecha (no futura), nota?}` carga lo que la clienta ya debía antes del sistema (la libreta) como asiento **sin ticket** `Deuda anterior[: nota]` fechado el día de la deuda (mediodía de México); responde `{entry, customer_balance}`. No es venta: `fiado`, la venta neta y el corte solo leen asientos ligados a un ticket. El abono libre la cubre **antes** que los tickets (asiento `ABONO A DEUDA ANTERIOR: …`) y `AbonoResponse.deuda_anterior` dice cuánto; `unapplied` ya no lo cuenta como saldo a favor. `DELETE /{id}/deuda-anterior/{entry_id}` la borra (404 si el asiento no es deuda anterior, 409 si después llegó un abono sin ticket). Ambos solo dueño/administrador/SUPERADMIN (`require_admin_or_owner`) y dejan rastro en `platform_audit_log` (`CUSTOMER_DEUDA_ANTERIOR_CREATE/DELETE`).
- `POST /api/printer/print-abono/{payment_id}` — recibo del abono (`RECIBO DE ABONO`, folio `AB-{payment_id[:8].upper()}`): `{status, job_id, content_base64, printer_target}`, mismo contrato que el ticket (el agente local imprime). 404 si el pago no es un abono de cliente o es de otra org; 403 salvo rol de oficina o quien cobró el abono. Reimprimir es volver a llamar (sin PIN) y reproduce el recibo original: saldos reconstruidos deshaciendo los asientos posteriores al abono, «Le atendió» = quien registró el abono y sucursal = la de la caja que lo recibió (cae al usuario/sucursal actual si faltan); solo las marcas «liquidado» de cada ticket reflejan la deuda al momento de imprimir.

## Cotizaciones · `/api/quotes` `[module:quotes]`
`POST / · GET / · GET/PUT/DELETE /{id}` · `GET /{id}/pdf` · **`POST /{id}/convert-to-sale`** (crea venta PAID; ⚠️ **no** emite el evento outbox → no dispara consumo de insumos/mesa) · `GET /stats/kpi`.

## Devoluciones · `/api/returns`
**Ámbito (2026-12-11, hueco 21):** ADMINISTRADOR/DUEÑO/SUPERADMIN, toda la organización; GERENTE, caja y demás, solo su sucursal: `GET /` y `/stats` filtran por ella (ignoran `branch_id`), y `GET /{id}`, `approve`, `reject` y `autorizar` de otra sucursal → 404; el PIN de un gerente de otra sucursal en `autorizar` cuenta como `PIN_INCORRECTO`. `POST /` y `POST /{id}/autorizar` exigen rol de caja (`require_rol_de_caja`; SOPORTE_OPERATIVO → 403). `GET /stats` · `POST /` crear PENDING (usuarios de sucursal solo sobre ventas de su sucursal, si no 404; **CAJERO/VENDEDOR** (2026-11-24) solo dentro del plazo de la tienda `organization.dias_ventas_caja`, si no 403; reembolso por el método con que se pagó, si no 400; efectivo exige turno abierto, si no 409; `reason_code` de catálogo opcional; se **aprueba sola** si el total ≤ `organization.devolucion_libre_hasta` (`autorizacion=POLITICA`), si no queda PENDING; el GERENTE devuelve cualquier fecha) · `GET /motivos` catálogo · `GET /sale/{id}/piezas` vendido/devuelto/en trámite/disponible por pieza, métodos de reembolso, pendiente y monto libre · `POST /{id}/autorizar` `{pin}` aprueba una pendiente con el PIN de un gerente en la caja (`autorizacion=PIN`; 403 `PIN_INCORRECTO`, 423 tras 3 intentos, mismo contador que la reimpresión) · comprobante: `POST /api/printer/print-return/{id}` · `GET /sale/{id} · / · /{id}` (`/` acepta `start_date`/`end_date` `YYYY-MM-DD` en día de México, una sola fecha = ese día, rango invertido = 422, `branch_id` para roles de oficina y `status`; sin fechas, todo el historial: la pantalla pondrá el rango en la Fase 3) · `POST /{id}/approve` (force p/ refunds >$10k; 409 si caja cerrada) · `POST /{id}/reject`. Approve/reject `[ADMIN/DUEÑO/GERENTE]`. **Vale y cambio (2026-11-24):** `POST /` acepta `destino` = `DINERO` (omisión) \| `VALE` \| `CAMBIO`; con vale/cambio `refund_method` queda en `OTHER`, no sale efectivo y al aprobar se emite un vale (`vale` en la respuesta: `code`, `balance`). Un ticket pagado por completo con vale solo se devuelve a vale desde la caja (400 si pide dinero).

### Vales de tienda — `/api/vales` (`app/routers/vales.py`, 2026-11-24)
`GET /{codigo}` saldo, estado y movimientos de un vale de la organización (404 si no existe; cualquier rol de tienda) · `GET /` lista de toda la organización con `estado`/`customer_id`/`q` (código o nombre del cliente)/`branch_id` (sucursal que lo emitió)/`start_date`/`end_date` (día de México de la emisión)/`skip`/`limit` ≤ 200; cada fila trae `branch_name` (CAJERO/VENDEDOR → 403) · `POST /{id}/cancelar` `[ADMIN/DUEÑO]` anula el saldo. **Cobro:** en `POST /api/sales/` el vale viaja como pago `{method: "OTHER", amount, reference: "VALE:<código>"}`; `app/services/vales.py::aplicar_vales_en_venta` le baja el saldo dentro de la transacción de `create_sale` (400 si no existe, está cancelado o no alcanza). Cancelar la venta (`DELETE /api/sales/{id}`) restituye el saldo.

### CRM de clientes — `/api/customers` (`app/modules/customers/router_crm.py`, 2026-11-24; se monta antes del router de clientes)
`GET /campos` campos propios activos · `POST /campos`, `PUT /campos/{id}`, `DELETE /campos/{id}` `[ADMIN/DUEÑO]` (tope 10 activos; tipos TEXTO, NUMERO, FECHA, LISTA, SI_NO) · `GET /seguimiento` (`estado` PENDIENTE\|HECHO\|TODOS, `customer_id`, `hasta`; la caja ve los de su sucursal y los suyos) · `POST /seguimiento` · `POST /seguimiento/{id}/hecho` `{resultado}` · `DELETE /seguimiento/{id}` · `GET /{id}/ficha` ficha 360 (datos, saldo, crédito disponible, compras, lo que más compra, vales, seguimiento; a CAJERO/VENDEDOR sin acumulados y solo compras de su sucursal en el plazo de la tienda). `POST /` y `PUT /{id}` aceptan `tipo` (MENUDEO\|MAYOREO), `birthday`, `company` y `campos`; desde la caja el alta solo toma nombre, teléfono, correo y nota (lo demás se ignora) y editar otra cosa da 403.

## Compras · `/api/purchases` `[module:purchasing]`
`GET /stats · / · /{id}` · `POST /` crear PO · `PATCH /{id}/status` · `POST /{id}/receive` (stock + costo promedio + Movement) · `DELETE /{id}`.

## Gastos · `/api/expenses` `[module:finance]`
`GET /stats · /categories · /` · `POST /` · `DELETE /{id}`.

## RRHH · `/api/hr`
`GET/PUT /employees/me` (self-service) · CRUD `/employees[/{id}]` `[module:hr]` · `POST /employees/{id}/assign` `[module:hr]` · `POST /attendance/check-in|check-out` · `GET /attendance/report` `[module:hr]`. `/employees/me` y la asistencia propia no piden módulo. (⚠️ sin gate de rol admin.)

## Reportes · `/api/reports`
| Ruta | Qué hace |
|---|---|
| /daily-summary · /dashboard · /sales-by-hour | **CAJERO → 403** («Los totales del día no están disponibles para la cajera.»; ninguna pantalla suya los llama). Ventas del día / KPIs+charts+alerts / por hora. `low_stock` de `/dashboard` marca existencia ≤ `organization.umbral_poca_existencia` (3 si no está capturado; antes 5 fijo, SP6). `/daily-summary`: `total_revenue` es venta **neta** (cobradas − devoluciones aprobadas del día, `app/services/metricas_ventas.py`); trae `gross_revenue`, `returns_total`, `returns_count`; `payments` resta el vuelto y lo devuelto por método. Ámbito: roles de oficina sin `branch_id` = toda la org. **Ámbito único desde 2026-12-11** (`metricas_ventas.ambito_con_eleccion`, también en `/by-waiter` y `/export/csv`): ADMINISTRADOR/DUEÑO/SUPERADMIN sin `branch_id` (o 0) = toda la org, con `branch_id` = esa sucursal (de otra organización: **404**); GERENTE y los demás roles, siempre su sucursal (el parámetro se ignora; sin sucursal asignada, cero filas). Antes `/daily-summary` y `/sales-by-hour` dejaban al gerente ver la organización o cualquier sucursal. Desde 2026-10-23 `/dashboard` y `/sales-by-hour` también usan `metricas_ventas.py`: `kpis.sales` es venta **neta**, nuevos `kpis.returns`/`returns_count`/`prev_returns`/`gross_sales`; `charts.trend` agrupa por día de México; `charts.hourly` y `sales-by-hour.hourly` traen las 24 horas; `charts.payments` es `{método: {total, count}}` neto de vuelto y devoluciones. Ámbito de `/dashboard`: ADMINISTRADOR/DUEÑO sin `branch_id` = toda la org (antes, la del usuario); GERENTE: siempre su sucursal (ignora `branch_id`, como la lista de ventas); una sola fecha = ese día y rango invertido = 422. `/sales-by-hour`: roles de oficina sin `branch_id` = toda la org. Fase 2 (2026-10-24): `kpis.gross_profit`/`prev_gross_profit`/`sales_without_cost`/`sales_with_cost` (**ojo:** `gross_profit` de `/dashboard` es solo sobre renglones con costo, mientras que el de `/daily-summary` es el contrato A-8 que suma lo sin costo con costo 0; no son comparables. `sales_with_cost` = importe bruto de los renglones con costo, la base de la utilidad; utilidad bruta solo sobre renglones con costo y neta de devoluciones por el costo de la variante; `null` para roles sin costos, p. ej. GERENTE) y `top_products[]` trae hasta 10 con `total` (importe). |
| /command-center/stats | **CAJERO → 403** (mismo detail). Desde 2026-11-17: ADMINISTRADOR, DUEÑO y SUPERADMIN ven toda la org; **GERENTE solo su sucursal** (totales, canceladas, `branches`); VENDEDOR, SOPORTE_OPERATIVO y demás roles de piso → 403. Mission control multi-sucursal (agregado, sin N+1). `branches[].critical_stock` y `alerts` usan el mismo umbral de la empresa (`app/services/existencias.py::umbral_poca_existencia`). Desde 2026-10-23 `global.total_sales` y `branches[].total_sales` son venta **neta** (cobradas − devoluciones aprobadas), `returns_total` es lo devuelto y `hourly_distribution` trae las 24 horas (`metricas_ventas.py`) |
| (cajera, 2026-11-17) | Fugas cerradas (`fix/fugas-cajera`). **Todo este renglón rige solo con `organization.conteo_ciego` encendido** (`app/services/ventas_cajero.py::cajera_a_ciegas`); con el conteo ciego apagado la cajera recibe lo mismo que antes. `/api/branch/dashboard` con el turno abierto manda `null` en `sales_total`, `avg_ticket`, `returns_total`, `goal_progress_pct` y `payment_methods` (se queda el conteo de tickets), su respaldo "cerrado hoy" es solo su propio turno y sin alerta `cash_variance`; `/api/cash/summary` con su turno abierto manda `null` en esperado, ventas totales, efectivo, reembolsos, totales de entradas/salidas y conciliación (tarjeta, transferencia y las listas se quedan), y con `session_id` solo sus turnos de hoy (si no, 404); `/api/cash/history` solo sus turnos de hoy; `/api/cash/{id}/pdf`, `/api/cash/{id}/ticket` y `POST /api/printer/print-cash-cut` solo sus turnos de hoy (si no, 404) y con el turno abierto 409 (el corte se imprime al cerrar); `/api/cash/{id}/audit-log` ya era 403 para ella. |
| (regla de venta, 2026-10-31) | Desde la cobranza, `metricas_ventas.py` reconoce como venta lo **cobrado y lo fiado**: `filtro_venta_reconocida` (`app/services/cash_reconciliation.py`) = PAID/REFUNDED_* **o** ticket (`INVOICE`) PENDING con cliente; un PENDING sin cliente y las cotizaciones/pedidos PENDING no cuentan. La fiada cuenta el día que sale la mercancía y los abonos posteriores son cobranza, no venta: `neta = cobrado_en_ventas + fiado − devuelto_de_ventas_no_fiadas`. `/dashboard` suma `kpis.credit_sales` (lo que quedó fiado en el periodo), `kpis.collections` (abonos recibidos) y `kpis.prev_credit_sales`. |
| **/by-waiter** | Ventas + **propinas** por mesero (`coalesce(server_user_id, seller_id)`). Ámbito de `/dashboard` (2026-12-11): el GERENTE ya no elige sucursal ni ve la org; un rol de piso sin sucursal ya no ve la org |
| /audit/discrepancies · /aging-report · /product/{id} · /export/csv | `/export/csv`: **CAJERO → 403** (mismo detail que `/daily-summary`). Arqueos / antigüedad de saldos (desde 2026-10-28 FIFO: los cubos suman lo que el cliente debe hoy, no todos sus cargos históricos; desde 2026-12-11 solo `HQ_ROLES` y SUPERADMIN —los demás **403**— y el GERENTE solo los clientes de su sucursal, la de su última venta, como `/customers/cobranza`) / analítica de producto (2026-12-11: CAJERO/VENDEDOR **403**; GERENTE y demás, lo vendido en su sucursal; ADMINISTRADOR/DUEÑO/SUPERADMIN, la org) / CSV (ámbito de `/dashboard`; la sección de existencias bajas sigue la sucursal del ámbito) (su sección "Alertas Stock Bajo" usa el umbral de la empresa, SP6; igual que `products/stats/catalog-kpis.threshold`, `branch-kpis.low_stock` y el filtro `stock_status` de `products/hq-inventory`) |
| **/valor-inventario** `?branch_id=&agrupar=sucursal\|departamento\|marca&department_id=` | Valor de la tienda (2026-10): `totales {piezas, skus, valor_venta, valor_costo, piezas_sin_costo, skus_sin_costo}` + `grupos[]` ordenados por `valor_venta`. Σ existencia × precio (completo) y Σ existencia × costo **solo de variantes con costo > 0**; costo NULL/0 cuenta como "sin costo". Sin borrados (`deleted_at`), sin existencias ≤ 0; sin `branch_id` el alcance por defecto son las sucursales con `is_active AND can_sell`; un `branch_id` explícito mira esa sucursal aunque esté cerrada, y uno de otra org devuelve 404. ADMIN/DUEÑO/SUPERADMIN ven todo; GERENTE recibe siempre su sucursal (ignora `branch_id`) con `valor_costo: null` (`ve_costo: false`) y sin sucursal asignada da 403; demás roles (CAJERO) 403. Vive en `app/routers/reports_valuacion.py`. Sin instantánea diaria (v1 calcula en vivo). `department_id` (UUID) acota totales y grupos a un departamento (la pantalla lo usa para repartir las marcas de un departamento); de otra org → 404; la respuesta lo devuelve en `department_id` (null si no se pidió). |
| **/inicio** `?branch_id=&completo=false&dias_sin_movimiento=30` (alias `/inicio-basico`) | Inicio del dueño (modo básico 2026-10 + SP6), una sola llamada: `hoy`/`ayer`/`semana` `{desde, hasta, total, devuelto, tickets}` (`total` neto de devoluciones aprobadas; 7 días incluido hoy), `por_metodo_hoy` (sin vuelto, netos de devoluciones), `top_semana[]` (máx. 5 por piezas), `poca_existencia {umbral, productos[]}` (existencia por variante ≤ `organization.umbral_poca_existencia` o 3, máx. 10, activos y no borrados; sin `branch_id` solo sucursales activas que venden) y `corte {estado: abierto\|cerrado\|sin_turno, cajera, abierto_en, cerrado_en, efectivo_esperado, efectivo_contado}`. Con **`completo=true`** suma: `sin_movimiento {dias, productos[{variant_id, nombre, sku, existencia, importe_venta}]}` (existencia > 0 y sin renglón de venta válida en `dias` días, 1..365, máx. 10 por importe), `pendientes {devoluciones (PENDING), turnos_abiertos (OPEN > 24 h), diferencias_caja[] (cortes de 7 días con diferencia recalculada ≠ 0, máx. 10)}`, `sucursales[]` (`null` con una sola que vende o al pedir `branch_id`; `{branch_id, nombre, ventas_hoy, devuelto_hoy, tickets_hoy, corte, poca_existencia}`) y `utilidad_bruta_hoy` (solo renglones con costo; `null` para el gerente) `venta_sin_costo_hoy` (lo vendido hoy sin costo) y `venta_con_costo_hoy` (importe bruto de los renglones con costo: la base de `utilidad_bruta_hoy`, la misma de `kpis.sales_with_cost` de Reportes; `null` para el gerente). Fase 2 (2026-10-24), también solo con `completo=true`: `tendencia {dias[7]{fecha, neta, tickets}, anterior[7]}` (hoy y 6 anteriores / los 7 previos, netos, día de México), `por_hora_hoy[24]{hora, neta, tickets}` (hora de México, el frontend recorta la ventana) y `utilidad_bruta_ayer` (`null` para el gerente). Sin `completo` esos nueve campos (`sin_movimiento`, `pendientes`, `sucursales`, `utilidad_bruta_hoy`, `venta_sin_costo_hoy`, `venta_con_costo_hoy`, `tendencia`, `por_hora_hoy`, `utilidad_bruta_ayer`) van en `null` y no se consultan. Cobranza (2026-10-31): `hoy`/`ayer`/`semana` traen además `fiado` (lo que quedó a cuenta en esas ventas) y `cobranza` (abonos recibidos), y cada `sucursales[]` trae `fiado_hoy`. Solo con `completo=true`, rol de oficina (ADMIN/GERENTE/DUEÑO/SUPERADMIN) y módulo `crm` encendido, suma `por_cobrar {total, vencido_30, clientes}` (cuentas por cobrar de la sucursal pedida o de la org; `vencido_30` = cubos 31_60 + 61_90 + 91_plus); si no, `null`. ADMIN/DUEÑO/SUPERADMIN: org o sucursal pedida (404 si es de otra org); GERENTE: siempre la suya; demás 403. Vive en `app/routers/reports_inicio.py`. |

## Impresora · `/api/printer`
`POST /test-print · /print-ticket · /reprint-ticket/{id} · /reprint-refunded/{id} · /print-cash-cut · /print-abono/{payment_id}` · `GET /printers · /download-agent`. Genera ESC/POS base64 (el agente local imprime, no el server). Registra `PrintJob`. `reprint-ticket`/`reprint-refunded` aceptan `pin` (2026-09-19): si la venta no es propia-y-reciente, primero prueban el PIN de reimpresión de un supervisor (`users.reprint_pin_hash`) y si no, su contraseña.

`POST /print-cash-cut` acepta `open_drawer` (por omisión `false`): solo el cierre de turno lo manda, y `branch.open_drawer_on_print` manda sobre él. `POST /drawer-opened` `{printer_name?}` → 204: registra `DRAWER_OPENED_MANUAL` en `cash_audit_log` con la caja abierta del usuario; la apertura la hace el agente local (2026-11-06).

`GET /download-agent?platform=windows|linux|mac` — redirige (302) al repositorio del
agente, <https://github.com/Ecamposg95/Atlas-Print-Agent> (ZIP de `main`; dentro,
`legacy/print_agent/` trae los launchers e instaladores de autoarranque). El agente ya no
vive en este repo (2026-09-22). `ATLAS_PRINT_AGENT_URL` sobreescribe el destino y admite
`{platform}` para cuando el repo publique un ZIP por plataforma. Runbook de
autoarranque en `docs/superpowers/runbooks/print-agent-autostart.md`.

## Canal Tienda en línea (`/api/channel/v1`) `[module:tienda_en_linea]`

API para que una tienda web externa (eleven.boutique) sincronice el catálogo publicado de una
organización (lectura, scope `catalog:read`) y devuelva clics y prospectos (`POST /leads`, scope
`leads:write`, abajo). No usa JWT: autentica con una llave de servidor con scope
`catalog:read` (`Authorization: Bearer atlas_xxxxxxxx_...` o `X-Api-Key`). Sin llave válida 401, sin
scope 403, módulo apagado 404, más de 120 llamadas/min por llave 429. Sin CORS: se llama desde el
servidor de la web, nunca desde el navegador. Nunca expone precios, costos, existencias, códigos de
barras ni proveedores.

Paginación común: `?updated_since=<ISO8601>&cursor=<opaco>&limit=<1..200, def 100>`. Orden
`(updated_at, id)`. Respuesta `{ "items": [...], "next_cursor": str|null, "server_time": ISO8601 }`;
`server_time` se toma **antes** de consultar. Siguiente `updated_since` = último `server_time` **− 10
minutos** (deduplica por id): `updated_at`/`changed_at` se sellan en Python antes del commit, y una
transacción larga (publicación masiva, recálculo al activar el módulo, un cobro esperando un lock)
puede confirmar filas con sello anterior a tu último `server_time`. Además, una carga completa
nocturna (sin `updated_since`). `updated_since` va en UTC con `Z` (`2026-11-14T10:00:00Z`) o con el
`+` codificado (`%2B00:00`): un `+` sin codificar llega como espacio → 422. `limit` fuera de
rango → 422; `cursor` inválido → 400.

| Endpoint | Item |
|---|---|
| `GET /brands` | `{id, name, logo_url, is_premium, updated_at, deleted}` |
| `GET /departments` | `{id, name, parent_id, updated_at, deleted}` |
| `GET /products` | publicado: `{id, name, description, brand_id, department_id, gender, model, material, available, images:[{url, alt, position, is_primary}], variants:[{id, sku, color, size, available}], updated_at, web_published_at, deleted:false}` |
| `GET /products/{id}` | mismo shape; 404 si no es de la org o nunca se publicó |
| `GET /availability` | `{product_id, variant_id, available, changed_at}` (orden `changed_at, variant_id`; solo productos alguna vez publicados) |

**Bajas:** sin `updated_since` (carga inicial) solo salen publicados. Con `updated_since`, un
producto que alguna vez se publicó y ya no (despublicado, inactivo, borrado o no aprobado) llega
como `{id, updated_at, deleted: true}`. Nunca publicados no existen para el canal.

**Marcas y departamentos:** se borran en duro, así que `/brands` y `/departments` nunca devuelven
`deleted: true`. Son catálogos chicos: en cada sincronización bájalos completos (sin
`updated_since`) y descarta los ids que ya no vengan.

```bash
KEY=atlas_xxxxxxxx_xxxxxxxxxxxxxxxxxxxxxxxx   # placeholder: la llave real se entrega por canal seguro
curl -H "Authorization: Bearer $KEY" "https://app.atlasone.com.mx/api/channel/v1/brands"
curl -H "Authorization: Bearer $KEY" "https://app.atlasone.com.mx/api/channel/v1/departments"
curl -H "Authorization: Bearer $KEY" "https://app.atlasone.com.mx/api/channel/v1/products?limit=100"
curl -H "Authorization: Bearer $KEY" "https://app.atlasone.com.mx/api/channel/v1/products?updated_since=2026-11-14T10:00:00Z&cursor=<next_cursor>"
curl -H "Authorization: Bearer $KEY" "https://app.atlasone.com.mx/api/channel/v1/products/<uuid>"
curl -H "Authorization: Bearer $KEY" "https://app.atlasone.com.mx/api/channel/v1/availability?updated_since=2026-11-14T10:00:00Z"
```

```json
{ "items": [
    { "id": "b1f0…", "name": "Bolsa hobo", "description": null, "brand_id": "9c2e…",
      "department_id": "41aa…", "gender": "MUJER", "model": null, "material": "Piel",
      "available": true,
      "images": [{ "url": "https://…/1.jpg", "alt": null, "position": 0, "is_primary": true }],
      "variants": [{ "id": "7d3c…", "sku": "BOL-001", "color": "Negro", "size": null, "available": true }],
      "updated_at": "2026-11-14T10:05:00Z", "web_published_at": "2026-11-13T18:00:00Z", "deleted": false },
    { "id": "c0de…", "updated_at": "2026-11-14T10:06:00Z", "deleted": true } ],
  "next_cursor": null, "server_time": "2026-11-14T10:07:00Z" }
```

### `POST /api/channel/v1/leads` — clics y prospectos de la web (scope `leads:write`)

Misma llave, mismo tope de 120/min y mismo 404 con el módulo apagado que la lectura; una llave sin
`leads:write` → 403. La web lo llama desde su servidor (el cron `sync` de eleven.boutique manda hasta
100 por corrida).

- **Header `Idempotency-Key` obligatorio** (1..200 caracteres; falta → 422). Repetir la clave devuelve
  la respuesta guardada sin volver a contar; las claves se guardan 7 días por organización. Dos
  peticiones simultáneas con la misma clave: gana una y la otra recibe su misma respuesta.
- **Cuerpo:**

| Campo | Tipo | Notas |
|---|---|---|
| `source` | `web_whatsapp_click` \| `web_selection` \| `web_form` | obligatorio |
| `product_ids` | `[uuid]`, máx. 50 | ids de `GET /products`; duplicados se cuentan una vez; los de otra org o inexistentes se ignoran en silencio (no reintentar) |
| `line` | `general` \| `boutique` | opcional (casa premium vs línea Boutique) |
| `name` | str ≤ 120 | opcional |
| `phone` | str ≤ 30 | opcional; se normaliza a los últimos 10 dígitos; con menos de 10 dígitos cuenta como sin teléfono |
| `email` | str ≤ 200 | opcional |
| `utm` | `{source, medium, campaign}` ≤ 100 c/u | opcional; otra clave → 422 |
| `occurred_at` | ISO 8601 | opcional (def. ahora); más de 7 días atrás o más de 1 día adelante → 422 |

- **Respuesta:** sin teléfono válido → **202** `{"recorded": "metric"}` (solo suma la métrica anónima
  por pieza y día de México en `channel_product_metrics`). Con teléfono → **201** `{"lead_id": uuid}`:
  crea un prospecto en `channel_leads` (`status: "nuevo"`, ligado a un cliente existente de la org si
  su teléfono normalizado coincide) y también suma la métrica.

```bash
curl -X POST -H "Authorization: Bearer $KEY" -H "Idempotency-Key: sel-2026-11-17-abc123" \
  -H "Content-Type: application/json" https://app.atlasone.com.mx/api/channel/v1/leads \
  -d '{"source":"web_selection","product_ids":["b1f0…"],"line":"boutique","name":"Ana","phone":"+52 55 1234 5678"}'
# 201 {"lead_id":"…"}
```

### Lado Atlas ONE (JWT, solo admin/dueño)

- `GET /api/canal/config` → `{activo, sucursales_web, sucursales:[{id, name, can_sell}]}`; con el
  módulo apagado `{activo:false, …}`. `PUT /api/canal/config` `{sucursales_web: [ids] | null}`
  (`null` = todas las que venden): fija qué sucursales cuentan para «disponible» y recalcula la
  disponibilidad; sucursal ajena → 422, módulo apagado → 404.
- `GET /api/reports/tienda-en-linea?desde=YYYY-MM-DD&hasta=YYYY-MM-DD` →
  `{piezas: [{product_id, name, consultas}] (top 10), prospectos}` (días de México); 403 a quien no es
  admin, 404 con el módulo apagado, `hasta < desde` → 422.

## API del agente (`/api/agente/v1`)

Para que un agente externo (Atlas Cortex) administre **una** organización con confirmación humana de
su lado. No usa JWT: autentica con una llave de servidor (`Authorization: Bearer atlas_...` o
`X-Api-Key`), igual que el canal pero **sin** exigir el módulo `tienda_en_linea` y con scopes propios.
La organización es siempre la de la llave: ninguna ruta acepta `organization_id`. Sin llave válida
401, sin scope 403, más de 120 llamadas/min por llave 429. Las llaves las emite el SUPERADMIN en
`/api/platform/api-keys`.

| Endpoint | Scope | Respuesta |
|---|---|---|
| `GET /sucursales` | `admin:read` | `[{id, nombre, tipo, vende, activa, es_matriz}]` |
| `GET /usuarios` | `admin:read` | `[{id, usuario, nombre, rol, sucursal_id, activo}]` (nunca contraseñas ni PIN) |
| `POST /sucursales` | `branches:write` | `{simulacion, sucursal:{...}, hereda_catalogo, variantes}` |

`POST /sucursales` recibe `{nombre, tipo?: HQ|STORE|WAREHOUSE|OFFICE (def STORE), vende?, heredar_catalogo?, simular?}`
y aplica las mismas reglas que `POST /api/branches/` (una sola matriz, bodega y oficina no venden,
tope del plan → 403). Con `simular: true` valida y responde lo que se crearía (`sucursal.id` nulo)
sin guardar. Sin `simular` exige el encabezado `Idempotency-Key` (≤ 200 caracteres; 400 si falta):
repetir la misma clave con la misma llave devuelve el primer resultado sin crear otra sucursal, y
con otros datos da 409. Cada alta queda en `platform_audit_log` como `AGENTE_CREATE_BRANCH`, con el
id y el prefijo de la llave (sin usuario actor).

## Etiquetas · `/api/labels` `[module:labels]`
`GET /candidates` (filtros `search`, `department_id`, `brand_id`, `gender`, `only_with_stock`, `product_id`, `created_after` ISO 8601 = solo tallas dadas de alta desde ese instante; la pantalla manda la medianoche local; `carga_id` = solo las variantes que recibieron piezas de esa carga —movimientos con `reference="carga:<id>"`— y `copies_default` y `piezas_carga` salen de lo que entró, no de la existencia) devuelve una fila por variante visible con sus campos de etiqueta, `created_at` (alta de la talla, UTC) y `copies_default` = existencia (admin/dueño suman la organización, el resto su sucursal; tope 99). Las no imprimibles NO se esconden: llegan con `printable:false` y su `reason`. `POST /preview` (`{variant_id}` o datos sueltos) devuelve el layout en dots sobre un lienzo 408×200 —`elements` con textos y el código de barras en `bits`— más el ZPL crudo, para que la pantalla dibuje exactamente lo que va a salir. `POST /jobs` (`{items:[{variant_id, copies}]}`, copias 1..99, tope de 500 etiquetas por lote) devuelve `{content_base64, labels, skipped}`; un renglón sin código de barras cae en `skipped` sin tumbar el trabajo. `GET /test` da la etiqueta de calibración. **El server no imprime**: entrega ZPL en base64 y el navegador lo manda al agente local (`POST https://localhost:9100/print`), igual que el ticket. El layout está portado byte a byte de `atlas_labels/` del repositorio del agente (51 × 25 mm a 203 dpi, Zebra GX420t) y un test lo congela contra un literal. **Tamaño del rollo** (`formato`: `51x25` por omisión | `51x51`): viaja en el cuerpo de `/preview` y `/jobs` y como query en `/test`; `51x51` es un lienzo de 408×406 con los mismos datos más grandes (nombre en dos renglones, código a módulo 3, precio grande) para el rollo cuadrado de Chetumal. Lo elige cada computadora en la pantalla (localStorage `atlas_labels_formato`), como la cola; un formato desconocido es 422. **Papel libre** (centro de impresión, 2026-12-11): `/preview` y `/jobs` aceptan `papel` (`ancho_mm`, `alto_mm`, `dpi` 203|300, `medio`, `dx`, `dy`, `tono`, `velocidad`) y, sin él, usan el de la impresora de etiquetas de la computadora (`X-Device-ID`); orden y garantías en [`impresion/centro-de-impresion.md`](impresion/centro-de-impresion.md). La respuesta de `/preview` trae `papel` y `descripcion`, y `formato` es la plantilla usada o `null`. Una variante que no cabe en el papel cae en `skipped`. `POST /calibracion` (`{herramienta: prueba|alineacion|guardar_en_impresora, papel?}`) devuelve el ZPL en base64.

## Centro de impresión · `/api/impresion`
`GET`/`PUT /estacion` (la de esta computadora, por `X-Device-ID` UUID; cualquier usuario), `GET /estaciones` y `PUT`/`DELETE /estaciones/{id}` (admin/dueño: toda la org; gerente: su sucursal, ajenas → 404; cajero → 403). Detalle: [`impresion/centro-de-impresion.md`](impresion/centro-de-impresion.md).

## Cargar mercancía · `/api/cargas` `[module:ai]` (gate estricto: ni ADMIN/DUEÑO lo saltan)
Subir, leer, contestar dudas y descartar: roles de oficina; **autorizar solo ADMINISTRADOR/DUEÑO**. Decimales viajan como string (`"1500.00"`); errores `{"detail": "<frase en español>"}`. Todo filtra `organization_id`; una carga de otra org da 404. Guía de operación: [`ai/cargar-mercancia.md`](ai/cargar-mercancia.md).

| Método y ruta | Entrada | Respuesta |
|---|---|---|
| `POST /api/cargas` | multipart: `archivo`, `proposito` (`entrada`\|`migracion`), `sucursal_id?` | 202 `{id, folio, estado}`; 413 si pasa de 20 MB; 415 tipo no soportado (pdf, xlsx, csv); 503 sin `ANTHROPIC_API_KEY` (no se crea la carga) |
| `GET /api/cargas` | — | `[CargaResumen]`, la más reciente primero |
| `GET /api/cargas/{id}` | — | `CargaDetalle`: `carga`, `contadores` por clase, `dudas`, `grupos` (renglones del plan, cada uno con `descripcion` original y `origen`), `cambios`, `ultimos_conteos`, `puede_autorizar` |
| `POST /api/cargas/{id}/respuestas` | `{texto}` (≤ 4000) | `{cambio, rechazos}`: la IA traduce el texto a operaciones, el código las valida y recalcula; `rechazos` = lo que no entendió (también un precio, costo o cantidad que no escribió); 422 si la respuesta del modelo se cortó ("contesta en partes") |
| `POST /api/cargas/{id}/dudas/{numero}` | `{opcion, valor?}` | `{cambio, rechazos}`; botón = clave de la opción; respuesta escrita (solo dudas con `acepta_texto`) = `{opcion: "", valor}` |
| `POST /api/cargas/{id}/cambios/{cambio_id}/deshacer` | — | `CargaDetalle` |
| `POST /api/cargas/{id}/reintentar` | — | `{id, folio, estado}`; relee si falló la lectura (con un intento nuevo), regresa al plan si falló la aplicación; **409** si la carga ya se aplicó alguna vez (`aplicada_at`) |
| `POST /api/cargas/{id}/autorizar` | — | `ResumenAplicacion` (`productos_nuevos`, `variantes_nuevas`, `piezas`, `valor_costo`, `etiquetas`); **403** si no es ADMINISTRADOR/DUEÑO, **409** con dudas abiertas |
| `POST /api/cargas/{id}/descartar` | — | `{id, folio, estado}` |
| `GET /api/cargas/{id}/etiquetas` | — | `[Etiqueta]` (marca, producto, sku, talla, barcode, piezas, precio) |

Estados: `leyendo` → `plan` → `aplicando` → `aplicada`; también `error` y `descartada`. Clases de renglón: `EXISTE`, `SUMA`, `NUEVO`, `YA_CARGADO`, `IGNORADO`; los `YA_CARGADO` siempre traen una duda `ya_cargado` (saltar \| cargar) por carga previa. Dudas que aceptan texto (`acepta_texto`): `tipo_cambio`, `precio_faltante`, `sin_costo`, `marca_nueva`, `precio_fuera_familia`, `sin_tipo`, `sin_marca`; además `moneda` (PDF con costo sin moneda) y `departamento`. La lectura corre en un hilo de fondo: la pantalla consulta `GET /api/cargas/{id}` hasta que sale de `leyendo`. `autorizar` aplica todo en una transacción (kardex `reference="carga:<id>"`, auditoría `CARGA_APLICADA`); si falla, revierte y deja la carga en `error`. Tope diario de tokens por org (`AI_TOKENS_DIA_ORG`): 429. Cada llamada al proveedor tiene tope de `AI_TIMEOUT_SEG` segundos (300) y un reintento; la lectura marca su avance tras cada bloque y descarta lo leído si la carga cambió de intento o de estado mientras leía.

## Agente · `/api/ai` `[module:ai]` (gate estricto: ni ADMIN/DUEÑO lo saltan)

Fase A1: consultas por rol, sin escrituras y sin streaming. Roles con agente: CAJERO, VENDEDOR, GERENTE, ADMINISTRADOR, DUEÑO (`app/modules/ai/matriz.py`); cualquier otro rol, y SUPERADMIN/SUPPORT (fase A4), reciben **403**. Una conversación es de una persona en una organización: la de otro usuario o de otra empresa responde **404**. Guía: `docs/ai/README.md`.

| Endpoint | Body | Respuesta |
|---|---|---|
| `POST /api/ai/conversaciones` | `{titulo?}` | 201 `{id, titulo, created_at, updated_at}` |
| `GET /api/ai/conversaciones` | — | las propias, la más reciente primero (máx. 50) |
| `GET /api/ai/conversaciones/{id}` | — | `{…, mensajes: [{id, rol, contenido, tablas, created_at}]}`: solo lo que escribió la persona y lo que contestó el agente (los pasos de herramientas no viajan) |
| `POST /api/ai/conversaciones/{id}/mensajes` | `{texto}` (1 a 4000) | `{mensaje}` con la respuesta y `tablas: [{titulo, columnas, filas, mas}]` (las arma el servidor con el resultado de las herramientas, máx. 3 tablas de 12 filas). **429** cupo diario de la organización o de la persona agotado; **503** sin llave del proveedor (`IA no configurada: falta …`) o proveedor caído (el turno no se guarda; lo gastado sí se cuenta) |
| `DELETE /api/ai/conversaciones/{id}` | — | 204; borra la conversación y sus mensajes |
| `GET /api/ai/health` | — | `{module, status, ready}` (solo sesión) |

El modelo solo recibe las herramientas del rol y el servidor rechaza cualquier otra. Organización y sucursal salen de la sesión; solo ADMINISTRADOR y DUEÑO pueden nombrar una sucursal. Cada llamada al modelo deja fila en `ai_llamadas` (rol, tarea `consulta`, modelo, tokens).

## Bodegas — `/api/bodegas`
Entradas y salidas de una ubicación (cualquier sucursal; una bodega central es una sucursal `WAREHOUSE` que no vende) como documentos con folio y renglones. Entran ADMINISTRADOR, DUEÑO, GERENTE y BODEGUERO con el módulo `logistics` (o la clave vieja `warehouse`); el resto recibe **403**. BODEGUERO y GERENTE solo operan `users.branch_id`; ADMINISTRADOR y DUEÑO eligen `branch_id`. La existencia **solo** se mueve en `/aplicar` (entrada) y `/aprobar` (salida), bajo candado y por `aplicar_ajuste` (kardex `ADJUSTMENT_IN/OUT` con `reference = folio`). Un documento de otra organización o de otra sucursal (para quien no es admin/dueño) da **404**. Tablas en [`DATA_MODEL.md`](DATA_MODEL.md). Diseño: `docs/superpowers/specs/2026-12-03-bodegas-design.md`. Traspasos y bodega de tienda: fases 2 y 3, aún no expuestos.

| Método | Ruta | Body / query | Respuesta | Reglas |
|---|---|---|---|---|
| GET | `/ubicaciones` | — | `[{id, nombre, tipo, vende}]` | Admin/dueño: todas las activas; los demás: la suya |
| GET | `/existencias` | `branch_id?`, `q?`, `todas?`, `limit`, `offset` | `{total, items: [{variant_id, nombre, sku, barcode, talla, color, existencia, apartado, disponible}]}` | **Sin costos ni precios.** `apartado` = piezas en salidas `PENDIENTE`. `todas=true` busca en todo el catálogo (existencia 0 si ahí nunca hubo). 403 si la sucursal no es suya |
| GET | `/destinos` | — | `[{id, nombre, tipo, vende}]` | A dónde se puede mandar un traspaso: todas las sucursales activas de la organización |
| GET | `/pendientes` | — | `{salidas_por_aprobar, diferencias_por_resolver, por_recibir}` | Los dos primeros en 0 para el bodeguero; `por_recibir` = traspasos en tránsito hacia su sucursal (admin/dueño: hacia cualquiera). El gerente cuenta solo su sucursal |
| GET | `/bitacora` | `branch_id?`, `fecha?` (día de México; hoy por omisión) | `{fecha, ubicacion, total_entradas, total_salidas, tarjetas: [{clave, titulo, subtitulo, entradas, salidas, total_*}]}` | La hoja de papel: una tarjeta por tienda con la que hubo traspaso (`sucursal:<id>`) y una por persona de bodega (`persona:<id>`: quien aplicó la entrada de proveedor o capturó la salida aprobada). Solo cuenta lo que ya movió existencia. 403 si la sucursal no es suya |
| GET | `/movimientos` | `branch_id?`, `tipo?`, `estado?`, `desde?`, `hasta?` (día de México), `por_recibir?`, `por_autorizar?`, `limit`, `offset` | `{total, items: [MovimientoRead]}` | Más reciente primero. La lista de una sucursal incluye los traspasos enviados hacia ella. `por_recibir`: en tránsito hacia la sucursal; `por_autorizar`: `PENDIENTE` o `CON_DIFERENCIA` |
| POST | `/movimientos` | `{tipo, branch_id?, motivo?, proveedor?, notas?, lineas: [{variant_id, cantidad, costo_unitario?}]}` | 201 `MovimientoDetalle` (`BORRADOR`, folio `BOD-000001` por organización) | Tipos: `ENTRADA_PROVEEDOR`, `MERMA`, `DEVOLUCION_PROVEEDOR`, `USO_INTERNO` y `TRASPASO` (con `destino_branch_id?`: otra sucursal activa de la organización; 422 si es la misma, 404 si es ajena) (422 en `INTERNO`: siguiente versión). Renglones repetidos se suman. 422 si una variante no es de la organización. El costo solo se guarda en entradas capturadas por oficina |
| GET | `/movimientos/{id}` | — | `MovimientoDetalle` (`lineas` con `existencia` actual mientras está `BORRADOR` o `PENDIENTE`; `costo_unitario` solo para oficina) | — |
| PUT | `/movimientos/{id}` | `{motivo?, proveedor?, notas?, lineas?}` | `MovimientoDetalle` | Solo `BORRADOR` (409). `lineas` reemplaza los renglones |
| DELETE | `/movimientos/{id}` | — | `MovimientoDetalle` (`CANCELADA`) | Solo `BORRADOR` (409) |
| POST | `/movimientos/{id}/aplicar` | — | `MovimientoDetalle` (`APLICADA`) | Solo entrada de proveedor en `BORRADOR` con renglones. Suma la existencia; crea la fila de `stock_on_hand` si no existía. Repetir → 409 |
| POST | `/movimientos/{id}/solicitar` | — | `MovimientoDetalle` (`PENDIENTE`) | Solo salidas. 422 sin motivo, sin renglones o si pide más que lo disponible (existencia − apartado de otros documentos). **No descuenta**; aparta |
| POST | `/movimientos/{id}/aprobar` | `{nota?}` | `MovimientoDetalle` (`APROBADA`) | ADMINISTRADOR, DUEÑO o GERENTE (403). El gerente no aprueba lo que él capturó. **409** si ya no alcanza la existencia (el documento sigue `PENDIENTE`) o si no está pendiente. Aquí se descuenta |
| POST | `/movimientos/{id}/rechazar` | `{nota}` (obligatoria) | `MovimientoDetalle` (`RECHAZADA`) | Mismos roles. Libera lo apartado |
| POST | `/movimientos/{id}/enviar` | — | `MovimientoDetalle` (`EN_TRANSITO`) | Solo traspaso en `BORRADOR`, quien opera el origen (403). 422 sin destino, sin renglones o si pide más que lo disponible. **Descuenta del origen** (`TRANSFER_OUT`); las piezas no son existencia de nadie hasta recibirse. No se cancela después |
| POST | `/movimientos/{id}/recibir` | `{lineas: [{linea_id, cantidad_recibida}]}` (lo que falte se da por completo) | `MovimientoDetalle` (`RECIBIDO` o `CON_DIFERENCIA`) | Quien opera el destino (403). Entra al destino lo contado sin pasar de lo enviado (`TRANSFER_IN`). 409 si no está en tránsito |
| POST | `/movimientos/{id}/resolver` | `{lineas: [{linea_id, resolucion}], nota?}` | `MovimientoDetalle` (`RECIBIDO`) | ADMINISTRADOR, DUEÑO o GERENTE (del origen o del destino). Faltante: `MERMA` (se da de baja), `REGRESO` (vuelve al origen) o `ERROR_CONTEO` (entra al destino). Sobrante: `ERROR_CONTEO` (se descuenta del origen y entra al destino; 409 si el origen ya no lo tiene) o `RECHAZO` (no entra). 422 si falta aclarar un renglón o la resolución no corresponde |

## Conteos — `/api/inventory/counts`
Conteo físico de una sucursal (y opcionalmente un departamento) con escáner. Solo ADMINISTRADOR/DUEÑO (403 al resto); el módulo `inventory` solo decide si el ítem Conteo aparece en el menú. Todo se filtra por organización: un conteo o línea de otra org da **404**. El conteo **nunca toca `stock_on_hand`**: lee la existencia y la congela al cerrar. Tablas en [`DATA_MODEL.md`](DATA_MODEL.md). Diseño: `docs/superpowers/specs/2026-10-22-conteo-inventario-design.md`.

| Método | Ruta | Body | Respuesta | Reglas |
|---|---|---|---|---|
| POST | `/` | `{branch_id?, department_id?, notes?}` | 201 `ConteoRead` (con `avance`) | Sin `branch_id` usa la del usuario; 422 si no hay ninguna. **409** si ya hay un conteo ABIERTO de esa sucursal+departamento (uno CERRADO o CANCELADO no cuenta). 404 si sucursal/departamento no son de la org |
| GET | `/` | query `status?`, `branch_id?` | lista `ConteoRead`, más reciente primero | — |
| GET | `/{id}` | — | `ConteoDetalle` (`ConteoRead` + `lineas`) | 404 cross-org |
| POST | `/{id}/scan` | `{code}` | `{resultado: contado\|ambiguo\|desconocido, linea?, producto?, qty_sistema?, fuera_de_alcance, candidatos}` | +1 a la línea de la variante; varias coincidencias → `ambiguo` sin contar; sin coincidencia → línea por código (`desconocido`). 422 código vacío; 409 si está cerrado o cancelado |
| POST | `/{id}/lines` | `{variant_id, qty=1}` (qty > 0) | `LineaRead` | Suma `qty` a la línea (la crea si no existe). 404 variante ajena; 409 cerrado o cancelado |
| PATCH | `/{id}/lines/{line_id}` | `{qty_contada?, corregida?}` (al menos uno; qty >= 0) | `LineaRead`, o `null` si quedó en 0 | **0 borra la línea.** `corregida` marca que la ficha de la pieza se corrigió durante el conteo. 422 si no manda ninguno; 409 cerrado o cancelado |
| DELETE | `/{id}/lines/{line_id}` | — | 204 | Equivale a fijar 0 |
| GET | `/{id}/lista` | — | `{filas: [{producto, sistema, contado, estado: pendiente\|revisado\|diferencia, corregida, line_id}], totales: {total, revisados, pendientes, con_diferencia, corregidas}}` | Lista completa del alcance (departamento o tienda) con su estado de paloma, para la sesión "lista primero". 404 cross-org |
| POST | `/{id}/close` | — | `ConteoDetalle` | **Congela**: guarda `qty_sistema` en cada línea, `status=CERRADO`, `closed_at` y el reporte en `resumen`. Cerrado ya no admite escaneos ni ediciones (409) |
| POST | `/{id}/cancel` | — | `ConteoRead` | **Descarta** un conteo ABIERTO: `status=CANCELADO` y `closed_at`; no congela `qty_sistema` ni `resumen` y **nunca toca `stock_on_hand`**. Los ajustes ya hechos en piso se conservan (son movimientos de kardex reales) y las líneas quedan como rastro. Un cancelado se comporta como cerrado para escanear/editar/ajustar/aplicar (409) y libera la sucursal+departamento para abrir otro conteo. **409** si ya estaba CERRADO o CANCELADO; 403 a quien no sea admin/dueño; 404 cross-org |
| POST | `/{id}/lines/{line_id}/ajustar` | — | `{linea, qty_sistema, movimiento_id}` | Ajuste en piso (conteo ABIERTO): `delta = qty_contada − existencia actual`; mueve el kardex (ADJUSTMENT_IN/OUT, `reference="Conteo"`) y marca `ajustada_at`. **409** si ya cuadra, o si el conteo está cerrado o cancelado |
| POST | `/{id}/apply` | `{variant_ids: [...]}` | `Reporte` (con `ajustes[]`, `aplicado_en`) | Aplica al kardex las tallas elegidas de un conteo CERRADO (**409** "Primero cierra el conteo." si sigue abierto; "Este conteo fue cancelado." si está cancelado). **El delta está congelado** (`qty_contada − qty_sistema` al cierre), no la existencia de hoy; una salida mayor a la existencia se recorta a 0 (`recortado`). Ya ajustadas se omiten |
| GET | `/{id}/report` | — | `{estado, generado_en, alcance, totales, faltantes, sobrantes, fuera_de_alcance, desconocidos}` | Abierto: se calcula con la existencia actual; cerrado: sobre las líneas congeladas; cancelado: también se calcula en vivo (no hay `resumen` congelado). Filas ordenadas por diferencia absoluta |

Reporte: `faltantes` (sistema > contado), `sobrantes` (contado > sistema), `fuera_de_alcance` (variantes contadas fuera del departamento) y `desconocidos` (códigos sin variante). `totales` trae `esperadas_/contadas_variantes|piezas`, `cuadradas_variantes`, `faltantes_piezas`, `sobrantes_piezas`, `fuera_de_alcance_piezas` y `desconocidos`.

## Portal cliente · `/api/portal`
`GET /accounts · /my-account/balance · /quotes · /my-account/transactions`. Busca los perfiles de cliente por el correo del usuario, solo en las organizaciones donde tiene membresía activa (2026-12-09; antes era entre organizaciones). Rol `CLIENTE` confinado a este prefijo. ⚠️ Conserva una cuenta de muestra para ADMIN/DUEÑO sin perfil de cliente.

## Branch dashboard · `/api/branch`
`GET /dashboard` — dashboard de una sucursal (branch de `current_user.branch_id` o header `X-Branch-ID`). El header solo lo respeta quien no tiene sucursal asignada **y** es ADMINISTRADOR/DUEÑO/SUPERADMIN (sucursal de su organización, si no 404); un gerente o cajera sin sucursal recibe **403** (2026-12-11).

---

## Gastro

### Mesas · `/api/tables`
CRUD `/areas` y `/` (mesas) · `POST /{id}/open` (crea ParkedTicket, lock anti doble-apertura) · `POST /{id}/free` (abandona cuenta + cancela KDS) · `POST /{id}/transfer` · `POST /{id}/assign-server` · `PATCH /{id}/status` (máquina de estados validada). Subscriber libera la mesa al cobrar.

### Cocina / KDS · `/api/kitchen`
CRUD `/stations`, `/routes` (dept→estación) · `POST /tickets` (fire) · `GET /tickets[/{id}]` (feed) · `POST /tickets/{id}/bump?station_id=` (avance por estación) · `/recall` · `/cancel` · `POST /items/{id}/bump|void` · `GET /stats` (ventana 24h).

### Recetas · `/api/recipes`
`GET / · GET/POST/PUT/DELETE /{id}` · `GET /{id}/cost` (costeo + margen). Subscriber descuenta insumos al vender (idempotente).

### Bar · `/api/bar`
`GET/POST /bottles` · `GET /report` (**corte de turno**: servido/merma/varianza) · `POST /bottles/{id}/pour|waste|refill` · `DELETE /bottles/{id}` (archiva). Ledger inmutable `bar_bottle_events`.

### Appointments · `/api/appointments` (staff) + `/api/portal/booking` (cliente)
**Staff** (27, `[module:appointments]`): CRUD `/resources`, `/professionals` (+ `/schedule`, `/blocks`), `/services` (`/from-variant`); `GET /availability` (slots); `GET/POST/PUT /appointments`; transiciones `/confirm · /start · /complete · /cancel · /no-show`. **Portal público** (9): `/register` (crea CLIENTE+JWT; 409 si la tienda ya tiene un cliente con ese correo), `/me`, `/branches`, `/services`, `/professionals`, `/availability`, `POST/GET /appointments`, `/appointments/{id}/cancel` (política 24h). Anti double-booking con `pg_advisory_xact_lock`.

---

## Platform (SaaS) · `/api/platform/*` — lectura `[SUPERADMIN o SUPPORT]`, escritura `[SUPERADMIN]`
15 sub-routers (`app/routers/platform/`), montados con `require_platform_admin` + `support_solo_lectura` a nivel router (`app/modules/platform/dependencies.py`). Desde 2026-12-11 (hueco 10 de `RBAC.md` §5) **SUPPORT es de solo lectura**: cualquier POST/PUT/PATCH/DELETE del paquete le responde 403, salvo `POST /impersonate` y `/impersonate/exit` (auditados). `set-support-context`/`clear-support-context` (`app/main.py`) siguen abiertos a SUPPORT. Además, crear/editar/archivar/desarchivar/suspender/activar organización, `industry`, `apply-preset`, `reset-preset`, `modules/{key}` y `GET /audit/logs` llevan `require_superadmin` en el handler. La suscripción (`app/modules/suscripciones/`) tiene su propio gating (abajo).

| Sub-router | Prefijo | Qué gestiona |
|---|---|---|
| stats | /stats/* | KPIs cross-tenant (kpis-extended, trends-multi, top-tenants, top-branches, branch-comparison, top-products, payment-methods, cohort-retention, activity-heatmap) — caché TTL. Toda venta sale de `app/services/metricas_plataforma.py` (regla de los reportes, día de México). `global`, `trends`, `industry-distribution`, `tenant-size-distribution`, `branch-distribution` y `control_tower` se retiraron 2026-12-15 (sin pantalla) |
| organizations | /organizations | **CRUD de tenants** + plan (cambio vía selector); módulos/preset por org; `apply-preset`, `modules/{key}` toggle, `industry`, `bootstrap`, `reset-preset`, `{id}/plan-uso`, delete `?force=` (cascade ~30 tablas) `[SUPERADMIN]` |
| suscripciones | /suscripciones, /organizations/{id}/suscripcion | Cobro de la mensualidad a cada tienda (suscripción, cargos, pagos manuales). Ver abajo |
| plans | /plans | Catálogo de planes (FREE, START, PRO, BUSINESS, SCALE, ULTRA_PLUS); topes y módulos por plan |
| branches | /branches | Sucursales cross-tenant (CRUD, archive) |
| users | /users | Usuarios cross-tenant (CRUD, reset-password, `role` `[SUPERADMIN]`) |
| admins | /admins | Platform-admins (invite, manual, role, revoke) `[SUPERADMIN]` |
| modules | /modules | Catálogo global (catalog, counts, dependencies; CRUD `[SUPERADMIN]`) |
| presets | /presets | CRUD de industry presets (system presets protegidos) |
| feature_flags | /flags | Flags con rollout determinístico (crc32) + overrides por org; resolved/preview |
| incidents | /incidents | Incident mode (suspensión masiva por scope; restaura por snapshot) `[SUPERADMIN]` |
| alerts | /alerts | Inbox de anomalías (scan, ack, resolve) |
| announcements | /announcements | Broadcast a tenants (targeting, publish) |
| api_keys | /api-keys | API keys server-to-server (SHA-256, secreto una vez) |
| health | /health/matrix | Salud por tenant (score, última venta, revenue) |
| reports | /reports/* | Reportería cross-tenant + export CSV streaming |
| audit | /audit/logs | Bitácora de acciones del personal de plataforma `[SUPERADMIN]`. Incluye `TENANT_WRITE_AS_PLATFORM`: cada escritura de un SUPERADMIN en una organización donde no es miembro (payload `{metodo, ruta, path, status, via: header\|cookie}`) |
| impersonation | /impersonate[/exit] | ⚠️ **Stub**: audita pero no emite JWT scoped |

- `PUT /api/platform/organizations/{id}` es solo de SUPERADMIN (antes SUPPORT editaba todo menos `plan`). Acepta `perfil_ui` (`auto`\|`basico`\|`completo`, 422 si es otro); el `PUT /api/organization/` de tenant lo descarta como a `plan`. `OrganizationRead` expone `perfil_ui` y `umbral_poca_existencia` (este sí lo guarda la dueña).

**Suspensión de una tienda (2026-12-21).** `POST /api/platform/organizations/{id}/suspend` (SUPERADMIN; cuerpo opcional `{"motivo": "≤300"}`; 409 si está archivada) pone `status = SUSPENDED`, guarda `suspension_motivo` y `suspendida_en`; `POST …/activate` los limpia. Desde ese momento toda petición autenticada de la gente de esa tienda responde **403 con la cabecera `X-Atlas-Bloqueo: cuenta-suspendida`** (`app/services/suspension.py`, llamado por `get_current_user`); el personal de plataforma no se bloquea. Un usuario con dos tiendas solo pierde la suspendida (cuenta `X-Organization-ID`, o su membresía principal). Única ruta libre: `GET /api/auth/estado-cuenta` → `{suspendida, organizacion, motivo, desde}`. `OrganizationRead` expone `suspension_motivo` y `suspendida_en`.

**Corte por adeudo (2026-12-21, `app/modules/suscripciones/corte.py`).** `GET /api/platform/suscripciones/corte` → `{dias_de_gracia, suspension_automatica, items[]}` con las tiendas `en_gracia`, `por_suspender` o `suspendida` (`dias_atraso`, `vencido_desde`, `suspende_el`, `saldo_vencido`, `motivo_sugerido`). `POST /api/platform/suscripciones/corte/revisar` (SUPERADMIN) corre la revisión diaria ahora (cargos del periodo; suspende solo si `ATLAS_SUSPENSION_AUTOMATICA=1`). `POST /api/platform/organizations/{id}/suspender-por-adeudo` (SUPERADMIN; 409 sin adeudo vencido o ya suspendida) suspende con el mensaje de adeudo y `suspension_origen = adeudo`. `POST …/suspend` marca el origen `adeudo` si la tienda debe algo vencido, `manual` si no. Registrar un pago o cancelar un cargo reactiva sola a la suspendida por adeudo cuando su atraso ya no pasa de la gracia. Tienda: `GET /api/suscripcion/aviso` (cualquier rol) → `{nivel: por_vencer|vencida|null, mensaje, vence_el, suspende_el, dias_atraso}`; `por_vencer` solo se entrega a administrador y dueño. **Fase 4 (2026-12-22):** el tablero suma `max_dias_prorroga`, `resumen` (`vence_esta_semana`, `vencido`, `suspendidas` como `{tiendas, monto}`; `cobrado_este_mes`, `por_suspender`, `proceden_manana`) y `por_vencer[]` (al corriente que vencen en 7 días); los `items` incluyen la situación `en_prorroga` y `prorroga_hasta`. `PUT /api/platform/organizations/{id}/suscripcion/prorroga` (SUPERADMIN) con `{hasta: "AAAA-MM-DD" | null}`: 409 sin adeudo vencido o exenta, 422 si la fecha ya pasó o excede 60 días, 404 sin suscripción; reactiva a la suspendida por adeudo; bitácora `SUSCRIPCION_PRORROGA`. La revisión diaria devuelve además `en_prorroga` y `avisos` (alertas `corte_adeudo` creadas en `platform_alert`).

### Suscripciones · `/api/platform/suscripciones` y `/api/suscripcion` (megaplan F3)
Lo que **Atlas le cobra a cada tienda**. No es CRM Cobranza (`/api/customers/…`, crédito de la tienda a sus clientes). Módulo `app/modules/suscripciones/`, montado aparte en `app/main.py` con `require_platform_admin`. Primera versión de **registro manual**: sin pasarela, sin CFDI y sin suspensión automática; `suspendida` (estado de la suscripción) es informativa y **no bloquea ningún acceso**; el bloqueo real es suspender la organización (`POST /api/platform/organizations/{id}/suspend`, ver `app/services/suspension.py`). Importes como cadena decimal (`"499.00"`). Toda escritura deja fila en `platform_audit_log` (`entity_type = SUSCRIPCION`, `entity_id` = id de la organización; acciones `SUSCRIPCION_ALTA`, `_EDICION`, `_CAMBIO_PLAN`, `_CARGO`, `_PAGO`, `_CARGO_CANCELADO`). Tablas en [`DATA_MODEL.md`](DATA_MODEL.md). Plan: `docs/superpowers/plans/2026-11-24-f3-cobro-de-suscripciones.md`.

| Método | Ruta | Quién | Qué hace |
|---|---|---|---|
| GET | `/api/platform/suscripciones?estado=&q=` | SUPERADMIN, SUPPORT | `{totales, items}`. `totales`: `cartera_vencida` (saldo de cargos pendientes ya vencidos), `por_vencer` (saldo de pendientes que aún no vencen), `ingreso_mensual_recurrente` (precios pactados llevados a mes de las `al_corriente` y `por_vencer`), `por_estado`, `sin_suscripcion`. Los filtros recortan `items`, no los totales. `estado` desconocido → 400 |
| GET | `/api/platform/organizations/{org_id}/suscripcion` | SUPERADMIN, SUPPORT | `{organizacion, plan_organizacion, suscripcion \| null, cargos[]}` con los pagos de cada cargo (incluye notas internas y quién registró) |
| PUT | `/api/platform/organizations/{org_id}/suscripcion` | SUPERADMIN | Alta o edición (solo aplica lo que viene): `plan`, `precio_mxn`, `periodicidad` (`mensual`\|`anual`), `dia_corte` (1–28), `fecha_inicio`, `proxima_renovacion`, `estado`, `notas`, `rfc`, `razon_social`, `correo_facturacion`. En el alta el precio por omisión es el de lista del plan. **Cambiar `plan` cambia también `organization.plan`** (`plans.asignar_plan`); plan desconocido → 400. `estado` solo se guarda si es manual (`suspendida`, `cortesia`); mandar uno automático quita el manual y se recalcula |
| POST | `/api/platform/organizations/{org_id}/suscripcion/cargos` | SUPERADMIN | Cargo del periodo. Body opcional `{periodo_desde, importe, vence_el}`; por omisión el periodo que empieza en `proxima_renovacion`, importe = precio pactado, vence el primer día. **Idempotente**: 201 `{creado: true}` la primera vez, 200 `{creado: false}` con el mismo cargo si ya existía. Sin suscripción → 409; precio 0 → 422 |
| POST | `/api/platform/suscripciones/cargos/{cargo_id}/pagos` | SUPERADMIN | `{importe, metodo, fecha_pago?, referencia?, notas?}`; `metodo` ∈ `transferencia`, `deposito`, `efectivo`, `tarjeta`, `otro`. Parcial o total; mayor al saldo, cero, método desconocido o fecha futura → 422; cargo pagado o cancelado → 409. Al cubrir el importe el cargo queda `pagado` y `proxima_renovacion` avanza al día siguiente del fin del periodo (nunca retrocede). Devuelve el detalle |
| POST | `/api/platform/suscripciones/cargos/{cargo_id}/cancelar` | SUPERADMIN | `{motivo?}`. Solo cargos sin pagos (409 si los tiene). Generar de nuevo ese periodo lo reabre |
| GET | `/api/suscripcion/mia` | ADMINISTRADOR, DUEÑO | Solo lectura, de la organización activa: `{plan (nombre, precio de lista, topes), uso (usuarios activos, sucursales que venden), suscripcion \| null, cargos[]}`. Sin notas internas ni quién registró. Cajera, gerente y demás roles → 403 |

- **Estado** (`services.calcular_estado`, día de México): se calcula al leer. Manual gana → precio 0 es `al_corriente` → cargo pendiente vencido es `vencida` → cargo pendiente que vence en ≤ 7 días es `por_vencer` → sin cargos pendientes manda `proxima_renovacion` (pasada = `vencida`, en ≤ 7 días = `por_vencer`).
- `PUT /api/platform/organizations/{id}` con `plan` refleja el plan en la suscripción (el precio pactado no se toca).

---

## Stubs / Beta (solo `GET /health`, `ready:false`)
`/api/commissions`, `/api/memberships`, `/api/purchasing`. (Nota: compras REAL vive en `/api/purchases`; `/api/purchasing` es el placeholder del rediseño modular.)

---

## Gotchas transversales (para quien consume la API)
- **Códigos de error por plan** (2026-09-30): `PUT /api/platform/organizations/{id}` → 400 plan desconocido (el `detail` lista las claves válidas); `PATCH /api/platform/organizations/{id}/modules/{key}?enable=` → 403 módulo fuera de plan (el `detail` nombra el plan mínimo o "fuera del preset"); `POST /api/users/`, `PUT /api/users/{id}` (reactivar), `POST /api/branches/` (que vende), `PUT /api/branches/{id}` (pasar a vender) → 403 tope de plan.
- **Campos nuevos** (2026-09-30): `GET /api/platform/organizations/{id}/modules` devuelve por módulo `plan_minimo` (clave del plan que lo incluye, o `null` si es base o del preset) y `permitido_por_plan` (bool: base ∪ preset ∪ plan actual); `GET /api/platform/organizations/{id}/upsell-recommendations` devuelve `plan_minimo` por recomendación.
- **`convert-to-sale` de quotes NO dispara el evento outbox** (a diferencia de `create_sale`): no descuenta insumos ni libera mesa. Tampoco congela `usd_rate` ni comisión de tarjeta (ambos son exclusivos de `create_sale`).
- **`GET /api/products/search` es inalcanzable** (preexistente, hallado 2026-09-21): `core.router` monta `/{product_id}` antes que `search.router` en `app/modules/products/router/__init__.py`, así que cualquier ruta declarada en `search.py` queda tapada por el match de `/{product_id}`.
- **Alta y retiro de tallas** (`POST /products/{id}/variants`, `DELETE /products/variants/{id}`) exigen `require_module("variants")`. **`PUT /products/variants/{id}`** exige `catalog`, y `variants` solo si el producto tiene más de una variante viva o la petición cambia color/talla (editar la variante única es editar el producto: conteo, escáner). Los endpoints de `barcodes.py` no lo exigen (solo rol donde aplica). Desde 2026-12-11 ADMIN/DUEÑO ya no hacen bypass (RBAC.md §5, hueco 7).
- **Endpoints sin `get_current_user`** (solo `org_id`, menor atribución de auditoría): `purchases:/stats,/,/{id}`, `expenses:/stats,/categories,/`, `transfers:/,/{id}/fulfill`. Logistics `/containers`,`/boxes` no tienen ni org (sin tenant scope).
- **Debug prints en prod**: `sales.py` (export CSV), `quotes.py` (create).
- **Definición de "HQ" en reportes** (unificada 2026-12-11): todos los reportes de ventas excluyen al GERENTE de la vista de organización (`ambito_con_eleccion` / `ambito_sin_eleccion` de `metricas_ventas.py`). `/returns/` sigue con `resolver_ambito` (hueco 21 de RBAC.md).
