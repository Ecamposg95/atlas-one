/// <reference types="node" />
import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { entraAWms, ROLES_WMS } from '../acceso'

describe('acceso a WMS', () => {
  it('entran oficina y bodeguero', () => {
    for (const rol of ['ADMINISTRADOR', 'DUEÑO', 'GERENTE', 'BODEGUERO']) expect(entraAWms(rol)).toBe(true)
  })

  it('no entra la caja ni un rol vacío', () => {
    for (const rol of ['CAJERO', 'VENDEDOR', 'CLIENTE', '', null, undefined]) expect(entraAWms(rol)).toBe(false)
  })

  it('coincide con los roles que el backend deja pasar a /api/bodegas', () => {
    const servicios = readFileSync(resolve(__dirname, '../../../../app/modules/bodegas/services.py'), 'utf8')
    // ROLES_TODO = ("ADMINISTRADOR", "DUEÑO") · OFICINA = (*TODO, "GERENTE") · BODEGA = (*OFICINA, "BODEGUERO")
    const lineas = [...servicios.matchAll(/^ROLES_(?:TODO|OFICINA|BODEGA) = \((.*?)\)/gm)]
    expect(lineas).toHaveLength(3)
    const enBackend = lineas.flatMap((m) => [...m[1].matchAll(/"([A-ZÑ_]+)"/g)].map((r) => r[1]))
    expect(new Set(enBackend)).toEqual(new Set(ROLES_WMS))
  })
})
