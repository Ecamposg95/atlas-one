import { afterEach, describe, expect, it, vi } from 'vitest'
import { printerApi } from '../api/printer'
import {
  IMPRESORA_ANDROID, esAndroid, esImpresoraAndroid, guardarAnchoPapelDispositivo, leerAnchoPapelDispositivo, urlRawbt,
} from './impresionAndroid'

vi.mock('../api/client', () => ({ default: { post: vi.fn(), get: vi.fn() } }))

const UA_TABLET = 'Mozilla/5.0 (Linux; Android 14; SM-X210) AppleWebKit/537.36 Chrome/130.0 Safari/537.36'
const UA_ESCRITORIO = 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/130.0 Safari/537.36'
const UA_WINDOWS = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/130.0 Safari/537.36'

describe('esAndroid', () => {
  it('reconoce el user agent de Android', () => {
    expect(esAndroid(UA_TABLET, 5, false)).toBe(true)
  })
  it('reconoce la tablet que pide el sitio de escritorio', () => {
    expect(esAndroid(UA_ESCRITORIO, 5, false)).toBe(true)
  })
  it('una PC Linux no es Android, aunque sea táctil', () => {
    expect(esAndroid(UA_ESCRITORIO, 0, true)).toBe(false)
    expect(esAndroid(UA_ESCRITORIO, 10, true)).toBe(false)
  })
  it('una PC Windows táctil no es Android', () => {
    expect(esAndroid(UA_WINDOWS, 10, false)).toBe(false)
  })
})

describe('esImpresoraAndroid', () => {
  it('solo la impresora de la tablet', () => {
    expect(esImpresoraAndroid(IMPRESORA_ANDROID)).toBe(true)
    expect(esImpresoraAndroid('POS-80')).toBe(false)
    expect(esImpresoraAndroid('BT:MP-D1')).toBe(false)
    expect(esImpresoraAndroid(null)).toBe(false)
  })
})

describe('impresión por la app puente', () => {
  afterEach(() => vi.unstubAllGlobals())

  it('la URL lleva el base64 tal cual y el paquete de RawBT', () => {
    expect(urlRawbt('G0A+/w==')).toBe(
      'intent:base64,G0A+/w==#Intent;scheme=rawbt;package=ru.a402d.rawbtprinter;end;',
    )
  })

  it('la impresora de Android no toca al agente local', async () => {
    const fetchEspia = vi.fn()
    vi.stubGlobal('fetch', fetchEspia)
    const destino = { href: '' }
    vi.stubGlobal('window', { location: destino })
    await printerApi.printViaAgent(IMPRESORA_ANDROID, 'QUJD')
    expect(fetchEspia).not.toHaveBeenCalled()
    expect(destino.href).toBe(urlRawbt('QUJD'))
  })

  it('abrir cajón con la impresora de Android no hace nada', async () => {
    const fetchEspia = vi.fn()
    vi.stubGlobal('fetch', fetchEspia)
    await expect(printerApi.openDrawerViaAgent(IMPRESORA_ANDROID)).resolves.toBeUndefined()
    expect(fetchEspia).not.toHaveBeenCalled()
  })

  it('una impresora de PC sigue yendo al agente', async () => {
    const fetchEspia = vi.fn().mockResolvedValue({ ok: true })
    vi.stubGlobal('fetch', fetchEspia)
    await printerApi.printViaAgent('POS-80', 'QUJD')
    expect(fetchEspia.mock.calls[0][0]).toBe('https://localhost:9100/print')
  })
})

describe('ancho de papel del dispositivo', () => {
  afterEach(() => vi.unstubAllGlobals())

  const almacen = () => {
    const datos = new Map<string, string>()
    vi.stubGlobal('localStorage', {
      getItem: (k: string) => datos.get(k) ?? null,
      setItem: (k: string, v: string) => { datos.set(k, v) },
      removeItem: (k: string) => { datos.delete(k) },
    })
    return datos
  }

  it('sin elegir, manda la sucursal (null)', () => {
    almacen()
    expect(leerAnchoPapelDispositivo()).toBeNull()
  })

  it('guarda, lee y borra', () => {
    almacen()
    guardarAnchoPapelDispositivo(58)
    expect(leerAnchoPapelDispositivo()).toBe(58)
    guardarAnchoPapelDispositivo(null)
    expect(leerAnchoPapelDispositivo()).toBeNull()
  })

  it('un valor ajeno no cuenta', () => {
    almacen().set('atlas_pos_ancho_papel', '72')
    expect(leerAnchoPapelDispositivo()).toBeNull()
  })
})
