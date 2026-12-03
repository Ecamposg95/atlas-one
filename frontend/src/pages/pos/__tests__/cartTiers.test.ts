import { describe, it, expect } from 'vitest'
import {
  autoTierTarget, cajaTierOf, cartKeyOf, forcedTierMap, priceForQty,
  nuevaLinea, sumarALinea, planConversionACaja, lineaDeCaja, piezaDesdeFantasma,
  precioBasePieza, precioPorCaja, type LineaCaja,
} from '../cartTiers'
import type { CartItem } from '../../../types/sales'

const tiers = [
  { id: '1', price_name: 'Menudeo', min_quantity: 1, unit_price: 15 },
  { id: '2', price_name: 'Mayoreo', min_quantity: 6, unit_price: 13 },
  { id: '3', price_name: 'Caja', min_quantity: 12, unit_price: 10.83 },
]
const unit = (over: Partial<CartItem> = {}): CartItem => ({
  product_id: 'p1', cart_key: 'p1', sku: 'M-1', name: 'Mantequilla chica',
  price: 15, base_price: 15, quantity: 1, discount: 0, subtotal: 15,
  prices: tiers as CartItem['prices'],
  ...over,
} as CartItem)

describe('autoTierTarget — precio automático por cantidad total', () => {
  it('sin escalones no propone nada', () => {
    expect(autoTierTarget(unit({ prices: [] }), 0)).toBeNull()
  })
  it('1 pieza queda en menudeo (ya correcto → null)', () => {
    expect(autoTierTarget(unit({ quantity: 1, price: 15 }), 0)).toBeNull()
  })
  it('6 piezas proponen mayoreo', () => {
    expect(autoTierTarget(unit({ quantity: 6, price: 15 }), 0)).toBe(13)
  })
  it('las cajas cuentan como sus piezas: 1 caja + 1 pieza = 13 piezas → precio de caja', () => {
    expect(autoTierTarget(unit({ quantity: 1, price: 15 }), 1)).toBe(10.83)
  })
  it('un precio FORZADO nunca se toca, sin importar la cantidad (regla del dueño: caja sin cantidad es lo normal)', () => {
    expect(autoTierTarget(unit({ quantity: 1, price: 10.83, forcedPriceTier: 'Caja' }), 0)).toBeNull()
    expect(autoTierTarget(unit({ quantity: 20, price: 15, forcedPriceTier: 'Menudeo' }), 0)).toBeNull()
  })
  it('cajaForcedByBulk tampoco se toca', () => {
    expect(autoTierTarget(unit({ quantity: 20, price: 15, cajaForcedByBulk: true }), 0)).toBeNull()
  })
  it('sin escalón que empate cae al precio base', () => {
    const t = [{ id: '2', price_name: 'Mayoreo', min_quantity: 6, unit_price: 13 }]
    expect(autoTierTarget(unit({ quantity: 2, price: 13, base_price: 15, prices: t as CartItem['prices'] }), 0)).toBe(15)
  })
})

describe('forcedTierMap — el Map se deriva del carrito, no de un estado aparte', () => {
  it('solo incluye ítems con forcedPriceTier', () => {
    const m = forcedTierMap([unit(), unit({ cart_key: 'p2', product_id: 'p2', forcedPriceTier: 'Caja' })])
    expect(m.size).toBe(1)
    expect(m.get('p2')).toBe('Caja')
  })
  it('usa cart_key y cae a product_id si no hay cart_key', () => {
    const m = forcedTierMap([unit({ cart_key: undefined, product_id: 'p9', forcedPriceTier: 'libre' })])
    expect(m.get('p9')).toBe('libre')
  })
})

describe('cartKeyOf — la misma clave que usa el carrito', () => {
  it('prefiere cart_key', () => {
    expect(cartKeyOf(unit({ cart_key: 'p1::caja::3', product_id: 'p1' }))).toBe('p1::caja::3')
  })
  it('cae a product_id cuando no hay cart_key', () => {
    expect(cartKeyOf(unit({ cart_key: undefined, product_id: 'p7' }))).toBe('p7')
  })
})

describe('cajaTierOf — el primer escalon cuyo nombre contiene "caja"', () => {
  it('lo encuentra sin importar mayusculas', () => {
    const t = [{ id: '9', price_name: 'CAJA de 12', min_quantity: 12, unit_price: 10 }]
    expect(cajaTierOf(unit({ prices: t as CartItem['prices'] }))?.id).toBe('9')
  })
  it('devuelve el PRIMERO que coincide, no el mas barato', () => {
    const t = [
      { id: 'a', price_name: 'Media caja', min_quantity: 6, unit_price: 13 },
      { id: 'b', price_name: 'Caja completa', min_quantity: 12, unit_price: 10 },
    ]
    expect(cajaTierOf(unit({ prices: t as CartItem['prices'] }))?.id).toBe('a')
  })
  it('sin escalon de caja devuelve undefined', () => {
    const t = [{ id: '1', price_name: 'Menudeo', min_quantity: 1, unit_price: 15 }]
    expect(cajaTierOf(unit({ prices: t as CartItem['prices'] }))).toBeUndefined()
  })
  it('un item sin escalones no rompe', () => {
    expect(cajaTierOf(unit({ prices: undefined }))).toBeUndefined()
  })
})

