import { useState, type FormEvent } from 'react'
import { Navigate, useNavigate } from 'react-router-dom'
import { authApi, mensajeDeAcceso, pideCodigo } from '../api/auth'
import { useAuthStore } from '../store/authStore'
import { RUTA_INICIO_WMS } from './acceso'

/** Entrada a WMS: mismo usuario y contraseña que en Atlas ONE. */
export function WmsLogin() {
  const navigate = useNavigate()
  const isAuthenticated = useAuthStore((s) => s.isAuthenticated)
  const setAuth = useAuthStore((s) => s.setAuth)
  const setBranch = useAuthStore((s) => s.setBranch)
  const [usuario, setUsuario] = useState('')
  const [clave, setClave] = useState('')
  const [entrando, setEntrando] = useState(false)
  const [error, setError] = useState('')

  if (isAuthenticated) return <Navigate to={RUTA_INICIO_WMS} replace />

  const entrar = async (e: FormEvent) => {
    e.preventDefault()
    setEntrando(true)
    setError('')
    try {
      const data = await authApi.login(usuario.trim(), clave)
      if (pideCodigo(data)) {
        setError('Esta cuenta usa verificación en dos pasos: entra desde Atlas ONE.')
        setEntrando(false)
        return
      }
      setAuth(data.user, data.access_token, data.organization)
      setBranch(data.branch ?? null)
      navigate(RUTA_INICIO_WMS, { replace: true })
    } catch (err) {
      setError(mensajeDeAcceso(err))
      setEntrando(false)
    }
  }

  return (
    <div className="min-h-screen flex items-center justify-center bg-dax-bg px-4">
      <form onSubmit={entrar} className="w-full max-w-sm bg-dax-card border border-dax-border rounded-2xl p-6 space-y-4">
        <div>
          <p className="text-xs uppercase tracking-widest text-dax-muted">Atlas ONE</p>
          <h1 className="text-2xl font-semibold text-dax-text">WMS</h1>
          <p className="text-sm text-dax-muted mt-1">Entra con tu usuario de Atlas ONE.</p>
        </div>
        <label className="block text-sm text-dax-muted">
          Usuario
          <input
            className="dax-input mt-1" autoFocus autoCapitalize="none" autoCorrect="off" autoComplete="username"
            value={usuario} onChange={(e) => setUsuario(e.target.value)} required
          />
        </label>
        <label className="block text-sm text-dax-muted">
          Contraseña
          <input
            className="dax-input mt-1" type="password" autoComplete="current-password"
            value={clave} onChange={(e) => setClave(e.target.value)} required
          />
        </label>
        {error && <p role="alert" className="text-sm text-dax-danger">{error}</p>}
        <button type="submit" className="dax-btn-primary w-full justify-center" disabled={entrando}>
          {entrando ? 'Entrando…' : 'Iniciar sesión'}
        </button>
      </form>
    </div>
  )
}
