import type { CartItem } from '../../types/sales'

/** Misma clave que CartPanel.ck(): cart_key o, si falta, product_id. */
export const cartKeyOf = (item: CartItem): string => item.cart_key ?? item.product_id

/** Escalón de caja: el primero cuyo nombre contiene "caja". */
export const cajaTierOf = (item: CartItem) =>
  item.prices?.find((p) => p.price_name.toLowerCase().includes('caja'))

/**
 * Precio automático por cantidad total (piezas + cajas × piezas por caja).
 * Devuelve null cuando no hay nada que cambiar: sin escalones, precio forzado
 * por la cajera (`forcedPriceTier`, regla del dueño: dar precio de caja sin la
 * cantidad es lo normal), caja aplicada en bloque, o precio ya correcto.
 */
export function autoTierTarget(unit: CartItem, cajasQty: number): number | null {
  if (!unit.prices?.length) return null
  if (unit.forcedPriceTier) return null
  if (unit.cajaForcedByBulk) return null

  const unitsPerBox = cajaTierOf(unit)?.min_quantity ?? 1
  const totalUnits = unit.quantity + cajasQty * unitsPerBox

  const sorted = [...unit.prices].sort((a, b) => b.min_quantity - a.min_quantity)
  const matched = sorted.find((t) => totalUnits >= t.min_quantity)
  const target = matched?.unit_price ?? (unit.base_price ?? unit.price)

  return Math.abs(unit.price - target) > 0.001 ? target : null
}

/**
 * Precio que le toca a un ítem cuando cambia su cantidad.
 *
 * Es la contraparte de `autoTierTarget` para una sola línea: no mira cajas ni
 * decide si hay cambio, solo responde "con esta cantidad, ¿a cuánto va?".
 * Devuelve el precio intacto cuando no le corresponde tocarlo: ítem vendido por
 * caja, precio de "Aplicar caja" (`cajaForcedByBulk`), o precio pactado a mano
 * por la cajera (`forcedPriceTier`). Sin ese
 * segundo guard, subir la cantidad de una línea con precio forzado recalculaba
 * el escalón y pisaba el trato, dejando la fila marcada como "forzada" con otro
 * precio.
 */
export function priceForQty(item: CartItem, qty: number): number {
  if (item.unit_kind === 'package') return item.price
  if (item.forcedPriceTier) return item.price
  // "Aplicar caja" fija el precio de caja sin importar la cantidad: mientras el
  // botón diga "Caja n/m", +/- no puede devolver la línea al escalón por cantidad.
  if (item.cajaForcedByBulk) return item.price

  const base = item.base_price ?? item.price
  if (!item.prices?.length) return base

  const qualifying = item.prices
    .filter((t) => t.min_quantity <= qty)
    .sort((a, b) => b.min_quantity - a.min_quantity)

  return qualifying.length ? qualifying[0].unit_price : base
}

const subtotalDe = (qty: number, price: number, discount: number): number =>
  qty * price * (1 - (discount || 0) / 100)

/**
 * Línea nueva del carrito: solo garantiza `base_price` (para que `priceForQty`
 * pueda volver al precio base). Precio, descuento y banderas entran tal cual:
 * es lo que rehidrata un ticket pausado sin tocar lo que la cajera pactó.
 */
export function nuevaLinea(item: CartItem): CartItem {
  return item.base_price != null ? item : { ...item, base_price: item.price }
}

/**
 * Suma `incoming` a una línea que ya está en el carrito (re-escaneo, otro clic
 * en la tarjeta, o un ticket pausado que trae la clave repetida).
 *
 * El precio sale de `priceForQty`, la misma regla que usa +/-: un precio puesto
 * por la cajera (`forcedPriceTier`), el de "Aplicar caja" y el de una línea de
 * caja sobreviven; solo una línea en automático se recalcula por cantidad.
 * Antes `addItem` recalculaba siempre desde base/escalones, así que re-escanear
 * un producto con precio "Libre" lo devolvía al base con la insignia puesta.
 *
 * Si la línea existente está en automático y la que llega trae un precio
 * forzado (ticket pausado con clave repetida), gana lo que la cajera puso.
 */
export function sumarALinea(existing: CartItem, incoming: CartItem): CartItem {
  const qty = existing.quantity + incoming.quantity
  const adopta = !existing.forcedPriceTier && !!incoming.forcedPriceTier
  const linea: CartItem = adopta
    ? { ...existing, price: incoming.price, forcedPriceTier: incoming.forcedPriceTier }
    : existing
  const price = priceForQty(linea, qty)
  return { ...linea, price, quantity: qty, subtotal: subtotalDe(qty, price, linea.discount) }
}

/**
 * Una línea de caja guarda en `base_price` el precio de UNA CAJA, así que el
 * precio base por pieza del producto se pierde cuando todas las piezas se
 * convierten en cajas. `piece_base_price` lo conserva en la propia línea (viaja
 * en cart_json al pausar). Vive aquí como extensión local del tipo; lo natural
 * es moverlo a `CartItem` en `types/sales.ts`.
 */
export type LineaCaja = CartItem & { piece_base_price?: number }

