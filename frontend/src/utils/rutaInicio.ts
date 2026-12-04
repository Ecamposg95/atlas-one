/**
 * A dónde va cada rol al entrar. Vive fuera de App.tsx para poder probarse:
 * vitest incluye los `.test.ts` y `.test.tsx` de `src/`.
 */
export function rutaInicioPorRol(
  rol?: string | null,
  esMovil = false,
  preset?: string | null,
): string {
  const esOficina = rol === 'ADMINISTRADOR' || rol === 'DUEÑO'
  // esMovil se conserva en la firma por compatibilidad; ya no cambia el destino de ningún rol
  // (desde la ola 1 del responsivo el escritorio cabe en teléfono).
  if (esOficina) {
    if (preset && preset.startsWith('ATLAS_ONE_')) return '/home'
    return '/hq/operations'
  }
  if (rol === 'SOPORTE_OPERATIVO') return '/mobile/dashboard'
  // El bodeguero solo tiene Bodega: el servidor le responde 403 en ventas, caja y reportes.
  if (rol === 'BODEGUERO') return '/bodega'
  if (rol === 'CLIENTE') return '/portal'
  return '/atlas-pos'
}
