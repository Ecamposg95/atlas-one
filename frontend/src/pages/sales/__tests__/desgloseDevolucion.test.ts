import { describe, expect, it } from 'vitest'
import { desgloseDevolucion } from '../desgloseDevolucion'

describe('desgloseDevolucion', () => {
  it('artículos − devuelto = lo que queda (2 × 500, una pieza devuelta)', () => {
    const d = desgloseDevolucion({
      lines: [{ total_line: 1000 }],
      returns: [{ status: 'APPROVED', total_refunded: 500 }],
    })
    expect(d).toEqual({ importeArticulos: 1000, devuelto: 500, articulosNetos: 500, hayDevolucion: true })
  })

  it('sin devoluciones no hay renglón que mostrar', () => {
    expect(desgloseDevolucion({ lines: [{ total_line: 1000 }], returns: [] }).hayDevolucion).toBe(false)
    expect(desgloseDevolucion({ lines: [{ total_line: 1000 }] }).devuelto).toBe(0)
    expect(desgloseDevolucion({ lines: null, returns: null }).importeArticulos).toBe(0)
  })

  it('solo cuentan las aprobadas: pendientes y rechazadas no movieron el total', () => {
    const d = desgloseDevolucion({
      lines: [{ total_line: 1000 }],
      returns: [
        { status: 'PENDING', total_refunded: 500 },
        { status: 'REJECTED', total_refunded: 500 },
        { status: 'APPROVED', total_refunded: 250 },
      ],
    })
    expect(d.devuelto).toBe(250)
    expect(d.articulosNetos).toBe(750)
  })

  it('suma varias devoluciones y acepta los decimales como texto de la API', () => {
    const d = desgloseDevolucion({
      lines: [{ total_line: '33.10' }, { total_line: '33.20' }, { total_line: '33.70' }],
      returns: [
        { status: 'APPROVED', total_refunded: '33.10' },
        { status: 'APPROVED', total_refunded: '33.20' },
      ],
    })
    expect(d.importeArticulos).toBe(100)
    expect(d.devuelto).toBe(66.3)
    expect(d.articulosNetos).toBe(33.7)
  })

  it('devolución completa deja la mercancía en cero', () => {
    const d = desgloseDevolucion({
      lines: [{ total_line: 1000 }],
      returns: [{ status: 'APPROVED', total_refunded: 1000 }],
    })
    expect(d.articulosNetos).toBe(0)
    expect(d.hayDevolucion).toBe(true)
  })
})
