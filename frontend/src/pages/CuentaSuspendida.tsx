import { useCallback, useEffect, useState } from 'react'
import client from '../api/client'
import { useAuthStore } from '../store/authStore'
import { MarcaAtlas } from './Login'
import './login-niebla.css'

interface EstadoCuenta {
  suspendida: boolean
  organizacion: string | null
  motivo: string | null
  desde: string | null
}

const WHATSAPP_ATLAS = 'https://wa.me/527221425755'

/**
 * Lo único que ve una tienda suspendida (`organization.status = SUSPENDED`).
 * `api/client.ts` trae aquí a cualquiera que reciba el 403 de bloqueo. La
 * pantalla pregunta a `/auth/estado-cuenta` (la única ruta que el bloqueo
 * deja pasar) el motivo y, con «Ya pagué», si ya la reactivaron.
 * Siempre en Niebla, sin importar el tema: es un aviso, no una pantalla de trabajo.
 */
export function CuentaSuspendida() {
  const logout = useAuthStore((s) => s.logout)
  const [estado, setEstado] = useState<EstadoCuenta | null>(null)
  const [revisando, setRevisando] = useState(false)
  const [sigue, setSigue] = useState(false)

  const revisar = useCallback(async (aMano: boolean) => {
    setRevisando(true)
    setSigue(false)
    try {
      const { data } = await client.get<EstadoCuenta>('/auth/estado-cuenta')
      if (!data.suspendida) {
        window.location.href = '/'
        return
      }
      setEstado(data)
      if (aMano) setSigue(true)
    } catch {
      // Sin sesión el interceptor ya manda al login; sin red, se queda el aviso.
      if (aMano) setSigue(true)
    } finally {
      setRevisando(false)
    }
  }, [])

  useEffect(() => { revisar(false) }, [revisar])

  const salir = async () => {
    try { await client.post('/auth/logout') } catch { /* la sesión local se limpia igual */ }
    logout()
    window.location.href = '/login'
  }

  const desde = estado?.desde
    ? new Date(estado.desde).toLocaleDateString('es-MX', { day: 'numeric', month: 'long', year: 'numeric' })
    : null

  return (
    <div className="login-niebla">
      <div className="ln-velo" aria-hidden="true"><i /><i /><i /></div>
      <main className="ln-columna ln-susp">
        <div className="ln-marca">
          <MarcaAtlas />
          <b>Atlas</b> <span>ONE</span>
        </div>
        <p className="ln-cejilla">{estado?.organizacion || 'Tu tienda'}{desde ? ` · desde el ${desde}` : ''}</p>
        <h1 className="ln-titular">
          Cuenta <em>suspendida.</em>
        </h1>
        <section className="ln-tarjeta" aria-live="polite">
          <h2 className="ln-titulo">No puedes entrar por ahora</h2>
          <p className="ln-susp__motivo">
            {estado?.motivo || 'Tu cuenta está suspendida. Comunícate con Atlas para reactivarla.'}
          </p>
          <p className="ln-ayuda">
            Tu información está completa y a salvo: ventas, inventario y cortes siguen ahí.
            En cuanto se reactive la cuenta, todo vuelve como lo dejaste.
          </p>
          <div className="ln-susp__acciones">
            <a className="ln-boton" href={WHATSAPP_ATLAS} target="_blank" rel="noreferrer">
              Escribir a Atlas por WhatsApp ↗
            </a>
            <button type="button" className="ln-boton ln-boton--contorno" onClick={() => revisar(true)} disabled={revisando}>
              {revisando ? 'Revisando…' : 'Ya pagué, volver a intentar'}
            </button>
          </div>
          {sigue && !revisando && (
            <p className="ln-error" role="alert">La cuenta sigue suspendida. Si ya pagaste, avísanos para reactivarla.</p>
          )}
        </section>
        <footer className="ln-pie">
          <span>Atlas ONE — Atlas Tech</span>
          <button type="button" className="ln-susp__salir" onClick={salir}>Cerrar sesión</button>
        </footer>
      </main>
    </div>
  )
}
