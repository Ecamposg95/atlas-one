/**
 * Regla del backend (app/routers/sales.py): total_paid > total × 10 → 422
 * "Sobrepago anómalo", y en efectivo solo si además sobran más de $1,000
 * (`SOBREPAGO_EFECTIVO_MINIMO`): pagar $18 con un billete de $200 es normal.
 */
export const OVERPAY_FACTOR = 10
export const OVERPAY_MIN_CHANGE = 1000

export function cashPaymentValidity(received: number, total: number) {
  const r = Number.isFinite(received) ? received : 0
  // Misma tolerancia que el backend: tolerance = Decimal("0.01") en sales.py.
  const short = r < total - 0.01
  const overpay = total > 0 && r > total * OVERPAY_FACTOR && r - total > OVERPAY_MIN_CHANGE
  return { ok: !short && !overpay, short, overpay }
}
