/**
 * Tienda suspendida. El backend responde 403 con la cabecera
 * `X-Atlas-Bloqueo: cuenta-suspendida` (app/services/suspension.py); eso la
 * distingue de un 403 cualquiera (permiso, plan, usuario inactivo).
 */
export const RUTA_CUENTA_SUSPENDIDA = '/cuenta-suspendida'

export function esCuentaSuspendida(err: any): boolean {
  const r = err?.response
  if (!r || r.status !== 403) return false
  const h = r.headers
  const valor = typeof h?.get === 'function' ? h.get('x-atlas-bloqueo') : h?.['x-atlas-bloqueo']
  return valor === 'cuenta-suspendida'
}
