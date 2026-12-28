/**
 * Offline queue para ventas POS usando IndexedDB nativo.
 *
 * Cuando `POST /api/sales` falla por error de red (no por 4xx/5xx del backend),
 * la venta se persiste aquí y se reintenta al reconectar.
 *
 * IDEMPOTENCIA: cada intento de cobro lleva un `client_uuid` en el payload
 * (ver POS.tsx). Como aquí el payload se guarda y se reenvía tal cual, el
 * reintento llega con el MISMO valor y el backend devuelve la venta original
 * en vez de crear un ticket duplicado.
 *
 * La espera de 2 min de `flushPending` se conserva como segunda barrera: cubre
 * los payloads encolados por versiones anteriores del POS, que no traen
 * `client_uuid`.
 */
/* eslint-disable @typescript-eslint/no-explicit-any */

import { esCuentaSuspendida } from './cuentaSuspendida'
import { formatCurrency } from './currency'
import { errorDetailText } from './errorDetail'

const DB_NAME = 'atlas_pos_offline'
const DB_VERSION = 1
const STORE = 'pending_sales'

/** Mínimo tiempo de espera antes de reintentar una venta encolada (ms). */
export const REPLAY_MIN_AGE_MS = 2 * 60 * 1000 // 2 min

export interface PendingSale {
  id: string // UUID v4 generado en cliente
  payload: unknown // body tal como se mandaría a POST /api/sales
  enqueued_at: number // epoch ms
  attempts: number
  last_error?: string
  /** Quién la cobró. Solo esa sesión la reenvía: en una PC compartida, otra
   *  cajera no debe registrarla en su turno ni en su sucursal. Las entradas
   *  anteriores a 2026-12-15 no lo traen y las reenvía cualquiera (como antes). */
  owner?: DuenoVenta
  /**
   * Cuándo el servidor la rechazó en definitiva (4xx que no se arregla solo).
   * No se reenvía sola: espera a que una persona la reintente o la quite.
   */
  rejected_at?: number
}

export interface DuenoVenta {
  user_id: number
  org_id: number | null
  branch_id: number | null
}

/** Rechazos del cobro EN LÍNEA que no cambian al reintentar (el payload es el
 *  problema): el POS suelta el `client_uuid` del carrito. Con cualquier otro
 *  (401, 403, 408, 409, 429, 5xx) lo conserva, para que reintentar no cobre dos
 *  veces. No decide qué pasa con la cola: eso es `flushPending`, que nunca borra. */
const RECHAZO_DEFINITIVO = new Set([400, 404, 410, 422])

export function esRechazoDefinitivo(status: number | undefined): boolean {
  return status !== undefined && RECHAZO_DEFINITIVO.has(status)
}

function mismoDueno(a: DuenoVenta | undefined, b: DuenoVenta | undefined): boolean {
  if (!a) return true
  if (!b) return false
  return a.user_id === b.user_id && a.org_id === b.org_id && a.branch_id === b.branch_id
}

/**
 * 4xx que se arreglan sin tocar la venta: sesión vencida (401), petición
 * lenta (408), turno sin abrir (409), registro bloqueado (423) o demasiadas
 * peticiones (425, 429). La venta sigue en la cola y se reenvía sola.
 */
const REINTENTABLES = new Set([401, 408, 409, 423, 425, 429])

function openDB(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const req = indexedDB.open(DB_NAME, DB_VERSION)
    req.onupgradeneeded = () => {
      const db = req.result
      if (!db.objectStoreNames.contains(STORE)) {
        db.createObjectStore(STORE, { keyPath: 'id' })
      }
    }
    req.onsuccess = () => resolve(req.result)
    req.onerror = () => reject(req.error ?? new Error('IndexedDB open failed'))
  })
}

function tx(db: IDBDatabase, mode: IDBTransactionMode): IDBObjectStore {
  return db.transaction(STORE, mode).objectStore(STORE)
}

function uuid(): string {
  // crypto.randomUUID es estándar en navegadores modernos; fallback seguro.
  const c: any = globalThis.crypto
  if (c?.randomUUID) return c.randomUUID()
  // RFC4122 v4 fallback
  return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, (ch) => {
    const r = (Math.random() * 16) | 0
    const v = ch === 'x' ? r : (r & 0x3) | 0x8
    return v.toString(16)
  })
}

