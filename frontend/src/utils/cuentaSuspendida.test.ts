import { describe, expect, it } from 'vitest'
import { esCuentaSuspendida } from './cuentaSuspendida'

const con = (status: number, headers: Record<string, string>) => ({ response: { status, headers } })

describe('esCuentaSuspendida', () => {
  it('reconoce el 403 con la cabecera de bloqueo', () => {
    expect(esCuentaSuspendida(con(403, { 'x-atlas-bloqueo': 'cuenta-suspendida' }))).toBe(true)
  })
  it('un 403 cualquiera no es suspensión', () => {
    expect(esCuentaSuspendida(con(403, {}))).toBe(false)
  })
  it('la cabecera en otro status no cuenta', () => {
    expect(esCuentaSuspendida(con(500, { 'x-atlas-bloqueo': 'cuenta-suspendida' }))).toBe(false)
  })
  it('sin respuesta (sin red) no es suspensión', () => {
    expect(esCuentaSuspendida(new Error('Network Error'))).toBe(false)
    expect(esCuentaSuspendida(undefined)).toBe(false)
  })
})
