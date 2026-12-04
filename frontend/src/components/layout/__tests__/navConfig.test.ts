import { describe, it, expect } from 'vitest'

import {
  ALL_NAV, ROLE_ROUTES, HQ_NAV_GROUPS, BRANCH_NAV_GROUPS,
  ROUTE_TITLES, routeTitle, rolesConAcceso,
} from '../navConfig'
import { visibleNavItems } from '../navVisibility'
import type { Role } from '../../../types/auth'

/** Menú tal como lo vería alguien de esta organización. */
const menu = (role: Role, enabledModules: string[], isGastro = false) =>
  visibleNavItems(ALL_NAV, {
    role, allowed: ROLE_ROUTES[role] ?? [], enabledModules, isGastro,
  }).map((i) => i.url)

// Eleven Fashion: boutique de una sola sucursal, preset ATLAS_POS_BOUTIQUE.
const BOUTIQUE = [
  'core', 'pos', 'cash_management', 'catalog', 'inventory', 'returns',
  'pricing', 'payments', 'reports', 'scanner', 'variants', 'labels', 'crm',
]

describe('el menú de la boutique', () => {
  it('Conteo entra al menú del admin y del dueño con el módulo inventory, no al de la cajera', () => {
    expect(menu('ADMINISTRADOR', BOUTIQUE)).toContain('/inventory/conteos')
    expect(menu('DUEÑO', BOUTIQUE)).toContain('/inventory/conteos')
    expect(menu('CAJERO', BOUTIQUE)).not.toContain('/inventory/conteos')
    expect(menu('ADMINISTRADOR', BOUTIQUE.filter((m) => m !== 'inventory'))).not.toContain('/inventory/conteos')
    expect(HQ_NAV_GROUPS.find((g) => g.header === 'Inventario')?.urls).toContain('/inventory/conteos')
  })

  it('Cargar mercancía cuelga del módulo ai, es de admin, dueño y gerente, y no sale mientras ai no se estrene', () => {
    expect(ALL_NAV.find((n) => n.url === '/inventory/cargas')?.module).toBe('ai')
    for (const rol of ['ADMINISTRADOR', 'DUEÑO', 'GERENTE'] as const) {
      expect(ROLE_ROUTES[rol]).toContain('/inventory/cargas')
      // `ai` está en construcción (utils/estadoModulos): ni encendido se pinta.
      expect(menu(rol, [...BOUTIQUE, 'ai'])).not.toContain('/inventory/cargas')
      expect(menu(rol, BOUTIQUE)).not.toContain('/inventory/cargas')
    }
    expect(ROLE_ROUTES.CAJERO).not.toContain('/inventory/cargas')
    expect(HQ_NAV_GROUPS.find((g) => g.header === 'Inventario')?.urls).toContain('/inventory/cargas')
  })

  it('le da a la administradora camino para reimprimir, etiquetar y configurar la impresora', () => {
    const urls = menu('ADMINISTRADOR', BOUTIQUE)
    expect(urls).toEqual(expect.arrayContaining([
      '/sales', '/products', '/labels', '/configuracion',
    ]))
  })

  it('no le ofrece «Vender» a la administradora: cobrar es de la cajera', () => {
    const urls = menu('ADMINISTRADOR', BOUTIQUE)
    expect(urls).not.toContain('/pos')
    expect(rolesConAcceso('/pos')).not.toContain('ADMINISTRADOR')
  })

  it('el dueño conserva el punto de venta', () => {
    expect(menu('DUEÑO', BOUTIQUE)).toContain('/pos')
    expect(rolesConAcceso('/pos')).toEqual(expect.arrayContaining(['DUEÑO', 'GERENTE', 'CAJERO']))
  })

  it('Clientes llega al menú de la cajera y del gerente', () => {
    expect(menu('CAJERO', BOUTIQUE)).toContain('/customers')
    expect(menu('GERENTE', BOUTIQUE)).toContain('/customers')
    expect(menu('ADMINISTRADOR', BOUTIQUE)).toContain('/customers')
  })

  it('Clientes se apaga donde la organización no tiene el módulo crm', () => {
    const sinCrm = BOUTIQUE.filter((m) => m !== 'crm')
    expect(menu('CAJERO', sinCrm)).not.toContain('/customers')
  })

  it('no muestra Compras, Gastos ni Recursos Humanos: la boutique no tiene esos módulos', () => {
    const urls = menu('ADMINISTRADOR', BOUTIQUE)
    expect(urls).not.toContain('/purchases')
    expect(urls).not.toContain('/expenses')
    expect(urls).not.toContain('/hr')
  })

  it('sí los muestra donde el preset los incluye', () => {
    const urls = menu('ADMINISTRADOR', [...BOUTIQUE, 'purchasing', 'finance', 'hr'])
    expect(urls).toEqual(expect.arrayContaining(['/purchases', '/expenses', '/hr']))
  })

  it('mantiene el fail-open mientras los módulos no cargan', () => {
    expect(menu('ADMINISTRADOR', [])).toContain('/purchases')
  })
})

