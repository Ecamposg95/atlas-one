# Modelo de Datos · Atlas BOS (74 tablas)

Catálogo de la base de datos por dominio. Fuente: auditoría profunda (julio 2026). Modelos en `app/models/*.py` y `app/modules/*/models.py`.

## Mixins base (`app/models/mixins.py`)

| Mixin | Aporta | Notas |
|---|---|---|
| `UUIDMixin` | `id = String(36)` PK (uuid4) | PK **UUID**. Catálogo (products) y ventas. |
| `AuditMixin` | `created_at`, `updated_at`, `deleted_at` (tz-aware) | `deleted_at` = soft-delete. |
| `TenantMixin` | `organization_id = Integer FK→organization.id` (**nullable**, index) | Scoping multi-tenant. |

**Dos convenciones de PK conviven:** catálogo/ventas usan `id UUID String(36)`; tenancy/usuarios/caja/RRHH/logística/gastro/appointments usan `id Integer`. **Las FKs a IDs UUID (`product_variants.id`, `sales_documents.id`, `parked_tickets.id`, `departments.id`) deben declararse `String(36)`, nunca Integer** (SQLite no lo valida, Postgres crashea en `create_all`).

---

## Organización / Tenancy
| Tabla | PK | Propósito | Enums |
|---|---|---|---|
| `organization` | Int | Tenant root (fiscal, branding, plan SaaS) | `industry_type`=IndustryType |
| `branches` | Int | Sucursal (tienda/HQ/almacén/oficina) | `branch_type`=BranchType |
| `modules` | **String (key)** | Catálogo global de módulos SaaS | `scope`=ModuleScope, `status`=ModuleStatus |
| `organization_modules` | (org_id, module_key) | Habilitación de módulo por org | — |
| `industry_presets` | Int | Preset de módulos por vertical | `industry_type` (String) |
| `exchange_rates` | Int | FIX de Banxico diario, **global** (sin `organization_id`/`TenantMixin` a propósito — dato público) | `source`=String (`banxico`\|`manual`); UNIQUE `(currency, rate_date)` |

`BranchType`{HQ,STORE,WAREHOUSE,OFFICE} · `ModuleScope`{HQ,BRANCH,WAREHOUSE,GLOBAL} · `ModuleStatus`{BETA,STABLE} · `IndustryType` (~19 valores: ATLAS_POS, **ATLAS_POS_BOUTIQUE** (2026-09-16, ver [`presets/BOUTIQUE.md`](presets/BOUTIQUE.md)), DISTRIBUTOR_POS, RETAIL_CHAIN, RESTAURANT_QSR/FULL, CAFE_BAKERY, AUTO_REPAIR_SHOP, WAREHOUSE_LOGISTICS, CUSTOM, familia ATLAS_ONE_* incl. RESTAURANT/CAFE/BAR, varios legacy).

**`organization.plan`** (2026-09-30): String. Claves: FREE, START, PRO, BUSINESS, SCALE, ULTRA_PLUS (NULL o desconocido se tratan como FREE). Catálogo, topes y módulos por plan en `app/services/plans.py`. No tiene FK ni enum DB a propósito.

**Columnas boutique/2026-09 en `organization`** (`app/modules/tenants/models.py`, todas
con `ALTER` idempotente en `railway_init.py`, todas opcionales/apagadas por default —
ninguna organización existente cambia de comportamiento sin configurarlas):

