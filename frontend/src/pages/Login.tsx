import { useState, useEffect, useRef, FormEvent, MouseEvent, RefObject } from 'react'
import { useNavigate } from 'react-router-dom'
import { authApi, mensajeDeAcceso, pideCodigo, type LoginResponse } from '../api/auth'
import { useAuthStore } from '../store/authStore'
import { useTheme } from '../context/ThemeContext'
import './login.css'
import './login-niebla.css'

/* Inter solo hace falta aquí: se inyecta al montar el login para no
   sumarla a index.html (la ruta crítica del POS no la descarga). */
const FUENTE_LOGIN = 'https://fonts.googleapis.com/css2?family=Inter:wght@300;400;500&display=swap'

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
   la usa; el resto de la app sigue con AtlasMark. */
function MarcaAtlas() {
  return (
    <svg viewBox="0 0 375.71 340" fill="currentColor" aria-hidden="true">
      <polygon points="252.36 236.3 195.47 110.84 140.66 236.21 98.8 235.8 174.88 71.93 216.92 71.85 295.23 235.73 252.36 236.3" />
      <polygon points="235.1 264.18 156.85 264.18 169.04 236.37 222.59 236.45 235.1 264.18" />
      <path d="M322.77,271.46c-5.63,7.02-12.31,13.43-18.68,19.74-31,30.74-75.65,46.25-119.14,44.73-92.04-3.23-164.14-80-162.22-171.68C24.29,89.2,76.26,23.61,149.63,4.95,164.96,1.05,180.47-.39,196.78.09c49.74,1.45,95.91,25.54,126.33,64.35,47.43,60.52,48.14,146.58-.34,207.02ZM285.77,268.38c61.55-58.4,56.66-157.12-9.84-209.36-54.27-42.64-132.41-38.36-181.82,10.11-54.43,53.4-55.5,140.38-2.56,195.07,52.52,54.26,139.28,56.32,194.22,4.19Z" />
    </svg>
  )
}

/* Atardecer de fondo: cielo, tres colinas, la sombra de un árbol y grano. Decorativo. */
function Paisaje() {
  return (
    <div aria-hidden="true">
      <div className="login-cielo" />
      <svg className="login-colinas" viewBox="0 0 1440 600" preserveAspectRatio="none">
        <defs>
          <linearGradient id="login-colina-1" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0" stopColor="#B8431A" /><stop offset=".5" stopColor="#5A1D0C" /><stop offset="1" stopColor="#1A0B07" />
          </linearGradient>
          <linearGradient id="login-colina-2" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0" stopColor="#6B260F" /><stop offset=".45" stopColor="#2A120A" /><stop offset="1" stopColor="#0E0806" />
          </linearGradient>
          <linearGradient id="login-colina-3" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0" stopColor="#2B170D" /><stop offset=".5" stopColor="#0E0907" /><stop offset="1" stopColor="#050505" />
          </linearGradient>
        </defs>
        <path fill="url(#login-colina-1)" d="M0 250 C240 170 480 240 720 215 S1200 90 1440 170 V600 H0Z" />
        <path fill="url(#login-colina-2)" d="M0 380 C300 300 600 410 900 345 S1300 300 1440 350 V600 H0Z" />
        <path fill="url(#login-colina-3)" d="M0 500 C260 430 520 525 820 480 S1250 450 1440 500 V600 H0Z" />
      </svg>
      <div className="login-arbol" />
      <div className="login-grano" />
    </div>
  )
}

/* Terminal encendida sobre la colina: firma visual del login, decorativa. */
function TerminalEncendida() {
  return (
    <div aria-hidden="true">
      <div className="login-loma" />
      <div className="login-sombra" />
      <div className="login-terminal">
        <div className="login-terminal__carcasa">
          <div className="login-terminal__pantalla"><MarcaAtlas />Atlas <span>ONE</span></div>
          <div className="login-terminal__ranura" />
        </div>
      </div>
    </div>
  )
}

