# Bodegas · Fase 1: entradas y salidas con autorización + rol Bodeguero — Implementation Plan

> **For agentic workers:** implementa tarea por tarea, en orden. Cada paso usa casilla
> (`- [ ]`). Prueba primero, luego código. No pases a la siguiente tarea con pruebas rojas.

**Goal:** Un bodeguero registra entradas de proveedor y salidas (merma, devolución a proveedor,
uso interno) de su ubicación como documentos con folio y renglones. Las entradas se aplican al
momento; las salidas no descuentan hasta que admin, dueño o gerente las aprueba.

**Architecture:** Módulo nuevo `app/modules/bodegas/` (models, schemas, services, router). Dos
tablas que crea `create_all`. El kardex sigue siendo `inventory_movements` con los tipos que ya
existen y `reference = folio`. Rol nuevo `BODEGUERO` en el enum `role` de Postgres. Pantalla
`/bodega` en el admin.

**Tech Stack:** FastAPI + SQLAlchemy (pytest, SQLite en memoria) · React + TS (vitest).

**Spec:** `docs/superpowers/specs/2026-12-03-bodegas-design.md` §3–§7, §10 (fase 1), §12.

## Global Constraints

- **`app/routers/sales.py` no se toca.** Tampoco `stock_on_hand` cambia de forma en esta fase.
- Fuera de esta fase: traspasos, `qty_bodega`, `branches.tiene_bodega`, movimiento interno,
  retiro de «Logística». Los tipos `TRASPASO` e `INTERNO` existen como constantes pero la API
  los rechaza con 422 «Disponible en la siguiente versión».
- Estados y tipos como `String` con constantes Python. No se agregan valores a `MovementType`.
- Cantidades `Numeric(10, 2)` / `Decimal`; nunca float.
- PKs enteras; `variant_id` es `String(36)`; toda tabla lleva `organization_id` y toda query lo
  filtra.
- Candados: documento (`with_for_update`) → filas de `stock_on_hand` ordenadas por id. Releer
  con `populate_existing()` si la fila pudo cargarse antes sin candado.
- Gate: `require_module("logistics", "warehouse")`.
- Confinamiento por sucursal en `services`, no en el router: BODEGUERO y GERENTE solo su
  `users.branch_id`; ADMINISTRADOR y DUEÑO cualquier sucursal activa de la organización.
- Mensajes de error en español, accionables.
- Pruebas: en la imagen docker local (memoria «Correr pruebas en esta máquina»); vitest con
  `NODE_OPTIONS=--no-experimental-webstorage`. Siempre `--ignore=tests/test_cash_complete.py`.
- Nada de commit ni push sin que el usuario lo pida. `main` es producción.

## Modelo de datos

| Tabla | Columnas |
|---|---|
| `movimientos_bodega` | `id`, `organization_id`, `folio` (único por org), `tipo`, `estado`, `branch_id`, `destino_branch_id` (null), `motivo`, `proveedor`, `notas`, `creado_por_user_id`, `created_at`, `enviado_at`, `enviado_por_user_id`, `resuelto_at`, `resuelto_por_user_id`, `nota_resolucion` |
| `movimientos_bodega_lineas` | `id`, `organization_id`, `movimiento_id`, `variant_id`, `cantidad`, `costo_unitario` (null), `cantidad_recibida` (null), `resolucion` (null) |

Las columnas de traspaso (`destino_branch_id`, `cantidad_recibida`, `resolucion`) nacen ya para
no migrar en la fase 2.

---

## Tarea 1 — Rol BODEGUERO

**Archivos:** `app/modules/users/models.py`, `scripts/railway_init.py`,
`app/core/role_permissions.py`, `app/ui/nav_registry.py`, `frontend/src/types/auth.ts`,
`frontend/src/utils/enumsEspanol.ts`, `frontend/src/utils/rutaInicio.ts`,
`frontend/src/components/layout/navConfig.ts`, `frontend/src/pages/core/Users.tsx`,
`frontend/src/pages/platform/PlatformUsers.tsx`.

- [ ] Prueba `tests/test_rol_bodeguero.py`: un usuario BODEGUERO se crea, inicia sesión y
      `/me/context` devuelve su rol.
- [ ] `Role.BODEGUERO = "BODEGUERO"`.
- [ ] `railway_init.py`: bloque AUTOCOMMIT `ALTER TYPE role ADD VALUE IF NOT EXISTS 'BODEGUERO'`,
      junto al de `industrytype`, solo si el dialecto es Postgres. Idempotente.
- [ ] `role_permissions.py`: entrada explícita para el rol (solo inventario de lectura y
      bodegas) y su tipo de interfaz. Verificar que ningún `dict[role]` truene con `KeyError`.
- [ ] Frontend: tipo, etiqueta «Bodeguero», `ROLE_ROUTES.BODEGUERO = ['/bodega', '/hr/me']`,
      ruta de inicio `/bodega`, opción en los selectores de rol de usuarios.