| Columna | Tipo | Default | Propósito |
|---|---|---|---|
| `ticket_terms` | `Text` | `NULL` | Términos y condiciones impresos al pie del ticket |
| `ticket_terms_url` | `String` | `NULL` | URL de términos; si está capturada, el ticket emite un QR nativo ESC/POS |
| `ticket_instagram`/`ticket_facebook`/`ticket_tiktok`/`ticket_whatsapp` | `String` | `NULL` | Redes sociales del bloque "SIGUENOS" del ticket |
| `ticket_show_vendor` | `Boolean` | `false` | Imprime "Sistema: Atlas One \| Atlas Tech" + dominio al pie |
| `ticket_line_style` | `String(12)` | `'compact'` | `compact` (una línea por producto, formato de hoy) \| `detailed` (marca/nombre/talla en 2-4 líneas, ver [`presets/BOUTIQUE.md §3.3`](presets/BOUTIQUE.md)) |
| `card_surcharge_pct` | `Numeric(5,2)` | `0` | % de comisión por pago con tarjeta, `0`=apagado. `NUMERIC(5,2)` y no `(6,3)`: con 3 decimales la etiqueta del ticket desborda el papel de 58 mm |
| `usd_rate_mode` | `String(10)` | `'off'` | `off`\|`auto`(FIX+margen)\|`manual`. String con constantes Python, no enum de Postgres (regla de oro §5) |
| `usd_rate_manual` | `Numeric(10,4)` | `NULL` | Tipo fijo si `mode='manual'` |
| `usd_rate_margin` | `Numeric(10,4)` | `0` | Se suma al FIX en modo `auto` |
| `perfil_ui` | `String(12)` | `NULL` | Modo básico (2026-10): `NULL`/`auto` = se deriva del plan (solo `FREE` explícito → básico; NULL, vacío, desconocido o de paga → completo), `basico`/`completo` = forzado por la plataforma. Solo decide qué muestra la interfaz (`app/services/perfil_ui.py`) |
| `umbral_poca_existencia` | `Integer` | `NULL` | Tope en piezas de "Se está acabando" del Inicio básico; `NULL` = 3. Lo guarda la dueña en Empresa |
| `conteo_ciego` | `Boolean` | `true` | Corte de caja a ciegas: con el turno abierto la caja no ve el esperado ni su desglose. Viaja en `/users/me/context` (`frontend/src/utils/blindCash.ts`) y, encendido, el servidor tampoco le manda a la cajera lo que la pantalla esconde (`app/services/ventas_cajero.py::cajera_a_ciegas`). Lo apaga ADMINISTRADOR/DUEÑO en Empresa → Corte de caja |
| `dias_ventas_caja` | `Integer` | `30` | Días hacia atrás que la caja (cajera, vendedor) consulta, reimprime y devuelve ventas de su sucursal; 0 = solo hoy. Regla en `app/services/ventas_cajero.py`. Viaja en `/users/me/context`. Empresa → Ventas y devoluciones en caja |
| `devolucion_libre_hasta` | `Numeric(10,2)` | `0` | Monto hasta el que la caja aprueba sola una devolución; 0 = toda devolución pide gerente (PIN en la caja o aprobación después). `app/services/devoluciones.py` |
| `precio_por_sucursal` | `Boolean` | `false` | Cada sucursal con su precio: encendido, el precio que edita alguien con sucursal (ficha o talla) se guarda en `product_branch_status.price_override` de su sucursal y no toca el base; la ficha le muestra ese precio. ADMINISTRADOR/DUEÑO (y quien no tiene sucursal) editan el base y fijan el de cada sucursal en la matriz de la ficha; escalones y empaques no se tocan desde una sucursal. `app/modules/products/services/precio_sucursal.py`. Lo enciende ADMINISTRADOR/DUEÑO en Empresa → Precios |
| `cajera_cambia_precio_lista` | `Boolean` | `false` | La cajera cambia el precio de lista (ficha, talla, importación) aunque la auditoría A3 lo dejó a gerencia. `precio_sucursal.cambia_precio_de_lista`. Lo enciende ADMINISTRADOR/DUEÑO en Empresa → Precios |

**Columnas en `branches`** (`app/modules/tenants/models.py`):

| Columna | Tipo | Propósito |
|---|---|---|
| `printer_name` | `String` | Nombre de la impresora ESC/POS de la sucursal (seteada por el gerente o dueño) |
| `ticket_footer` | `String` | Pie de ticket por sucursal (sobreescribe el de org si está seteado) |
| `folio_inicial` | Integer, NULL | Primer folio que emite la sucursal en todas sus series; `get_next_folio` devuelve `max(máximo+1, folio_inicial)`. Para tiendas que llegan de otro sistema (Coqueta: 1464). |

## Usuarios / Auth
| Tabla | PK | Propósito | Enums |
|---|---|---|---|
| `users` | Int | Cuenta login (perfil, FaceID, roles) | `role`=Role, `platform_role`=PlatformRole |
| `user_organizations` | (user_id, org_id) | Membresía M2M user↔org | `org_role` String (ADMIN/MEMBER/OWNER) |

`Role`{ADMINISTRADOR,GERENTE,CAJERO,DUEÑO,VENDEDOR,SOPORTE_OPERATIVO,CLIENTE} · `PlatformRole`{SUPERADMIN,SUPPORT,NONE}. `users` **no** usa TenantMixin (scoping vía `user_organizations`). Ver [`RBAC.md`](RBAC.md).

`users.reprint_pin_hash` (`String`, nullable, 2026-09-19) — PIN de reimpresión de 4-8
dígitos, hasheado igual que la contraseña, **independiente de ella**; solo tiene efecto
en roles gerenciales (ADMINISTRADOR/DUEÑO/GERENTE). Nunca se expone: `UserRead` solo
trae el derivado `has_reprint_pin: bool` (propiedad `User.has_reprint_pin`). El POS
prueba primero el PIN de los supervisores de la sucursal y luego su contraseña —
mismo orden que ya existía, con el PIN como primer intento.

Sesiones y verificación en dos pasos (2026-12-15, ALTERs en `railway_init.py`; ver
[`RBAC.md §2`](RBAC.md)):
- `users.token_version` (`Integer`, NOT NULL, default 0) — viaja en el JWT como `tv`;
  `sesiones.py::cerrar_sesiones` lo sube y anula todo token emitido antes. Un token
  sin `tv` cuenta como 0.
