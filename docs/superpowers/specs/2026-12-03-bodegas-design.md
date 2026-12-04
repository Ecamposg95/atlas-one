# Bodegas: entradas, salidas y traspasos — diseño

**Fecha:** 2026-12-03 · **Estado:** aprobado en charla, pendiente de revisión del spec ·
**Caso guía:** Eleven Boutique (org 17): bodegas centrales y tiendas que además tienen su
propia bodega. **Quién lo usa:** un rol nuevo «Bodeguero» que captura a mano (buscar por nombre o
SKU y teclear cantidad); admin, dueño y gerente autorizan.

## 1. Problema

El sistema ya lleva existencias por sucursal y ya admite sucursales de tipo «Almacén»
(`BranchType.WAREHOUSE`, `can_sell = False`), pero no hay forma ordenada de operar una bodega:

- Entradas y salidas solo existen como «ajuste +/−» de **un** producto con una nota libre
  (`POST /api/inventory/adjust`). No hay documento con folio, motivo ni varios renglones, y
  nadie autoriza una merma.
- Hay **dos** traspasos que no se hablan: uno inmediato (`POST /api/inventory/transfer`) y otro
  por pasos en «Logística» (`app/routers/transfers.py`: solicitar → surtir → enviar → recibir).
  Ninguno registra qué pasó con lo que no llegó.
- Una tienda con trastienda no puede decir cuánto tiene en piso y cuánto en bodega.
- Quien opera la bodega necesita un usuario que no vea ventas ni dinero; hoy no existe ese rol.
- El módulo `warehouse` está «en construcción» y sus claves están cruzadas con `logistics`
  (`docs/presets/ESTADO-DE-MODULOS.md` §4).

Decisiones tomadas con el usuario el 2026-12-03:

| Pregunta | Decisión |
|---|---|
| Operación | Híbrida: bodegas centrales + tiendas con bodega propia |
| Traspaso | Envío y recepción: sale del origen, queda en tránsito, el destino confirma lo recibido |
| Diferencia al recibir | Queda pendiente de aclarar; la resuelve admin/dueño/gerente (merma, regreso al origen o error de conteo) |
| Otros movimientos | Entrada de proveedor, merma o daño, devolución a proveedor, uso interno / muestra |
| Autorización de salidas | **Siempre** (toda salida que no sea traspaso); no descuenta hasta aprobarse |
| Bodega de tienda | Cuenta como disponible para la caja; se ve aparte cuánto hay en piso y cuánto en bodega |
| Quién opera | Rol nuevo «Bodeguero» |
| Captura | A mano por ahora; el buscador acepta código de barras para automatizar después |

## 2. Ubicaciones

**Bodega central** = `Branch` con `branch_type = WAREHOUSE` y `can_sell = False`. No se crea
ninguna tabla: sus existencias son filas de `stock_on_hand` como las de cualquier sucursal. No
cuenta para el tope de sucursales del plan (ya es así: `plans.py` solo cuenta `can_sell`).

**Bodega de tienda** = una parte de la existencia de la tienda, no otra sucursal. Columna nueva
`stock_on_hand.qty_bodega` (Numeric(10,2), default 0): «de `qty_on_hand`, cuántas piezas están
en la trastienda».

- En bodega (lo que se muestra) = `min(qty_bodega, qty_on_hand)`; en piso = `qty_on_hand` − eso.
- La caja vende contra `qty_on_hand`, como hoy. **`create_sale` no se toca.** Si una venta deja
  `qty_on_hand` por debajo de `qty_bodega`, la lectura ya lo recorta; el siguiente movimiento
  del módulo normaliza la columna.
- Mover bodega ↔ piso es un movimiento interno de un paso (cambia `qty_bodega`, no
  `qty_on_hand`), sin tránsito ni autorización, y deja renglón en el historial del módulo.
- Se enciende por sucursal: `branches.tiene_bodega` (Boolean, default false). Con el interruptor
  apagado la tienda se ve como hoy.

Se descartó modelar la bodega de tienda como sucursal aparte ligada a la tienda: obligaría a
que `create_sale` descuente de dos ubicaciones (motor ATS-crítico) y duplicaría el catálogo
activo por sucursal.

