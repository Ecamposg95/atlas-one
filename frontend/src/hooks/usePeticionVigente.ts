import { useCallback, useEffect, useRef } from 'react'

/**
 * Respuestas fuera de orden (fase 5 de plataforma, 2026-12-15).
 *
 * Cuando una pantalla vuelve a pedir datos porque cambió un filtro, la
 * respuesta vieja puede llegar DESPUÉS de la nueva y pisarla: el usuario ve
 * "30 días" con las cifras de "7 días". Cada carga pide un turno con
 * `nuevoTurno()` y solo escribe estado si su turno sigue siendo el último:
 *
 *   const nuevoTurno = usePeticionVigente()
 *   const cargar = async () => {
 *     const vigente = nuevoTurno()
 *     const datos = await api()
 *     if (!vigente()) return      // ya hay una petición más nueva (o se desmontó)
 *     setDatos(datos)
 *   }
 *
 * Desmontar la pantalla también invalida el turno: nada escribe estado tarde.
 */
export function usePeticionVigente(): () => () => boolean {
  const ultimo = useRef(0)
  useEffect(() => () => { ultimo.current += 1 }, [])
  return useCallback(() => {
    const mio = ++ultimo.current
    return () => mio === ultimo.current
  }, [])
}