- `users.totp_secret` (`String`, nullable) — secreto TOTP cifrado con una llave
  derivada de `SECRET_KEY` (rotarla obliga a reactivar la verificación).
- `users.totp_activo` (`Boolean`, NOT NULL, default false) — solo se enciende tras
  confirmar un código.
- `users.totp_ultimo_paso` (`BigInteger`, nullable) — último paso aceptado; impide
  reusar un código. Ninguna de las tres de TOTP se expone en la API.

## Productos / Catálogo (`modules/products/models.py`, PK UUID)
| Tabla | Propósito |
|---|---|
| `departments` | Departamento/categoría |
| `brands` | Marca |
| `uom` | Unidad de medida |
| `products` | Producto padre (approval_status) |
| `product_variants` | SKU vendible (precio, costo, IVA) — UNIQUE `(org, sku) WHERE deleted_at IS NULL` |
| `product_prices` | Precios escalonados por cantidad |
| `packaging_units` | Jerarquía de empaque (caja/pack) |
| `product_branch_status` | Matriz habilitación producto×sucursal — UNIQUE `(variant_id, branch_id)` |

**Columnas boutique/2026-09 (preset `ATLAS_POS_BOUTIQUE`, ver [`presets/BOUTIQUE.md`](presets/BOUTIQUE.md)):**

- `products.gender` `String(10)` nullable — `HOMBRE|MUJER|UNISEX|NINO`. String con
  constantes Python (`app/modules/products/sale_name.py::GENDERS`), no enum de Postgres.
- `products.model` `String(80)` nullable — nombre comercial del modelo ("Air Force 1").
- `products.material` `String(80)` nullable — informativo; no entra en `sale_name` ni SKU.
- `product_variants.color` `String(60)` nullable, `product_variants.size` `String(30)`
  nullable (2026-09-17, módulo `variants`) — la unidad de venta real de una prenda con
  variaciones; conviven con la `variant_name` heredada (etiqueta libre, sigue en uso en
  el catálogo viejo 1:1). **`barcode` sigue sin UNIQUE a nivel de base** (§Gotchas E más
  abajo y CLAUDE.md §6): la unicidad de código por talla/color es solo aplicativa.
- `sale_name` (producto y variante) **no es columna**: es un campo calculado y aplanado
  en la respuesta por `app/modules/products/sale_name.py` + `_compute_product_read`
  (`app/modules/products/router/_shared.py`). Ver la fórmula en `presets/BOUTIQUE.md §2.2`.

## Inventario (`app/models/inventory.py`)
| Tabla | PK | Propósito | Enums |
|---|---|---|---|
| `inventory_movements` | Int | Kardex de stock | `movement_type`=MovementType |
| `stock_on_hand` | Int | Existencias por sucursal+variante — UNIQUE `(branch, variant)` | — |

`MovementType`{PURCHASE_IN,SALE_OUT,ADJUSTMENT_IN/OUT,TRANSFER_IN/OUT,SALE_RETURN,RECIPE_CONSUMPTION}.

## Bodegas (`modules/bodegas/models.py`)
| Tabla | PK | Propósito |
|---|---|---|
| `movimientos_bodega` | Int | Documento de entrada, salida o traspaso: `folio` (`BOD-000001`, UNIQUE `(organization_id, folio)`), `tipo` y `estado` (String + constantes), `branch_id` (dónde ocurre; origen en un traspaso), `destino_branch_id` (traspaso), `motivo`, `proveedor`, `notas`, `creado_por_user_id`, `created_at`, `enviado_at`/`enviado_por_user_id` (se pidió autorización; en un traspaso, salió del origen), `recibido_at`/`recibido_por_user_id` (traspaso: quién contó lo que llegó; columnas agregadas por `railway_init.py` el 2026-12-06), `resuelto_at`/`resuelto_por_user_id`/`nota_resolucion` (aprobó, rechazó, aplicó o canceló; en un traspaso, cuándo quedó cerrado) + `organization_id` |
| `movimientos_bodega_lineas` | Int | Renglón: `movimiento_id`, `variant_id` (`String(36)`), `cantidad` `Numeric(10,2)`, `costo_unitario` (informativo, solo entradas), `cantidad_recibida` (lo que contó el destino) y `resolucion` (`MERMA`, `REGRESO`, `ERROR_CONTEO`, `RECHAZO`: cómo se aclaró un renglón que no cuadró) + `organization_id` |