## 3. Documento de movimiento

Módulo nuevo `app/modules/bodegas/` (`models.py`, `schemas.py`, `services.py`, `router.py`),
registrado en `app/models/__init__.py`. Tablas nuevas, las crea `create_all`.

**`movimientos_bodega`** (`MovimientoBodega`, `TenantMixin`, PK entera)

| Columna | Notas |
|---|---|
| `folio` | `BOD-000123`, consecutivo por organización |
| `tipo` | String: `ENTRADA_PROVEEDOR`, `MERMA`, `DEVOLUCION_PROVEEDOR`, `USO_INTERNO`, `TRASPASO`, `INTERNO` |
| `estado` | String, ver §4 |
| `branch_id` | Ubicación donde ocurre (origen en un traspaso) |
| `destino_branch_id` | Solo traspaso |
| `motivo` | Texto obligatorio en las salidas |
| `proveedor` | Texto libre opcional (entrada y devolución a proveedor) |
| `notas` | Opcional |
| `creado_por_user_id`, `created_at` | |
| `enviado_at`, `enviado_por_user_id` | Salidas: cuándo se pidió autorización. Traspaso: cuándo salió |
| `resuelto_at`, `resuelto_por_user_id`, `nota_resolucion` | Aprobación/rechazo, o recepción del traspaso |

**`movimientos_bodega_lineas`** (`MovimientoBodegaLinea`, `TenantMixin`)