/** Lo que comparten las dos caras del login (Niebla en claro, Horizon en oscuro). */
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

/* Un solo formulario para los dos temas: cambia el prefijo de las clases
   (`login-*` en Horizon, `ln-*` en Niebla), no los campos ni su accesibilidad. */
function FormularioAcceso({ prefijo, acceso, usuarioRef, enfocar = false }: {
  prefijo: 'login' | 'ln'; acceso: Acceso; usuarioRef?: RefObject<HTMLInputElement>; enfocar?: boolean
}) {
  const { username, setUsername, password, setPassword, showPassword, setShowPassword, error, isLoading, isSuccess } = acceso
  if (acceso.reto) return <FormularioCodigo prefijo={prefijo} acceso={acceso} />
  return (
    <form className={`${prefijo}-form`} onSubmit={acceso.handleSubmit}>
      <div className={`${prefijo}-campo`}>
        <label htmlFor="login-user">Usuario</label>
        <input
          id="login-user"
          ref={usuarioRef}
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
      <div className={`${prefijo}-campo`}>
        <label htmlFor="login-pass">Contraseña</label>
        <div className={`${prefijo}-campo__clave`}>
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
            className={`${prefijo}-ojo`}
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

      {error && <p className={`${prefijo}-error`} role="alert">{error}</p>}

      <button
        type="submit"
        className={`${prefijo}-boton${isSuccess ? ' is-listo' : ''}`}
        disabled={isLoading}
        aria-busy={isLoading && !isSuccess}
      >
        {isLoading && !isSuccess && <span className={`${prefijo}-boton__giro`} aria-hidden="true" />}
        {isSuccess && (
          <svg className={`${prefijo}-boton__palomita`} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <path d="M5 12.5l4.5 4.5L19 7.5" />
          </svg>
        )}
        {isSuccess ? 'Bienvenido' : isLoading ? 'Verificando…' : 'Entrar'}
      </button>
    </form>
  )
}

/* Segundo paso: el código de 6 dígitos de la app de autenticación. */
function FormularioCodigo({ prefijo, acceso }: { prefijo: 'login' | 'ln'; acceso: Acceso }) {
  const { codigo, setCodigo, error, isLoading, isSuccess } = acceso
  return (
    <form className={`${prefijo}-form`} onSubmit={acceso.handleSubmit}>
      <div className={`${prefijo}-campo`}>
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

      {error && <p className={`${prefijo}-error`} role="alert">{error}</p>}

      <button
        type="submit"
        className={`${prefijo}-boton${isSuccess ? ' is-listo' : ''}`}
        disabled={isLoading}
        aria-busy={isLoading && !isSuccess}
      >
        {isLoading && !isSuccess && <span className={`${prefijo}-boton__giro`} aria-hidden="true" />}
        {isSuccess ? 'Bienvenido' : isLoading ? 'Verificando…' : 'Confirmar'}
      </button>
      <button type="button" className={`${prefijo}-volver`} onClick={acceso.cancelarReto} disabled={isLoading}>
        Volver
      </button>
    </form>
  )
}

