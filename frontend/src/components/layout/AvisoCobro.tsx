import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { suscripcionesApi, type AvisoCobro as Aviso } from '../../api/suscripciones'
import { useAuthStore } from '../../store/authStore'

const CLAVE = 'atlas_aviso_cobro_cerrado'
const hoy = () => new Date().toISOString().slice(0, 10)

/**
 * Franja de cobro de la mensualidad (corte por adeudo, fase 3).
 * - `por_vencer`: solo la ven administrador y dueño; se puede cerrar por hoy.
 * - `vencida`: la ven todos y NO se cierra: dice qué día se suspende el servicio.
 * El texto lo arma el backend (`GET /suscripcion/aviso`). Si falla, no pinta nada.
 */
export function AvisoCobro() {
  const [aviso, setAviso] = useState<Aviso | null>(null)
  const [cerrado, setCerrado] = useState(() => {
    try { return localStorage.getItem(CLAVE) === hoy() } catch { return false }
  })
  const rol = useAuthStore((s) => s.user?.role)
  const esAdmin = rol === 'ADMINISTRADOR' || rol === 'DUEÑO'

  useEffect(() => {
    let vivo = true
    const cargar = () => suscripcionesApi.aviso()
      .then((a) => { if (vivo) setAviso(a) })
      .catch(() => { if (vivo) setAviso(null) })
    cargar()
    const id = setInterval(cargar, 30 * 60 * 1000)
    return () => { vivo = false; clearInterval(id) }
  }, [])

  if (!aviso?.nivel || !aviso.mensaje) return null
  const vencida = aviso.nivel === 'vencida'
  if (!vencida && cerrado) return null

  const cerrar = () => {
    try { localStorage.setItem(CLAVE, hoy()) } catch { /* reaparece y ya */ }
    setCerrado(true)
  }

  return (
    <div
      role={vencida ? 'alert' : 'status'}
      data-testid="aviso-cobro"
      style={{
        background: vencida
          ? 'linear-gradient(90deg, rgba(190,18,60,0.95) 0%, rgba(225,29,72,0.95) 100%)'
          : 'linear-gradient(90deg, rgba(180,83,9,0.95) 0%, rgba(217,119,6,0.95) 100%)',
        color: 'white',
        padding: '0.5rem 1rem',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        flexWrap: 'wrap',
        gap: '0.4rem 0.75rem',
        fontSize: '0.8125rem',
        fontFamily: 'var(--font-sans)',
        textAlign: 'center',
      }}
    >
      <i className={`fa-solid ${vencida ? 'fa-circle-exclamation' : 'fa-triangle-exclamation'}`} aria-hidden="true" />
      <span style={{ fontWeight: 600 }}>{aviso.mensaje}</span>
      {esAdmin && (
        <Link to="/configuracion?tab=plan" style={{ color: 'inherit', textDecoration: 'underline', textUnderlineOffset: 3 }}>
          Ver mi plan y pagos
        </Link>
      )}
      {!vencida && (
        <button
          type="button"
          onClick={cerrar}
          aria-label="Cerrar el aviso por hoy"
          style={{ background: 'transparent', border: 'none', color: 'inherit', cursor: 'pointer', opacity: 0.85 }}
        >
          <i className="fa-solid fa-xmark" aria-hidden="true" />
        </button>
      )}
    </div>
  )
}