- [ ] Prueba de aislamiento (misma `tests/test_rol_bodeguero.py`): con token de bodeguero,
      `POST /api/sales/`, `GET /api/sales/`, `GET /api/sales/stats`, `GET /api/cash/…` (sesión
      actual e historial), `GET /api/reports/…` (inicio) y `GET /api/customers/` responden 403.
      Donde hoy respondan 200 por «no es cajero», agregar el rechazo en ese endpoint y anotarlo
      en el reporte de la tarea. **No** tocar el cuerpo de `create_sale`: el rechazo va en una
      dependencia o al inicio del handler, antes de cualquier lógica.
- [ ] Vitest: `navConfig.test.ts` y `rutaInicio.test.ts` cubren el rol nuevo.

## Tarea 2 — Modelos y folio

**Archivos:** `app/modules/bodegas/__init__.py`, `models.py`; `app/models/__init__.py`.

- [ ] Constantes de tipo y estado; `TIPOS_SALIDA = (MERMA, DEVOLUCION_PROVEEDOR, USO_INTERNO)`.
- [ ] Modelos `MovimientoBodega` y `MovimientoBodegaLinea` (tabla de arriba), relación `lineas`
      con `cascade="all, delete-orphan"`. `UniqueConstraint(organization_id, folio)`.
- [ ] `services.siguiente_folio(db, org_id)` → `BOD-000001`: máximo actual + 1 bajo candado de
      la fila de la organización; el índice único es el respaldo ante una carrera.
- [ ] Prueba `tests/test_bodegas_modelos.py`: `create_all` crea las tablas; dos documentos
      seguidos reciben folios consecutivos; dos organizaciones no comparten consecutivo.

## Tarea 3 — Servicios: ámbito, disponible y borradores

**Archivo:** `app/modules/bodegas/services.py`, `schemas.py`.

- [ ] `ubicaciones_del_usuario(db, user, org_id)` y `exigir_ubicacion(db, user, org_id,
      branch_id)` (403 si no es suya; 404 si no es de la organización).
- [ ] `es_oficina(user)` = ADMINISTRADOR, DUEÑO, GERENTE.
- [ ] `apartado(db, org_id, branch_id, variant_ids)` = suma de renglones en documentos
      `PENDIENTE` de esa ubicación. `disponible = qty_on_hand − apartado`.
- [ ] `existencias(db, org_id, branch_id, q, pagina)` → variante, nombre, SKU, código,
      `existencia`, `apartado`, `disponible`. Sin costos ni precios. `q` busca nombre, SKU y
      código de barras (reusar `conteos.services.resolver_codigo` para el código exacto).
- [ ] `crear_borrador`, `editar_borrador`, `cancelar_borrador`: validan tipo permitido en esta
      fase, variantes de la organización, cantidades > 0, sin variantes repetidas (se suman),
      `motivo` obligatorio en salidas. Editar y cancelar solo en `BORRADOR`.
- [ ] Pruebas `tests/test_bodegas_borradores.py`: cada validación; bodeguero no crea en otra
      sucursal; otra organización no ve el documento (404).

## Tarea 4 — Entrada de proveedor

- [ ] `aplicar_entrada(db, mov, user)`: exige `BORRADOR` y tipo entrada; bajo candado, por
      renglón crea la fila de `stock_on_hand` si falta (sin filtrar org al buscarla, igual que
      `fijar_existencia`), suma, escribe `InventoryMovement` `ADJUSTMENT_IN` con
      `reference = folio` y `notes = "Entrada de proveedor · <proveedor>"`. Estado `APLICADA`.
- [ ] Prueba `tests/test_bodegas_entrada.py`: existencia sube lo capturado; kardex con folio;
      aplicar dos veces → 409 y la existencia no se duplica; variante sin fila de stock en esa
      sucursal queda creada y activa.

## Tarea 5 — Salidas con autorización

- [ ] `solicitar(db, mov, user)`: `BORRADOR → PENDIENTE`; valida que cada renglón quepa en
      `disponible` (existencia − apartado de **otros** documentos); si no, 422 con producto,
      pedido y disponible.
- [ ] `aprobar(db, mov, user, nota)`: solo oficina; quien lo creó no aprueba salvo
      ADMINISTRADOR/DUEÑO; GERENTE solo de su sucursal. Bajo candado revalida existencia real;
      si falta, 409 «Ya no hay suficientes piezas de X: quedan N y el documento pide M» y el
      documento sigue `PENDIENTE`. Si alcanza, resta y escribe `ADJUSTMENT_OUT` con
      `reference = folio` y `notes = "<Merma|Devolución a proveedor|Uso interno> · <motivo>"`.
      Estado `APROBADA`.
