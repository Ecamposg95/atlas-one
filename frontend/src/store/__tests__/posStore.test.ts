import { describe, it, expect, beforeAll, beforeEach, vi } from 'vitest'
import type { CartItem } from '../../types/sales'

// posStore lee localStorage al cargarse (impresora); en entorno node no existe.
vi.stubGlobal('localStorage', {
  getItem: () => null, setItem: () => undefined, removeItem: () => undefined,
})

type Modulo = typeof import('../posStore')
let usePOSStore: Modulo['usePOSStore']
let puedeAplicarCaja: Modulo['puedeAplicarCaja']
beforeAll(async () => {
  const m = await import('../posStore')
  usePOSStore = m.usePOSStore
  puedeAplicarCaja = m.puedeAplicarCaja
})

const tiers = [
  { id: '2', price_name: 'Mayoreo', min_quantity: 6, unit_price: 13 },
  { id: '3', price_name: 'Caja', min_quantity: 12, unit_price: 10 },
] as CartItem['prices']

const linea = (over: Partial<CartItem> = {}): CartItem => ({
  product_id: 'p1', sku: 'S-1', name: 'Bolsa', price: 2400, base_price: 2400,
  quantity: 1, discount: 0, subtotal: 2400, ...over,
})
const conEscalones = (over: Partial<CartItem> = {}): CartItem =>
  linea({ product_id: 'p2', price: 15, base_price: 15, subtotal: 15, prices: tiers, ...over })

const s = () => usePOSStore.getState()
const cart = () => s().cart

beforeEach(() => { s().clearCart() })

describe('posStore.addItem — el precio que puso la cajera sobrevive', () => {
  it('re-escanear una línea con precio Libre no la devuelve al base', () => {
    s().addItem(linea())
    s().setPrice('p1', 2500)
    s().setForcedTier('p1', 'Libre')
    s().addItem(linea())
    expect(cart()).toHaveLength(1)
    expect(cart()[0].price).toBe(2500)
    expect(cart()[0].quantity).toBe(2)
    expect(cart()[0].subtotal).toBe(5000)
    expect(cart()[0].forcedPriceTier).toBe('Libre')
    expect(s().total()).toBe(5000)
  })
  it('en automático sigue subiendo de escalón al re-escanear', () => {
    s().addItem(conEscalones({ quantity: 5, subtotal: 75 }))
    s().addItem(conEscalones())
    expect(cart()[0].price).toBe(13)
    expect(cart()[0].quantity).toBe(6)
  })
  it('un ticket pausado se rehidrata con precio, descuento y banderas intactos', () => {
    const guardado: CartItem[] = [
      linea({ price: 2500, quantity: 2, discount: 10, subtotal: 4500, forcedPriceTier: 'Libre' }),
      conEscalones({ price: 10, quantity: 3, subtotal: 30, cajaForcedByBulk: true }),
      conEscalones({ product_id: 'p3', cart_key: 'p3::caja::3', unit_kind: 'package', price: 110, base_price: 110, quantity: 2, subtotal: 220, forcedPriceTier: 'Caja libre' }),
    ]
    for (const it0 of guardado) s().addItem(it0)
    expect(cart()).toEqual(guardado)
    expect(s().subtotal()).toBe(4750)
  })
})

describe('posStore — "Aplicar caja" y precio forzado no se contradicen', () => {
  it('+/- después de "Aplicar caja" conserva el precio de caja', () => {
    s().addItem(conEscalones({ quantity: 2, subtotal: 30 }))
    const r = s().applyCajaToAll(new Map([['p2', { prices: tiers }]]))
    expect(r.applied).toBe(1)
    expect(cart()[0].price).toBe(10)
    s().updateQty('p2', 3)
    expect(cart()[0].price).toBe(10)
    expect(cart()[0].subtotal).toBe(30)
    s().updateQty('p2', 1)
    expect(cart()[0].price).toBe(10)
    expect(cart()[0].cajaForcedByBulk).toBe(true)
  })
  it('applyCajaToAll no pisa una línea con precio Libre', () => {
    s().addItem(conEscalones({ price: 14, subtotal: 14, forcedPriceTier: 'Libre' }))
    s().addItem(conEscalones({ product_id: 'p4' }))
    const r = s().applyCajaToAll(new Map([['p2', { prices: tiers }], ['p4', { prices: tiers }]]))
    expect(r).toEqual({ applied: 1, total: 2 })
    const libre = cart().find((c) => c.product_id === 'p2')!
    expect(libre.price).toBe(14)
    expect(libre.forcedPriceTier).toBe('Libre')
    expect(libre.cajaForcedByBulk).toBeUndefined()
    expect(cart().find((c) => c.product_id === 'p4')!.price).toBe(10)
  })
  it('puedeAplicarCaja ignora las líneas con precio forzado', () => {
    expect(puedeAplicarCaja([conEscalones()])).toBe(true)
    expect(puedeAplicarCaja([conEscalones({ price: 14, forcedPriceTier: 'Libre' })])).toBe(false)
  })
  it('restaurar tras "Aplicar caja" respeta un precio fijado a mano después', () => {
    s().addItem(conEscalones())
    s().applyCajaToAll(new Map([['p2', { prices: tiers }]]))
    s().setPrice('p2', 12)
    s().setForcedTier('p2', 'Libre')
    s().restoreAutoTier()
    expect(cart()[0].price).toBe(12)
    expect(cart()[0].forcedPriceTier).toBe('Libre')
    expect(cart()[0].cajaForcedByBulk).toBe(false)
  })
  it('restaurar sin precio manual vuelve al base', () => {
    s().addItem(conEscalones())
    s().applyCajaToAll(new Map([['p2', { prices: tiers }]]))
    s().restoreAutoTier()
    expect(cart()[0].price).toBe(15)
    expect(cart()[0].cajaForcedByBulk).toBe(false)
  })
})