/* Sol o luna, arriba a la derecha: el login respeta el tema de la app y deja cambiarlo. */
function BotonTema() {
  const { theme, toggleTheme } = useTheme()
  const oscuro = theme === 'dark'
  return (
    <button
      type="button"
      className="login-tema"
      onClick={(e) => { e.stopPropagation(); toggleTheme() }}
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

/* El mostrador: catálogo a la izquierda, ticket a la derecha y la pieza que se
   está cobrando encendida en ember. Firma del login Niebla; decorativo, sin cifras. */
function Mostrador() {
  const piezas = [
    [0, 0, ''], [1, 0, 'lavanda'], [2, 0, ''],
    [0, 1, 'indigo'], [1, 1, 'ember'], [2, 1, ''],
    [0, 2, ''], [1, 2, ''], [2, 2, 'lavanda'],
  ] as const
  return (
    <svg className="ln-mostrador" viewBox="0 0 560 420" role="presentation">
      {/* Catálogo: rejilla de piezas con su etiqueta de precio. */}
      {piezas.map(([c, f, tono]) => (
        <g key={`${c}-${f}`} transform={`translate(${24 + c * 104} ${36 + f * 112})`}>
          <rect className={`ln-pieza${tono ? ` ln-pieza--${tono}` : ''}`} width="88" height="96" rx="16" />
          <rect className="ln-pieza__raya" x="14" y="66" width="34" height="5" rx="2.5" />
          <rect className="ln-pieza__raya ln-pieza__raya--corta" x="14" y="77" width="20" height="5" rx="2.5" />
        </g>
      ))}
      {/* De la pieza al ticket. */}
      <path className="ln-hilo" d="M216 196 C 270 196, 300 150, 352 150" />
      {/* Ticket. */}
      <g transform="translate(352 44)">
        <rect className="ln-ticket" width="184" height="300" rx="18" />
        <rect className="ln-ticket__titulo" x="22" y="26" width="64" height="7" rx="3.5" />
        {[0, 1, 2, 3].map((i) => (
          <g key={i} transform={`translate(22 ${66 + i * 30})`}>
            <rect className={`ln-renglon${i === 1 ? ' ln-renglon--ember' : ''}`} width={i === 1 ? 140 : 76 + (i % 2) * 18} height={i === 1 ? 20 : 6} y={i === 1 ? -7 : 0} rx={i === 1 ? 8 : 3} />
            {i !== 1 && <rect className="ln-renglon ln-renglon--monto" x="112" width="28" height="6" rx="3" />}
          </g>
        ))}
        <line className="ln-ticket__corte" x1="22" y1="196" x2="162" y2="196" />
        <rect className="ln-ticket__total" x="22" y="216" width="52" height="9" rx="4.5" />
        <rect className="ln-ticket__total ln-ticket__total--monto" x="106" y="212" width="56" height="16" rx="8" />
        {/* Métodos de pago: efectivo ember, tarjeta índigo, transferencia lavanda. */}
        <rect className="ln-pago ln-pago--ember" x="22" y="252" width="40" height="22" rx="11" />
        <rect className="ln-pago ln-pago--indigo" x="70" y="252" width="40" height="22" rx="11" />
        <rect className="ln-pago ln-pago--lavanda" x="118" y="252" width="40" height="22" rx="11" />
      </g>
      <line className="ln-suelo" x1="0" y1="384" x2="560" y2="384" />
    </svg>
  )
}

export function LoginPage() {
  const [isLoading, setIsLoading] = useState(false)
  const [isSuccess, setIsSuccess] = useState(false)
  // Portada primero: el formulario entra al oprimir «Iniciar sesión».
  const [isRevealed, setIsRevealed] = useState(false)
  const panelRef = useRef<HTMLDivElement>(null)
  const usuarioRef = useRef<HTMLInputElement>(null)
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

  const revelar = () => {
    setIsRevealed(true)
    // El foco entra cuando la tarjeta ya viene llegando (preventScroll: sigue en transición).
    setTimeout(() => usuarioRef.current?.focus({ preventScroll: true }), 350)
  }

  // Clic fuera de la tarjeta: de vuelta a la portada (salvo a media entrada).
  const alTocarFondo = (e: MouseEvent) => {
    if (!isRevealed || isLoading || isSuccess) return
    if (panelRef.current && !panelRef.current.contains(e.target as Node)) setIsRevealed(false)
  }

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

  // Tema claro: Niebla, con el formulario a la vista (misma estética que el WMS).
  // Tema oscuro: Horizon, la portada del atardecer de siempre.
  if (theme !== 'dark') {
    const punteroFino = typeof window !== 'undefined' && !!window.matchMedia?.('(pointer: fine)').matches
    return (
      <div className={`login-niebla${isSuccess ? ' is-success' : ''}`}>
        {/* Velo: masa índigo-lavanda con núcleo ember y bruma en la esquina opuesta. Decorativo. */}
        <div className="ln-velo" aria-hidden="true"><i /><i /><i /></div>
        <BotonTema />
        <div className="ln-marco">
          <main className="ln-columna">
            <div className="ln-marca">
              <MarcaAtlas />
              <b>Atlas</b> <span>ONE</span>
            </div>
            <p className="ln-cejilla">Punto de venta · Inventario · Caja</p>
            <h1 className="ln-titular">
              Tu negocio, <em>al día.</em>
            </h1>
            <section className="ln-tarjeta">
              <h2 className="ln-titulo">Entra a tu tienda</h2>
              <FormularioAcceso prefijo="ln" acceso={acceso} enfocar={punteroFino} />
              <p className="ln-ayuda">
                ¿Problemas para entrar? Pide ayuda al administrador de tu negocio.
              </p>
            </section>
            <footer className="ln-pie">
              <span>Atlas ONE — Atlas Tech</span>
              <a href="https://atlasone.com.mx">Conoce Atlas ONE ↗</a>
            </footer>
          </main>
          <aside className="ln-vista" aria-hidden="true">
            <Mostrador />
            <ol className="ln-pasos">
              <li><b>01</b> Cobra</li>
              <li><b>02</b> Surte</li>
              <li><b>03</b> Cierra el día</li>
            </ol>
          </aside>
        </div>
      </div>
    )
  }

  return (
    <div className={`login${isRevealed ? ' is-revealed' : ''}${isSuccess ? ' is-success' : ''}`} onClick={alTocarFondo}>
      <BotonTema />
      <Paisaje />
      {/* Al entrar amanece: la luz del horizonte crece mientras el panel se va. Decorativo. */}
      <div className="login-amanecer" aria-hidden="true" />

      {/* Portada: lo primero que se ve. Al revelar se desvanece hacia la izquierda. */}
      <div className="login-portada" {...(isRevealed ? { inert: '' } : {})}>
        <div className="login-portada__marca">
          <MarcaAtlas />
          Atlas <span>ONE</span>
        </div>
        <p className="login-portada__cejilla">Punto de venta · Inventario · Caja</p>
        <p className="login-portada__titular">
          Tu negocio, <em>al día.</em>
        </p>
        <p className="login-portada__bajada">
          Cobra rápido, lleva tu inventario y cierra el día con las cuentas claras.
        </p>
        <button type="button" className="login-portada__boton" onClick={(e) => { e.stopPropagation(); revelar() }} autoFocus>
          Iniciar sesión
        </button>
      </div>

      <div className="login-panel" ref={panelRef} {...(isRevealed ? {} : { inert: '' })}>
        {/* Va primero en el DOM (lleva el h1) y a la derecha en escritorio (grid-area). */}
        <section className="login-vista">
          <TerminalEncendida />
          <div className="login-lema">
            <p className="login-cejilla">Software de operación</p>
            <h1 className="login-titular">
              Un punto de venta por <em>cada giro.</em>
            </h1>
          </div>
        </section>

        <main className="login-columna">
          <div className="login-marca">
            <MarcaAtlas />
            Atlas <span>ONE</span>
          </div>

          <div className="login-acceso">
            <div>
              <h2 className="login-titulo">Entra a tu tienda</h2>
              <p className="login-bajada">Atlas ONE llega configurado para tu negocio.</p>
            </div>

            <FormularioAcceso prefijo="login" acceso={acceso} usuarioRef={usuarioRef} />

            <p className="login-ayuda">
              ¿Problemas para entrar? Pide ayuda al administrador de tu negocio.
            </p>
          </div>

          <footer className="login-pie">
            <span>Atlas ONE — Atlas Tech</span>
            <a href="https://atlasone.com.mx">Conoce Atlas ONE ↗</a>
          </footer>
        </main>
      </div>
    </div>
  )
}
