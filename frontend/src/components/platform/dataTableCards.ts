import type { DataTableColumn } from './DataTable'

export const CARD_SECONDARY_MAX = 3

/**
 * Partición de columnas para el modo tarjeta de DataTable (≤640 px).
 * La columna `key === 'actions'` (si existe) se separa como `actions` y
 * se excluye de `secondary`, para que no desaparezca en tablas sin
 * `onRowClick` (Organizaciones, Usuarios, API keys).
 *
 * Una columna con `enTarjeta: true` entra siempre, aunque venga después de
 * la cuarta: el estado (activo, suspendida, saldo vencido) es justo lo que
 * hace falta ver en el teléfono para encender o apagar una cuenta. Las
 * demás rellenan hasta `max`, y todas conservan el orden de la tabla.
 */
export function cardColumns<T>(
  columns: DataTableColumn<T>[],
  max: number = CARD_SECONDARY_MAX,
): { primary: DataTableColumn<T>; secondary: DataTableColumn<T>[]; actions: DataTableColumn<T> | undefined } {
  if (columns.length === 0) throw new Error('DataTable sin columnas')
  const primary = columns[0]
  const actions = columns.find((c) => c.key === 'actions')
  const candidatas = columns.slice(1).filter((c) => c.key !== 'actions')
  const libres = Math.max(0, max - candidatas.filter((c) => c.enTarjeta).length)
  let usadas = 0
  const secondary = candidatas.filter((c) => c.enTarjeta || usadas++ < libres)
  return { primary, secondary, actions }
}

/**
 * ¿Este `keydown` sobre la tarjeta debe disparar `onRowClick`?
 *
 * Solo si la tecla es Enter o Espacio **y** el evento nació en la tarjeta
 * misma. Un Enter sobre un botón de acción o un Espacio sobre el checkbox
 * burbujean hasta el contenedor: sin este filtro el Enter dispararía la
 * acción y además la fila (doble acción), y el `preventDefault` del
 * contenedor dejaría al checkbox sin marcar.
 */
export function cardKeyActivatesRow(key: string, targetIsCard: boolean): boolean {
  return targetIsCard && (key === 'Enter' || key === ' ')
}