- [ ] `rechazar(db, mov, user, nota)`: `nota` obligatoria; libera el apartado; estado
      `RECHAZADA`.
- [ ] Pruebas `tests/test_bodegas_salidas.py`:
      - pendiente no descuenta y sí aparta (un segundo documento por las mismas piezas rebota);
      - aprobar descuenta una sola vez (segunda aprobación → 409);
      - rechazar libera;
      - bodeguero no aprueba (403); gerente no aprueba lo propio (403) ni de otra sucursal;
        admin sí aprueba lo propio;
      - venta intermedia que deja sin existencia → aprobar responde 409 y nada cambia.
- [ ] `tests/test_candados_bodegas.py`: vigila que `aprobar` y `aplicar_entrada` conserven
      `with_for_update` (mismo estilo que `tests/test_candados_dinero.py`).

## Tarea 6 — Router

**Archivos:** `app/modules/bodegas/router.py`, `app/main.py`.

- [ ] Endpoints de la fase 1 del spec §6: `GET /ubicaciones`, `GET /existencias`,
      `GET|POST /movimientos`, `GET|PUT|DELETE /movimientos/{id}`, `POST …/aplicar`,
      `…/solicitar`, `…/aprobar`, `…/rechazar`, `GET /pendientes`. Montado en `/api/bodegas`.
- [ ] `enviar`, `recibir`, `resolver`, `/interno` **no** se registran todavía.
- [ ] Prueba `tests/test_bodegas_router.py`: módulo apagado → 403; recorrido completo
      entrada → salida → aprobación por HTTP; listado filtra por tipo, estado y fechas (día de
      México); CAJERO → 403 en todo el router.

## Tarea 7 — Pantalla `/bodega`

**Archivos:** `frontend/src/api/bodegas.ts`, `frontend/src/pages/bodega/Bodega.tsx`,
`DocumentoBodega.tsx`, lógica pura en `frontend/src/pages/bodega/documento.ts`,
`frontend/src/App.tsx`, `navConfig.ts`.

- [ ] `documento.ts` (puro, con vitest): acciones permitidas según estado y rol; validación de
      renglones; etiquetas de tipo y estado en español.
- [ ] `Bodega.tsx`: `CabeceraPagina`; selector de ubicación solo si hay más de una; pestañas
      «Existencias», «Movimientos» y, para oficina, «Autorizaciones» con contador
      (`GET /pendientes`). Botones «Entrada» y «Salida». Tabla en escritorio, `ListaTarjetas` en
      teléfono.
- [ ] `DocumentoBodega.tsx`: cabecera (tipo, motivo, proveedor, notas), buscador de producto
      (nombre, SKU o código; Enter agrega y enfoca la cantidad), renglones editables, y los
      botones que devuelva `documento.ts`. Rechazar pide nota en `ui/Modal`.
- [ ] Ruta `/bodega` y `/bodega/movimientos/:id` con `RutaPorRol`; ítem «Bodega» en `ALL_NAV`
      (grupo Inventario, `module: 'logistics'`) y en `ROLE_ROUTES` de ADMINISTRADOR, DUEÑO,
      GERENTE y BODEGUERO.
- [ ] Guardias que deben seguir verdes: `coloresPorTokens`, `overlaysFueraDelKit`,
      `botonesDelKit`, `responsivoOla2` (agregar la página), `estadoModulos`, `navConfig`.
- [ ] `npx tsc --noEmit` limpio y presupuesto de bundle sin exceder (la pantalla va con
      `lazy()`).

## Tarea 8 — Verificación y documentación

- [ ] Suite completa de backend: el conteo de fallos no sube respecto a `origin/main`.
- [ ] Vitest completo, `tsc`, `vite build`.
- [ ] Recorrido en navegador con el stack local (`docker compose up -d`): crear bodega tipo
      Almacén, usuario bodeguero, entrada, salida, aprobar como admin, revisar kardex. Capturas
      a 390, 768 y 1440.
- [ ] Concurrencia contra Postgres desechable: dos aprobaciones simultáneas del mismo documento
      descuentan una sola vez; dos solicitudes simultáneas por las mismas piezas no sobre-apartan.
- [ ] `docs/API_REFERENCE.md`, `docs/DATA_MODEL.md`, `docs/RBAC.md` (rol nuevo),
      `docs/FRONTEND_VIEWS.md`, `docs/ONTOLOGY.md`. `ESTADO-DE-MODULOS.md` no cambia hasta la
      fase 4.

## Preguntas abiertas (no bloquean la fase 1)

- Piloto: Eleven Boutique (org 17). Falta decidir a qué usuarios se les da el rol.
- ¿El gerente autoriza, o solo admin y dueño? El plan asume que el gerente sí, en su sucursal.
- ¿La entrada de proveedor debe poder dar de alta un producto que aún no existe en el
  catálogo? El plan asume que no: el producto se crea antes en Productos.