- Tipos: `ENTRADA_PROVEEDOR`, `MERMA`, `DEVOLUCION_PROVEEDOR`, `USO_INTERNO`, `TRASPASO`; `INTERNO` (reservado, fase 3). Estados: `BORRADOR`, `PENDIENTE`, `APROBADA`, `RECHAZADA`, `APLICADA`, `CANCELADA`; del traspaso: `EN_TRANSITO` (salió del origen y no es existencia de nadie), `RECIBIDO`, `CON_DIFERENCIA`.
- **No es existencia.** `stock_on_hand` sigue siendo la única existencia; el documento solo la mueve al aplicar una entrada o aprobar una salida (renglón `ADJUSTMENT_IN/OUT` en `inventory_movements`) y, en un traspaso, al enviar, recibir y resolver (`TRANSFER_OUT/IN`); siempre con `reference = folio`. No se agregaron valores a `MovementType`.
- **Apartado** no es una columna: es la suma de renglones de documentos `PENDIENTE` de la sucursal (`bodegas.services.apartado`).
- Tablas nuevas: las crea `create_all`. El rol `BODEGUERO` sí necesita migración: `railway_init.py::asegurar_valores_de_rol` agrega al tipo `role` de Postgres los valores que falten.

## Conteos de inventario (`modules/conteos/models.py`)
| Tabla | PK | Propósito |
|---|---|---|
| `estaciones_impresion` | UUID `String(36)` | Una computadora de tienda (centro de impresión): `device_id` (`X-Device-ID`, UUID), `branch_id`, `nombre`, `impresoras` (JSON validado por `ImpresoraEstacion`: `rol` tickets/etiquetas, `cola`, `papel_etiqueta`/`papel_ticket`), `updated_by_user_id`, `created_at`, `updated_at` + `organization_id`. Única por `(organization_id, device_id)`. Ver `docs/impresion/centro-de-impresion.md` |
| `inventory_counts` | Int | Sesión de conteo: `branch_id`, `department_id` (`String(36)`, NULL = toda la tienda), `status` (`ABIERTO`/`CERRADO`/`CANCELADO`, String(10)), `notes`, `created_by_user_id`, `created_at`, `closed_at`, `resumen` (Text) + `organization_id` (`TenantMixin`) |
| `inventory_count_lines` | Int | Una línea por variante o por código desconocido: `count_id`, `variant_id` (`String(36)`, NULL = desconocido), `codigo`, `qty_contada` `Numeric(10,2)`, `qty_sistema` `Numeric(10,2)`, `corregida` `Boolean` (default false; la ficha de la pieza se corrigió durante el conteo), `created_by_user_id`, `created_at`, `updated_at` + `organization_id` |

- `UniqueConstraint(count_id, variant_id)` (`uq_count_line_variant`) y `UniqueConstraint(count_id, codigo)` (`uq_count_line_codigo`): escanear dos veces la misma talla o el mismo código desconocido suma a la misma línea (NULL no choca en ninguna de las dos).
- **`qty_sistema` está congelada al cerrar:** es NULL mientras el conteo está ABIERTO (el reporte lee la existencia viva de `stock_on_hand`) y se llena con la existencia de la sucursal en `close`. `resumen` guarda el JSON del reporte congelado en ese momento.
- Fase 2: `inventory_count_lines.ajustada_at`, `inventory_counts.aplicado_at` y `inventory_counts.aplicado_por_user_id` (ALTER idempotentes en `scripts/railway_init.py`). Ajustar escribe `stock_on_hand` e `inventory_movements` (`reference="Conteo"`) solo por `/ajustar` y `/apply`; el resto del conteo no los toca. Tablas nuevas: las crea `create_all`.

## Cargar mercancía (`modules/cargas/models.py`, PK UUID `String(36)`, todas con `TenantMixin`)
| Tabla | Propósito |
|---|---|
| `cargas_mercancia` | Una carga: `folio` (entero por org, el "#N"), `user_id`, `proposito` (`entrada`/`migracion`), `estado` (`leyendo`/`plan`/`aplicando`/`aplicada`/`error`/`descartada`, String), `archivo_nombre`, `archivo_sha256` (indexado; detecta el mismo archivo), `archivo_tipo`, `sucursal_destino_id`, `monedas` JSON (tipo de cambio por moneda, NULL si falta), `totales` JSON, `lectura` JSON, `error` Text, `intento` String(36) (uuid de la lectura vigente: lo renuevan la subida y cada reintento; un hilo con otro intento descarta lo leído), `aplicada_por`, `aplicada_at`, `tokens_entrada`, `tokens_salida` |
| `cargas_archivos` | El archivo original (`contenido` LargeBinary) como evidencia, 1 por carga |
| `cargas_renglones` | Un renglón del plan: `carga_id`, `orden`, `crudo` JSON (lo extraído), `normalizado` JSON, `clase` (`EXISTE`/`SUMA`/`NUEVO`/`YA_CARGADO`/`IGNORADO`), `grupo` (llave del producto destino), `product_id`/`variant_id` (`String(36)`, NULL), `sku`, `cantidad` `Numeric(12,3)`, `precio`/`costo` `Numeric(12,2)`, `resultado` JSON (qué se creó al aplicar) |
| `cargas_dudas` | `carga_id`, `numero`, `tipo`, `texto`, `opciones` JSON `[{clave, etiqueta}]`, `recomendada`, `renglones` JSON, `clave`, `contexto` JSON, `estado` (`abierta`/`resuelta`), `respuesta`, `resuelta_por` |
| `cargas_cambios` | Bitácora de cada tanda de respuestas: `secuencia`, `texto`, `operaciones` JSON validadas, `antes`/`despues` JSON, `deshecho` |

