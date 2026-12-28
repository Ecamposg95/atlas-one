# RBAC, Autenticación y Multi-tenancy · Atlas BOS

Quién puede hacer qué, y cómo se aísla cada tenant. Fuente: auditoría profunda (julio 2026), puesta al día con la auditoría de roles del 2026-12-09.

Archivos load-bearing:
- Roles/modelo: `app/modules/users/models.py`
- Matriz de vistas por rol: `app/core/role_permissions.py`
- Auth core: `app/core/security/{auth,jwt,config,passwords,guards}.py`
- Login/switch/logout: `app/modules/auth/router.py`
- Gating por módulo: `app/core/permissions.py`
- Resolución de módulos: `app/services/capabilities_service.py`, `app/models/modules.py`
- Tenancy: `app/core/tenant_context.py`, `app/core/tenant_query.py`, `app/models/mixins.py`
- Platform guards: `app/modules/platform/dependencies.py`
- Impersonación: `app/routers/platform/impersonation.py`, `app/main.py:268-279`

---

## 1. Dos ejes de identidad

Un mismo registro `User` tiene **dos roles ortogonales**:
- `role` — rol de **tenant** (enum `Role`, default `CAJERO`).
- `platform_role` — rol de **plataforma SaaS** (enum `PlatformRole`, default `NONE`).

Un usuario pertenece a una o más organizaciones vía `UserOrganization` (PK compuesta `user_id + organization_id`, con `org_role` = ADMIN/MEMBER/OWNER, distinto del `role` de tenant).

### Roles de tenant (`Role`)

| Rol | Contexto | Home | Alcance |
|---|---|---|---|
| **ADMINISTRADOR** | HQ | `/hq/operations` | Máximo tenant: HQ ops/reportes/control, catálogo, organización, usuarios, clientes, sucursales, inventario, ventas, compras, gastos, HR. **Bypass de gating por módulo.** Puede cambiar de contexto/sucursal. |
| **DUEÑO** | HQ | `/hq/operations` | Como admin pero reducido (sin organización, usuarios, HR, gestión de sucursales). **Bypass de gating por módulo.** |
| **GERENTE** | Sucursal | `/atlas-pos` | POS + reportes de sucursal: pos, caja, ventas, productos, reportes, devoluciones. Puede cerrar cajas de otros. Devoluciones: solo las de su sucursal (lista, detalle, aprobar, rechazar, su PIN en la caja; 2026-12-11). |
| **CAJERO** | Sucursal | `/atlas-pos` | Solo POS: pos, caja, productos, config impresora, ventas, devoluciones, reportes. Ventas: las de su sucursal dentro del plazo de la tienda (`organization.dias_ventas_caja`, 30 días por omisión; 0 = solo hoy; día de México), sin totales del día (`/sales/stats`, `/sales/export/csv` y `/reports/{daily-summary,dashboard,sales-by-hour,export/csv,command-center/stats}` → 403); `/sales/by-folio` solo encuentra las de ese plazo (si no, 404); devoluciones solo de ventas de su sucursal dentro del mismo plazo, por el método con que se pagó y con turno abierto si es efectivo; las aprueba sola hasta `organization.devolucion_libre_hasta` (0 por omisión = nunca) y arriba de eso un gerente autoriza con su PIN en la caja (`POST /returns/{id}/autorizar`) o después (2026-11-24; el GERENTE conserva el histórico y el criterio). Regla única: `app/services/ventas_cajero.py`. `/sales/my-last` también solo de hoy. Clientes (2026-11-24): da de alta con nombre, teléfono, correo y nota (crédito, fiscal, tipo y campos propios se ignoran en el alta y editarlos da 403); la ficha 360 le llega sin acumulados; consulta un vale por código pero no ve la lista ni lo cancela. Caja (2026-11-17; solo mientras la tienda tenga el conteo ciego encendido, `cajera_a_ciegas`): con su turno abierto `/api/branch/dashboard` y `/api/cash/summary` no le mandan importes que despejen el esperado; `/api/cash/summary?session_id=` y `/api/cash/history` solo sus propios turnos de hoy. |
| **VENDEDOR** | Sucursal (mostrador) | `/atlas-pos` | Menú corto desde 2026-11-20: Mi día, Cobrar, Ventas, Corte de caja, Clientes y Productos (solo consulta). Desde 2026-11-24 además sube fotos de producto y publica en la tienda en línea producto por producto desde `/fotos` (`ROLES_FOTOS`; nunca en bloque). Misma regla de ventas y devoluciones que la cajera (`ventas_cajero.es_cajero`): su sucursal, el plazo de la tienda, sin totales. No da de alta ni edita productos, departamentos, marcas ni el precio/disponibilidad por sucursal (403 desde 2026-12-11). |
| **SOPORTE_OPERATIVO** | Móvil | `/mobile/dashboard` | Móvil: consulta y cotización (`/mobile/sales` crea cotizaciones). Sin caja ni catálogo: cobrar, cancelar, turno, efectivo, devoluciones, convertir cotización y altas/ediciones de producto → 403 (2026-12-11). |
| **BODEGUERO** | Sucursal | `/bodega` | Entradas y salidas de su bodega. **Rol confinado**: fuera de `/api/bodegas` y lo mínimo de arranque, toda la API responde 403 (ver §3 C). |
| **CLIENTE** | Portal | `/portal` | Solo portal de clientes (estado de cuenta cross-org por email). |

