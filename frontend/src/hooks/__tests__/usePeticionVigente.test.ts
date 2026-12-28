// @vitest-environment jsdom
import { describe, it, expect } from 'vitest'
import { renderHook } from '@testing-library/react'
import { usePeticionVigente } from '../usePeticionVigente'

describe('usePeticionVigente', () => {
  it('solo el último turno sigue vigente', () => {
    const { result } = renderHook(() => usePeticionVigente())
    const primero = result.current()
    const segundo = result.current()
    expect(primero()).toBe(false)
    expect(segundo()).toBe(true)
  })

  it('al desmontar ningún turno queda vigente', () => {
    const { result, unmount } = renderHook(() => usePeticionVigente())
    const turno = result.current()
    unmount()
    expect(turno()).toBe(false)
  })

  it('la función es estable entre renders', () => {
    const { result, rerender } = renderHook(() => usePeticionVigente())
    const antes = result.current
    rerender()
    expect(result.current).toBe(antes)
  })
})