- `organization.reglas_carga` (JSON, ALTER idempotente en `scripts/railway_init.py`): reglas que aplica el código (ver `app/modules/cargas/reglas.py::ReglasCarga` y `docs/ai/cargar-mercancia.md §3`). `organization.ai_instrucciones` (texto) es la otra mitad: convenciones que van al prompt.
- Lo aplicado deja `inventory_movements.reference = "carga:<id>"` y `notes = "Carga #<folio> · <archivo>"`; el filtro `carga_id` de Etiquetas se apoya en eso.
- Tope diario de tokens: `ai_uso_diario` (SP4), acumulado por organización y día; se suma con UPSERT atómico. Detalle por llamada en `ai_llamadas` (fase A0: `organization_id`, `user_id`, `rol`, `tarea`, `proveedor`, `modelo`, `tokens_entrada`, `tokens_salida`, `fecha`). Cupo y excepciones: `organization.ai_tokens_dia`, `organization.ai_modelos` (JSON, lista de modelos por tarea), ambas con ALTER idempotente; ver `docs/ai/README.md`.

## Ventas / Caja
| Tabla | PK | Propósito | Enums |
|---|---|---|---|
| `sales_documents` | UUID | Venta/cotización/pedido (tip_amount, server_user_id) | `doc_type`=DocumentType, `status`=DocumentStatus |
| `sales_lines` | UUID | Detalle de venta | — |
| `payments` | UUID | Pagos (o abono si doc NULL) | `method`=PaymentMethod |
| `parked_tickets` | UUID | Tickets pausados / cuentas de mesa (cart_json JSONB) | — |
| `cash_sessions` | Int | Turno de caja | `status`=CashSessionStatus |
| `cash_movements` | Int | Entradas/salidas manuales | `type` String (IN/OUT) |
| `cash_audit_log` | Int | Log append-only monetario | `event_type` String |

`DocumentType`{QUOTE,ORDER,INVOICE,RETURN} · `DocumentStatus`{DRAFT,PENDING,PAID,CANCELLED,REFUNDED_PARTIAL,REFUNDED_TOTAL} · `PaymentMethod`{CASH,CARD,TRANSFER,OTHER} · `CashSessionStatus`{OPEN,CLOSED}.

**Columnas 2026-09 en `sales_documents`** (`app/models/sales.py`), ambas snapshot —
se congelan al cobrar y una reimpresión/reenvío idempotente NUNCA las recalcula:

- `usd_rate` `Numeric(10,4)` nullable — tipo de cambio efectivo aplicado a esta venta
  (`NULL` = sin equivalente mostrado, venta anterior a la función, u organización en
  modo `off`). Ver `app/services/exchange_rate.py`.
- `card_surcharge_pct` `Numeric(5,2)` nullable (`NULL` = no aplicó comisión, distinto
  de `0`) y `card_surcharge_amount` `Numeric(10,2)` NOT NULL default `0`. `total_amount`
  **sigue siendo la mercancía**; la comisión vive aparte para no mover ningún KPI
  histórico. Ver `app/services/card_surcharge.py`.

**Columnas 2026-11 — desglose fiscal de toda venta** (megaplan CFDI de Atlas ONE
Financials, fase 3; regla en `app/services/desglose_fiscal.py`). Todas nullable, sin
default; `NULL` = venta anterior a la función (el histórico no se reescribe; relleno
opcional y manual en `scripts/backfill_desglose_fiscal.py`). No sustituyen a
`subtotal`/`tax_amount`, que siguen siendo el desglose del ticket (IVA solo con factura).

- `sales_documents`: `iva_base_16`, `iva_16`, `iva_base_8`, `iva_8`, `iva_base_0`,
  `iva_base_exenta`, `iva_base_no_objeto` `Numeric(12,2)` — su suma es exactamente
  `total_amount - tip_amount`; `lugar_expedicion` `String(5)` (CP de la sucursal o, si no
  tiene, `organization.codigo_postal_fiscal`). Una devolución aprobada NO los toca.
- `sales_lines`: fotografía al cobrar — `sat_clave_prod_serv`, `sat_clave_unidad`,
  `sat_objeto_imp`, `iva_tipo_factor` (`Tasa`|`Exento`|NULL = no objeto), `iva_tasa`
  `Numeric(6,4)` (fracción), `iva_base`, `iva_importe` `Numeric(12,2)` (base + IVA = lo
  cobrado por el renglón), `iva_inferido` (el producto no tenía tasa capturada).
