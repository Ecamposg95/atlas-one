import { describe, it, expect } from 'vitest'

import {
  cartLineName, groupVariants, needsPicker, pickVariantForCart, sizeOnly, variantAxisLabel,
  variantDisplayName, variantPrice, variantShortLabel,
} from '../variantPicker'
import type { Product, ProductVariant } from '../../../types/products'

const v = (id: string, color: string | null, size: string | null, stock: number): ProductVariant => ({
  id, product_id: 'p1', sku: `PLY-${id}`, color, size, variant_name: [color, size].filter(Boolean).join(' / ') || 'Estándar',
  price: 120, cost: 60, stock_total: stock,
})
const base: Product = {
  id: 'p1', sku: 'PLY-s', name: 'Playera', description: null, brand_id: null, brand_name: null, department: null,
  department_name: null, unit: 'pza', cost: 60, price: 100, stock: 0, stock_total: 3, image_url: null, is_active: true,
  variants: [v('s', 'Rojo', 'S', 3), v('m', 'Rojo', 'M', 0), v('lm', 'Negro', 'M', 5)],
}

describe('needsPicker', () => {
  it('sí con varias variantes y sin empate de código', () => {
    expect(needsPicker({ ...base, matched_variant_id: null })).toBe(true)
  })
  it('sí con el payload real de /pos/search por texto (el backend omite el empate)', () => {
    // Lo que devuelve search_products_pos al teclear "playera": campos
    // aplanados de la primera variante viva y matched_variant_id en null.
    const payload = { ...base, sku: 'PLY-s', price: 100, matched_variant_id: null }
    expect(needsPicker(payload)).toBe(true)
  })
  it('no cuando el escaneo ya resolvió la variante', () => {
    expect(needsPicker({ ...base, matched_variant_id: 'm' })).toBe(false)
  })
  it('no con una sola variante', () => {
    expect(needsPicker({ ...base, variants: [v('s', null, null, 3)], matched_variant_id: null })).toBe(false)
  })
})

describe('groupVariants', () => {
  it('lista colores y tallas en orden de aparición y localiza la celda', () => {
    const g = groupVariants(base.variants!)
    expect(g.colors).toEqual(['Rojo', 'Negro'])
    expect(g.sizes).toEqual(['S', 'M'])
    expect(g.at('Negro', 'M')?.id).toBe('lm')
    expect(g.at('Negro', 'S')).toBeUndefined()
  })
})

describe('pickVariantForCart', () => {
  it('deja el producto listo para addToCart con los datos de la talla', () => {
    const p = pickVariantForCart(base, base.variants![2])
    expect(p.matched_variant_id).toBe('lm')
    expect(p.sku).toBe('PLY-lm')
    expect(Number(p.stock_total)).toBe(5)
    expect(Number(p.price)).toBe(120)
  })
  // El backend cobra el price_override de la sucursal (sales.py::create_sale);
  // mandar `price` al carrito dejaba al cajero viendo un precio y cobrando otro.
  it('manda al carrito el precio de la sucursal, no el base', () => {
    const conOverride = { ...base.variants![2], effective_price: 99 }
    const p = pickVariantForCart(base, conOverride)
    expect(Number(p.price)).toBe(99)
  })
  // Con precio fijo, un escalón del catálogo en el carrito cambiaba solo el
  // precio al llegar a la cantidad (fijo 2400 → "Mayoreo" 3500 desde 3 piezas).
  it('con precio fijo de sucursal no manda los escalones del catálogo', () => {
    const escalones = [{ price_name: 'Mayoreo', min_quantity: 3, unit_price: 90 }]
    const fija = { ...base.variants![2], effective_price: 99, precio_fijo: true, prices: escalones }
    expect(pickVariantForCart(base, fija as ProductVariant).prices).toEqual([])
    const libre = { ...base.variants![2], prices: escalones }
    expect(pickVariantForCart(base, libre as ProductVariant).prices).toEqual(escalones)
  })
  it('sin override el carrito sigue con el precio base', () => {
    const p = pickVariantForCart(base, { ...base.variants![2], effective_price: null })
    expect(Number(p.price)).toBe(120)
  })
})

