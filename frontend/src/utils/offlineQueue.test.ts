import { beforeEach, describe, it, expect, vi } from 'vitest'

import { flushPending, listPending, rejectedSaleMessage, retryRejected, REPLAY_MIN_AGE_MS, type PendingSale } from './offlineQueue'

// Una venta encolada ya se cobró: el cliente pagó y se llevó la mercancía. Hasta
// 2026-12-22 cualquier 4xx la BORRABA de la cola, incluida la sesión vencida
// (401). Ahora solo sale de la cola la que el servidor confirma.

const venta = (payments: unknown) => ({
  id: 'abc-123',
  payload: { payments },
  enqueued_at: 0,
  attempts: 1,
})

describe('rejectedSaleMessage', () => {
  it('nombra el monto cobrado y el motivo del rechazo', () => {
    const msg = rejectedSaleMessage(
      venta([{ method: 'CARD', amount: 1035 }]),
      { response: { status: 422, data: { detail: 'Pagos insuficientes: recibido 1000.00 vs total 1000.00 (incluye comisión tarjeta 35.00)' } } },
    )
    expect(msg).toContain('1,035.00')
    expect(msg).toContain('comisión tarjeta')
    expect(msg).toContain('No se pudo registrar')
  })

  it('suma todos los renglones de un pago mixto', () => {
    const msg = rejectedSaleMessage(
      venta([{ method: 'CASH', amount: 600 }, { method: 'CARD', amount: 517.5 }]),
      { response: { status: 400, data: { detail: 'Caja cerrada' } } },
    )
    expect(msg).toContain('1,117.50')
    expect(msg).toContain('Caja cerrada')
  })

  it('sin detalle usable cae a un motivo genérico con el código HTTP', () => {
    const msg = rejectedSaleMessage(venta([{ method: 'CASH', amount: 50 }]), { response: { status: 409 } })
    expect(msg).toContain('50.00')
    expect(msg).toContain('409')
  })

  it('aguanta un payload sin pagos', () => {
    const msg = rejectedSaleMessage(
      { id: 'x', payload: null, enqueued_at: 0, attempts: 0 },
      { response: { status: 422, data: { detail: 'Sin productos' } } },
    )
    expect(msg).toContain('Sin productos')
    expect(msg).not.toContain('NaN')
  })
})

/** IndexedDB mínimo en memoria: solo lo que usa la cola (add/put/getAll/delete). */
function idbFalso(filas: Map<string, PendingSale>) {
  const pedir = (hacer: () => unknown) => {
    const req: any = {}
    queueMicrotask(() => { req.result = hacer(); req.onsuccess?.() })
    return req
  }
  const store = {
    add: (e: PendingSale) => pedir(() => filas.set(e.id, structuredClone(e))),
    put: (e: PendingSale) => pedir(() => filas.set(e.id, structuredClone(e))),
    getAll: () => pedir(() => [...filas.values()].map((f) => structuredClone(f))),
    delete: (id: string) => pedir(() => filas.delete(id)),
  }
  const db = { transaction: () => ({ objectStore: () => store }), close: () => {} }
  return { open: () => pedir(() => db) }
}

const http = (status: number, detail?: string) => ({ response: { status, data: { detail } } })