const esLineaCaja = (item: CartItem): boolean => !!item.cart_key?.includes('::caja::')

/** Precio de una caja: el del empaque vinculado al escalón o precio/pieza × piezas. */
export function precioPorCaja(source: CartItem, cajaTier: NonNullable<CartItem['prices']>[0]): number {
  const linkedPkg = cajaTier.linked_package_id
    ? source.packaging_units?.find((pk) => pk.id === cajaTier.linked_package_id)
    : null
  return linkedPkg?.package_price ?? cajaTier.unit_price * cajaTier.min_quantity
}

/**
 * Precio base POR PIEZA del producto de una línea, sea de piezas o de caja.
 * Para una caja: el que guardó al nacer; si es una caja vieja sin ese dato
 * (ticket pausado antes de este cambio), el escalón que aplica a 1 pieza y, en
 * último caso, el precio de la caja entre sus piezas. Nunca el precio de la caja.
 */
export function precioBasePieza(item: CartItem): number {
  if (!esLineaCaja(item)) return item.base_price ?? item.price
  const guardado = (item as LineaCaja).piece_base_price
  if (guardado != null) return guardado
  const menudeo = (item.prices ?? [])
    .filter((t) => t.min_quantity <= 1)
    .sort((a, b) => b.min_quantity - a.min_quantity)[0]
  if (menudeo) return menudeo.unit_price
  const tierId = item.cart_key!.split('::caja::')[1]
  const tier = item.prices?.find((p) => p.id === tierId) ?? cajaTierOf(item)
  const piezas = tier?.min_quantity ?? 0
  return piezas > 0 ? item.price / piezas : item.price
}

/** Línea de `qty` cajas de un producto, a partir de cualquiera de sus líneas. */
export function lineaDeCaja(
  source: CartItem,
  cajaTier: NonNullable<CartItem['prices']>[0],
  qty: number,
): CartItem {
  const pricePerBox = precioPorCaja(source, cajaTier)
  const linea: LineaCaja = {
    product_id: source.product_id,
    cart_key: `${source.product_id}::caja::${cajaTier.id}`,
    unit_kind: 'package',
    // base_price del ítem caja = precio de UNA caja (no del producto en piezas).
    base_price: pricePerBox,
    piece_base_price: precioBasePieza(source),
    sku: source.sku,
    name: source.name,
    price: pricePerBox,
    quantity: qty,
    discount: 0,
    subtotal: qty * pricePerBox,
    stock: source.stock,
    prices: source.prices,
    packaging_units: source.packaging_units,
  }
  return linea
}

/**
 * La pieza que crea el "+" de la fila fantasma "0 piezas" (todas las piezas se
 * volvieron cajas). Entra al precio base POR PIEZA: antes copiaba `base_price`
 * de la línea de caja y la pieza nacía costando una caja entera.
 * Nunca copia el `cart_key` de una caja (lleva '::caja::' y la pieza volvería a
 * contarse como caja); si la línea tiene talla, la conserva.
 */
export function piezaDesdeFantasma(displayItem: CartItem): CartItem {
  const base = precioBasePieza(displayItem)
  return {
    product_id: displayItem.product_id,
    base_price: base,
    sku: displayItem.sku,
    name: displayItem.name,
    price: base,
    quantity: 1,
    discount: 0,
    subtotal: base,
    stock: displayItem.stock,
    prices: displayItem.prices,
    packaging_units: displayItem.packaging_units,
    ...(displayItem.variant_id
      ? { variant_id: displayItem.variant_id, cart_key: displayItem.variant_id }
      : {}),
    ...(displayItem.variant_label ? { variant_label: displayItem.variant_label } : {}),
  }
}

/**
 * ¿Las piezas de esta línea se convierten solas en cajas? Devuelve el reparto o
 * null si la línea se queda como está. No se convierte lo que la cajera fijó:
 * - `cajaForcedByBulk`: ya aplicó caja en bloque;
 * - `forcedPriceTier`: eligió ese precio; la caja nace a precio de lista y lo pisaría;
 * - descuento de línea > 0: la caja nace sin descuento (y su fila no tiene dónde
 *   verlo ni quitarlo), así que convertir lo borraría en silencio.
 */
export function planConversionACaja(
  unit: CartItem,
): { cajaTier: NonNullable<CartItem['prices']>[0]; cajasQty: number; remainder: number } | null {
  if (unit.cajaForcedByBulk) return null
  if (unit.forcedPriceTier) return null
  if ((unit.discount ?? 0) > 0) return null
  const cajaTier = cajaTierOf(unit)
  if (!cajaTier || cajaTier.min_quantity <= 0) return null
  if (unit.quantity < cajaTier.min_quantity) return null
  return {
    cajaTier,
    cajasQty: Math.floor(unit.quantity / cajaTier.min_quantity),
    remainder: unit.quantity % cajaTier.min_quantity,
  }
}

/** Map clave → nombre del escalón forzado, derivado del carrito (fuente única). */
export function forcedTierMap(cart: CartItem[]): Map<string, string> {
  const m = new Map<string, string>()
  for (const item of cart) if (item.forcedPriceTier) m.set(cartKeyOf(item), item.forcedPriceTier)
  return m
}