> `Role` hereda de `str, Enum`; el código compara a veces con el enum (`Role.GERENTE`) y a veces con strings (`"ADMINISTRADOR"`) — funciona por igualdad de valor, pero es frágil.

### Roles de plataforma (`PlatformRole`)

| Rol | Alcance | Guard |
|---|---|---|
| **SUPERADMIN** | Staff total de plataforma: cualquier org, ops destructivas. | `require_superadmin` |
| **SUPPORT** | Staff de solo lectura en `/api/platform/*`: toda escritura del paquete le responde 403 (`support_solo_lectura`), salvo impersonar (`/impersonate[/exit]`, auditado) y fijar/limpiar la cookie de soporte. En la API de tenant solo entra donde tiene membresía activa. | `require_platform_admin` + `support_solo_lectura` |
| **NONE** | Usuario normal de tenant (default). | — |

---

## 2. Autenticación

- **Password = PIN**, hasheado con bcrypt (passlib). Helpers en `app/core/security/passwords.py`.
- **JWT HS256**, `SECRET_KEY` de env. En producción (`DATABASE_URL` de Postgres, o `ATLAS_ENTORNO` distinto de `desarrollo`/`dev`/`local`/`pruebas`/`test`) la app **no arranca** sin ella o con el valor por omisión del repositorio; con SQLite (pruebas, dev) usa el valor por omisión con un aviso. Expira en **12h**, salvo que antes se cierren las sesiones (abajo).

### Flujo de login (`POST /api/auth/login`, OAuth2 password form)
```
username + password(=PIN)
  → freno de intentos (app/core/security/intentos_login.py): 429 + Retry-After
       tras 5 fallos equipo+usuario, 20 por equipo o 30 por usuario en 15 min
  → get_user_by_username (filtra is_active) ; verify_pin
       ; mismo 401 "Usuario o contraseña incorrectos." en los dos casos
  → con verificación en dos pasos (users.totp_activo): responde
       {requires_2fa, challenge} y la sesión sale de POST /login/2fa con el código
  → contexto inicial: ADMIN/DUEÑO/SUPERADMIN → HQ (ctx_id=None) ; resto → su branch
  → token_de_sesion(user, ctx_id, ctx_type)   [claims: sub, tv, role, ctx_id, ctx_type, exp]
  → Set-Cookie access_token="Bearer <jwt>" (httponly, samesite=lax, secure según COOKIE_SECURE)
  → resuelve org = primera membresía ACTIVA del user (orden fijo)
  → devuelve { access_token, user, organization, branch }
```

`get_current_user` (`app/core/security/auth.py`): lee el token del header `Authorization` **o** de la cookie; decodifica, **relee el User de la DB** (la BD manda; el claim `role` es informativo); 403 si `is_active=False`; 401 "Tu sesión se cerró" si el claim `tv` no es `users.token_version` (un token sin `tv` cuenta como 0) y 401 si es un challenge (`uso`); adjunta `ctx_id`/`ctx_type` a `request.state`.

**Cerrar sesiones** (`app/core/security/sesiones.py::cerrar_sesiones`, sube `token_version`): al cambiar la contraseña (tenant o plataforma, reset incluido), al desactivar, al cambiar o quitar el rol de plataforma, al quitar la verificación en dos pasos, con `POST /api/platform/users/{id}/revoke-sessions` (SUPERADMIN) y con `POST /api/auth/logout-all` (la propia cuenta).