describe('los grupos del menú', () => {
  it('el menú del admin tiene los grupos y el orden de la Fase 3 (spec §4.2), sin «Mi tienda» ni «Caja»', () => {
    expect(HQ_NAV_GROUPS.map((g) => g.header)).toEqual([
      'Operación', 'Ventas', 'Catálogo', 'Inventario', 'Compras', 'Clientes', 'Restaurante', 'Organización', 'Inteligencia',
    ])
    const grupo = (h: string) => HQ_NAV_GROUPS.find((g) => g.header === h)?.urls
    expect(grupo('Operación')).toEqual(['/hq/operations', '/hq/reports-hub', '/hq/valor-inventario'])
    expect(grupo('Ventas')).toEqual(['/sales', '/returns', '/vales', '/cash-history', '/quotes', '/quotes/new', '/seguimiento'])
    expect(grupo('Catálogo')).toEqual(['/products', '/fotos', '/departments', '/brands', '/labels'])
    expect(grupo('Inventario')).toEqual(['/inventory', '/inventory/conteos', '/inventory/cargas', '/mobile/query', '/bodega', '/logistics', '/boxes'])
    expect(grupo('Compras')).toEqual(['/purchases', '/expenses'])
    expect(grupo('Clientes')).toEqual(['/customers', '/appointments', '/commissions', '/memberships'])
    expect(grupo('Restaurante')).toEqual(['/menu', '/tables', '/mobile/comanda', '/kitchen', '/recipes', '/meseros', '/bar/bottles'])
    expect(grupo('Organización')).toEqual(['/configuracion', '/users', '/hr'])
    expect(grupo('Inteligencia')).toEqual(['/ai'])
  })

  it('Ventas, Devoluciones, Productos e Inventario son un solo ítem con la URL corta', () => {
    const urls = menu('ADMINISTRADOR', BOUTIQUE)
    expect(urls).toEqual(expect.arrayContaining(['/sales', '/returns', '/products', '/inventory']))
    for (const u of ['/hq/sales', '/hq/returns', '/hq/inventory', '/admin/catalog']) expect(urls).not.toContain(u)
    expect(ALL_NAV.filter((n) => n.label === 'Ventas')).toHaveLength(1)
    expect(ALL_NAV.filter((n) => n.label === 'Devoluciones')).toHaveLength(1)
    expect(ALL_NAV.filter((n) => n.label === 'Inventario')).toHaveLength(1)
    expect(rolesConAcceso('/inventory')).toEqual(expect.arrayContaining(['ADMINISTRADOR', 'DUEÑO']))
    expect(rolesConAcceso('/returns')).toEqual(expect.arrayContaining(['ADMINISTRADOR', 'DUEÑO', 'GERENTE', 'CAJERO']))
  })

  it('Bodega cuelga de logistics y la ven administrador, dueño, gerente y bodeguero; la cajera no', () => {
    const conBodega = [...BOUTIQUE, 'logistics']
    expect(ALL_NAV.find((n) => n.url === '/bodega')).toMatchObject({ label: 'Bodega', module: 'logistics', icon: 'fa-warehouse' })
    for (const rol of ['ADMINISTRADOR', 'DUEÑO', 'GERENTE', 'BODEGUERO'] as const) {
      expect(menu(rol, conBodega), rol).toContain('/bodega')
      expect(menu(rol, BOUTIQUE), rol).not.toContain('/bodega')
    }
    expect(menu('CAJERO', conBodega)).not.toContain('/bodega')
    expect(menu('VENDEDOR', conBodega)).not.toContain('/bodega')
    expect(rolesConAcceso('/bodega').sort()).toEqual(['ADMINISTRADOR', 'BODEGUERO', 'DUEÑO', 'GERENTE'])
    // El gerente usa el menú de sucursal: ahí Bodega va en Inventario, no en «Más».
    expect(BRANCH_NAV_GROUPS.find((g) => g.urls.includes('/bodega'))?.header).toBe('Inventario')
    expect(routeTitle('/bodega/movimientos/12')).toBe('Bodega')
  })

  it('el bodeguero solo tiene Bodega: ni ventas, ni caja, ni reportes, ni expediente', () => {
    expect(ROLE_ROUTES.BODEGUERO).toEqual(['/bodega'])
    expect(menu('BODEGUERO', [])).toEqual(['/bodega']) // también mientras los módulos no cargan
    for (const u of ['/pos', '/sales', '/cash-history', '/reports', '/customers', '/products', '/inventory', '/hr/me', '/atlas-pos']) {
      expect(rolesConAcceso(u), u).not.toContain('BODEGUERO')
    }
  })

  it('la cajera encuentra Clientes en su propio grupo, no en «Más»', () => {
    const grupo = BRANCH_NAV_GROUPS.find((g) => g.urls.includes('/customers'))
    expect(grupo?.header).toBe('Clientes')
  })

  it('el corte de caja vive en Ventas y ya no cae en «Más»', () => {
    const grupo = HQ_NAV_GROUPS.find((g) => g.urls.includes('/cash-history'))
    expect(grupo?.header).toBe('Ventas')
  })

  it('ninguna URL está en dos grupos (se pintaría dos veces)', () => {
    for (const grupos of [HQ_NAV_GROUPS, BRANCH_NAV_GROUPS]) {
      const urls = grupos.flatMap((g) => g.urls)
      expect(new Set(urls).size).toBe(urls.length)
    }
  })

  it('el ítem del corte de caja se llama «Corte de caja»', () => {
    expect(ALL_NAV.find((n) => n.url === '/cash-history')?.label).toBe('Corte de caja')
  })
})

