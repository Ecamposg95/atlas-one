import { describe, it, expect } from 'vitest'
import { cashPaymentValidity } from '../cashPayment'

describe('cashPaymentValidity — espejo del guard de sobrepago del backend (>10x → 422)', () => {
  it('recibido menor al total: falta', () => {
    expect(cashPaymentValidity(10, 15)).toEqual({ ok: false, short: true, overpay: false })
  })
  it('exacto y con cambio razonable: ok', () => {
    expect(cashPaymentValidity(15, 15).ok).toBe(true)
    expect(cashPaymentValidity(100, 15).ok).toBe(true)
    expect(cashPaymentValidity(150, 15).ok).toBe(true) // exactamente 10x sigue siendo válido
  })
  it('más de 10 veces el total y más de $1,000 de cambio: sobrepago (el backend lo rechazaría)', () => {
    expect(cashPaymentValidity(2000, 15)).toEqual({ ok: false, short: false, overpay: true })
  })
  it('un billete grande sobre un ticket chico es normal: $18 con $200, $45 con $500', () => {
    expect(cashPaymentValidity(200, 18).ok).toBe(true)
    expect(cashPaymentValidity(500, 45).ok).toBe(true)
    expect(cashPaymentValidity(1000, 15).ok).toBe(true) // cambio de 985: todavía cabe
  })
  it('total cero no dispara sobrepago', () => {
    expect(cashPaymentValidity(50, 0).overpay).toBe(false)
  })
  it('NaN o negativo cuentan como falta', () => {
    expect(cashPaymentValidity(NaN, 15).short).toBe(true)
    expect(cashPaymentValidity(-5, 15).short).toBe(true)
  })
  it('tolerancia de centavo, espejo de tolerance = Decimal("0.01") del backend: diferencia de redondeo no es falta', () => {
    expect(cashPaymentValidity(15, 15.000000001).short).toBe(false)
  })
  it('un centavo justo de menos NO es falta: el backend usa la misma tolerancia (total_paid < total - 0.01)', () => {
    expect(cashPaymentValidity(14.99, 15).short).toBe(false)
  })
  it('dos centavos de menos ya salen de la tolerancia y son falta', () => {
    expect(cashPaymentValidity(14.98, 15).short).toBe(true)
  })
})
