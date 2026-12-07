// frontend/src/pages/bodega/documento.ts
import type { Existencia, LineaIn, LineaMovimiento, Resolucion } from '../../api/bodegas'

/**
 * Reglas del documento de bodega, sin React ni red para poder probarlas.
 *
 * Son el espejo de `app/modules/bodegas/services.py`: aquí solo se decide qué
 * se ENSEÑA (botones, campos, avisos antes de mandar). El servidor es el que
 * autoriza y valida de verdad; si una regla cambia allá, cámbiala aquí.
 */

// ── Etiquetas ────────────────────────────────────────────────────────────────
export const TIPOS: Record<string, string> = {
  ENTRADA_PROVEEDOR: 'Entrada de proveedor',
  MERMA: 'Merma',
  DEVOLUCION_PROVEEDOR: 'Devolución a proveedor',
  USO_INTERNO: 'Uso interno',
  TRASPASO: 'Traspaso',
}

/** Las salidas piden autorización; la entrada se aplica directo. */
export const TIPOS_SALIDA: readonly string[] = ['MERMA', 'DEVOLUCION_PROVEEDOR', 'USO_INTERNO']

/** Qué es cada salida, para quien la elige. */
export const AYUDA_SALIDA: Record<string, string> = {
  MERMA: 'Mercancía dañada, caducada o perdida.',
  DEVOLUCION_PROVEEDOR: 'Mercancía que regresa al proveedor.',
  USO_INTERNO: 'Mercancía que se usa en la tienda.',
}

export const ESTADOS: Record<string, string> = {
  BORRADOR: 'Borrador',
  PENDIENTE: 'Por autorizar',
  APROBADA: 'Autorizada',
  RECHAZADA: 'Rechazada',
  APLICADA: 'Aplicada',
  CANCELADA: 'Cancelada',
  EN_TRANSITO: 'En tránsito',
  RECIBIDO: 'Recibido',
  CON_DIFERENCIA: 'Con diferencia',
}

/** Un valor que este archivo no conoce se muestra legible, nunca vacío. */
function legible(valor: string | null | undefined): string {
  if (!valor) return '—'
  const limpio = valor.replace(/_/g, ' ').trim().toLowerCase()
  return limpio ? limpio.charAt(0).toUpperCase() + limpio.slice(1) : '—'
}

export const etiquetaTipo = (tipo: string | null | undefined): string => TIPOS[tipo ?? ''] ?? legible(tipo)
export const etiquetaEstado = (estado: string | null | undefined): string => ESTADOS[estado ?? ''] ?? legible(estado)

export type VarianteEstado = 'green' | 'red' | 'yellow' | 'blue' | 'slate'

/** Color del `Badge` del kit para cada estado. */
export function varianteEstado(estado: string | null | undefined): VarianteEstado {
  switch (estado) {
    case 'PENDIENTE':
    case 'EN_TRANSITO': return 'yellow'
    case 'APROBADA':
    case 'APLICADA':
    case 'RECIBIDO': return 'green'
    case 'RECHAZADA':
    case 'CON_DIFERENCIA': return 'red'
    case 'BORRADOR': return 'blue'
    default: return 'slate'
  }
}

export const esSalida = (tipo: string | null | undefined): boolean => TIPOS_SALIDA.includes(tipo ?? '')
export const esEntrada = (tipo: string | null | undefined): boolean => tipo === 'ENTRADA_PROVEEDOR'
export const esTraspaso = (tipo: string | null | undefined): boolean => tipo === 'TRASPASO'
/** El proveedor se captura al recibirle y al devolverle. */
export const llevaProveedor = (tipo: string | null | undefined): boolean =>
  tipo === 'ENTRADA_PROVEEDOR' || tipo === 'DEVOLUCION_PROVEEDOR'

// ── Roles ────────────────────────────────────────────────────────────────────
/** Autorizan y rechazan salidas, y ven costos (`ROLES_OFICINA` del servidor). */
const ROLES_OFICINA: readonly string[] = ['ADMINISTRADOR', 'DUEÑO', 'GERENTE']
/** Eligen ubicación y pueden autorizar lo que ellos mismos capturaron (`ROLES_TODO`). */
const ROLES_TODO: readonly string[] = ['ADMINISTRADOR', 'DUEÑO']
const ROLES_BODEGA: readonly string[] = [...ROLES_OFICINA, 'BODEGUERO']

