/**
 * Cuentas del detalle de una venta con devoluciones.
 *
 * El backend deja `subtotal` / `tax_amount` / `total_amount` ya NETOS al
 * aprobar una devolución (`app/crud/returns.py::approve_return`), pero las
 * partidas (`lines`) siguen siendo las originales. Sin un renglón que lo
 * explique, el detalle listaba artículos por $1,000 y debajo "Total $500".
 *
 * Solo cuentan las devoluciones APROBADAS: una pendiente o rechazada no ha
 * movido el total de la venta.
 */

interface DevolucionDeVenta {
  status?: string | null
  total_refunded?: number | string | null
}

interface VentaConDevoluciones {
  lines?: Array<{ total_line?: number | string | null }> | null
  /** `SalesDocument.returns` llega tipado como `unknown[]`. */
  returns?: unknown[] | null
}

export interface DesgloseDevolucion {
  /** Suma de las partidas tal como se vendieron (antes de devolver). */
  importeArticulos: number
  /** Lo devuelto por devoluciones aprobadas (positivo). */
  devuelto: number
  /** `importeArticulos − devuelto`: lo que queda de la mercancía. */
  articulosNetos: number
  hayDevolucion: boolean
}

const aNumero = (v: unknown): number => {
  const n = Number(v)
  return Number.isFinite(n) ? n : 0
}

/** Suma en centavos para no arrastrar errores de punto flotante. */
const sumar = (valores: unknown[]): number =>
  valores.reduce<number>((acc, v) => acc + Math.round(aNumero(v) * 100), 0) / 100

export function desgloseDevolucion(venta: VentaConDevoluciones): DesgloseDevolucion {
  const importeArticulos = sumar((venta.lines ?? []).map(l => l?.total_line))
  const aprobadas = ((venta.returns ?? []) as DevolucionDeVenta[])
    .filter(r => r != null && String(r.status ?? '').toUpperCase() === 'APPROVED')
  const devuelto = sumar(aprobadas.map(r => r.total_refunded))
  return {
    importeArticulos,
    devuelto,
    articulosNetos: Math.round((importeArticulos - devuelto) * 100) / 100,
    hayDevolucion: devuelto > 0,
  }
}
