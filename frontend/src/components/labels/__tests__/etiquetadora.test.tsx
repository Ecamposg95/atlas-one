// @vitest-environment jsdom
import { renderHook, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

const { miEstacion, guardarMiEstacion } = vi.hoisted(() => ({ miEstacion: vi.fn(), guardarMiEstacion: vi.fn() }))
vi.mock('../../../api/impresion', async (orig) => ({
  ...(await orig<typeof import('../../../api/impresion')>()),
  impresionApi: { miEstacion, guardarMiEstacion },
}))

import { PAPEL_ETIQUETA_DEFAULT, type Estacion } from '../../../api/impresion'
import { avisosDeCola } from '../ConfigEtiquetadora'
import { conEtiquetadora, etiquetadoraDe, useEtiquetadora } from '../useEtiquetadora'

const estacion = (impresoras: Estacion['impresoras']): Estacion => ({
  id: 'e1', device_id: 'd', branch_id: 1, branch_name: 'A', nombre: 'Caja', impresoras,
  es_esta_computadora: true, updated_at: null, updated_by: null,
})

describe('avisosDeCola', () => {
  const q = (name: string, extra: object = {}) => ({
    name, device_uri: 'usb://Zebra/1', accepting: true, enabled: true, is_raw: true, ...extra,
  })
  it('sin datos del agente no inventa avisos', () => {
    expect(avisosDeCola('Zebra', null)).toEqual([])
    expect(avisosDeCola('', [q('Zebra')])).toEqual([])
  })
  it('avisa cola con driver, pausada y duplicada', () => {
    const avisos = avisosDeCola('Zebra', [
      q('Zebra', { is_raw: false, enabled: false }), q('ZTC-ZP-550e-EPL'), q('Otra', { device_uri: 'usb://Epson' }),
    ])
    expect(avisos).toHaveLength(3)
    expect(avisos[0]).toContain('driver')
    expect(avisos[1]).toContain('pausada')
    expect(avisos[2]).toContain('"ZTC-ZP-550e-EPL"')
    expect(avisos[2]).not.toContain('Otra')
  })
})

describe('etiquetadora en la estación', () => {
  it('lee la de etiquetas y conserva las demás al reemplazarla', () => {
    const est = estacion([
      { rol: 'tickets', cola: 'TM', papel_ticket: { ancho_mm: 80 } },
      { rol: 'etiquetas', cola: 'Vieja', papel_etiqueta: { ...PAPEL_ETIQUETA_DEFAULT } },
    ])
    expect(etiquetadoraDe(est)?.cola).toBe('Vieja')
    const nuevas = conEtiquetadora(est, { cola: 'Zebra', papel: { ...PAPEL_ETIQUETA_DEFAULT, alto_mm: 51 } })
    expect(nuevas.map((i) => `${i.rol}:${i.cola}`)).toEqual(['tickets:TM', 'etiquetas:Zebra'])
    expect(etiquetadoraDe(null)).toBeNull()
  })
})

describe('useEtiquetadora', () => {
  beforeEach(() => {
    localStorage.clear()
    miEstacion.mockReset()
    guardarMiEstacion.mockReset()
  })

  it('sube una sola vez la configuración que el navegador ya tenía', async () => {
    localStorage.setItem('atlas_labels_printer', 'ZebraEtiquetas')
    localStorage.setItem('atlas_labels_formato', '51x51')
    miEstacion.mockResolvedValue(null)
    guardarMiEstacion.mockImplementation(async (body) => estacion(body.impresoras))
    const { result } = renderHook(() => useEtiquetadora())
    await waitFor(() => expect(result.current.cargando).toBe(false))
    expect(guardarMiEstacion).toHaveBeenCalledTimes(1)
    expect(guardarMiEstacion.mock.calls[0][0].impresoras[0]).toMatchObject({
      rol: 'etiquetas', cola: 'ZebraEtiquetas', papel_etiqueta: { ancho_mm: 51, alto_mm: 51 },
    })
    expect(result.current.etiquetadora?.cola).toBe('ZebraEtiquetas')
    expect(result.current.sinServidor).toBe(false)
  })

  it('sin red imprime con lo último conocido y lo dice', async () => {
    localStorage.setItem('atlas_estacion_cache', JSON.stringify(estacion([
      { rol: 'etiquetas', cola: 'Cache', papel_etiqueta: { ...PAPEL_ETIQUETA_DEFAULT } },
    ])))
    miEstacion.mockRejectedValue(new Error('Network Error'))
    const { result } = renderHook(() => useEtiquetadora())
    await waitFor(() => expect(result.current.cargando).toBe(false))
    expect(result.current.etiquetadora?.cola).toBe('Cache')
    expect(result.current.sinServidor).toBe(true)
    expect(guardarMiEstacion).not.toHaveBeenCalled()
  })

  it('el servidor manda sobre el navegador', async () => {
    localStorage.setItem('atlas_labels_printer', 'Local')
    miEstacion.mockResolvedValue(estacion([
      { rol: 'etiquetas', cola: 'Servidor', papel_etiqueta: { ...PAPEL_ETIQUETA_DEFAULT, ancho_mm: 102 } },
    ]))
    const { result } = renderHook(() => useEtiquetadora())
    await waitFor(() => expect(result.current.cargando).toBe(false))
    expect(result.current.etiquetadora).toMatchObject({ cola: 'Servidor', papel: { ancho_mm: 102 } })
    expect(guardarMiEstacion).not.toHaveBeenCalled()
  })
})
