// frontend/src/pages/bodega/__tests__/documento.test.ts
import { describe, it, expect } from 'vitest'

import type { Existencia } from '../../../api/bodegas'
import {
  SIN_ACCIONES, aLineasIn, accionesPermitidas, agregarRenglon, cantidadTexto, coincidenciaUnica, eligeUbicacion, esOficina,
  etiquetaEstado, etiquetaTipo, faltaExistencia, leerDecimal, llevaProveedor, muestraCosto, num, totalPiezas,
  validarEnvio, validarRenglones, varianteEstado, type Renglon,
} from '../documento'

const renglon = (extra: Partial<Renglon> = {}): Renglon => ({
  variant_id: 'v1', nombre: 'Blusa azul M', sku: 'BL-1', barcode: '750001', cantidad: '2', costo: '', existencia: '10',
  ...extra,
})
const producto = (extra: Partial<Existencia> = {}): Existencia => ({
  variant_id: 'v1', nombre: 'Blusa azul M', sku: 'BL-1', barcode: '750001', talla: 'M', color: 'Azul',
  existencia: '10', apartado: '0', disponible: '10', ...extra,
})

describe('etiquetas', () => {
  it('tipos y estados en español llano', () => {
    expect(etiquetaTipo('ENTRADA_PROVEEDOR')).toBe('Entrada de proveedor')
    expect(etiquetaTipo('MERMA')).toBe('Merma')
    expect(etiquetaTipo('DEVOLUCION_PROVEEDOR')).toBe('Devolución a proveedor')
    expect(etiquetaTipo('USO_INTERNO')).toBe('Uso interno')
    expect(etiquetaEstado('BORRADOR')).toBe('Borrador')
    expect(etiquetaEstado('PENDIENTE')).toBe('Por autorizar')
    expect(etiquetaEstado('APROBADA')).toBe('Autorizada')
    expect(etiquetaEstado('RECHAZADA')).toBe('Rechazada')
    expect(etiquetaEstado('APLICADA')).toBe('Aplicada')
    expect(etiquetaEstado('CANCELADA')).toBe('Cancelada')
  })

  it('un valor nuevo del servidor se lee, no desaparece', () => {
    expect(etiquetaTipo('TRASPASO')).toBe('Traspaso')
    expect(etiquetaEstado('EN_TRANSITO')).toBe('En transito')
    expect(etiquetaEstado(null)).toBe('—')
    expect(etiquetaTipo('')).toBe('—')
  })

  it('cada estado tiene su color', () => {
    expect(varianteEstado('PENDIENTE')).toBe('yellow')
    expect(varianteEstado('APROBADA')).toBe('green')
    expect(varianteEstado('APLICADA')).toBe('green')
    expect(varianteEstado('RECHAZADA')).toBe('red')
    expect(varianteEstado('BORRADOR')).toBe('blue')
    expect(varianteEstado('CANCELADA')).toBe('slate')
    expect(varianteEstado('OTRO')).toBe('slate')
  })

  it('el proveedor va en la entrada y en la devolución', () => {
    expect(llevaProveedor('ENTRADA_PROVEEDOR')).toBe(true)
    expect(llevaProveedor('DEVOLUCION_PROVEEDOR')).toBe(true)
    expect(llevaProveedor('MERMA')).toBe(false)
    expect(llevaProveedor('USO_INTERNO')).toBe(false)
  })
})

