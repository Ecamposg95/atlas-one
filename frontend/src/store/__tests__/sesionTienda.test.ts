import { describe, expect, it } from 'vitest'

// Entorno `node`: localStorage de juguete (mismo patrón que authStore.test.ts).
const almacen = new Map<string, string>()
;(globalThis as unknown as { localStorage: Storage }).localStorage = {
  getItem: (k: string) => (almacen.has(k) ? almacen.get(k)! : null),
  setItem: (k: string, v: string) => void almacen.set(k, v),
  removeItem: (k: string) => void almacen.delete(k),
  clear: () => almacen.clear(),
  key: (i: number) => [...almacen.keys()][i] ?? null,
  get length() { return almacen.size },
} as Storage

import { useAuthStore } from '../authStore'
import { usePOSStore } from '../posStore'
import { useValeStore } from '../valeStore'
import type { Organization, User } from '../../types/auth'

const ana: User = { id: 1, username: 'ana', email: null, full_name: 'Ana', role: 'GERENTE',
  platform_role: 'NONE', branch_id: 5, organization_id: 5, is_active: true }
const bety: User = { ...ana, id: 2, username: 'bety', full_name: 'Bety', role: 'CAJERO' }
const kaory: Organization = { id: 5, name: 'Kaory', industry_type: null, hq_branch_id: null }

function dejarCarritoArmado() {
  usePOSStore.setState({ cart: [{ product_id: 'p1' } as never], customerId: 9, customerName: 'Fiado',
                         globalDiscount: 40, currentParkedId: 't-1' })
  useValeStore.setState({ vale: { code: 'V1', balance: 300 } as never })
}

describe('PC de mostrador compartida (auditoría 2026-12-15)', () => {
  it('cerrar sesión vacía carrito, cliente, descuento y vale', () => {
    useAuthStore.getState().setAuth(ana, 't', kaory)
    dejarCarritoArmado()
    useAuthStore.getState().logout()
    const pos = usePOSStore.getState()
    expect(pos.cart).toHaveLength(0)
    expect(pos.customerId).toBeNull()
    expect(pos.globalDiscount).toBe(0)
    expect(pos.currentParkedId).toBeNull()
    expect(useValeStore.getState().vale).toBeNull()
  })

  it('entrar con otra persona sin cerrar sesión también limpia', () => {
    useAuthStore.getState().setAuth(ana, 't', kaory)
    dejarCarritoArmado()
    useAuthStore.getState().setAuth(bety, 't2', kaory)
    expect(usePOSStore.getState().cart).toHaveLength(0)
    expect(usePOSStore.getState().globalDiscount).toBe(0)
  })

  it('renovar la sesión de la misma persona no le borra el carrito', () => {
    useAuthStore.getState().setAuth(ana, 't', kaory)
    dejarCarritoArmado()
    useAuthStore.getState().setAuth(ana, 't-nuevo', kaory)
    expect(usePOSStore.getState().cart).toHaveLength(1)
  })
})