export async function enqueueSale(payload: unknown, owner?: DuenoVenta): Promise<PendingSale> {
  const entry: PendingSale = {
    id: uuid(),
    payload,
    enqueued_at: Date.now(),
    attempts: 0,
    ...(owner ? { owner } : {}),
  }
  const db = await openDB()
  await new Promise<void>((resolve, reject) => {
    const req = tx(db, 'readwrite').add(entry)
    req.onsuccess = () => resolve()
    req.onerror = () => reject(req.error)
  })
  db.close()
  return entry
}

export async function listPending(): Promise<PendingSale[]> {
  const db = await openDB()
  const items = await new Promise<PendingSale[]>((resolve, reject) => {
    const req = tx(db, 'readonly').getAll()
    req.onsuccess = () => resolve((req.result ?? []) as PendingSale[])
    req.onerror = () => reject(req.error)
  })
  db.close()
  return items.sort((a, b) => a.enqueued_at - b.enqueued_at)
}

export async function removePending(id: string): Promise<void> {
  const db = await openDB()
  await new Promise<void>((resolve, reject) => {
    const req = tx(db, 'readwrite').delete(id)
    req.onsuccess = () => resolve()
    req.onerror = () => reject(req.error)
  })
  db.close()
}

async function updatePending(entry: PendingSale): Promise<void> {
  const db = await openDB()
  await new Promise<void>((resolve, reject) => {
    const req = tx(db, 'readwrite').put(entry)
    req.onsuccess = () => resolve()
    req.onerror = () => reject(req.error)
  })
  db.close()
}

/**
 * Detecta si un error de Axios es de red (no respuesta HTTP del server).
 * Solo estos deben encolar o mantener la venta en la cola.
 */
export function isNetworkError(err: any): boolean {
  if (!err) return false
  // Axios: si hay response, el servidor respondió (aunque sea 4xx/5xx).
  if (err.response) return false
  const code = err.code as string | undefined
  if (code === 'ECONNABORTED' || code === 'ERR_NETWORK' || code === 'ETIMEDOUT') return true
  const msg = (err.message ?? '').toString().toLowerCase()
  if (msg.includes('network error') || msg.includes('timeout') || msg.includes('failed to fetch')) return true
  // offline según el navegador
  if (typeof navigator !== 'undefined' && navigator.onLine === false) return true
  return false
}

export interface FlushResult {
  sent: number
  rejected: number // el servidor las rechazó: se conservan, pero ya no se reenvían solas
  kept: number // siguen pendientes (sin red, sesión vencida o muy recientes)
  /**
   * Un aviso por cada venta rechazada en esta pasada, con monto y motivo. El
   * contador no basta: ese cobro YA ocurrió en el mundo real, así que la
   * cajera tiene que enterarse de cuál fue y por qué (ver `rejectedSaleMessage`).
   */
  rejectedMessages: string[]
}

/** Lo que el cliente pagó según el payload encolado. 0 si no se puede leer. */
export function paidAmountOf(payload: unknown): number {
  const pagos = (payload as { payments?: unknown })?.payments
  if (!Array.isArray(pagos)) return 0
  const suma = pagos.reduce((s: number, p: any) => s + (Number(p?.amount) || 0), 0)
  return Number.isFinite(suma) ? suma : 0
}

/** Motivo legible de un rechazo del servidor. */
function motivoDe(err: any): string {
  const status = err?.response?.status
  return errorDetailText(
    err?.response?.data?.detail,
    status ? `el servidor la rechazó (HTTP ${status})` : 'el servidor la rechazó',
  )
}

/**
 * Aviso para una venta encolada que el backend rechazó con un 4xx definitivo.
 *
 * No se reenvía sola (daría el mismo 4xx para siempre), pero el cobro ya
 * ocurrió: el cliente pagó y se llevó la mercancía. Por eso se conserva en la
 * lista de pendientes y el texto lleva el monto y el motivo.
 *
 * El caso real que lo dispara: el administrador cambia el porcentaje de
 * comisión mientras el POS está sin red; al reconectar, la venta con tarjeta
 * encolada trae el importe viejo y el backend la rechaza con 422.
 */
