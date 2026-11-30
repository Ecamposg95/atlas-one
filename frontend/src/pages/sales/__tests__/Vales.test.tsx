// frontend/src/pages/sales/__tests__/Vales.test.tsx
// @vitest-environment jsdom
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { MemoryRouter } from 'react-router-dom'
import { render, screen, cleanup, fireEvent, waitFor, within } from '@testing-library/react'

const { listar, consultar, cancelar, getBranches, esTelefono } = vi.hoisted(() => ({
  listar: vi.fn(), consultar: vi.fn(), cancelar: vi.fn(), getBranches: vi.fn(), esTelefono: { valor: false },
}))
vi.mock('../../../api/vales', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../../api/vales')>()),
  valesApi: { listar, consultar, cancelar },
}))
vi.mock('../../../api/organization', () => ({ organizationApi: { getBranches } }))
vi.mock('../../../hooks/useIsMobile', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../../hooks/useIsMobile')>()),
  useEsTelefono: () => esTelefono.valor,
}))

import { Vales } from '../Vales'
import { useAuthStore } from '../../../store/authStore'
import { useToastStore } from '../../../store/toastStore'

const VALE = (id: string, code: string, status: 'ACTIVO' | 'AGOTADO' | 'CANCELADO' = 'ACTIVO', extra = {}) => ({
  id, code, status, initial_amount: '300.00', balance: status === 'ACTIVO' ? '120.00' : '0.00',
  customer_id: 7, customer_name: 'Lucía Pérez', branch_id: 1, branch_name: 'Roma', return_id: 'r1',
  created_at: '2026-11-20T18:00:00Z', ...extra,
})
const SUC = (id: number, name: string) =>
  ({ id, name, branch_type: 'STORE', address: null, phone: null, is_headquarters: false, is_active: true, can_sell: true })
const usuario = (role: string, branch_id: number | null = null) =>
  useAuthStore.setState({ user: { id: 1, username: 'u', role, branch_id, platform_role: 'NONE' } } as never)
const pintar = () => render(<MemoryRouter><Vales /></MemoryRouter>)

beforeEach(() => {
  esTelefono.valor = false
  listar.mockReset().mockResolvedValue({ items: [VALE('v1', 'ABCD2345'), VALE('v2', 'WXYZ6789', 'AGOTADO', { customer_name: null })], total: 2 })
  consultar.mockReset().mockResolvedValue({
    ...VALE('v1', 'ABCD2345'),
    movimientos: [
      { kind: 'EMISION', amount: '300.00', created_at: '2026-11-20T18:00:00Z' },
      { kind: 'USO', amount: '180.00', created_at: '2026-11-21T18:00:00Z', sales_document_id: 's1' },
    ],
  })
  cancelar.mockReset().mockResolvedValue(VALE('v1', 'ABCD2345', 'CANCELADO'))
  getBranches.mockReset().mockResolvedValue([SUC(1, 'Roma'), SUC(2, 'Condesa')])
  useToastStore.setState({ toasts: [] })
})
afterEach(cleanup)

