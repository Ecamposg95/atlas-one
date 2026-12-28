import { useState, useEffect, useRef, FormEvent, RefObject } from 'react'
import { useNavigate } from 'react-router-dom'
import { authApi, mensajeDeAcceso, pideCodigo, type LoginResponse } from '../api/auth'
import { useAuthStore } from '../store/authStore'
import { useTheme } from '../context/ThemeContext'
import './login.css'

/* Inter solo hace falta aquí: se inyecta al montar el login para no
   sumarla a index.html (la ruta crítica del POS no la descarga). */
const FUENTE_LOGIN = 'https://fonts.googleapis.com/css2?family=Inter:wght@200;300;400;500&display=swap'

function useFuenteLogin() {
  useEffect(() => {
    if (document.querySelector(`link[href="${FUENTE_LOGIN}"]`)) return
    const link = document.createElement('link')
    link.rel = 'stylesheet'
    link.href = FUENTE_LOGIN
    document.head.appendChild(link)
  }, [])
}

/* Marca de Atlas Tech (la "A" en el círculo). Vive aquí porque solo el login
   y «Cuenta suspendida» la usan; el resto de la app sigue con AtlasMark. */
export function MarcaAtlas() {
  return (
    <svg viewBox="0 0 375.71 340" fill="currentColor" aria-hidden="true">
      <polygon points="252.36 236.3 195.47 110.84 140.66 236.21 98.8 235.8 174.88 71.93 216.92 71.85 295.23 235.73 252.36 236.3" />
      <polygon points="235.1 264.18 156.85 264.18 169.04 236.37 222.59 236.45 235.1 264.18" />
      <path d="M322.77,271.46c-5.63,7.02-12.31,13.43-18.68,19.74-31,30.74-75.65,46.25-119.14,44.73-92.04-3.23-164.14-80-162.22-171.68C24.29,89.2,76.26,23.61,149.63,4.95,164.96,1.05,180.47-.39,196.78.09c49.74,1.45,95.91,25.54,126.33,64.35,47.43,60.52,48.14,146.58-.34,207.02ZM285.77,268.38c61.55-58.4,56.66-157.12-9.84-209.36-54.27-42.64-132.41-38.36-181.82,10.11-54.43,53.4-55.5,140.38-2.56,195.07,52.52,54.26,139.28,56.32,194.22,4.19Z" />
    </svg>
  )
}

/* Horizonte: la luz sale por detrás del borde de un planeta enorme, con la marca
   encendida sobre la línea. Un solo dibujo para los dos temas (ember con contraluz
   índigo sobre negro en Horizon; velo ember-índigo sobre niebla en Niebla). Decorativo. */
function Horizonte() {
  return (
    <div className="login-escena" aria-hidden="true">
      <i className="login-contraluz" />
      <i className="login-resplandor" />
      <i className="login-planeta" />
      <i className="login-anillo" />
      <span className="login-faro"><MarcaAtlas /></span>
      <i className="login-amanecer" />
      <i className="login-grano" />
    </div>
  )
}

/* «DOM 27 DIC · 09:41» en la barra: el lema es «al día» y la caja lo agradece. */
const ahoraEnTexto = () => {
  const d = new Date()
  const fecha = d.toLocaleDateString('es-MX', { weekday: 'short', day: 'numeric', month: 'short' }).replace(/[.,]| de /g, (c) => (c === ' de ' ? ' ' : ''))
  const hora = d.toLocaleTimeString('es-MX', { hour: '2-digit', minute: '2-digit', hour12: false })
  return `${fecha} · ${hora}`
}
function Reloj() {
  const [texto, setTexto] = useState(ahoraEnTexto)
  useEffect(() => {
    const id = setInterval(() => setTexto(ahoraEnTexto()), 15000)
    return () => clearInterval(id)
  }, [])
  return <p className="login-reloj">{texto}</p>
}

/* La luz sigue al puntero unos píxeles (solo ratón y sin «reducir movimiento»). */
function useLuzAlPuntero(ref: RefObject<HTMLDivElement>) {
  useEffect(() => {
    const el = ref.current
    const mm = (q: string) => !!window.matchMedia?.(q).matches
    if (!el || !mm('(pointer: fine)') || mm('(prefers-reduced-motion: reduce)')) return
    let cuadro = 0
    const mover = (e: PointerEvent) => {
      cancelAnimationFrame(cuadro)
      cuadro = requestAnimationFrame(() => {
        el.style.setProperty('--px', (e.clientX / window.innerWidth - 0.5).toFixed(3))
        el.style.setProperty('--py', (e.clientY / window.innerHeight - 0.5).toFixed(3))
      })
    }
    window.addEventListener('pointermove', mover, { passive: true })
    return () => { window.removeEventListener('pointermove', mover); cancelAnimationFrame(cuadro) }
  }, [ref])
}