export function rejectedSaleMessage(entry: PendingSale, err: any): string {
  return `No se pudo registrar la venta de ${formatCurrency(paidAmountOf(entry?.payload))}: ${motivoDe(err)}. Quedó guardada en ventas pendientes`
}

/** Vuelve a poner en la cola una venta rechazada, para el siguiente envío. */
export async function retryRejected(entry: PendingSale): Promise<void> {
  await updatePending({ ...entry, rejected_at: undefined })
}

/**
 * Recorre la cola y reintenta cada venta vía `poster`.
 *
 * Solo una venta CONFIRMADA por el servidor sale de la cola. Cualquier otra
 * respuesta la conserva: es dinero que ya se cobró.
 * - 200 OK → remove
 * - 401 → keep y se corta la pasada (las demás darían lo mismo hasta volver a entrar)
 * - 403 de tienda suspendida → igual que el 401: se corta y sube sola al reactivarla
 * - 408, 409, 423, 425, 429 → keep (se arregla sin tocar la venta)
 * - otro 4xx → se marca `rejected_at` y espera a una persona
 * - 5xx / error de red → keep
 * - edad < REPLAY_MIN_AGE_MS → skip (kept)
 * - de otra sesión (`owner` distinto) → skip (kept): la reenvía su cajera
 */
// Un solo reenvío a la vez: el temporizador, el evento `online` y el botón
// «Reintentar» se encimaban.
let enCurso: Promise<FlushResult> | null = null

export function flushPending(
  poster: (payload: unknown) => Promise<unknown>,
  owner?: DuenoVenta,
): Promise<FlushResult> {
  if (enCurso) return enCurso
  enCurso = flushPendingSinCandado(poster, owner).finally(() => { enCurso = null })
  return enCurso
}

async function flushPendingSinCandado(
  poster: (payload: unknown) => Promise<unknown>,
  owner?: DuenoVenta,
): Promise<FlushResult> {
  const result: FlushResult = { sent: 0, rejected: 0, kept: 0, rejectedMessages: [] }
  let pending: PendingSale[]
  try {
    pending = await listPending()
  } catch (e) {
    console.warn('[offlineQueue] listPending failed:', e)
    return result
  }

  const now = Date.now()
  for (const [i, entry] of pending.entries()) {
    // Ya rechazada: la decide una persona desde la lista de pendientes.
    if (entry.rejected_at) continue
    // Defensive: si la venta fue encolada hace <2min, deja que el POST online
    // que acaba de disparar el usuario (si lo hubo) termine primero.
    if (now - entry.enqueued_at < REPLAY_MIN_AGE_MS) {
      result.kept++
      continue
    }
    if (!mismoDueno(entry.owner, owner)) {
      // De otra sesión: espera a que su cajera vuelva a entrar.
      result.kept++
      continue
    }
    try {
      await poster(entry.payload)
    } catch (err: any) {
      const status = err?.response?.status as number | undefined
      const sinRed = isNetworkError(err)
      const suspendida = esCuentaSuspendida(err)
      const definitivo = !sinRed && !suspendida && !!status && status >= 400 && status < 500 && !REINTENTABLES.has(status)
      // Si guardar la marca falla, la venta sigue en la cola tal como estaba.
      await updatePending({
        ...entry,
        attempts: entry.attempts + 1,
        last_error: sinRed ? 'Sin conexión' : motivoDe(err),
        ...(definitivo ? { rejected_at: now } : {}),
      }).catch(() => {})
      if (definitivo) {
        result.rejected++
        result.rejectedMessages.push(rejectedSaleMessage(entry, err))
        continue
      }
      result.kept++
      if (status === 401 || suspendida) {
        result.kept += pending.slice(i + 1).filter((p) => !p.rejected_at).length
        break
      }
      continue
    }
    // Confirmada. Si borrarla falla, el siguiente reenvío trae el mismo
    // `client_uuid` y el servidor devuelve la venta original.
    await removePending(entry.id).catch(() => {})
    result.sent++
  }
  return result
}