describe('priceForQty — cambiar la cantidad NO pisa el precio pactado', () => {
  it('sin forzar, la cantidad manda: 6 piezas caen en mayoreo', () => {
    expect(priceForQty(unit({ quantity: 1, price: 15 }), 6)).toBe(13)
  })
  it('un precio forzado sobrevive al cambio de cantidad (defecto de updateQty)', () => {
    const pactado = unit({ price: 10.83, forcedPriceTier: 'Caja' })
    expect(priceForQty(pactado, 1)).toBe(10.83)
    expect(priceForQty(pactado, 30)).toBe(10.83)
  })
  it('el item vendido por caja conserva su precio de caja', () => {
    expect(priceForQty(unit({ unit_kind: 'package', price: 130 }), 5)).toBe(130)
  })
  it('sin escalon que empate vuelve al precio base', () => {
    const t = [{ id: '2', price_name: 'Mayoreo', min_quantity: 6, unit_price: 13 }]
    expect(priceForQty(unit({ price: 13, base_price: 15, prices: t as CartItem['prices'] }), 2)).toBe(15)
  })
  it('sin escalones se queda en el precio base', () => {
    expect(priceForQty(unit({ prices: [], price: 13, base_price: 15 }), 9)).toBe(15)
  })
})

describe('priceForQty — "Aplicar caja" tampoco se pisa con +/-', () => {
  it('con cajaForcedByBulk la cantidad no devuelve la línea al escalón ni al base', () => {
    const enCaja = unit({ price: 10.83, cajaForcedByBulk: true })
    expect(priceForQty(enCaja, 1)).toBe(10.83)
    expect(priceForQty(enCaja, 7)).toBe(10.83)
  })
})

describe('sumarALinea — volver a agregar un producto NO pisa el precio de la cajera', () => {
  const sinEscalones = (over: Partial<CartItem> = {}) =>
    unit({ prices: [], price: 2400, base_price: 2400, subtotal: 2400, ...over })

  it('precio Libre de 2500 sobre base 2400 sobrevive al re-escaneo', () => {
    const libre = sinEscalones({ price: 2500, subtotal: 2500, forcedPriceTier: 'Libre' })
    const r = sumarALinea(libre, sinEscalones())
    expect(r.price).toBe(2500)
    expect(r.quantity).toBe(2)
    expect(r.subtotal).toBe(5000)
    expect(r.forcedPriceTier).toBe('Libre')
    expect(r.base_price).toBe(2400)
  })
  it('un escalón forzado sobrevive aunque la nueva cantidad caiga en otro', () => {
    const r = sumarALinea(unit({ quantity: 5, price: 10.83, forcedPriceTier: 'Caja' }), unit())
    expect(r.price).toBe(10.83)
    expect(r.quantity).toBe(6)
  })
  it('una línea con "Aplicar caja" conserva el precio de caja', () => {
    const r = sumarALinea(unit({ quantity: 1, price: 10.83, cajaForcedByBulk: true }), unit())
    expect(r.price).toBe(10.83)
    expect(r.cajaForcedByBulk).toBe(true)
  })
  it('en automático la cantidad manda: 5 + 1 piezas pasan a mayoreo', () => {
    const r = sumarALinea(unit({ quantity: 5, price: 15, subtotal: 75 }), unit())
    expect(r.price).toBe(13)
    expect(r.subtotal).toBeCloseTo(78)
  })
  it('conserva el descuento de la línea en el subtotal', () => {
    const r = sumarALinea(sinEscalones({ price: 2500, forcedPriceTier: 'Libre', discount: 10 }), sinEscalones())
    expect(r.discount).toBe(10)
    expect(r.subtotal).toBeCloseTo(4500)
  })
  it('la línea de caja conserva su precio de caja', () => {
    const caja = unit({ cart_key: 'p1::caja::3', unit_kind: 'package', price: 130, base_price: 130, quantity: 1 })
    const r = sumarALinea(caja, { ...caja, quantity: 2 })
    expect(r.price).toBe(130)
    expect(r.subtotal).toBe(390)
  })
  it('si la existente va en automático y la que llega trae precio forzado, gana el forzado', () => {
    const r = sumarALinea(sinEscalones(), sinEscalones({ price: 2500, forcedPriceTier: 'Libre' }))
    expect(r.price).toBe(2500)
    expect(r.forcedPriceTier).toBe('Libre')
    expect(r.subtotal).toBe(5000)
  })
})

describe('nuevaLinea — un ítem rehidratado entra tal cual', () => {
  it('conserva precio, descuento y banderas', () => {
    const it0 = unit({ price: 2500, base_price: 2400, quantity: 3, discount: 5, subtotal: 7125, forcedPriceTier: 'Libre' })
    expect(nuevaLinea(it0)).toEqual(it0)
  })
  it('solo completa base_price cuando falta', () => {
    const r = nuevaLinea(unit({ base_price: undefined, price: 15 }))
    expect(r.base_price).toBe(15)
    expect(r.price).toBe(15)
  })
})