describe('los rótulos', () => {
  it('no dicen «HQ» ni «Global»', () => {
    const sospechosos = ALL_NAV.filter((n) => /\bHQ\b|Global/i.test(n.label))
    expect(sospechosos.map((n) => n.label)).toEqual([])
  })
})

describe('el título de la barra superior', () => {
  it('sale del mismo NavItem que el menú, no de una segunda lista', () => {
    for (const item of ALL_NAV) {
      expect(ROUTE_TITLES[item.url]).toBe(item.label)
    }
  })

  it('usa el rótulo del menú para las pantallas que antes tenían dos nombres', () => {
    expect(routeTitle('/inventory')).toBe('Inventario')
    expect(routeTitle('/sales')).toBe('Ventas')
    expect(routeTitle('/products')).toBe('Productos')
    expect(routeTitle('/cash-history')).toBe('Corte de caja')
    expect(routeTitle('/configuracion')).toBe('Configuración')
  })

  it('todos los roles de tienda entran a Configuración', () => {
    for (const rol of ['CAJERO', 'GERENTE', 'ADMINISTRADOR', 'DUEÑO'] as const) {
      expect(ROLE_ROUTES[rol], rol).toContain('/configuracion')
    }
  })

  it('cae al ítem más específico del que cuelga la URL', () => {
    expect(routeTitle('/products/42/edit')).toBe('Productos')
    expect(routeTitle('/inventory/conteos/3')).toBe('Conteo')
  })

  it('prefiere el prefijo más largo cuando hay dos candidatos', () => {
    expect(routeTitle('/mobile/comanda/7')).toBe('Comanda')
  })

  it('no deja pantallas sin nombre', () => {
    expect(routeTitle('/ruta/que/no/existe')).toBe('Atlas One')
  })
})

