// @vitest-environment jsdom
import { describe, it, expect, afterEach, vi } from 'vitest'
import { render, screen, cleanup, fireEvent } from '@testing-library/react'
import { FiltrosAvanzadosProductos } from '../FiltrosAvanzadosProductos'
import { AVANZADOS_VACIOS, SIN_TALLA, paramsAvanzados } from '../filtrosAvanzadosProductos'

afterEach(cleanup)
const base = { id: 'f', marcas: [], colores: [], onChange: vi.fn() }

describe('Productos: filtro «Sin talla»', () => {
  it('aparece cuando el catálogo usa tallas y viaja como size=__sin_talla__', () => {
    const onChange = vi.fn()
    render(<FiltrosAvanzadosProductos {...base} onChange={onChange} valor={AVANZADOS_VACIOS} tallas={['CH', 'M']} />)
    fireEvent.change(screen.getByLabelText('Talla'), { target: { value: SIN_TALLA } })
    const elegido = onChange.mock.lastCall?.[0]
    expect(elegido.size).toBe(SIN_TALLA)
    expect(paramsAvanzados(elegido).size).toBe('__sin_talla__')
  })
  it('sin tallas en el catálogo no se ofrece', () => {
    render(<FiltrosAvanzadosProductos {...base} valor={AVANZADOS_VACIOS} tallas={[]} />)
    expect(screen.queryByRole('option', { name: 'Sin talla' })).toBeNull()
  })
})
