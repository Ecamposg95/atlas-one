import { FormEvent, useCallback, useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { authApi } from '../../api/auth'
import { useAuthStore } from '../../store/authStore'
import { toast } from '../../store/toastStore'
import { errorDetailText } from '../../utils/errorDetail'
import '../../styles/platform-v2.css'

/**
 * Mi seguridad (fase 3, 2026-12-15): verificación en dos pasos de la propia
 * cuenta y «cerrar todas mis sesiones». Sin dependencia de QR: la app de
 * autenticación acepta la clave escrita («Ingresar clave de configuración»), y
 * en el teléfono el enlace otpauth:// abre la app directamente.
 */

type Estado = { activo: boolean; pendiente: boolean }

function detalle(err: unknown, porOmision: string): string {
  const e = err as { response?: { data?: { detail?: unknown } } }
  return errorDetailText(e?.response?.data?.detail, porOmision)
}

const tarjeta: React.CSSProperties = {
  background: 'var(--p-surface)',
  border: '1px solid var(--p-border)',
  borderRadius: 8,
  padding: 20,
  display: 'flex',
  flexDirection: 'column',
  gap: 12,
  maxWidth: 560,
}
const campo: React.CSSProperties = {
  background: 'var(--p-surface-2)',
  border: '1px solid var(--p-border)',
  borderRadius: 6,
  color: 'var(--p-text)',
  padding: '8px 10px',
  fontSize: 13,
  fontFamily: 'inherit',
  width: '100%',
  maxWidth: 280,
}
const boton: React.CSSProperties = {
  alignSelf: 'flex-start',
  background: 'var(--p-accent, #6366f1)',
  color: '#fff',
  border: 'none',
  borderRadius: 6,
  padding: '8px 14px',
  fontSize: 13,
  fontWeight: 600,
  cursor: 'pointer',
  fontFamily: 'inherit',
}
const botonPeligro: React.CSSProperties = { ...boton, background: 'var(--p-danger)' }
const botonFantasma: React.CSSProperties = {
  ...boton, background: 'none', color: 'var(--p-muted)', border: '1px solid var(--p-border)',
}
const nota: React.CSSProperties = { color: 'var(--p-muted)', fontSize: 13, margin: 0, lineHeight: 1.5 }

export function PlatformSeguridad() {
  const [estado, setEstado] = useState<Estado | null>(null)
  const [ocupado, setOcupado] = useState(false)
  const [clave, setClave] = useState('')
  const [codigo, setCodigo] = useState('')
  const [alta, setAlta] = useState<{ secreto: string; uri: string } | null>(null)
  const [confirmarCierre, setConfirmarCierre] = useState(false)
  const logout = useAuthStore((s) => s.logout)
  const navigate = useNavigate()

  const cargar = useCallback(async () => {
    try {
      setEstado(await authApi.estado2fa())
    } catch (err) {
      toast.error(detalle(err, 'No se pudo leer tu configuración de seguridad'))
    }
  }, [])

  useEffect(() => { cargar() }, [cargar])

  const limpiar = () => { setClave(''); setCodigo('') }

  const iniciar = async (e: FormEvent) => {
    e.preventDefault()
    if (ocupado) return
    setOcupado(true)
    try {
      setAlta(await authApi.iniciar2fa(clave))
      limpiar()
    } catch (err) {
      toast.error(detalle(err, 'No se pudo generar la clave'))
    } finally {
      setOcupado(false)
    }
  }

  const activar = async (e: FormEvent) => {
    e.preventDefault()
    if (ocupado) return
    setOcupado(true)
    try {
      await authApi.activar2fa(codigo)
      toast.success('Verificación en dos pasos activada')
      setAlta(null)
      limpiar()
      await cargar()
    } catch (err) {
      toast.error(detalle(err, 'Código incorrecto'))
    } finally {
      setOcupado(false)
    }
  }

  const desactivar = async (e: FormEvent) => {
    e.preventDefault()
    if (ocupado) return
    setOcupado(true)
    try {
      await authApi.desactivar2fa(clave, codigo)
      toast.success('Verificación en dos pasos desactivada')
      limpiar()
      await cargar()
    } catch (err) {
      toast.error(detalle(err, 'No se pudo desactivar'))
    } finally {
      setOcupado(false)
    }
  }

  const cerrarTodo = async () => {
    if (ocupado) return
    setOcupado(true)
    try {
      await authApi.cerrarTodasLasSesiones()
      toast.success('Se cerraron todas tus sesiones')
      logout()
      navigate('/login', { replace: true })
    } catch (err) {
      toast.error(detalle(err, 'No se pudieron cerrar las sesiones'))
      setOcupado(false)
    }
  }

  const secretoLegible = alta?.secreto.replace(/(.{4})/g, '$1 ').trim()

  return (
    <div style={{ padding: 24, display: 'flex', flexDirection: 'column', gap: 20 }}>
      <div>
        <h1 style={{ color: 'var(--p-text)', fontSize: 20, fontWeight: 600, margin: 0 }}>Mi seguridad</h1>
        <p style={nota}>Protege tu cuenta de plataforma: tiene acceso a todas las tiendas.</p>
      </div>

      <section style={tarjeta} aria-labelledby="titulo-2fa">
        <h2 id="titulo-2fa" style={{ color: 'var(--p-text)', fontSize: 15, fontWeight: 600, margin: 0 }}>
          Verificación en dos pasos{' '}
          {estado && (
            <span style={{ fontSize: 12, fontWeight: 500, color: estado.activo ? 'var(--p-success)' : 'var(--p-muted)' }}>
              · {estado.activo ? 'Activa' : 'Inactiva'}
            </span>
          )}
        </h2>

        {!estado && <p style={nota}>Cargando…</p>}

        {estado && !estado.activo && !alta && (
          <form onSubmit={iniciar} style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
            <p style={nota}>
              Al entrar, además de tu contraseña se pedirá un código de 6 dígitos de una app de
              autenticación (Google Authenticator, Microsoft Authenticator, 1Password…).
              Confirma tu contraseña para empezar.
            </p>
            <input type="password" style={campo} value={clave} onChange={(e) => setClave(e.target.value)}
              autoComplete="current-password" placeholder="Tu contraseña" aria-label="Tu contraseña" required />
            <button type="submit" style={boton} disabled={ocupado}>Empezar</button>
          </form>
        )}

        {alta && (
          <form onSubmit={activar} style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
            <p style={nota}>
              1. En tu app elige «Agregar cuenta» → «Ingresar clave de configuración» y escribe esta
              clave (tipo: basada en tiempo):
            </p>
            <code style={{
              fontFamily: 'var(--font-mono)', fontSize: 15, letterSpacing: '0.05em', color: 'var(--p-text)',
              background: 'var(--p-surface-2)', border: '1px solid var(--p-border)', borderRadius: 6,
              padding: '10px 12px', userSelect: 'all', wordBreak: 'break-all',
            }}>
              {secretoLegible}
            </code>
            <p style={nota}>
              Si estás en el teléfono, <a href={alta.uri} style={{ color: 'var(--p-text)' }}>toca aquí</a> para
              abrir la app con la clave ya puesta.
            </p>
            <p style={nota}>2. Escribe el código de 6 dígitos que muestra la app:</p>
            <input style={campo} value={codigo} onChange={(e) => setCodigo(e.target.value)}
              inputMode="numeric" autoComplete="one-time-code" maxLength={7} placeholder="123456"
              aria-label="Código de la app" required />
            <div style={{ display: 'flex', gap: 8 }}>
              <button type="submit" style={boton} disabled={ocupado}>Activar</button>
              <button type="button" style={botonFantasma} disabled={ocupado}
                onClick={() => { setAlta(null); limpiar() }}>Cancelar</button>
            </div>
          </form>
        )}

        {estado?.activo && (
          <form onSubmit={desactivar} style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
            <p style={nota}>
              Cada inicio de sesión pide un código de tu app. Si pierdes el teléfono, otro SUPERADMIN
              puede quitártela desde Usuarios. Para desactivarla tú, confirma contraseña y código:
            </p>
            <input type="password" style={campo} value={clave} onChange={(e) => setClave(e.target.value)}
              autoComplete="current-password" placeholder="Tu contraseña" aria-label="Tu contraseña" required />
            <input style={campo} value={codigo} onChange={(e) => setCodigo(e.target.value)}
              inputMode="numeric" autoComplete="one-time-code" maxLength={7} placeholder="Código de la app"
              aria-label="Código de la app" required />
            <button type="submit" style={botonPeligro} disabled={ocupado}>Desactivar</button>
          </form>
        )}
      </section>

      <section style={tarjeta} aria-labelledby="titulo-sesiones">
        <h2 id="titulo-sesiones" style={{ color: 'var(--p-text)', fontSize: 15, fontWeight: 600, margin: 0 }}>
          Sesiones
        </h2>
        <p style={nota}>
          Cierra tu cuenta en todos los equipos donde esté abierta, este incluido. Úsalo si dejaste la
          sesión abierta en otro lado o perdiste un equipo.
        </p>
        {!confirmarCierre ? (
          <button type="button" style={botonPeligro} onClick={() => setConfirmarCierre(true)}>
            Cerrar todas mis sesiones
          </button>
        ) : (
          <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
            <span style={{ ...nota, color: 'var(--p-text)' }}>¿Seguro? Tendrás que volver a entrar.</span>
            <button type="button" style={botonPeligro} disabled={ocupado} onClick={cerrarTodo}>Sí, cerrar</button>
            <button type="button" style={botonFantasma} disabled={ocupado} onClick={() => setConfirmarCierre(false)}>
              Cancelar
            </button>
          </div>
        )}
      </section>
    </div>
  )
}