describe('las guardas de ruta', () => {
  it('se derivan de la misma lista que dibuja el menú', () => {
    expect(rolesConAcceso('/users')).toContain('ADMINISTRADOR')
    expect(rolesConAcceso('/pos')).toContain('CAJERO')
  })

  it('dejan entrar a la cajera y al gerente a Clientes', () => {
    expect(rolesConAcceso('/customers')).toEqual(
      expect.arrayContaining(['CAJERO', 'GERENTE', 'ADMINISTRADOR', 'DUEÑO']),
    )
  })

  it('dejan fuera a la cajera de Usuarios y del Inicio de oficina', () => {
    expect(rolesConAcceso('/users')).not.toContain('CAJERO')
    expect(rolesConAcceso('/hq/operations')).not.toContain('CAJERO')
  })

  it('el dueño hereda lo del administrador aunque su menú sea más corto', () => {
    expect(rolesConAcceso('/users')).toContain('DUEÑO')
    expect(ROLE_ROUTES.DUEÑO).not.toContain('/users')
  })

  it('una ruta de nadie no se la queda nadie', () => {
    expect(rolesConAcceso('/ruta/inventada')).toEqual([])
  })

  it('Fase 3: el admin y el dueño abren /returns (antes solo /hq/returns)', () => {
    expect(rolesConAcceso('/returns')).toEqual(expect.arrayContaining(['ADMINISTRADOR', 'DUEÑO', 'GERENTE', 'CAJERO']))
  })
})

describe('Valor de la tienda (/hq/valor-inventario)', () => {
  it('lo ven administrador, dueño y gerente con el módulo reports', () => {
    expect(menu('ADMINISTRADOR', BOUTIQUE)).toContain('/hq/valor-inventario')
    expect(menu('DUEÑO', BOUTIQUE)).toContain('/hq/valor-inventario')
    expect(menu('GERENTE', BOUTIQUE)).toContain('/hq/valor-inventario')
    expect(rolesConAcceso('/hq/valor-inventario')).toEqual(
      expect.arrayContaining(['ADMINISTRADOR', 'DUEÑO', 'GERENTE']),
    )
  })

  it('la cajera no lo ve ni lo abre por URL', () => {
    expect(menu('CAJERO', BOUTIQUE)).not.toContain('/hq/valor-inventario')
    expect(rolesConAcceso('/hq/valor-inventario')).not.toContain('CAJERO')
  })

  it('depende del módulo reports (módulo base: lo tienen FREE y ULTRA+)', () => {
    const sinReports = BOUTIQUE.filter((m) => m !== 'reports')
    expect(menu('ADMINISTRADOR', sinReports)).not.toContain('/hq/valor-inventario')
  })

  it('tiene título para la barra superior y cae en el grupo Operación del menú HQ', () => {
    expect(ROUTE_TITLES['/hq/valor-inventario']).toBe('Valor de la tienda')
    const operacion = HQ_NAV_GROUPS.find((g) => g.header === 'Operación')
    expect(operacion?.urls).toContain('/hq/valor-inventario')
  })
})

describe('los ítems que recibieron `module:` en SP2', () => {
  const conModulo = Object.fromEntries(ALL_NAV.map((n) => [n.url, n.module]))

  it('Mi expediente exige hr; Cotización móvil, quotes; Consulta móvil, catalog', () => {
    expect(conModulo['/hr/me']).toBe('hr')
    expect(conModulo['/mobile/sales']).toBe('quotes')
    expect(conModulo['/mobile/query']).toBe('catalog')
  })

  it('Reportes HQ y el panel móvil de vendedor NO exigen módulo (nada se apaga)', () => {
    for (const u of ['/hq/reports-hub', '/mobile/dashboard']) {
      expect(conModulo[u], u).toBeUndefined()
    }
  })

  it('SP6: Control y Resumen móvil ya no están en el menú; /mobile/owner sigue abriendo por URL', () => {
    const urls = ALL_NAV.map((n) => n.url)
    expect(urls).not.toContain('/hq/control')
    expect(urls).not.toContain('/mobile/owner')
    expect(HQ_NAV_GROUPS.some((g) => g.header === 'Móvil')).toBe(false)
    expect(ROLE_ROUTES.ADMINISTRADOR).not.toContain('/hq/control')
    expect(ROLE_ROUTES.ADMINISTRADOR).toContain('/mobile/owner')
  })

  it('la operación diaria sigue sin `module:` (no hay vía nueva para esconderle la caja a una tienda)', () => {
    for (const u of ['/atlas-pos', '/pos', '/sales', '/cash-history', '/returns', '/products', '/reports',
                     '/configuracion', '/hq/operations', '/users']) {
      expect(conModulo[u], u).toBeUndefined()
    }
  })

  it('una org con solo core (preset nunca aplicado) conserva Mi día, Cobrar y Corte', () => {
    expect(menu('CAJERO', ['core'])).toEqual(expect.arrayContaining(['/atlas-pos', '/pos', '/cash-history']))
  })
})