| Columna | Notas |
|---|---|
| `movimiento_id` | FK entera |
| `variant_id` | `String(36)` (regla de oro #4) |
| `cantidad` | Numeric(10,2), > 0 |
| `costo_unitario` | Opcional, solo entrada de proveedor; informativo, no recalcula costo promedio |
| `cantidad_recibida` | Solo traspaso; se llena al recibir |
| `resolucion` | Solo traspaso con diferencia: `MERMA`, `REGRESO`, `ERROR_CONTEO` |

Estados y tipos son `String` con constantes Python (sin enum de Postgres). El kardex
(`inventory_movements`) sigue siendo el rastro de piezas: cada efecto escribe ahí con los tipos
que ya existen (`ADJUSTMENT_IN/OUT`, `TRANSFER_IN/OUT`) y `reference = folio`. No se agregan
valores a `MovementType` (enum de Postgres).

## 4. Estados y reglas

**Entrada de proveedor:** `BORRADOR → APLICADA` (o `CANCELADA`). Al aplicar suma a
`qty_on_hand` (y a `qty_bodega` si la ubicación es una tienda con bodega y así se indica).

**Salidas (merma, devolución a proveedor, uso interno):**
`BORRADOR → PENDIENTE → APROBADA | RECHAZADA`; `BORRADOR → CANCELADA`.

- Solo `APROBADA` descuenta existencia.
- Mientras está `PENDIENTE`, sus piezas quedan **apartadas**: disponible para bodega =
  `qty_on_hand` − suma de renglones en documentos `PENDIENTE` de esa ubicación. Otro documento
  del módulo (salida o traspaso) no puede tomar piezas apartadas.
- El apartado **no bloquea a la caja** en esta versión: `create_sale` no consulta el módulo. Si
  al aprobar ya no alcanza la existencia (se vendió mientras tanto), la aprobación se rechaza
  con un mensaje que dice qué producto y cuánto falta; quien autoriza corrige o rechaza el
  documento. En una bodega central no puede ocurrir porque no vende.
- Quien creó el documento no puede aprobarlo, salvo ADMINISTRADOR o DUEÑO.

**Traspaso:** `BORRADOR → EN_TRANSITO → RECIBIDO | CON_DIFERENCIA → RECIBIDO`;
`BORRADOR → CANCELADA`.

1. **Enviar** (origen): resta `cantidad` de cada renglón en el origen (`TRANSFER_OUT`). Las
   piezas quedan en tránsito: no son existencia de nadie.
2. **Recibir** (destino): captura `cantidad_recibida` por renglón; suma eso al destino
   (`TRANSFER_IN`). Si todo coincide → `RECIBIDO`. Si no → `CON_DIFERENCIA`.
3. **Resolver** (admin/dueño/gerente), por renglón con diferencia:
   - `MERMA`: la diferencia se da de baja (no entra a ningún lado; queda anotada).
   - `REGRESO`: vuelve a la existencia del origen (`TRANSFER_IN` al origen).
   - `ERROR_CONTEO`: sí llegó; entra al destino (`TRANSFER_IN`).
   - Si se recibió de más, la única resolución es `ERROR_CONTEO` con ajuste al origen
     (se descuenta el excedente del origen si lo tiene) o rechazo del excedente.
   Con todos los renglones resueltos → `RECIBIDO`.
- Un traspaso en tránsito no se cancela: se recibe (aunque sea en cero) y se resuelve.
- Aplica entre cualquier par de sucursales activas de la organización.

**Candados:** toda operación que mueve existencia toma `with_for_update()` sobre el documento
y luego sobre las filas de `stock_on_hand` ordenadas por id (orden global de candados de
CLAUDE.md §6: documento → existencias). Las transiciones son idempotentes por estado: aprobar
dos veces no descuenta dos veces.

## 5. Rol «Bodeguero»

`Role.BODEGUERO`. El tipo `role` es enum de Postgres: se agrega con
`ALTER TYPE role ADD VALUE IF NOT EXISTS 'BODEGUERO'` en AUTOCOMMIT dentro de
`scripts/railway_init.py` (mismo patrón que `industrytype`).

| Puede | No puede |
|---|---|
| Ver existencias de **su** sucursal (`users.branch_id`), sin costos ni precios | Ver ventas, caja, reportes, clientes |
| Crear y editar borradores de entrada, salida y traspaso desde su sucursal | Aprobar salidas |
| Aplicar entradas de proveedor | Resolver diferencias |
| Enviar traspasos y recibir los que llegan a su sucursal | Operar otra sucursal |
| Mover bodega ↔ piso si su sucursal tiene bodega | Entrar al POS |

ADMINISTRADOR, DUEÑO y GERENTE hacen todo lo del bodeguero y además aprueban y resuelven. El
GERENTE queda confinado a su sucursal; ADMINISTRADOR y DUEÑO eligen ubicación. El CAJERO no
entra al módulo en esta versión.

## 6. API (`/api/bodegas`, gate `require_module("logistics", "warehouse")`)

| Método y ruta | Quién | Qué hace |
|---|---|---|
| `GET /ubicaciones` | todos | Sucursales que el usuario puede operar, con `tiene_bodega` |
| `GET /existencias?branch_id&q` | todos | Existencia, apartado, en bodega y en piso por variante |
| `GET /movimientos?branch_id&tipo&estado&desde&hasta` | todos | Lista paginada |
| `POST /movimientos` | todos | Crea borrador (cabecera + renglones) |
| `GET /movimientos/{id}` · `PUT` · `DELETE` | todos | Detalle; editar o cancelar solo en `BORRADOR` |
| `POST /movimientos/{id}/aplicar` | todos | Entrada de proveedor |
| `POST /movimientos/{id}/solicitar` | todos | Salida → `PENDIENTE` |
| `POST /movimientos/{id}/aprobar` · `/rechazar` | oficina | Salidas |
| `POST /movimientos/{id}/enviar` | origen | Traspaso → `EN_TRANSITO` |
| `POST /movimientos/{id}/recibir` | destino | Traspaso → `RECIBIDO` o `CON_DIFERENCIA` |
| `POST /movimientos/{id}/resolver` | oficina | Diferencias |
| `GET /pendientes` | oficina | Conteo de salidas por aprobar y diferencias por resolver |
| `POST /interno` | todos | Mueve bodega ↔ piso en una tienda con bodega |

Errores con `detail` accionable en español. Toda query filtra `organization_id`.

## 7. Pantallas

- **Bodega** (`/bodega`): selector de ubicación (oficina), existencias con buscador (nombre, SKU
  o código de barras), botones «Entrada», «Salida», «Traspaso» y la bandeja «Por recibir». Es la
  pantalla de inicio del bodeguero.
- **Documento** (`/bodega/movimientos/:id`): cabecera, renglones con buscador de producto y
  cantidad, y los botones que correspondan al estado y al rol.
- **Autorizaciones** (pestaña dentro de `/bodega`, solo oficina): salidas pendientes y traspasos
  con diferencia. Un contador en el menú avisa cuántos hay.
- **Movimientos** (pestaña): historial filtrable.
- Kit del admin: `CabeceraPagina`, `BarraFiltros`, `ui/Modal`, tarjetas en teléfono
  (`useEsTelefono`), colores por tokens `dax-*`.
- En `Sucursales.tsx`, interruptor «Tiene bodega propia» (admin/dueño) para tiendas.

## 8. Lo que se retira

En la fase 2, «Logística» (`/logistics`, `app/routers/transfers.py`) y
`POST /api/inventory/transfer` dejan de usarse desde la interfaz: `/logistics` redirige a
`/bodega`. Las tablas `transfer_orders*` y sus datos se conservan; los endpoints viejos quedan
vivos hasta confirmar que nadie los llama. Antes de retirar se revisa en producción si hay
traspasos viejos sin recibir.

Las compras (`app/routers/purchases.py`, orden de compra con recepción) no cambian: la entrada
de proveedor de este módulo es para mercancía que llega sin orden de compra.

## 9. Reportes

- En tránsito no es existencia de ninguna sucursal: «Valor del inventario» lo muestra en un
  renglón aparte («En tránsito») a partir de los traspasos `EN_TRANSITO` y `CON_DIFERENCIA`.
- Las mermas aprobadas quedan consultables por periodo, ubicación y motivo desde «Movimientos».

## 10. Fases

1. **Entradas y salidas con autorización + rol Bodeguero.** Módulo, tablas, folio, entrada de
   proveedor, las tres salidas con su ciclo y apartado, pantalla Bodega con existencias,
   documento, autorizaciones e historial.
2. **Traspaso** con tránsito, recepción y diferencias; retiro de los dos traspasos viejos;
   renglón «En tránsito» en el valor del inventario.
3. **Bodega de tienda:** `qty_bodega`, `branches.tiene_bodega`, movimiento interno, columnas
   piso/bodega.
4. **Destapar el módulo:** unificar `warehouse`/`logistics`, estado `DISPONIBLE`, documentación
   (`ESTADO-DE-MODULOS.md`, `FRONTEND_VIEWS.md`, `API_REFERENCE.md`, `DATA_MODEL.md`, `RBAC.md`).

Mientras tanto la pantalla se entrega tras el gate `logistics`/`warehouse`, que la plataforma
enciende a mano para la organización piloto.

## 11. Fuera de alcance

- Costo promedio, valuación por lotes, caducidades, números de serie.
- Ubicaciones dentro de la bodega (pasillo, anaquel).
- Umbral para salidas sin autorización (si «autorizar siempre» estorba, se agrega después).
- Bloqueo de la caja por piezas apartadas.
- Captura con escáner de cámara, etiquetas de traspaso, impresión del documento.
- Solicitudes de surtido de la tienda a la bodega (el flujo «pedir → surtir» de Logística).

## 12. Riesgos

- **Enum `role` en Postgres:** si el `ADD VALUE` no corre antes de crear el primer bodeguero, el
  INSERT falla. Va en `railway_init.py`, que corre en cada deploy antes de levantar la API.
- **Lugares que enumeran roles a mano** (`role_permissions.py`, `nav_registry.py`,
  `navConfig.ts::ROLE_ROUTES`, `rutaInicio.ts`, `types/auth.ts`, `enumsEspanol.ts`,
  `Users.tsx`): un rol sin entrada cae en comportamientos por omisión distintos en cada uno. El
  plan los recorre uno por uno y fija con pruebas que el bodeguero no llega a ventas ni a caja.
- **RBAC débil** (CLAUDE.md §6): el confinamiento del bodeguero a su sucursal se impone en los
  servicios del módulo, no se confía en el framework. Los endpoints viejos de inventario y
  productos se revisan para que el rol nuevo no herede accesos por «no es cajero».
- **SQLite no prueba candados:** la concurrencia de aprobar/enviar/recibir se ejercita con un
  Postgres desechable, como `scripts/prueba_concurrencia_ventas.py`.