**Verificación en dos pasos** (TOTP RFC 6238, `app/core/security/totp.py`, opcional, por persona): la activa cada quien en `/platform/seguridad`. El secreto va cifrado con una llave derivada de `SECRET_KEY` (rotarla obliga a reactivarla); un código no se acepta dos veces (`totp_ultimo_paso`). Si alguien pierde el teléfono, otro SUPERADMIN la quita con `POST /api/platform/users/{id}/reset-2fa` (no a sí mismo). Si el único SUPERADMIN pierde el teléfono: `UPDATE users SET totp_activo=false, totp_secret=NULL WHERE username=…` en el servidor.

Otros: `POST /api/auth/context/switch?branch_id=` (reemite JWT con nuevo contexto — solo ADMIN/SUPERADMIN o `org_role=ADMIN`), `POST /api/auth/logout` (borra cookies `access_token` + `support_org_id`).

---

## 3. Autorización (RBAC dual)

Dos mecanismos paralelos (el código los reconoce como "dual RBAC" pendiente de unificar):

### A) Gating por rol
1. **Matriz de vistas** `ATLAS_POS_ROLE_VIEWS` (`role_permissions.py`): rol → templates permitidos. Alimenta el nav/sidebar del frontend (`get_atlas_pos_nav`, `/users/me/context`). Es gating de **UI/navegación**, no de datos.
   - **Frontend:** el menú y las guardas de ruta salen de `ROLE_ROUTES` (`frontend/src/components/layout/navConfig.ts`; `rolesConAcceso` + `RutaPorRol`). Desde la Fase 3 del admin (2026-10-25) ADMINISTRADOR y DUEÑO tienen `/returns` e `/inventory`, y `/hq/sales`, `/hq/returns`, `/hq/inventory` y `/admin/catalog` solo redirigen. `/returns` no lleva `module:` ni `RutaPorRol` propio y `/inventory` no lleva `hideForGastro` (a propósito: un solo ítem sirve a todos los roles y giros); `/reports` lo alcanzan ADMINISTRADOR/DUEÑO (por `/hq/reports-hub`) y GERENTE, no CAJERO (no está en su `ROLE_ROUTES`). `TEMPLATE_METADATA` de `role_permissions.py` y `app/ui/nav_registry.py` aún listan esas URL viejas: el frontend no los consume y el redirect las cubre (deuda, no bloqueante).
2. **Guards**: `require_admin_or_owner` (SUPERADMIN o ADMIN/DUEÑO).
3. **Checks inline ad-hoc**: ~67 sitios comparan `current_user.role` directamente. No hay decorador central de rol.
4. **Costos (2026-11-28):** solo dueño, administrador y superadmin ven el costo del producto (`ve_costos` de `app/services/metricas_ventas.py`, la misma regla de reportes y valuación). Las lecturas de producto (`_compute_product_read`, `/products/search`, `/products/pos/search`) pasan por `ocultar_costo` y a los demás les llega `cost = null`; el export a Excel de esos roles no lleva la columna «Costo». Cajera y gerente lo capturan al dar de alta, pero al editar (`PUT /products/{id}`, `PUT /products/variants/{id}`, importación de un producto existente) su costo se ignora.

### B) Gating por módulo — `require_module(key)` (`app/core/permissions.py`)
Dependencia que exige que `key` esté habilitado para la org activa; con varias claves basta una (`require_module("logistics", "warehouse")`). La regla es la misma que ve la interfaz en `/me/context.enabled_modules`: `core` siempre, el resto según `organization_modules.is_enabled` (`modulo_encendido` de `app/core/permissions.py`; sin fila = apagado). El plan y el preset dicen qué *se puede* encender, no qué está encendido. **Es candado para todos los roles de la organización, ADMINISTRADOR y DUEÑO incluidos (desde 2026-12-11); solo el SUPERADMIN de plataforma pasa con el módulo apagado.** Para candados que dependen del cuerpo de la petición está `exigir_modulo(db, org_id, clave)`. Al 2026-12-11 lo aplican:

| Clave | Dónde |
|---|---|
| `pos` | `app/routers/sales.py` |
| `quotes` | `app/routers/quotes.py` |
| `logistics` o `warehouse` | `app/routers/logistics.py`, `app/modules/bodegas/router.py` |
| `crm` | `app/modules/customers/router.py`, `router_crm.py` |
| `catalog` | `app/modules/products/router/core.py`, `import_export.py` |
| `variants` | `app/modules/products/router/variants.py`: alta y retiro de tallas. Editar una variante (`PUT /products/variants/{id}`) pide `catalog`, y `variants` además solo si el producto tiene más de una variante viva o la petición le cambia color/talla: ligar un código o corregir la ficha de la variante única (conteo, escáner) es editar el producto, en cualquier giro (2026-12-11) |
| `inventory` | `app/modules/conteos/router.py` |
| `labels` | `app/modules/labels/router.py` |
| `purchasing` | `app/routers/purchases.py` (2026-12-09) |
| `finance` | `app/routers/expenses.py` (2026-12-09) |
| `appointments` | `app/modules/appointments/router.py`, solo el de personal; la reserva pública (`portal_router.py`) no (2026-12-09) |
| `hr` | `app/routers/hr.py`, solo la gestión: alta/lista/edición de empleados, asignaciones y `/attendance/report`. «Mi expediente» (`/employees/me`) y la asistencia propia quedan abiertos (2026-12-09) |

**No** exigen módulo: `cash`, `returns`, `transfers`, `inventory` (`app/routers/inventory.py`), `reports` y **todos los módulos gastro**: basta auth + tenant scope.

### C) Roles confinados — `app/core/security/rol_confinado.py`
El gating por rol de A) es de lista negra: cada endpoint decide a quién rechaza, y un rol nuevo hereda lo que nadie pensó en negarle. Para un rol que no debe ver dinero la regla se invierte: `RUTAS_PERMITIDAS[rol]` enumera los prefijos de `/api/` que puede tocar (con método opcional) y `get_current_user` responde **403** en cualquier otro, tenga o no candado propio el endpoint. Hoy están confinados `BODEGUERO` y `CLIENTE`. `BODEGUERO`: `/api/bodegas`, `/api/auth`, `/api/users/me*`, y en solo lectura `/api/branches`, `/api/announcements/active`, `/api/org/capabilities`, `/api/organization/exchange-rate` y `/api/organization/card-surcharge`. `tests/test_rol_bodeguero.py` recorre todas las rutas GET de la app para que un endpoint nuevo no quede abierto. `CLIENTE` (2026-12-09, `tests/test_seguridad_roles.py`): `/api/portal`, `/api/auth`, `/api/users/me`, y en solo lectura `/api/announcements/active` y `/api/org/capabilities`. El 403 dice a qué tiene acceso cada rol (`_MENSAJE`). Los demás roles no pasan por esta lista.

### D) Portal de clientes (`/api/portal`)
La cuenta de portal (`CLIENTE`) ve sus perfiles de cliente por correo **solo** en las organizaciones donde tiene una `UserOrganization` activa (`_mis_clientes` de `app/routers/portal.py`). El registro público (`POST /api/portal/booking/register`) no verifica el correo, así que **no** se liga a un cliente que la tienda ya tiene con ese correo: responde 409 y ese acceso lo da la tienda.

### Resolución de módulos habilitados de una org
- Habilitación viva: tabla `organization_modules`. La lee `/api/users/me/context` → `enabled_modules = {"core", …módulos activos}` (`core` siempre habilitado). Es lo que consume el Sidebar del frontend.
- Se siembra desde presets: `apply_industry_preset` toma de `industry_presets` (DB = fuente de verdad; fallback a dict hardcodeado `INDUSTRY_PRESETS`), filtra keys inexistentes contra el catálogo `modules`, y hace upsert.

> **Nota (2026-09-30): Los 403 por tope de plan (`app/services/plans.py`) no son RBAC:** dependen de la organización, no del rol. Un ADMINISTRADOR en una org FREE al tope recibe 403 al crear el tercer usuario.

---

## 4. Multi-tenancy (ver también ARCHITECTURE.md §4)

