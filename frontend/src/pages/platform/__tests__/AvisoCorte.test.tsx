// @vitest-environment jsdom
import { describe, it, expect, vi, afterEach, beforeEach } from 'vitest'
import { MemoryRouter } from 'react-router-dom'
import { render, screen, cleanup, waitFor } from '@testing-library/react'

const { api } = vi.hoisted(() => ({ api: { corte: vi.fn() } }))
vi.mock('../../../api/suscripciones', async (original) => ({
  ...(await original<typeof import('../../../api/suscripciones')>()),
  suscripcionesApi: api,
}))

import { AvisoCorte, textoAvisoCorte } from '../AvisoCorte'

const R = {
  vence_esta_semana: { tiendas: 0, monto: '0.00' }, vencido: { tiendas: 0, monto: '0.00' },
  suspendidas: { tiendas: 0, monto: '0.00' }, cobrado_este_mes: '0.00', por_suspender: 0, proceden_manana: 0,
}
const pintar = (ruta: string) => render(<MemoryRouter initialEntries={[ruta]}><AvisoCorte /></MemoryRouter>)

beforeEach(() => { api.corte.mockReset() })
afterEach(cleanup)

describe('Plataforma · aviso de corte', () => {
  it('sin nada que avisar no hay texto', () => {
    expect(textoAvisoCorte(R, false)).toBeNull()
    expect(textoAvisoCorte(undefined, false)).toBeNull()
  })

  it('distingue la víspera con aprobación de la automática', () => {
    expect(textoAvisoCorte({ ...R, proceden_manana: 1 }, false)).toBe('Mañana procede suspender 1 tienda')
    expect(textoAvisoCorte({ ...R, proceden_manana: 2 }, true)).toBe('Mañana se suspenden solas 2 tiendas')
    expect(textoAvisoCorte({ ...R, por_suspender: 3 }, false)).toContain('3 tiendas con la gracia vencida')
  })

  it('se pinta en el panel y lleva a Suscripciones', async () => {
    api.corte.mockResolvedValue({ dias_de_gracia: 5, suspension_automatica: false, items: [], resumen: { ...R, por_suspender: 1 } })
    pintar('/platform/organizations')
    const franja = await screen.findByTestId('aviso-corte')
    expect(franja.getAttribute('href')).toBe('/platform/suscripciones')
    expect(franja.textContent).toContain('ya procede suspender')
  })

  it('no se pinta en Suscripciones ni si la consulta falla', async () => {
    api.corte.mockResolvedValue({ dias_de_gracia: 5, suspension_automatica: false, items: [], resumen: { ...R, por_suspender: 1 } })
    pintar('/platform/suscripciones')
    expect(api.corte).not.toHaveBeenCalled()
    cleanup()
    api.corte.mockRejectedValue(new Error('red'))
    pintar('/platform/organizations')
    await waitFor(() => expect(api.corte).toHaveBeenCalled())
    expect(screen.queryByTestId('aviso-corte')).toBeNull()
  })
})