describe('flushPending', () => {
  const filas = new Map<string, PendingSale>()
  const encolar = (id: string, extra: Partial<PendingSale> = {}) =>
    filas.set(id, {
      id, attempts: 0, enqueued_at: Date.now() - REPLAY_MIN_AGE_MS - 1000 + filas.size,
      payload: { client_uuid: id, payments: [{ method: 'CASH', amount: 100 }] }, ...extra,
    })

  beforeEach(() => {
    filas.clear()
    vi.stubGlobal('indexedDB', idbFalso(filas))
  })

  it('quita de la cola la venta confirmada', async () => {
    encolar('a')
    const r = await flushPending(async () => ({}))
    expect(r.sent).toBe(1)
    expect(filas.size).toBe(0)
  })

  it('con la sesión vencida no pierde ninguna y deja de insistir', async () => {
    encolar('a'); encolar('b'); encolar('c')
    const poster = vi.fn().mockRejectedValue(http(401, 'Token vencido'))
    const r = await flushPending(poster)
    expect(poster).toHaveBeenCalledTimes(1)
    expect(r).toMatchObject({ sent: 0, rejected: 0, kept: 3 })
    expect(filas.size).toBe(3)

    // Al volver a entrar se envían solas, con su mismo client_uuid.
    const enviadas: unknown[] = []
    await flushPending(async (p) => { enviadas.push((p as any).client_uuid) })
    expect(enviadas).toEqual(['a', 'b', 'c'])
    expect(filas.size).toBe(0)
  })

  it('con la tienda suspendida no pierde ninguna, no la rechaza y sube sola al reactivarla', async () => {
    encolar('a'); encolar('b'); encolar('c')
    const suspendida = {
      response: {
        status: 403,
        headers: { 'x-atlas-bloqueo': 'cuenta-suspendida' },
        data: { detail: 'Tienda suspendida' },
      },
    }
    const poster = vi.fn().mockRejectedValue(suspendida)
    expect(await flushPending(poster)).toMatchObject({ sent: 0, rejected: 0, kept: 3 })
    expect(poster).toHaveBeenCalledTimes(1)
    expect([...filas.values()].every((f) => !f.rejected_at)).toBe(true)

    expect((await flushPending(async () => ({}))).sent).toBe(3)
    expect(filas.size).toBe(0)
  })

  it('un 403 sin esa cabecera sí queda como rechazada', async () => {
    encolar('a')
    expect(await flushPending(async () => { throw http(403, 'Sin permiso') })).toMatchObject({ rejected: 1, kept: 0 })
    expect(filas.get('a')?.rejected_at).toBeTruthy()
  })

  it.each([408, 409, 423, 425, 429, 500, 503])('HTTP %i: la conserva y la reintenta sola', async (status) => {
    encolar('a')
    expect(await flushPending(async () => { throw http(status, 'x') })).toMatchObject({ rejected: 0, kept: 1 })
    expect(filas.get('a')?.rejected_at).toBeUndefined()
    expect((await flushPending(async () => ({}))).sent).toBe(1)
  })

  it('sin red la conserva', async () => {
    encolar('a')
    await flushPending(async () => { throw { code: 'ERR_NETWORK' } })
    expect(filas.get('a')).toMatchObject({ attempts: 1 })
  })

  it.each([400, 403, 404, 422])('HTTP %i: la guarda como rechazada, avisa una vez y sigue con las demás', async (status) => {
    encolar('a'); encolar('b')
    const poster = vi.fn(async (p: unknown) => {
      if ((p as any).client_uuid === 'a') throw http(status, 'Stock insuficiente')
    })
    const r = await flushPending(poster)
    expect(r).toMatchObject({ sent: 1, rejected: 1 })
    expect(r.rejectedMessages[0]).toContain('Stock insuficiente')
    expect(filas.get('a')).toMatchObject({ last_error: 'Stock insuficiente' })
    expect(filas.get('a')?.rejected_at).toBeTruthy()

    poster.mockClear()
    expect((await flushPending(poster)).rejectedMessages).toEqual([])
    expect(poster).not.toHaveBeenCalled()
  })

  it('una rechazada se puede reintentar a mano', async () => {
    encolar('a', { rejected_at: 1, last_error: 'Stock insuficiente' })
    await retryRejected((await listPending())[0])
    expect((await flushPending(async () => ({}))).sent).toBe(1)
    expect(filas.size).toBe(0)
  })

  it('la venta de otra cajera espera a su dueña; la de antes de 2026-12-15 (sin dueña) la reenvía cualquiera', async () => {
    const ana = { user_id: 1, org_id: 1, branch_id: 1 }
    const beto = { user_id: 2, org_id: 1, branch_id: 1 }
    encolar('de-ana', { owner: ana }); encolar('sin-duena')
    const enviadas: unknown[] = []
    const poster = async (p: unknown) => { enviadas.push((p as any).client_uuid) }
    expect(await flushPending(poster, beto)).toMatchObject({ sent: 1, kept: 1, rejected: 0 })
    expect(enviadas).toEqual(['sin-duena'])
    expect(filas.has('de-ana')).toBe(true)
    expect((await flushPending(poster, ana)).sent).toBe(1)
    expect(filas.size).toBe(0)
  })

  it('dos reenvíos a la vez son uno solo: no manda la misma venta dos veces', async () => {
    encolar('a')
    const poster = vi.fn(async () => ({}))
    const [r1, r2] = await Promise.all([flushPending(poster), flushPending(poster)])
    expect(poster).toHaveBeenCalledTimes(1)
    expect(r1).toBe(r2)
  })
})

describe('esRechazoDefinitivo (qué rechazos borran una venta encolada)', () => {
  it('solo los que no cambian al reintentar', async () => {
    const { esRechazoDefinitivo } = await import('./offlineQueue')
    for (const s of [400, 404, 410, 422]) expect(esRechazoDefinitivo(s)).toBe(true)
    // 401 token vencido, 403, 408, 409 caja cerrada, 429 y 5xx: la venta se conserva.
    for (const s of [401, 403, 408, 409, 429, 500, 502, 504, undefined]) expect(esRechazoDefinitivo(s)).toBe(false)
  })
})