describe('roles', () => {
  it('oficina autoriza; solo administrador y dueño eligen ubicación', () => {
    for (const r of ['ADMINISTRADOR', 'DUEÑO', 'GERENTE']) expect(esOficina(r)).toBe(true)
    for (const r of ['BODEGUERO', 'CAJERO', 'VENDEDOR', undefined, null]) expect(esOficina(r)).toBe(false)
    expect(eligeUbicacion('ADMINISTRADOR')).toBe(true)
    expect(eligeUbicacion('DUEÑO')).toBe(true)
    expect(eligeUbicacion('GERENTE')).toBe(false)
    expect(eligeUbicacion('BODEGUERO')).toBe(false)
  })

  it('el costo solo lo ve oficina y solo en entradas', () => {
    expect(muestraCosto('ADMINISTRADOR', 'ENTRADA_PROVEEDOR')).toBe(true)
    expect(muestraCosto('GERENTE', 'ENTRADA_PROVEEDOR')).toBe(true)
    expect(muestraCosto('BODEGUERO', 'ENTRADA_PROVEEDOR')).toBe(false)
    expect(muestraCosto('ADMINISTRADOR', 'MERMA')).toBe(false)
    expect(muestraCosto('DUEÑO', 'DEVOLUCION_PROVEEDOR')).toBe(false)
  })
})

describe('accionesPermitidas', () => {
  const de = (estado: string, tipo: string, rol: string | undefined, esAutor = false) =>
    accionesPermitidas({ estado, tipo, rol, esAutor })

  it('borrador de entrada: guardar, cancelar y aplicar para cualquiera de bodega', () => {
    for (const rol of ['BODEGUERO', 'GERENTE', 'ADMINISTRADOR', 'DUEÑO']) {
      expect(de('BORRADOR', 'ENTRADA_PROVEEDOR', rol)).toEqual({
        ...SIN_ACCIONES, guardar: true, cancelar: true, aplicar: true,
      })
    }
  })

  it('borrador de salida: se pide autorización, no se aplica', () => {
    for (const tipo of ['MERMA', 'DEVOLUCION_PROVEEDOR', 'USO_INTERNO']) {
      expect(de('BORRADOR', tipo, 'BODEGUERO', true)).toEqual({
        ...SIN_ACCIONES, guardar: true, cancelar: true, solicitar: true,
      })
    }
  })

  it('pendiente: el bodeguero solo consulta', () => {
    expect(de('PENDIENTE', 'MERMA', 'BODEGUERO', true)).toEqual(SIN_ACCIONES)
    expect(de('PENDIENTE', 'MERMA', 'BODEGUERO', false)).toEqual(SIN_ACCIONES)
  })

  it('pendiente: oficina autoriza o rechaza lo que capturó otro', () => {
    for (const rol of ['ADMINISTRADOR', 'DUEÑO', 'GERENTE']) {
      expect(de('PENDIENTE', 'MERMA', rol, false)).toEqual({ ...SIN_ACCIONES, aprobar: true, rechazar: true })
    }
  })

  it('pendiente: el gerente no autoriza lo que él capturó, pero puede rechazarlo', () => {
    expect(de('PENDIENTE', 'USO_INTERNO', 'GERENTE', true)).toEqual({ ...SIN_ACCIONES, rechazar: true })
  })

  it('pendiente: administrador y dueño sí autorizan lo propio', () => {
    expect(de('PENDIENTE', 'MERMA', 'ADMINISTRADOR', true).aprobar).toBe(true)
    expect(de('PENDIENTE', 'MERMA', 'DUEÑO', true).aprobar).toBe(true)
  })

  it('lo que ya terminó no tiene botones', () => {
    for (const estado of ['APROBADA', 'RECHAZADA', 'APLICADA', 'CANCELADA', 'OTRO']) {
      for (const rol of ['ADMINISTRADOR', 'GERENTE', 'BODEGUERO']) {
        expect(de(estado, 'MERMA', rol)).toEqual(SIN_ACCIONES)
        expect(de(estado, 'ENTRADA_PROVEEDOR', rol)).toEqual(SIN_ACCIONES)
      }
    }
  })

  it('un rol sin acceso a Bodega no ve ningún botón', () => {
    for (const rol of ['CAJERO', 'VENDEDOR', 'SOPORTE_OPERATIVO', 'CLIENTE', undefined]) {
      expect(de('BORRADOR', 'ENTRADA_PROVEEDOR', rol)).toEqual(SIN_ACCIONES)
      expect(de('PENDIENTE', 'MERMA', rol)).toEqual(SIN_ACCIONES)
    }
  })
})