export const esOficina = (rol: string | null | undefined): boolean => ROLES_OFICINA.includes(rol ?? '')
export const eligeUbicacion = (rol: string | null | undefined): boolean => ROLES_TODO.includes(rol ?? '')
/** El costo solo lo captura oficina y solo al recibir de proveedor. */
export const muestraCosto = (rol: string | null | undefined, tipo: string | null | undefined): boolean =>
  esOficina(rol) && esEntrada(tipo)

// ── Acciones ─────────────────────────────────────────────────────────────────
export interface Acciones {
  guardar: boolean
  cancelar: boolean
  aplicar: boolean
  solicitar: boolean
  aprobar: boolean
  rechazar: boolean
  /** Traspaso: sacarlo del origen. */
  enviar: boolean
  /** Traspaso: contar lo que llegó al destino. */
  recibir: boolean
  /** Traspaso: aclarar lo que no cuadró. */
  resolver: boolean
}

export const SIN_ACCIONES: Acciones = {
  guardar: false, cancelar: false, aplicar: false, solicitar: false, aprobar: false, rechazar: false,
  enviar: false, recibir: false, resolver: false,
}

/**
 * Qué botones se muestran.
 *
 * - Borrador: cualquiera con acceso a Bodega lo edita o lo cancela; la entrada
 *   se aplica y la salida pide autorización.
 * - Pendiente: oficina autoriza o rechaza. El gerente no autoriza lo que él
 *   mismo capturó (sí puede rechazarlo).
 * - Traspaso: lo envía quien lo capturó en el origen; lo recibe quien opera el
 *   destino (su sucursal, o cualquiera para administrador y dueño); si lo
 *   contado no cuadra, oficina lo resuelve.
 * - Lo demás ya terminó: solo se consulta.
 */
export function accionesPermitidas({ estado, tipo, rol, esAutor, sucursalUsuario, destinoId }: {
  estado: string | null | undefined
  tipo: string | null | undefined
  rol: string | null | undefined
  esAutor: boolean
  /** Sucursal del usuario y destino del traspaso: deciden quién recibe. */
  sucursalUsuario?: number | null
  destinoId?: number | null
}): Acciones {
  if (!ROLES_BODEGA.includes(rol ?? '')) return SIN_ACCIONES
  if (estado === 'BORRADOR') {
    return {
      ...SIN_ACCIONES, guardar: true, cancelar: true,
      aplicar: esEntrada(tipo), solicitar: esSalida(tipo), enviar: esTraspaso(tipo),
    }
  }
  if (esTraspaso(tipo)) {
    if (estado === 'EN_TRANSITO') {
      const esDestino = !!destinoId && sucursalUsuario === destinoId
      return { ...SIN_ACCIONES, recibir: eligeUbicacion(rol) || esDestino }
    }
    if (estado === 'CON_DIFERENCIA') return { ...SIN_ACCIONES, resolver: esOficina(rol) }
    return SIN_ACCIONES
  }
  if (estado === 'PENDIENTE' && esOficina(rol)) {
    return { ...SIN_ACCIONES, aprobar: eligeUbicacion(rol) || !esAutor, rechazar: true }
  }
  return SIN_ACCIONES
}

// ── Cantidades ───────────────────────────────────────────────────────────────
/** Las cantidades del servidor llegan como cadena ("10", "2.5"). */
export function num(v: string | number | null | undefined): number {
  if (v === null || v === undefined || v === '') return 0
  const n = Number(v)
  return Number.isFinite(n) ? n : 0
}

/** "1,250" · "2.5": sin ceros de relleno. */
export function cantidadTexto(v: string | number | null | undefined): string {
  return num(v).toLocaleString('es-MX', { maximumFractionDigits: 2 })
}

// ── Renglones ────────────────────────────────────────────────────────────────
/** Un renglón tal como se captura: la cantidad y el costo son lo que hay escrito en la caja. */
export interface Renglon {
  variant_id: string
  nombre: string
  sku: string | null
  barcode: string | null
  cantidad: string
  costo: string
  /** Lo que hay hoy en la ubicación; `null` si no se sabe. */
  existencia: string | null
  /** Id del renglón en el servidor (0 si todavía no se guarda). */
  id: number
  /** Traspaso: lo que contó el destino y cómo se aclaró. */
  recibida: string | null
  resolucion: string | null
}

