/**
 * Limpieza de lo que es de la sesión de una tienda y vive en memoria.
 *
 * En una PC de mostrador compartida, salir y entrar con otra cajera no recarga
 * la página: sin esto el carrito, el cliente, el descuento global, el vale y la
 * comisión de tarjeta de la sesión anterior pasaban al siguiente (auditoría
 * 2026-12-15). Cada store se inscribe al cargarse; así `authStore` no arrastra
 * el POS a la ruta crítica (el login no lo necesita). Un store que nunca se
 * cargó no tiene nada que limpiar.
 */
const limpiezas = new Set<() => void>()

export function alCerrarSesionDeTienda(limpiar: () => void): void {
  limpiezas.add(limpiar)
}

export function limpiarSesionDeTienda(): void {
  for (const limpiar of limpiezas) {
    try { limpiar() } catch { /* una limpieza rota no frena las demás */ }
  }
}