describe('cantidades', () => {
  it('num y cantidadTexto leen las cadenas del servidor', () => {
    expect(num('10')).toBe(10)
    expect(num('2.5')).toBe(2.5)
    expect(num(null)).toBe(0)
    expect(num('abc')).toBe(0)
    expect(cantidadTexto('2.5')).toBe('2.5')
    expect(cantidadTexto('3.00')).toBe('3')
    expect(cantidadTexto('1250')).toBe('1,250')
    expect(cantidadTexto(undefined)).toBe('0')
  })

  it('leerDecimal acepta hasta dos decimales y coma decimal', () => {
    expect(leerDecimal('3')).toBe('3')
    expect(leerDecimal(' 2.5 ')).toBe('2.5')
    expect(leerDecimal('2,25')).toBe('2.25')
    expect(leerDecimal('0')).toBe('0')
    expect(leerDecimal('')).toBeNull()
    expect(leerDecimal('1.234')).toBeNull()
    expect(leerDecimal('-1')).toBeNull()
    expect(leerDecimal('1e3')).toBeNull()
    expect(leerDecimal('7501234567890')).toBeNull() // un código de barras no es una cantidad
  })
})

describe('agregarRenglon', () => {
  it('un producto nuevo entra con una pieza y su existencia', () => {
    const { renglones, repetido } = agregarRenglon([], producto({ existencia: '7' }))
    expect(repetido).toBe(false)
    expect(renglones).toEqual([renglon({ cantidad: '1', existencia: '7' })])
  })

  it('un producto que ya estaba suma una pieza en su renglón, no se repite', () => {
    const antes = [renglon({ cantidad: '2' }), renglon({ variant_id: 'v2', nombre: 'Falda' })]
    const { renglones, repetido } = agregarRenglon(antes, producto())
    expect(repetido).toBe(true)
    expect(renglones).toHaveLength(2)
    expect(renglones[0].cantidad).toBe('3')
    expect(renglones[1]).toBe(antes[1])
    expect(antes[0].cantidad).toBe('2') // no muta lo que recibe
  })

  it('suma sin ruido de punto flotante y repone una cantidad ilegible', () => {
    expect(agregarRenglon([renglon({ cantidad: '0.1' })], producto()).renglones[0].cantidad).toBe('1.1')
    expect(agregarRenglon([renglon({ cantidad: '2.2' })], producto()).renglones[0].cantidad).toBe('3.2')
    expect(agregarRenglon([renglon({ cantidad: '' })], producto()).renglones[0].cantidad).toBe('1')
  })
})

describe('coincidenciaUnica (Enter en el buscador)', () => {
  const a = producto({ variant_id: 'a', sku: 'BL-1', barcode: '750001' })
  const b = producto({ variant_id: 'b', sku: 'BL-10', barcode: '750002' })

  it('con un solo resultado, ese se agrega', () => {
    expect(coincidenciaUnica([a], 'blusa')).toBe(a)
  })

  it('con varios, gana el código de barras o el SKU exacto (lo que manda un escáner)', () => {
    expect(coincidenciaUnica([a, b], '750002')).toBe(b)
    expect(coincidenciaUnica([a, b], ' bl-1 ')).toBe(a)
  })

  it('si no hay uno claro, se elige a mano', () => {
    expect(coincidenciaUnica([a, b], 'blusa')).toBeNull()
    expect(coincidenciaUnica([a, { ...b, barcode: '750001' }], '750001')).toBeNull()
    expect(coincidenciaUnica([], '750001')).toBeNull()
    expect(coincidenciaUnica([a, b], '')).toBeNull()
  })
})