- `products`: `sat_clave_prod_serv` (8 dígitos), `sat_clave_unidad` (1-3), `sat_objeto_imp`
  (`01`-`08`), `iva_tratamiento` (`16`|`8`|`0`|`EXENTO`). La tasa efectiva de cobro y
  desglose sale de `desglose_fiscal.iva_efectivo`: con `iva_tratamiento` (u objeto `01`)
  manda la clasificación; sin ella, `has_iva`/`tax_rate` de la variante. El alta, la
  edición y la importación rechazan (422) una clasificación que cobraría distinto que
  `has_iva`/`tax_rate`, así que el cobro no cambia. Pendientes por sucursal:
  `GET /api/products/revision-fiscal`.
- `organization.codigo_postal_fiscal` `String(5)`.

**Columnas 2026-09-22 — atribución del efectivo por pago** (fusión
`feat/pago-atribuido-a-caja`, `63ee8a2`; reporte de la fusión en
`.superpowers/sdd/audit-funcional/pago-merge-report.md`, no versionado):

- `payments.cash_session_id` `Integer` nullable, FK → `cash_sessions.id`, con índice
  `ix_payments_cash_session_id`. **Un pago cuenta en el corte de la sesión que lo
  recibió** (nueva regla primaria), no en la del documento de venta —
  `sales_documents.cash_session_id` se queda como respaldo/índice, no como criterio
  primario (sigue alimentando `_compute_change_given` y `branch_dashboard.py`, que
  mantiene su propia copia del filtro por documento — inconsistencia conocida, ver
  `pago-merge-report.md §5.3`). Regla completa e idempotente en
  `app/services/cash_reconciliation.py::session_payments_filter` — un pago cuenta si
  `cash_session_id` apunta a la sesión, **o** es `NULL` y su documento cae en el filtro
  por documento (mutuamente excluyentes, sin doble conteo). Escritores:
  `app/routers/sales.py::create_sale`, `app/modules/customers/router.py::register_customer_payment`,
  `app/routers/quotes.py::convert_quote_to_sale`. Pagos históricos: backfill automático
  en cada deploy (`rellenar_payments_cash_session()` en `railway_init.py`) — copia
  `sales_documents.cash_session_id` a los pagos huérfanos, no inventa sesión para los
  que tampoco tenían una en el documento.
- `cash_movements.created_by_user_id` `Integer` nullable, FK → `users.id`, con índice
  `ix_cash_movements_created_by`. Autoría de una entrada/salida de efectivo manual —
  el modelo ya existía en `main`, pero su DDL solo vivía en un script manual
  (`scripts/migrate_add_cash_movement_author.py`); desde el 2026-09-22 es automática
  (`railway_init.py`), ver `CLAUDE.md §6`.

Consecuencia de negocio (no de esquema): `CASH_INCLUDED_STATUSES` volvió a incluir
`DocumentStatus.PENDING` — con atribución por pago, liquidar una venta a crédito ya
no reatribuye retroactivamente el abono viejo a la sesión de hoy (antes vaciaba un
corte ya cerrado). `SALES_REPORT_STATUSES` sigue **sin** `PENDING` — una venta a
crédito con abono parcial no debe inflar "ventas totales" con la deuda aún no cobrada.

## CRM / Finanzas
| Tabla | PK | Propósito | Enums |
|---|---|---|---|
| `customers` | Int | Cliente (crédito, lealtad) | — |
| `customer_ledger_entries` | Int | Kardex financiero del cliente | — |
| `account_transactions` | Int | Movimientos de cuenta (cargo/pago) | `tx_type`=TransactionType |
| `expenses` | Int | Egresos operativos | `category` String |
| `purchase_orders` | Int | OC a proveedor | `status`=PurchaseOrderStatus |
| `purchase_order_lines` | Int | Línea de OC | — |
| `purchase_recommendations` | UUID | Reorden por bajo stock (abasto) | `status`=RecommendationStatus |

## Devoluciones (`app/models/returns.py`, PK UUID)
`sale_returns` (refund_method=PaymentMethod, status String; `reason_code` = motivo de catálogo y `autorizacion` = POLITICA \| PIN \| SUPERVISOR, ambos String NULL en filas anteriores al 2026-11-24; `destino` = DINERO \| VALE \| CAMBIO (NULL = dinero) y `vale_id` String(36) del vale emitido), `sale_return_items` (reentrada a stock o merma). `store_vouchers` (vale de tienda: `code` único por organización, `initial_amount`, `balance`, `status` ACTIVO \| AGOTADO \| CANCELADO, `return_id`, `customer_id`) y `store_voucher_movements` (EMISION, USO, RESTITUCION, CANCELACION; `sales_document_id` String(36)). CRM (2026-11-24): `customers.tipo` (MENUDEO \| MAYOREO), `birthday`, `company`, `campos` (JSON con los valores de los campos propios); `customer_field_defs` (campos propios por tienda, tope 10 activos) y `customer_followups` (seguimiento: tipo, nota, `due_date`, PENDIENTE \| HECHO).