/** Estado y acciones del formulario. */
type Acceso = {
  username: string; setUsername: (v: string) => void
  password: string; setPassword: (v: string) => void
  showPassword: boolean; setShowPassword: (f: (v: boolean) => boolean) => void
  error: string; isLoading: boolean; isSuccess: boolean
  handleSubmit: (e: FormEvent) => void
  /** Verificación en dos pasos: con `reto`, el formulario pide el código. */
  reto: string | null
  codigo: string; setCodigo: (v: string) => void
  cancelarReto: () => void
}

function FormularioAcceso({ acceso, enfocar = false }: { acceso: Acceso; enfocar?: boolean }) {
  const { username, setUsername, password, setPassword, showPassword, setShowPassword, error, isLoading, isSuccess } = acceso
  if (acceso.reto) return <FormularioCodigo acceso={acceso} />
  return (
    <form className="login-form" onSubmit={acceso.handleSubmit}>
      <div className="login-campo">
        <label htmlFor="login-user">Usuario</label>
        <input
          id="login-user"
          autoFocus={enfocar}
          type="text"
          value={username}
          onChange={(e) => setUsername(e.target.value)}
          autoComplete="username"
          autoCapitalize="none"
          spellCheck={false}
          placeholder="Tu usuario"
          required
        />
      </div>
      <div className="login-campo">
        <label htmlFor="login-pass">Contraseña</label>
        <div className="login-campo__clave">
          <input
            id="login-pass"
            type={showPassword ? 'text' : 'password'}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            autoComplete="current-password"
            placeholder="Tu contraseña"
            required
          />
          <button
            type="button"
            className="login-ojo"
            onClick={() => setShowPassword((v) => !v)}
            aria-label={showPassword ? 'Ocultar contraseña' : 'Mostrar contraseña'}
          >
            {showPassword ? (
              <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                <path d="M17.94 17.94A10.07 10.07 0 0 1 12 20c-7 0-11-8-11-8a18.45 18.45 0 0 1 5.06-5.94M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 8 11 8a18.5 18.5 0 0 1-2.16 3.19m-6.72-1.07a3 3 0 1 1-4.24-4.24" />
                <line x1="1" y1="1" x2="23" y2="23" />
              </svg>
            ) : (
              <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                <path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8Z" />
                <circle cx="12" cy="12" r="3" />
              </svg>
            )}
          </button>
        </div>
      </div>

      {error && <p className="login-error" role="alert">{error}</p>}

      <button
        type="submit"
        className={`login-boton${isSuccess ? ' is-listo' : ''}`}
        disabled={isLoading}
        aria-busy={isLoading && !isSuccess}
      >
        {isLoading && !isSuccess && <span className="login-boton__giro" aria-hidden="true" />}
        {isSuccess && (
          <svg className="login-boton__palomita" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <path d="M5 12.5l4.5 4.5L19 7.5" />
          </svg>
        )}
        {isSuccess ? 'Bienvenido' : isLoading ? 'Verificando…' : 'Entrar'}
        {!isLoading && !isSuccess && (
          <svg className="login-boton__flecha" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <path d="M5 12h14M13 6l6 6-6 6" />
          </svg>
        )}
      </button>
    </form>
  )
}

/* Segundo paso: el código de 6 dígitos de la app de autenticación. */
function FormularioCodigo({ acceso }: { acceso: Acceso }) {
  const { codigo, setCodigo, error, isLoading, isSuccess } = acceso
  return (
    <form className="login-form" onSubmit={acceso.handleSubmit}>
      <div className="login-campo">
        <label htmlFor="login-codigo">Código de verificación</label>
        <input
          id="login-codigo"
          autoFocus
          type="text"
          inputMode="numeric"
          autoComplete="one-time-code"
          pattern="[0-9 ]*"
          maxLength={7}
          value={codigo}
          onChange={(e) => setCodigo(e.target.value)}
          placeholder="6 dígitos de tu app"
          required
        />
      </div>

      {error && <p className="login-error" role="alert">{error}</p>}

      <button
        type="submit"
        className={`login-boton${isSuccess ? ' is-listo' : ''}`}
        disabled={isLoading}
        aria-busy={isLoading && !isSuccess}
      >
        {isLoading && !isSuccess && <span className="login-boton__giro" aria-hidden="true" />}
        {isSuccess ? 'Bienvenido' : isLoading ? 'Verificando…' : 'Confirmar'}
      </button>
      <button type="button" className="login-volver" onClick={acceso.cancelarReto} disabled={isLoading}>
        Volver
      </button>
    </form>
  )
}