describe('planConversionACaja — las piezas solo se vuelven caja si la cajera no fijó nada', () => {
  it('12 piezas en automático → 1 caja, 0 piezas', () => {
    const plan = planConversionACaja(unit({ quantity: 12 }))
    expect(plan?.cajasQty).toBe(1)
    expect(plan?.remainder).toBe(0)
    expect(plan?.cajaTier.id).toBe('3')
  })
  it('26 piezas → 2 cajas y 2 piezas', () => {
    const plan = planConversionACaja(unit({ quantity: 26 }))
    expect(plan?.cajasQty).toBe(2)
    expect(plan?.remainder).toBe(2)
  })
  it('menos de una caja no se convierte', () => {
    expect(planConversionACaja(unit({ quantity: 11 }))).toBeNull()
  })
  it('precio forzado por la cajera: no se convierte', () => {
    expect(planConversionACaja(unit({ quantity: 12, price: 14, forcedPriceTier: 'Libre' }))).toBeNull()
  })
  it('línea con descuento: no se convierte (la caja nacería sin descuento)', () => {
    expect(planConversionACaja(unit({ quantity: 12, discount: 10 }))).toBeNull()
  })
  it('caja aplicada en bloque: no se convierte', () => {
    expect(planConversionACaja(unit({ quantity: 12, cajaForcedByBulk: true }))).toBeNull()
  })
  it('sin escalón de caja no hay conversión', () => {
    expect(planConversionACaja(unit({ quantity: 50, prices: [tiers[0], tiers[1]] as CartItem['prices'] }))).toBeNull()
  })
})

describe('lineaDeCaja / precioPorCaja', () => {
  const cajaTier = (tiers as NonNullable<CartItem['prices']>)[2]
  it('precio por caja = precio/pieza × piezas cuando no hay empaque vinculado', () => {
    expect(precioPorCaja(unit(), cajaTier)).toBeCloseTo(129.96)
  })
  it('con empaque vinculado usa el precio del empaque', () => {
    const vinculado = { ...cajaTier, linked_package_id: 'pk1' }
    const u = unit({
      prices: [tiers[0], vinculado] as CartItem['prices'],
      packaging_units: [{ id: 'pk1', name: 'Caja', barcode: null, units_per_package: 12, package_price: 125 }] as CartItem['packaging_units'],
    })
    expect(precioPorCaja(u, vinculado)).toBe(125)
  })
  it('la línea de caja guarda el precio base POR PIEZA del producto', () => {
    const caja = lineaDeCaja(unit({ quantity: 12, price: 10.83 }), cajaTier, 2) as LineaCaja
    expect(caja.cart_key).toBe('p1::caja::3')
    expect(caja.unit_kind).toBe('package')
    expect(caja.quantity).toBe(2)
    expect(caja.price).toBeCloseTo(129.96)
    expect(caja.subtotal).toBeCloseTo(259.92)
    expect(caja.piece_base_price).toBe(15)
  })
})

describe('piezaDesdeFantasma — el "+" de la fila "0 piezas" crea una PIEZA, no una caja', () => {
  const cajaTier = (tiers as NonNullable<CartItem['prices']>)[2]
  it('nace al precio base por pieza, no al de la caja', () => {
    const caja = lineaDeCaja(unit({ quantity: 12, price: 10.83 }), cajaTier, 1)
    const pz = piezaDesdeFantasma(caja)
    expect(pz.base_price).toBe(15)
    expect(pz.price).toBe(15)
    expect(pz.subtotal).toBe(15)
    expect(pz.quantity).toBe(1)
    expect(pz.cart_key).toBeUndefined()
    expect(pz.unit_kind).toBeUndefined()
    expect(pz.prices).toBe(caja.prices)
  })
  it('caja vieja sin piece_base_price: usa el escalón de 1 pieza', () => {
    const vieja = unit({ cart_key: 'p1::caja::3', unit_kind: 'package', price: 129.96, base_price: 129.96 })
    expect(precioBasePieza(vieja)).toBe(15)
  })
  it('caja vieja sin escalón de 1 pieza: precio de la caja entre sus piezas, nunca la caja entera', () => {
    const vieja = unit({
      cart_key: 'p1::caja::3', unit_kind: 'package', price: 120, base_price: 120,
      prices: [tiers[1], tiers[2]] as CartItem['prices'],
    })
    expect(precioBasePieza(vieja)).toBe(10)
  })
  it('de una línea de piezas devuelve su base_price', () => {
    expect(precioBasePieza(unit({ price: 13, base_price: 15 }))).toBe(15)
  })
  it('conserva la talla de la línea', () => {
    const pz = piezaDesdeFantasma(unit({ variant_id: 'v1', cart_key: 'v1', variant_label: 'M' }))
    expect(pz.cart_key).toBe('v1')
    expect(pz.variant_id).toBe('v1')
    expect(pz.variant_label).toBe('M')
  })
})