describe('variantPrice', () => {
  it('prefiere el precio de la sucursal', () => {
    expect(variantPrice({ ...base.variants![0], effective_price: 80 })).toBe(80)
  })
  it('cae al base cuando el backend no lo manda (respuesta vieja)', () => {
    expect(variantPrice(base.variants![0])).toBe(120)
  })
  it('respeta un override de cero (regalo/promoción), no lo confunde con ausente', () => {
    expect(variantPrice({ ...base.variants![0], effective_price: 0 })).toBe(0)
  })
})

// Vocabulario: la boutique no usa colores, solo tallas Ch/M/G. Hablar de
// "variantes" ahí no significa nada, y "Estándar" es un nombre que inventa el
// backend para el producto sin atributos — el cajero espera ver el producto.

describe('sizeOnly', () => {
  it('sí cuando ninguna variante tiene color', () => {
    const tallas = [v('ch', null, 'Ch', 4), v('m', null, 'M', 0), v('g', '', 'G', 2)]
    expect(sizeOnly(tallas)).toBe(true)
  })
  it('no cuando alguna tiene color', () => {
    expect(sizeOnly(base.variants!)).toBe(false)
  })
  it('no cuando no hay tallas tampoco (variante única sin atributos)', () => {
    expect(sizeOnly([v('u', null, null, 3)])).toBe(false)
  })
  it('no con una lista vacía', () => {
    expect(sizeOnly([])).toBe(false)
  })
})

describe('variantAxisLabel', () => {
  it('habla de tallas cuando no hay colores', () => {
    const tallas = [v('ch', null, 'Ch', 4), v('m', null, 'M', 0)]
    expect(variantAxisLabel(tallas)).toBe('Talla')
    expect(variantAxisLabel(tallas, true)).toBe('Tallas')
  })
  it('habla de variantes cuando hay colores', () => {
    expect(variantAxisLabel(base.variants!)).toBe('Variante')
    expect(variantAxisLabel(base.variants!, true)).toBe('Variantes')
  })
})

describe('variantDisplayName', () => {
  it('usa el nombre de la variante', () => {
    expect(variantDisplayName(v('m', 'Rojo', 'M', 1), 'Playera')).toBe('Rojo / M')
  })
  it('NUNCA muestra "Estándar": devuelve el nombre del producto', () => {
    const estandar = { ...v('u', null, null, 3), variant_name: 'Estándar' }
    expect(variantDisplayName(estandar, 'Playera')).toBe('Playera')
  })
  it('también atrapa "Estandar" sin acento y con espacios', () => {
    const estandar = { ...v('u', null, null, 3), variant_name: '  estandar ' }
    expect(variantDisplayName(estandar, 'Playera')).toBe('Playera')
  })
  it('arma el nombre con color/talla si el backend no mandó variant_name', () => {
    const sinNombre = { ...v('m', null, 'M', 1), variant_name: null }
    expect(variantDisplayName(sinNombre, 'Playera')).toBe('M')
  })
})

describe('variantShortLabel', () => {
  it('es la talla, para el badge del carrito', () => {
    expect(variantShortLabel(v('m', null, 'M', 1))).toBe('M')
  })
  it('es null cuando la variante no distingue nada (producto de una sola)', () => {
    const estandar = { ...v('u', null, null, 3), variant_name: 'Estándar' }
    expect(variantShortLabel(estandar)).toBeNull()
  })
})

// La línea del carrito lleva la talla en un badge aparte; el nombre del ítem
// sigue llevándola entre paréntesis porque es lo que se imprime en el ticket.
describe('cartLineName', () => {
  it('quita el paréntesis que ya muestra el badge', () => {
    expect(cartLineName('Playera (M)', 'M')).toBe('Playera')
    expect(cartLineName('Blusa (Rojo / M)', 'Rojo / M')).toBe('Blusa')
  })
  it('deja el nombre intacto si no hay badge', () => {
    expect(cartLineName('Playera (M)', undefined)).toBe('Playera (M)')
    expect(cartLineName('Playera', 'M')).toBe('Playera')
  })
  it('no recorta un paréntesis que no es la talla', () => {
    expect(cartLineName('Playera (oferta)', 'M')).toBe('Playera (oferta)')
  })
})