/** Hasta 8 enteros y 2 decimales: lo que cabe en `Numeric(10, 2)`. */
const DECIMAL = /^\d{1,8}(\.\d{1,2})?$/

/** Lo escrito en una caja de cantidad → cadena decimal limpia, o `null` si no es una cantidad. */
export function leerDecimal(texto: string): string | null {
  const limpio = texto.trim().replace(',', '.')
  return DECIMAL.test(limpio) ? limpio : null
}

export function renglonDeLinea(l: LineaMovimiento): Renglon {
  return {
    variant_id: l.variant_id, nombre: l.nombre, sku: l.sku, barcode: l.barcode,
    cantidad: l.cantidad, costo: l.costo_unitario ?? '', existencia: l.existencia,
    id: l.id, recibida: l.cantidad_recibida, resolucion: l.resolucion,
  }
}

/**
 * Agrega un producto al documento. Un producto va una sola vez: si ya estaba,
 * se le suma una pieza a su renglón en vez de repetirlo (así se cuenta con el
 * escáner: un pitido, una pieza).
 */
export function agregarRenglon(renglones: Renglon[], p: Existencia): { renglones: Renglon[]; repetido: boolean } {
  const i = renglones.findIndex((r) => r.variant_id === p.variant_id)
  if (i >= 0) {
    const actual = leerDecimal(renglones[i].cantidad)
    const suma = actual === null ? '1' : String(Math.round((Number(actual) + 1) * 100) / 100)
    return {
      renglones: renglones.map((r, j) => (j === i ? { ...r, cantidad: suma, existencia: p.existencia } : r)),
      repetido: true,
    }
  }
  return {
    renglones: [...renglones, {
      variant_id: p.variant_id, nombre: p.nombre, sku: p.sku, barcode: p.barcode,
      cantidad: '1', costo: '', existencia: p.existencia, id: 0, recibida: null, resolucion: null,
    }],
    repetido: false,
  }
}

/**
 * El producto que se agrega al dar Enter: el único resultado o, si hay varios,
 * el único cuyo código de barras o SKU es exactamente lo escrito (un escáner
 * manda el código completo; el servidor además busca por pedazos del SKU y del
 * nombre). `null` si hay que elegir a mano.
 */
export function coincidenciaUnica(items: Existencia[], texto: string): Existencia | null {
  if (items.length === 1) return items[0]
  const buscado = texto.trim().toLowerCase()
  if (!buscado) return null
  const exactos = items.filter((p) => p.barcode?.toLowerCase() === buscado || p.sku?.toLowerCase() === buscado)
  return exactos.length === 1 ? exactos[0] : null
}

/**
 * Primer problema de los renglones, en palabras para quien captura; `null` si
 * están bien. Un documento sin renglones se puede GUARDAR (borrador vacío);
 * para aplicar o solicitar usa `validarEnvio`.
 */
export function validarRenglones(renglones: Renglon[], conCosto = false): string | null {
  const vistos = new Set<string>()
  for (const r of renglones) {
    if (vistos.has(r.variant_id)) return `«${r.nombre}» está dos veces. Deja un solo renglón con el total.`
    vistos.add(r.variant_id)
    const cantidad = leerDecimal(r.cantidad)
    if (cantidad === null || Number(cantidad) <= 0) return `Escribe cuántas piezas de «${r.nombre}» (más de cero).`
    if (conCosto && r.costo.trim() !== '' && leerDecimal(r.costo) === null) {
      return `El costo de «${r.nombre}» no es un número válido.`
    }
  }
  return null
}

/** Lo que falta para aplicar una entrada o pedir autorización de una salida; `null` si se puede mandar. */
export function validarEnvio({ tipo, motivo, renglones, conCosto = false, destinoId }: {
  tipo: string | null | undefined
  motivo: string | null | undefined
  renglones: Renglon[]
  conCosto?: boolean
  destinoId?: number | null
}): string | null {
  if (esTraspaso(tipo) && !destinoId) return 'Elige a dónde va el traspaso.'
  if (renglones.length === 0) return 'Agrega al menos un producto.'
  const problema = validarRenglones(renglones, conCosto)
  if (problema) return problema
  if (esSalida(tipo) && !(motivo ?? '').trim()) return 'Escribe el motivo de la salida.'
  return null
}