## Logística (`app/models/logistics.py`, PK Int)
`container_types`, `box_types`, `product_packagings`, `container_load_calcs`, `inbound_shipments` (status String), `shipment_items`, `transfer_orders` (`TransferStatus`), `transfer_order_lines`, `transfer_fulfillments` (`FulfillmentStatus`), `transfer_fulfillment_lines`.

`TransferStatus`{DRAFT,REQUESTED,PARTIALLY_FULFILLED,COMPLETED,CANCELLED} · `FulfillmentStatus`{PREPARED,SHIPPED,RECEIVED,CANCELLED}.

## RRHH (`app/models/hr.py`, PK Int)
`employees` (fiscal MX, `employee_type`=EmployeeType), `branch_assignments`, `attendances` (`verification_method`=VerificationMethod, `incident_type`=IncidentType).

## Impresión
`print_jobs` (UUID, cola ESC/POS base64, `status`=PrintJobStatus).

## Platform / SaaS (`app/models/platform.py`, PK Int)
`platform_audit_log`, `platform_alert`, `platform_announcement`, `feature_flag`, `org_feature_override` (UNIQUE org+flag), `platform_incident`, `api_key` (SHA-256 hash + prefix). Ver [`API_REFERENCE.md`](API_REFERENCE.md) §platform.

## Suscripciones (`modules/suscripciones/models.py`, PK Int)
Lo que Atlas le cobra a cada tienda (megaplan F3). No es el crédito de la tienda a sus clientes (`customer_ledger_entries`). Las tres llevan `organization_id` **NOT NULL**; dinero en `Numeric(12,2)`; estados y métodos como `String` con constantes Python. Las crea `create_all` (sin ALTER en `railway_init.py`).

| Tabla | Columnas clave |
|---|---|
| `suscripciones` | Una por organización (`uq_suscripcion_org`): `plan` (espejo de `organization.plan`), `precio_mxn` (pactado, por periodo), `periodicidad` (`mensual`/`anual`), `dia_corte` (1–28), `fecha_inicio`, `proxima_renovacion`, `estado` (`al_corriente`/`por_vencer`/`vencida`/`suspendida`/`cortesia`), `notas` (internas), `rfc`, `razon_social`, `correo_facturacion` (para un CFDI futuro), `created_at`, `updated_at` |
| `suscripcion_cargos` | Un cargo por organización y periodo (`uq_suscripcion_cargo_periodo` sobre `organization_id, periodo_desde`): `suscripcion_id`, `periodo_desde`, `periodo_hasta` (inclusive), `importe`, `vence_el`, `estado` (`pendiente`/`pagado`/`cancelado`), `pagado_at`, `cancelado_at`, `motivo_cancelacion` |
| `suscripcion_pagos` | Pagos contra un cargo: `cargo_id`, `importe`, `fecha_pago`, `metodo` (`transferencia`/`deposito`/`efectivo`/`tarjeta`/`otro`), `referencia`, `notas`, `registrado_por_user_id` → `users.id`, `origen` (`manual`), `id_externo`; `uq_suscripcion_pago_externo` sobre `(origen, id_externo)` |

- **Suspensión (2026-12-21):** `organization.status = SUSPENDED` bloquea a la tienda; `suspension_motivo` (≤300, lo lee la tienda), `suspendida_en` y `suspension_origen` (`adeudo` \| `manual`) se limpian al reactivar. Ver `app/services/suspension.py` y `app/modules/suscripciones/corte.py`. **Prórroga (2026-12-22):** `suscripciones.prorroga_hasta` (DATE, NULL): hasta ese día inclusive no procede suspender por adeudo; ALTER idempotente en `railway_init.py`. `platform_alert.kind = corte_adeudo` es la alerta de víspera (su `detail` JSON guarda `suspende_el`).
- **`suscripciones.estado` es una foto**, no la verdad: se refresca en cada escritura, pero el paso del tiempo no la mueve. Lo que se muestra sale de `services.calcular_estado` al leer; lo guardado solo manda cuando es manual (`suspendida`, `cortesia`). No filtres por esa columna en SQL para saber quién está vencido.
- `origen` e `id_externo` no se usan todavía: son para que el webhook de la pasarela (segunda versión) sea idempotente sin migrar.
- El borrado forzado de la organización los elimina en orden pagos → cargos → suscripción.

## Outbox / Eventos
`event_outbox` (UUID, `status` String OutboxStatus{PENDING,PROCESSED,FAILED}, ml de reintento/backoff). Índice `ix_event_outbox_due (status, available_at)`. Ver [`ARCHITECTURE.md`](ARCHITECTURE.md) §3.

