import { useCallback, useEffect, useRef, useState } from 'react'

import {
  impresionApi, PAPEL_ETIQUETA_DEFAULT, type Estacion, type ImpresoraEstacion, type PapelEtiqueta,
} from '../../api/impresion'

/**
 * La impresora de etiquetas de ESTA computadora: su cola en el agente y su papel.
 *
 * Fuente de verdad: el servidor (`/api/impresion/estacion`). Dos respaldos, en
 * este orden, para que una caja nunca se quede sin imprimir por la red:
 *   1. la última configuración que trajo del servidor (`CACHE_KEY`);
 *   2. lo que la pantalla guardaba antes en este navegador (cola y tamaño).
 * Si el servidor no tiene nada pero el navegador sí, se sube una vez sola: así
 * las cajas que ya imprimían pasan al centro de impresión sin que nadie haga nada.
 */

const CACHE_KEY = 'atlas_estacion_cache'
const LEGADO_COLA = 'atlas_labels_printer'
const LEGADO_FORMATO = 'atlas_labels_formato'

export interface Etiquetadora {
  cola: string
  papel: PapelEtiqueta
}

function leerCache(): Estacion | null {
  try {
    const crudo = localStorage.getItem(CACHE_KEY)
    return crudo ? (JSON.parse(crudo) as Estacion) : null
  } catch {
    return null
  }
}

function escribirCache(est: Estacion | null) {
  try {
    if (est) localStorage.setItem(CACHE_KEY, JSON.stringify(est))
    else localStorage.removeItem(CACHE_KEY)
  } catch { /* sin localStorage: solo servidor */ }
}

function legado(): Etiquetadora | null {
  try {
    const cola = localStorage.getItem(LEGADO_COLA)
    if (!cola) return null
    const formato = localStorage.getItem(LEGADO_FORMATO)
    const papel = formato === '51x51' ? { ...PAPEL_ETIQUETA_DEFAULT, alto_mm: 51 } : { ...PAPEL_ETIQUETA_DEFAULT }
    return { cola, papel }
  } catch {
    return null
  }
}

export function etiquetadoraDe(est: Estacion | null): Etiquetadora | null {
  const imp = est?.impresoras.find((i) => i.rol === 'etiquetas')
  if (!imp) return null
  return { cola: imp.cola, papel: { ...PAPEL_ETIQUETA_DEFAULT, ...(imp.papel_etiqueta ?? {}) } }
}

export function conEtiquetadora(est: Estacion | null, nueva: Etiquetadora): ImpresoraEstacion[] {
  const otras = (est?.impresoras ?? []).filter((i) => i.rol !== 'etiquetas')
  return [...otras, { rol: 'etiquetas', cola: nueva.cola, papel_etiqueta: nueva.papel }]
}

export function useEtiquetadora() {
  const [estacion, setEstacion] = useState<Estacion | null>(() => leerCache())
  const [etiquetadora, setEtiquetadora] = useState<Etiquetadora | null>(
    () => etiquetadoraDe(leerCache()) ?? legado(),
  )
  const [cargando, setCargando] = useState(true)
  /** true si lo que se ve NO viene del servidor (sin red o sin guardar aún). */
  const [sinServidor, setSinServidor] = useState(false)
  const migrado = useRef(false)

  const guardar = useCallback(async (nueva: Etiquetadora) => {
    const guardada = await impresionApi.guardarMiEstacion({
      nombre: estacion?.nombre ?? '',
      impresoras: conEtiquetadora(estacion, nueva),
    })
    setEstacion(guardada)
    escribirCache(guardada)
    setEtiquetadora(etiquetadoraDe(guardada))
    setSinServidor(false)
    return guardada
  }, [estacion])

  useEffect(() => {
    let vivo = true
    ;(async () => {
      try {
        const est = await impresionApi.miEstacion()
        if (!vivo) return
        const propia = etiquetadoraDe(est)
        if (propia) {
          setEstacion(est)
          escribirCache(est)
          setEtiquetadora(propia)
          setSinServidor(false)
          return
        }
        // El servidor no la tiene: se sube lo que este navegador ya usaba.
        const local = legado()
        if (local && !migrado.current) {
          migrado.current = true
          try {
            const guardada = await impresionApi.guardarMiEstacion({
              nombre: est?.nombre ?? '', impresoras: conEtiquetadora(est, local),
            })
            if (!vivo) return
            setEstacion(guardada)
            escribirCache(guardada)
            setEtiquetadora(etiquetadoraDe(guardada))
            setSinServidor(false)
            return
          } catch {
            /* se queda la local y se reintenta la próxima vez */
          }
        }
        setEstacion(est)
        escribirCache(est)
        setEtiquetadora(local)
        setSinServidor(Boolean(local))
      } catch {
        // Sin red o error del servidor: se imprime con lo último conocido.
        if (vivo) setSinServidor(true)
      } finally {
        if (vivo) setCargando(false)
      }
    })()
    return () => { vivo = false }
  }, [])

  return { estacion, etiquetadora, cargando, sinServidor, guardar }
}