/* Sol o luna en la barra: el login respeta el tema de la app y deja cambiarlo. */
function BotonTema() {
  const { theme, toggleTheme } = useTheme()
  const oscuro = theme === 'dark'
  return (
    <button
      type="button"
      className="login-tema"
      onClick={toggleTheme}
      aria-label={oscuro ? 'Cambiar a tema claro' : 'Cambiar a tema oscuro'}
    >
      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        {oscuro ? (
          <><circle cx="12" cy="12" r="4" /><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4" /></>
        ) : (
          <path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8Z" />
        )}
      </svg>
    </button>
  )
}

export function LoginPage() {
  const [isLoading, setIsLoading] = useState(false)
  const [isSuccess, setIsSuccess] = useState(false)
  const raizRef = useRef<HTMLDivElement>(null)
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [showPassword, setShowPassword] = useState(false)
  const [error, setError] = useState('')
  const [reto, setReto] = useState<string | null>(null)
  const [codigo, setCodigo] = useState('')

  const navigate = useNavigate()
  const setAuth = useAuthStore((s) => s.setAuth)
  const setBranch = useAuthStore((s) => s.setBranch)
  const { theme } = useTheme()
  useFuenteLogin()
  useLuzAlPuntero(raizRef)

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault()
    setIsLoading(true)
    setError('')
    try {
      let data: LoginResponse
      if (reto) {
        data = await authApi.loginConCodigo(reto, codigo)
      } else {
        const r = await authApi.login(username, password)
        if (pideCodigo(r)) {
          setReto(r.challenge)
          setCodigo('')
          setIsLoading(false)
          return
        }
        data = r
      }
      setAuth(data.user, data.access_token, data.organization)
      // Sin sucursal en la respuesta hay que limpiar la que haya quedado en
      // localStorage de una sesión anterior (ver authStore#setAuth).
      setBranch(data.branch ?? null)
      setIsSuccess(true)
      setTimeout(() => {
        if (data.user.platform_role === 'SUPERADMIN') { navigate('/platform/metrics'); return }
        const role = data.user.role
        if (role === 'SOPORTE_OPERATIVO') navigate('/mobile/dashboard')
        else if (['CAJERO', 'GERENTE', 'VENDEDOR'].includes(role)) navigate('/atlas-pos')
        else if (role === 'CLIENTE') navigate('/portal')
        // Admin/Dueño → raíz: RoleHomeRedirect enruta por preset (gastro → /home
        // con el Home del día; sin preset Atlas One → /hq/operations).
        else navigate('/')
      }, 750)
    } catch (err) {
      const msg = mensajeDeAcceso(err)
      setError(msg)
      // Reto vencido: de vuelta a usuario y contraseña.
      if (reto && msg.includes('venció')) { setReto(null); setCodigo('') }
      setIsLoading(false)
    }
  }

  const acceso: Acceso = {
    username, setUsername, password, setPassword, showPassword, setShowPassword,
    error, isLoading, isSuccess, handleSubmit,
    reto, codigo, setCodigo,
    cancelarReto: () => { setReto(null); setCodigo(''); setError('') },
  }

  const punteroFino = typeof window !== 'undefined' && !!window.matchMedia?.('(pointer: fine)').matches

  // Una sola escena; el tema solo cambia la paleta (Niebla en claro, Horizon en oscuro).
  return (
    <div ref={raizRef} className={`login login--${theme === 'dark' ? 'horizon' : 'niebla'}${isSuccess ? ' is-success' : ''}`}>
      <Horizonte />

      <header className="login-barra">
        <div className="login-marca">
          <MarcaAtlas />
          Atlas <span>ONE</span>
        </div>
        <div className="login-barra__lado">
          <Reloj />
          <BotonTema />
        </div>
      </header>

      <div className="login-cuerpo">
        <section className="login-lema">
          <p className="login-cejilla">Punto de venta · Inventario · Caja</p>
          <h1 className="login-titular">
            <span>Tu negocio,</span> <em>al día.</em>
          </h1>
          <p className="login-bajada">
            Cobra rápido, lleva tu inventario y cierra el día con las cuentas claras.
          </p>
          <ol className="login-pasos" aria-hidden="true">
            <li><b>01</b>Cobra</li>
            <li><b>02</b>Surte</li>
            <li><b>03</b>Cierra el día</li>
          </ol>
        </section>

        <main className={`login-tarjeta${error ? ' is-error' : ''}`}>
          <h2 className="login-titulo">Entra a tu tienda</h2>
          <FormularioAcceso acceso={acceso} enfocar={punteroFino} />
          <p className="login-ayuda">
            ¿Problemas para entrar? Pide ayuda al administrador de tu negocio.
          </p>
        </main>
      </div>

      <footer className="login-pie">
        <span>Atlas ONE — Atlas Tech</span>
        <a href="https://atlasone.com.mx">Conoce Atlas ONE ↗</a>
      </footer>
    </div>
  )
}
