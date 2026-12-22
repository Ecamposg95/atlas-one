import { useEffect, useState } from 'react'
import { Link, useLocation } from 'react-router-dom'
import { suscripcionesApi, type ResumenCobranza } from '../../api/suscripciones'

const RUTA = '/platform/suscripciones'

/** Texto de la franja, o null si no hay nada que avisar. Pura: la prueba la usa. */
export function textoAvisoCorte(r: ResumenCobranza | undefined, automatica: boolean): string | null {
  if (!r) return null
  const partes: string[] = []
  const t = (n: number) => `${n} tienda${n === 1 ? '' : 's'}`
  if (r.por_suspender > 0) partes.push(`${t(r.por_suspender)} con la gracia vencida: ya procede suspender`)
  if (r.proceden_manana > 0) {
    partes.push(automatica ? `mañana se suspende${r.proceden_manana === 1 ? '' : 'n'} sola${r.proceden_manana === 1 ? '' : 's'} ${t(r.proceden_manana)}`
      : `mañana procede suspender ${t(r.proceden_manana)}`)
  }
  if (partes.length === 0) return null
  const frase = partes.join(' · ')
  return frase.charAt(0).toUpperCase() + frase.slice(1)
}

/**
 * Franja de cobranza en todo el panel de plataforma (fase 4): avisa la víspera
 * de cada suspensión y mientras haya tiendas por suspender. Lleva a
 * Suscripciones, donde se suspende o se da prórroga. Ahí mismo no se pinta.
 */
export function AvisoCorte() {
  const { pathname } = useLocation()
  const [texto, setTexto] = useState<string | null>(null)
  const enSuscripciones = pathname.startsWith(RUTA)

  useEffect(() => {
    if (enSuscripciones) return
    let vivo = true
    suscripcionesApi.corte()
      .then((d) => { if (vivo) setTexto(textoAvisoCorte(d.resumen, d.suspension_automatica)) })
      .catch(() => { if (vivo) setTexto(null) })
    return () => { vivo = false }
  }, [enSuscripciones])

  if (enSuscripciones || !texto) return null
  return (
    <Link to={RUTA} data-testid="aviso-corte" style={{
      display: 'flex', alignItems: 'center', gap: 10, padding: '10px 16px', textDecoration: 'none',
      background: 'var(--p-surface)', borderBottom: '1px solid var(--p-border)', borderLeft: '3px solid var(--p-danger)',
      color: 'var(--p-text)', fontSize: 13, lineHeight: 1.35,
    }}>
      <i className="fa-solid fa-hourglass-end" style={{ color: 'var(--p-danger)' }} aria-hidden="true" />
      <span style={{ minWidth: 0, flex: 1 }}>{texto}.</span>
      <span style={{ color: 'var(--p-accent)', fontWeight: 600, whiteSpace: 'nowrap' }}>Ver cobranza</span>
    </Link>
  )
}