- **Aislamiento por organización**: fuerte pero de cobertura desigual (solo ~6 módulos usan los helpers `get_tenant_scoped`/`scoped_query`; el resto filtra a mano).
- **Aislamiento por sucursal**: **NO enforced a nivel framework** — ad-hoc por router.
- **Impersonación** (staff → org): dos mecanismos. (a) cookie `support_org_id` (la que realmente afecta queries, leída en la precedencia de `get_current_active_organization`); (b) `POST /api/platform/impersonate` — **audita** (`PlatformAuditLog` START/END con `reason`) pero es un **stub**: no emite JWT scoped ni marca `impersonator_id`.
- **Huella de escrituras en org ajena** (2026-12-11): si un SUPERADMIN hace POST/PUT/PATCH/DELETE en una organización donde no tiene membresía activa (por `X-Organization-ID` o la cookie), `get_current_active_organization` marca la petición y `AuditoriaPlataformaMiddleware` (`app/core/auditoria_plataforma.py`) guarda un `PlatformAuditLog` `TENANT_WRITE_AS_PLATFORM` con actor, organización, método, ruta, status y vía, en sesión propia (queda aunque el handler falle). Se lee en `GET /api/platform/audit/logs?action=TENANT_WRITE_AS_PLATFORM`.

---

## 5. ⚠️ Huecos de seguridad conocidos

Priorizados; la numeración es la de la auditoría original y no se recicla. Cada hueco dice su estado: **ABIERTO**, **PARCIAL** o **RESUELTO** (con fecha). Resumen al 2026-12-15: resueltos 1, 3, 4, 7, 8, 10 a 24; parciales 2, 5, 6 y 9; ninguno abierto.