describe('Vales (/vales)', () => {
  it('pinta la lista con saldo por omisión: código, cliente, montos, estado y fecha', async () => {
    usuario('ADMINISTRADOR')
    pintar()
    await screen.findByText('ABCD2345')
    expect(listar).toHaveBeenCalledWith({ estado: 'ACTIVO', limit: 200 })
    expect(screen.getAllByRole('columnheader').map((th) => th.textContent)).toEqual(
      expect.arrayContaining(['Código', 'Cliente', 'Monto original', 'Saldo', 'Estado', 'Emitido']),
    )
    expect(screen.getByText('Lucía Pérez')).toBeTruthy()
    expect(screen.getByText('Sin cliente')).toBeTruthy()
    expect(screen.getByText('Con saldo', { selector: 'span' })).toBeTruthy()
    expect(screen.getByText('Agotado', { selector: 'span' })).toBeTruthy()
    // Solo el vale con saldo se puede cancelar
    expect(screen.getByLabelText('Cancelar vale ABCD2345')).toBeTruthy()
    expect(screen.queryByLabelText('Cancelar vale WXYZ6789')).toBeNull()
  })

  it('filtra: el estado se aplica al elegirlo; el texto, las fechas y la sucursal viajan al buscar', async () => {
    usuario('DUEÑO')
    pintar()
    await screen.findByText('ABCD2345')
    fireEvent.change(screen.getByLabelText('Estado'), { target: { value: '' } })
    await waitFor(() => expect(listar).toHaveBeenLastCalledWith({ limit: 200 }))
    fireEvent.change(screen.getByLabelText('Buscar por código o cliente'), { target: { value: ' lucía ' } })
    fireEvent.change(screen.getByLabelText('Emitido desde'), { target: { value: '2026-11-01' } })
    fireEvent.change(screen.getByLabelText('Emitido hasta'), { target: { value: '2026-11-30' } })
    fireEvent.click(screen.getByRole('button', { name: 'Buscar' }))
    await waitFor(() => expect(listar).toHaveBeenLastCalledWith({ q: 'lucía', start_date: '2026-11-01', end_date: '2026-11-30', limit: 200 }))
    fireEvent.change(await screen.findByLabelText('Sucursal que lo emitió'), { target: { value: '2' } })
    await waitFor(() => expect(listar).toHaveBeenLastCalledWith({ q: 'lucía', start_date: '2026-11-01', end_date: '2026-11-30', branch_id: 2, limit: 200 }))
  })

  it('no busca con la fecha inicial mayor que la final', async () => {
    usuario('ADMINISTRADOR')
    pintar()
    await screen.findByText('ABCD2345')
    const antes = listar.mock.calls.length
    fireEvent.change(screen.getByLabelText('Emitido desde'), { target: { value: '2026-11-30' } })
    fireEvent.change(screen.getByLabelText('Emitido hasta'), { target: { value: '2026-11-01' } })
    fireEvent.click(screen.getByRole('button', { name: 'Buscar' }))
    expect(listar.mock.calls.length).toBe(antes)
  })

  it('el detalle trae los movimientos del vale', async () => {
    usuario('GERENTE', 1)
    pintar()
    await screen.findByText('ABCD2345')
    fireEvent.click(screen.getByLabelText('Ver movimientos de ABCD2345'))
    const dialogo = within(await screen.findByRole('dialog'))
    await dialogo.findByText('Emisión')
    expect(consultar).toHaveBeenCalledWith('ABCD2345')
    expect(dialogo.getByText('Cobro en venta')).toBeTruthy()
  })

  it('el gerente ve la columna Sucursal pero no cancela', async () => {
    usuario('GERENTE', 1)
    pintar()
    await screen.findByText('ABCD2345')
    expect(getBranches).not.toHaveBeenCalled()
    expect(screen.getAllByRole('columnheader').map((th) => th.textContent)).toContain('Sucursal')
    expect(screen.queryByLabelText('Cancelar vale ABCD2345')).toBeNull()
  })

  it('cancelar pide confirmación, llama al backend y marca el vale como cancelado', async () => {
    usuario('ADMINISTRADOR')
    pintar()
    await screen.findByText('ABCD2345')
    fireEvent.click(screen.getByLabelText('Cancelar vale ABCD2345'))
    const dialogo = within(await screen.findByRole('dialog'))
    expect(dialogo.getByText(/pierde su saldo/)).toBeTruthy()
    expect(cancelar).not.toHaveBeenCalled()
    fireEvent.click(dialogo.getByRole('button', { name: /Sí, cancelar/ }))
    await waitFor(() => expect(cancelar).toHaveBeenCalledWith('v1'))
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull())
    expect(screen.getByText('Cancelado', { selector: 'span' })).toBeTruthy()
    expect(screen.queryByLabelText('Cancelar vale ABCD2345')).toBeNull()
  })

  it('si el backend rechaza la cancelación, enseña su detail y deja el modal abierto', async () => {
    usuario('ADMINISTRADOR')
    cancelar.mockRejectedValueOnce({ response: { data: { detail: 'No autorizado' } } })
    pintar()
    await screen.findByText('ABCD2345')
    fireEvent.click(screen.getByLabelText('Cancelar vale ABCD2345'))
    const dialogo = within(await screen.findByRole('dialog'))
    fireEvent.click(dialogo.getByRole('button', { name: /Sí, cancelar/ }))
    expect((await dialogo.findByRole('alert')).textContent).toBe('No autorizado')
    expect(screen.getByRole('dialog')).toBeTruthy()
  })

  it('un error al listar se enseña con reintento, no como lista vacía', async () => {
    usuario('ADMINISTRADOR')
    listar.mockRejectedValueOnce({ response: { data: { detail: 'La lista de vales es de la gerencia.' } } })
    pintar()
    expect((await screen.findByRole('alert')).textContent).toContain('La lista de vales es de la gerencia.')
    fireEvent.click(screen.getByRole('button', { name: /Reintentar/ }))
    await screen.findByText('ABCD2345')
  })

  it('en teléfono pinta tarjetas en lugar de la tabla', async () => {
    esTelefono.valor = true
    usuario('ADMINISTRADOR')
    pintar()
    await screen.findByText('ABCD2345')
    expect(screen.queryByRole('table')).toBeNull()
    expect(document.querySelectorAll('[data-tarjeta-fila]').length).toBe(2)
  })
})
