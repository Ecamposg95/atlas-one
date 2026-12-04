// frontend/src/components/layout/navPerfilBasico.ts
import type { PerfilUi } from '../../types/auth'
import type { NavItem } from './navVisibility'
import { coincideUrl } from './navPerfilPlan'

/**
 * Perfil de interfaz "básico" (modo básico, spec 2026-10-18 §4): URLs que NO
 * se ven en el menú. Se aplica DESPUÉS del gating por rol, módulo y plan, y
 * solo esconde: la URL sigue abriendo (`RutaPorRol` no cambia). Es una lista
 * de lo que sobra y no una lista blanca, para que una FREE de otro giro
 * (gastro) conserve sus pantallas.
 *
 * Para esconder algo más en básico, agrégalo aquí (CLAUDE.md §5).
 */

/** Cajera y gerente: Cobrar · Ventas · Corte · Productos · Configuración · Mi día. */
export const OCULTAS_BASICO_SUCURSAL: readonly string[] = [
  '/returns',             // se llega desde el ticket en Ventas y desde el POS
  '/vales',               // gerente: el POS consulta el vale por código
  '/labels', '/mobile/query', '/customers', '/hr/me', '/inventory/cargas',
  '/reports', '/hq/valor-inventario',   // gerente
  '/bodega',                            // gerente: la URL abre, el menú no la enseña
]

/** Dueña: Inicio · Ventas · Corte · Productos · Reportes · Usuarios · Configuración. */
export const OCULTAS_BASICO_HQ: readonly string[] = [
  '/departments', '/brands', '/labels', '/mobile/query',
  '/customers', '/customers/cobranza', '/inventory', '/inventory/conteos', '/inventory/cargas', '/bodega',
  '/returns',                          // Ventas (/sales) devuelve por ticket; Productos (/products) ya se ve en básico
  '/vales',                            // va con Devoluciones: la URL abre, el menú no la enseña
  '/hq/valor-inventario',              // entra como tarjeta en el Inicio básico
  '/hr/me', '/ai',
  '/quotes', '/quotes/new', '/seguimiento', '/purchases', '/expenses',
]

export function urlsOcultasPorPerfil(perfil: PerfilUi | null | undefined, esSucursal: boolean): readonly string[] {
  if (perfil !== 'basico') return []
  return esSucursal ? OCULTAS_BASICO_SUCURSAL : OCULTAS_BASICO_HQ
}

export function recortarPorPerfil(items: NavItem[], perfil: PerfilUi | null | undefined, esSucursal: boolean): NavItem[] {
  const ocultas = urlsOcultasPorPerfil(perfil, esSucursal)
  if (ocultas.length === 0) return items
  return items.filter((n) => !ocultas.some((p) => coincideUrl(n.url, p)))
}