1. **RESUELTO 2026-12-11 — SECRET_KEY con fallback hardcodeado** (`security/config.py`). Falla cerrado: en producción la app no arranca sin `SECRET_KEY` o con el valor público del repositorio (`resolver_secret_key`). "Producción" = `DATABASE_URL` de Postgres, salvo `ATLAS_ENTORNO=desarrollo|dev|local|pruebas|test`; `ATLAS_ENTORNO` con cualquier otro valor la fuerza aunque la base sea SQLite. El VPS no define ninguna variable de "entorno" (solo `DATABASE_URL` de Postgres y `SECRET_KEY` propia, verificado 2026-12-11), así que arranca igual. El `docker-compose.yml` local lleva `ATLAS_ENTORNO: desarrollo`; un script o API levantados a mano contra un Postgres desechable necesitan `SECRET_KEY` o `ATLAS_ENTORNO=desarrollo`. El fallback queda solo para SQLite (pruebas). Prueba: `tests/test_seg3_plataforma.py`.
2. **PARCIAL — Branch scoping no enforced** — `ctx_id`/`ctx_type` del token no se aplican a queries; `tenant_query` solo filtra por org. Se cierra endpoint por endpoint, no a nivel framework. **Cubierto** (regla de `app/services/metricas_ventas.py`: `ambito_con_eleccion` en reportes que dejan elegir sucursal, `ambito_sin_eleccion` en los que no; dueño/administrador/superadmin ven la organización o eligen una sucursal de SU organización —ajena: 404—; gerente y roles de piso, solo la suya): 2026-11-24 `/reports/audit/discrepancies` y `/reports/command-center/stats`; 2026-12-11 (`fix/seg3-sucursal`, `tests/test_seg3_sucursal.py`) `/reports/daily-summary`, `/reports/sales-by-hour`, `/reports/by-waiter`, `/reports/export/csv`, `/reports/dashboard` y `/sales/stats` (sucursal de otra org → 404), `/reports/product/{id}`, `/reports/aging-report`, `/inventory/kardex/{id}` (el gerente ya no elige sucursal), `/cash/{id}/pdf|ticket|audit-log` (sin sucursal asignada solo la oficina), `/branch/dashboard` (`X-Branch-ID` solo para la oficina), `/transfers/*` (los demás solo su sucursal; `source_branch_id` de otra org → 404) y `/logistics/shipments/{id}/receive` (sucursal de la org; los demás, la suya). Ya estaban bien: `/sales/` y su detalle/impresión, `/reports/inicio`, `/reports/valor-inventario`, `/cash/branch-summary`, `/customers/cobranza`, `/products/stats/*`, `/products/hq-inventory`, `/inventory/adjust|transfer`, conteos y bodegas. **Sigue abierto:** `/returns/` (hueco 21); `GET /expenses/` y `GET /purchases/` (cualquier rol con el módulo lista toda la organización y filtra por cualquier `branch_id`); `GET /hr/attendance/report`; listas operativas de gastro (`/tables/areas`, `/kitchen/*`, `/bar/bottles`) que filtran por cualquier `branch_id` de la org; `POST /printer/print-return/{id}` (GERENTE imprime devoluciones de otra sucursal, mismo `HQ_ROLES`).
3. **RESUELTO 2026-11-24 — `set-support-context` sin guard de auth.** `POST /api/platform/set-support-context` y `clear-support-context` (`app/main.py`) exigen `require_platform_admin` (SUPERADMIN o SUPPORT), y el lector de la cookie (`app/core/tenant_context.py`) la ignora si quien la trae no es personal de plataforma. Sigue abierto lo que describe el hueco 9: fijar el tenant por esta cookie no pasa por el flujo `/impersonate` auditado.
4. **RESUELTO 2026-11-24 — `context/switch` no validaba la sucursal.** Ahora la sucursal debe ser de una organización donde el usuario tiene membresía activa (el SUPERADMIN entra a cualquiera); si no, 404.
5. **PARCIAL — SUPERADMIN + `X-Organization-ID` sin verificación de membresía** (por diseño) — amplifica el impacto de un token superadmin comprometido. Desde 2026-12-11 cada escritura en una organización donde no es miembro queda en `PlatformAuditLog` (`TENANT_WRITE_AS_PLATFORM`, ver §4). **Sigue abierto:** el acceso no se restringe (sin motivo obligatorio ni expiración), las lecturas no se registran y el renglón de los datos (venta, cliente…) no lleva marca propia.
6. **PARCIAL — Ids de otra organización aceptados en el cuerpo.** Los ids de la ruta los cubre `get_tenant_scoped` (o un filtro explícito); los del cuerpo o la query se guardaban tal cual, y como los ids enteros son globales la fila quedaba ligada a datos ajenos. Barrido del 2026-12-11 (`tests/test_seg3_tenancy.py`, un caso por fuga): ahora responden 404 (422 en el departamento/marca del producto) el cliente de cotizaciones (alta y edición), tickets pausados, citas y apertura de mesa; el usuario de profesionales, meseros y expedientes de RR.HH.; la sucursal de áreas y mesas, estaciones y rutas de cocina, comandas, botellas, recursos y profesionales de agenda, el ajuste de inventario de un administrador y la recepción de entradas de mercancía; la sucursal base al editar un empleado (se llevaba el expediente a la otra tienda); la variante de recetas e insumos, comandas, botellas y renglones de entrada de mercancía (la respuesta enseñaba SKU y código); el departamento y la marca al editar un producto; y en el surtido de traspasos, la sucursal origen y que cada renglón sea de la misma orden (sumaba lo recibido a la orden de otra tienda). Helpers: `app/core/tenant_refs.py` (`exigir_de_la_org`, `exigir_varios_de_la_org`, `exigir_usuario_de_la_org`). **Sigue abierto:** `linked_package_id` de los escalones de precio no se valida (solo guarda el id); los módulos gastro, agenda y recetas resuelven la org con `_resolve_org_id(user)` (primera membresía) y no con `X-Organization-ID`; `TenantMixin.organization_id` es nullable (en producción, al 2026-12-11, solo `box_types` 2/2 y `container_types` 3/3 —semilla vieja de `scripts/init_users.py`— y `purchase_recommendations` 67/67 tienen filas sin org; las dos primeras no las ve ninguna tienda porque toda lectura filtra por org, y las recomendaciones nacían sin org en `app/subscribers/abasto.py`, ya corregido para las nuevas).
7. **RESUELTO 2026-12-11 — Bypass de gating por módulo para ADMIN/DUEÑO.** `require_module` ya no exime a ADMINISTRADOR ni a DUEÑO; solo al SUPERADMIN de plataforma (§3.B). Antes de quitarlo se midió producción (solo lectura, 2026-12-11) con la misma regla que la interfaz: de las 9 organizaciones, los módulos con candado que están apagados (quotes, logistics/warehouse, variants, purchasing, finance, appointments, hr en casi todas; además crm y labels en Novedades Kaory, apagados a propósito con fila `is_enabled = false`) no tienen datos que solo un admin con bypass pudo crear: cero cotizaciones, órdenes de compra, gastos, citas, embarques, cajas, conteos o productos con más de una variante; los 12 empleados vienen de «Mi expediente» (abierto) y Kaory no tiene clientes. El único uso real era `PUT /products/variants/{id}` sobre la variante única (ligar código en el conteo, ficha, escáner), que ahora pide `catalog` (§3.B). Las etiquetas no dejan rastro en la base: si un admin de Kaory imprimía etiquetas a mano, ahora necesita que la plataforma le encienda `labels`. Prueba: `tests/test_seg3_modulos.py`.
8. **RESUELTO 2026-11-24 — Login resolvía la org con el PRIMER `UserOrganization` sin filtrar `is_active`.** El login (y el acceso a cortes) solo considera membresías activas, en orden fijo. Un usuario multi-org sigue entrando a la primera de ese orden y cambia con `X-Organization-ID`.
9. **PARCIAL — Impersonación real es un stub** — sin claim `impersonator_id`. Desde 2026-12-11 lo que escribe el SUPERADMIN dentro de una organización ajena (por cabecera o por la cookie de soporte) queda en la bitácora con actor, organización, ruta y status (hueco 5). **Sigue abierto:** `/impersonate` no fija el contexto ni emite un token con vigencia corta y motivo; el contexto lo pone `set-support-context` aparte, sin `reason`.
10. **RESUELTO 2026-12-11 — Platform: gating inconsistente.** SUPPORT es de solo lectura en `/api/platform/*`: `support_solo_lectura` (`app/modules/platform/dependencies.py`, a nivel del paquete) le responde 403 en cualquier POST/PUT/PATCH/DELETE salvo `/impersonate` y `/impersonate/exit`; `set-support-context`/`clear-support-context` (`app/main.py`) siguen abiertos a SUPPORT. Además llevan `require_superadmin` en el handler (por si alguien quita la regla del paquete): crear organización, `PUT /organizations/{id}` entero (antes SUPPORT editaba todo menos `plan`), archivar/desarchivar, suspender/activar, `PATCH …/industry`, `apply-preset`, `reset-preset`, `PATCH …/modules/{key}` y `GET /audit/logs`. Desde 2026-11-24 ya eran de SUPERADMIN `bootstrap`, `admins`, `export` y `DELETE`. La regla del paquete también cierra a SUPPORT sucursales, usuarios, avisos, flags, presets, API keys y alertas (scan/ack/resolve). En producción no hay usuarios SUPPORT (2 SUPERADMIN, verificado 2026-12-11). Prueba: `tests/test_seg3_plataforma.py`.
11. **RESUELTO 2026-09-19 — `users` core sin control de rol.** Listar, ver, crear, editar y borrar usuarios exige `require_admin_or_owner` (`app/modules/users/router.py`), y desde 2026-12-09 la sucursal que se asigna debe ser de la misma organización.
12. **RESUELTO 2026-11-24 — Cookies `secure=False`.** `access_token` y `support_org_id` salen con `Secure` según `COOKIE_SECURE` (`app/core/security/cookies.py`): `auto` (por omisión) = solo si la petición llegó por https (`X-Forwarded-Proto`), `true` = siempre, `false` = nunca.
13. **RESUELTO 2026-12-09 — `CLIENTE` alcanzaba la API de la tienda.** Quedó confinado al portal (§3.C).
14. **RESUELTO 2026-12-09 — Devolución cargada a un turno de caja ajeno.** `cash_session_id` debe ser de la organización y de la sucursal de la venta o de quien devuelve (`app/routers/returns.py`); al aprobar, el turno original solo se usa si es de la misma organización y sucursal (`app/crud/returns.py`).
15. **RESUELTO 2026-12-09 — Usuario asignado a una sucursal de otra organización** (`PUT /api/users/{id}` con `branch_id` ajeno): 400.
16. **RESUELTO 2026-12-09 — Cajera cambiaba el precio de lista.** Solo ADMINISTRADOR, DUEÑO y GERENTE (`ROLES_PRECIO_DE_LISTA`, `exigir_cambio_de_precio_de_lista` en `app/modules/products/services/precio_sucursal.py`): edición de producto sin sucursal, edición de variante e importación. Si el precio no cambia, no hay 403. **Excepción por tienda (2026-12-14):** con `organization.cajera_cambia_precio_lista` encendido (Empresa → Precios, solo ADMINISTRADOR/DUEÑO; apagado por omisión) la CAJERA también lo cambia (`cambia_precio_de_lista`); el VENDEDOR no. Lo pidieron Kaory, Coqueta, America y Andy, donde la cajera pone los precios.
17. **RESUELTO 2026-12-09 — Portal entre organizaciones.** `/api/portal/accounts`, saldo, movimientos y cotizaciones buscaban el correo en todas las organizaciones, y el registro público se ligaba a un cliente existente sin verificar el correo. Ver §3.D. También se quitó el respaldo a la organización 1 en la cuenta de muestra del admin.
18. **RESUELTO 2026-12-09 — `/api/setup/initialize` cambiaba el giro a voluntad.** El giro decide qué módulos se pueden encender. ADMIN/DUEÑO lo eligen una vez (mismo giro = idempotente; otro = 409); `ATLAS_ONE_ENTERPRISE` solo lo asigna SUPERADMIN (403).
19. **RESUELTO 2026-12-09 — El 500 devolvía el texto de la excepción** (SQL, datos). Ahora responde `{"detail": "Error interno del servidor (código X).", "error_id": X}` y el log `app.errors` guarda el detalle con el mismo `error_id`.
20. **RESUELTO 2026-12-11 — GERENTE veía totales de toda la organización** en reportes que no pasaban por el ámbito por rol (`/reports/daily-summary`, `/sales-by-hour`, `/by-waiter`, `/export/csv` con `branch_id` 0 u omitido, `/reports/product/{id}`, `/reports/aging-report`). Todos usan ya `metricas_ventas.ambito_con_eleccion` / `ambito_sin_eleccion` (detalle en el hueco 2).
21. **RESUELTO 2026-12-11 — GERENTE aprobaba devoluciones de otras sucursales.** En `/api/returns` el gerente es de sucursal (`_devolucion_visible` de `app/routers/returns.py`): lista y `/stats` solo de la suya aunque mande otro `branch_id`; detalle, `approve`, `reject` y `autorizar` de otra tienda → 404; el PIN de un gerente solo autoriza devoluciones de su sucursal (el de dueño/administrador, de cualquiera). `metricas_ventas.resolver_ambito` (HQ_ROLES) no cambió: sigue rigiendo los reportes.
22. **RESUELTO 2026-12-11 — SOPORTE_OPERATIVO cobraba y VENDEDOR daba de alta productos.** La caja exige `require_rol_de_caja` (`app/core/security/guards.py`, lista blanca `ROLES_DE_CAJA` = administrador, dueño, gerente, cajero y vendedor; superadmin pasa): `POST /api/sales/`, `DELETE /api/sales/{id}`, `/api/cash` (abrir, corregir saldo inicial, cerrar, cierre guiado, movimientos, entradas y salidas), `POST /api/returns/` y `/autorizar`, y `POST /api/quotes/{id}/convert-to-sale` → 403 para SOPORTE_OPERATIVO (y cualquier rol nuevo). El VENDEDOR sigue cobrando (su menú tiene Cobrar y Corte). El catálogo exige `PRODUCT_ADVANCED_ROLES` (`exigir_rol_de_catalogo`): `POST /api/products/`, `PATCH /api/products/variants/{id}/branch-status` y altas/ediciones/bajas de `/api/departments` y `/api/brands` → 403 para VENDEDOR y SOPORTE_OPERATIVO (el vendedor conserva fotos, `ROLES_FOTOS`). Pruebas: `tests/test_seg3_roles.py`.
23. **RESUELTO 2026-12-11 — Los seeds de presets pisaban la plataforma.** `industry_presets.editado_en_plataforma` (ALTER en `railway_init.py`): el `PUT`/`POST /api/platform/presets` lo marca y `seed_modules_and_presets` (`scripts/init_presets_v2.py`, corre en cada deploy) ya no reescribe esa fila; las no editadas siguen la lista del código, y los presets que faltan se insertan. Un `PUT` con `editado_en_plataforma: false` devuelve el preset al código. Y `apply_industry_preset` solo enciende módulos `disponible` (`app/services/estado_modulos.py`): ni `oculto` ni `en_construccion` (la interfaz los esconde, encenderlos por preset solo abría endpoints que nadie ve); lo ya encendido a mano no se apaga. `/api/setup/initialize` ya no aplica preset (solo fija el giro). Prueba: `tests/test_seg3_modulos.py`.
24. **RESUELTO 2026-12-15 — Login sin freno ni forma de cerrar sesiones.** `/api/auth/login` aceptaba intentos sin límite (un PIN de 4 dígitos son 10 000 intentos) y decía si el usuario existía ("Usuario incorrecto" vs "PIN incorrecto"); un JWT robado o de alguien desactivado valía sus 12 h. Ahora: freno por equipo/usuario (429), un solo mensaje, `tv` en el token y verificación en dos pasos opcional (§2). El freno vive en memoria (un worker): un deploy lo reinicia. Prueba: `tests/test_plataforma_fase3.py`.