## Gastro
| Módulo | Tablas | Enums |
|---|---|---|
| **tables** | `dining_areas`, `dining_tables` (current_ticket_id→parked_tickets, server_user_id) | `TableStatus`{AVAILABLE,OCCUPIED,BILL_REQUESTED,CLEANING,RESERVED} |
| **kitchen** | `kitchen_stations`, `kitchen_routes` (dept→estación, UNIQUE branch+dept), `kitchen_tickets`, `kitchen_ticket_items` | `KdsStatus`{NEW,IN_PROGRESS,READY,SERVED,CANCELED}, `ItemStatus`{PENDING,PREPARING,READY,SERVED,VOIDED} |
| **recipes** | `recipes` (product_variant_id UNIQUE), `recipe_ingredients` | — |
| **bar** | `bar_bottles` (`BottleStatus`{OPEN,EMPTY,ARCHIVED}), `bar_bottle_events` (ledger: ml_change firmado) | `BarEventType`{OPEN,POUR,WASTE,REFILL} |

## Appointments (`modules/appointments/models.py`, PK Int)
`appointments_resources` (`ResourceType`), `appointments_professionals` (1:1 user), `appointments_schedules` (UNIQUE prof+weekday), `appointments_blocks`, `appointments_services` (1:1 variant), `appointments` (`AppointmentStatus`, `BookingChannel`), `appointments_services_link`, `appointments_events` (`AppointmentEventType`).

`ResourceType`{CHAIR,CABIN,CONSULTORY,BAY,TABLE} · `AppointmentStatus`{PENDING,CONFIRMED,IN_PROGRESS,COMPLETED,CANCELED,NO_SHOW} · `BookingChannel`{STAFF,PORTAL}.

---

## ⚠️ Gotchas de esquema

**A) FKs a IDs UUID = `String(36)`.** Cualquier tabla con `id` Integer que referencie `product_variants.id`, `sales_documents.id`, `parked_tickets.id` o `departments.id` (todos UUID) **debe** usar `String(36)`. Verificado correcto en todo el esquema actual; respetarlo en tablas nuevas.

**B) Columnas RAW añadidas por `scripts/railway_init.py` — NO están en el ORM** (se leen defensivamente vía `setattr`/SQL crudo). Documentarlas aunque no aparezcan en los modelos:
- `parked_tickets.status VARCHAR(16) DEFAULT 'ACTIVE'` (ACTIVE→CONVERTED/CANCELLED) — usada por tables/services y el subscriber.
- `parked_tickets.converted_to_sale_id VARCHAR(36) → sales_documents.id` — seteada en checkout.
- `sales_documents.global_discount_pct NUMERIC(5,2)` — descuento global.
- `branches.printer_cols INTEGER` — en DDL raw (creada también por
  `scripts/migrate_add_printer_cols.py`), no en el modelo `Branch`. La auditoría de
  esquema de 2026-09-19 confirmó **cero lectores** en todo `app/` (ni el impresor la
  lee ni ningún endpoint la escribe) — candidata a `DROP COLUMN`, verificando antes
  que ninguna integración externa la consulte.

**C) Tablas SIN tenant scoping** (ni TenantMixin ni FK org): `cash_movements`, `event_outbox`, `branch_assignments`, `attendances`, `purchase_order_lines`. `cash_audit_log` tiene `organization_id` Integer manual **sin FK**. El scoping depende de joins con la tabla padre.

**D) `organization_id` inconsistente:** TenantMixin lo hace nullable; los módulos gastro/appointments/tables lo declaran FK manual **NOT NULL** (más estricto). No hay patrón único.

**E) Enums-como-String sin validación DB:** `inbound_shipments.status`, `sale_returns.status`, `cash_movements.type`, `bar_bottle_events.event_type`, `event_outbox.status` son columnas `String` con valores tipo-enum (elegido a propósito para evitar migraciones de enum Postgres).

**F) Divergencias ORM↔DB:** `payments.sales_document_id` es `nullable=True` en el ORM pero railway_init lo fuerza a NOT NULL en prod. `CashSessionStatus` está definido dos veces (sales.py y cash.py). `event_outbox` usa `datetime.utcnow` **naive** (el resto usa tz-aware). `IndustryPreset` existe en el ORM pero no se exporta en `app/models/__init__.py` (se crea vía create_all porque comparte metadata).

**Conteo:** 74 tablas registradas en `Base.metadata` (corregido por la auditoría de
esquema de 2026-09-19, `.superpowers/sdd/db-audit/schema-findings.md` §resumen, que
introspeccionó `Base.metadata` directamente; el conteo previo de 73 estaba desactualizado).
Incluye `exchange_rates` (§Organización) y las columnas nuevas de esta sección — ningún
módulo nuevo (`app/modules/`) se agregó por el preset boutique, solo columnas y una
tabla global.