/** Renglones ya validados → cuerpo para el servidor. El costo solo viaja si `conCosto`. */
export function aLineasIn(renglones: Renglon[], conCosto: boolean): LineaIn[] {
  return renglones.map((r) => {
    const linea: LineaIn = { variant_id: r.variant_id, cantidad: leerDecimal(r.cantidad) ?? r.cantidad.trim() }
    if (conCosto) linea.costo_unitario = r.costo.trim() === '' ? null : (leerDecimal(r.costo) ?? r.costo.trim())
    return linea
  })
}

/** Piezas del documento según lo capturado (lo que no es número cuenta cero). */
export function totalPiezas(renglones: Renglon[]): number {
  return Math.round(renglones.reduce((s, r) => s + Number(leerDecimal(r.cantidad) ?? 0), 0) * 100) / 100
}

/** En una salida pendiente: `true` si hoy ya no alcanza lo que hay para lo que se pide. */
export function faltaExistencia(r: Pick<Renglon, 'cantidad' | 'existencia'>): boolean {
  return r.existencia !== null && num(r.cantidad) > num(r.existencia)
}

// ── Traspaso: recepción y diferencias ────────────────────────────────────────
/** Enviado − recibido: positivo falta, negativo sobra, 0 cuadra. `null` si aún no se recibe. */
export function diferencia(r: Pick<Renglon, 'cantidad' | 'recibida'>): number | null {
  if (r.recibida === null) return null
  return Math.round((num(r.cantidad) - num(r.recibida)) * 100) / 100
}

/** "Faltan 2" · "Sobra 1" · "" si cuadra o no se ha recibido. */
export function textoDiferencia(r: Pick<Renglon, 'cantidad' | 'recibida'>): string {
  const d = diferencia(r)
  if (!d) return ''
  const n = cantidadTexto(Math.abs(d))
  if (d > 0) return Math.abs(d) === 1 ? `Falta ${n}` : `Faltan ${n}`
  return Math.abs(d) === 1 ? `Sobra ${n}` : `Sobran ${n}`
}

export const RESOLUCIONES: Record<Resolucion, string> = {
  MERMA: 'Merma: se perdió o se dañó',
  REGRESO: 'Nunca salió: regresa al origen',
  ERROR_CONTEO: 'Error de conteo',
  RECHAZO: 'No se reconoce el sobrante',
}

/** Lo que se puede elegir para un renglón según le falte o le sobre (espejo del servidor). */
export function opcionesResolucion(r: Pick<Renglon, 'cantidad' | 'recibida'>): { clave: Resolucion; rotulo: string }[] {
  const d = diferencia(r)
  if (!d) return []
  return d > 0
    ? [
        { clave: 'MERMA', rotulo: 'Merma: se perdió o se dañó' },
        { clave: 'REGRESO', rotulo: 'Nunca salió: regresa al origen' },
        { clave: 'ERROR_CONTEO', rotulo: 'Sí llegó: entra al destino' },
      ]
    : [
        { clave: 'ERROR_CONTEO', rotulo: 'Sí salió de más: se descuenta del origen' },
        { clave: 'RECHAZO', rotulo: 'No se reconoce: no entra' },
      ]
}

export const etiquetaResolucion = (clave: string | null | undefined): string =>
  (clave ? RESOLUCIONES[clave as Resolucion] ?? legible(clave) : '')

/**
 * Lo contado por el destino → cuerpo para el servidor, o el problema en
 * palabras. Una caja vacía no es cero: hay que escribir cuántas llegaron.
 */
export function leerRecepcion(renglones: Renglon[], contado: Record<number, string>):
  { lineas: { linea_id: number; cantidad_recibida: string }[]; problema: null } | { lineas: null; problema: string } {
  const lineas: { linea_id: number; cantidad_recibida: string }[] = []
  for (const r of renglones) {
    const valor = leerDecimal(contado[r.id] ?? r.cantidad)
    if (valor === null) return { lineas: null, problema: `Escribe cuántas piezas llegaron de «${r.nombre}» (0 si no llegó ninguna).` }
    lineas.push({ linea_id: r.id, cantidad_recibida: valor })
  }
  return { lineas, problema: null }
}