describe('validación', () => {
  it('renglones correctos no tienen problema; la lista vacía tampoco (borrador)', () => {
    expect(validarRenglones([])).toBeNull()
    expect(validarRenglones([renglon(), renglon({ variant_id: 'v2', cantidad: '0.5' })])).toBeNull()
  })

  it('la cantidad debe ser mayor que cero', () => {
    for (const cantidad of ['0', '', '-1', 'dos', '1.234']) {
      expect(validarRenglones([renglon({ cantidad })])).toMatch(/Blusa azul M/)
    }
  })

  it('no admite el mismo producto dos veces', () => {
    expect(validarRenglones([renglon(), renglon()])).toMatch(/dos veces/)
  })

  it('el costo es opcional, pero si se escribe debe ser un número', () => {
    expect(validarRenglones([renglon({ costo: '' })], true)).toBeNull()
    expect(validarRenglones([renglon({ costo: '12.50' })], true)).toBeNull()
    expect(validarRenglones([renglon({ costo: '0' })], true)).toBeNull()
    expect(validarRenglones([renglon({ costo: 'x' })], true)).toMatch(/costo/)
    expect(validarRenglones([renglon({ costo: 'x' })], false)).toBeNull() // quien no ve el costo no lo manda
  })

  it('para mandar hace falta al menos un producto', () => {
    expect(validarEnvio({ tipo: 'ENTRADA_PROVEEDOR', motivo: '', renglones: [] })).toBe('Agrega al menos un producto.')
  })

  it('la salida exige motivo antes de pedir autorización; la entrada no', () => {
    const renglones = [renglon()]
    for (const tipo of ['MERMA', 'DEVOLUCION_PROVEEDOR', 'USO_INTERNO']) {
      expect(validarEnvio({ tipo, motivo: '   ', renglones })).toBe('Escribe el motivo de la salida.')
      expect(validarEnvio({ tipo, motivo: null, renglones })).toBe('Escribe el motivo de la salida.')
      expect(validarEnvio({ tipo, motivo: 'Se rompió', renglones })).toBeNull()
    }
    expect(validarEnvio({ tipo: 'ENTRADA_PROVEEDOR', motivo: '', renglones })).toBeNull()
  })

  it('un renglón malo gana al motivo: se arregla primero lo capturado', () => {
    expect(validarEnvio({ tipo: 'MERMA', motivo: '', renglones: [renglon({ cantidad: '0' })] })).toMatch(/Blusa azul M/)
  })
})

describe('cuerpo para el servidor', () => {
  it('manda cantidades como cadena decimal y sin costo para quien no lo ve', () => {
    expect(aLineasIn([renglon({ cantidad: ' 2,5 ', costo: '10' })], false)).toEqual([
      { variant_id: 'v1', cantidad: '2.5' },
    ])
  })

  it('con costo: vacío viaja como null, escrito como cadena', () => {
    expect(aLineasIn([renglon({ costo: '' }), renglon({ variant_id: 'v2', costo: '12.5' })], true)).toEqual([
      { variant_id: 'v1', cantidad: '2', costo_unitario: null },
      { variant_id: 'v2', cantidad: '2', costo_unitario: '12.5' },
    ])
  })

  it('totalPiezas suma lo capturado', () => {
    expect(totalPiezas([renglon({ cantidad: '2' }), renglon({ cantidad: '0.5' }), renglon({ cantidad: 'x' })])).toBe(2.5)
    expect(totalPiezas([renglon({ cantidad: '0.1' }), renglon({ cantidad: '0.2' })])).toBe(0.3)
    expect(totalPiezas([])).toBe(0)
  })
})

describe('faltaExistencia', () => {
  it('avisa a quien autoriza cuando hoy ya no alcanza', () => {
    expect(faltaExistencia({ cantidad: '5', existencia: '3' })).toBe(true)
    expect(faltaExistencia({ cantidad: '3', existencia: '3' })).toBe(false)
    expect(faltaExistencia({ cantidad: '5', existencia: null })).toBe(false) // documento ya cerrado: sin dato
  })
})
