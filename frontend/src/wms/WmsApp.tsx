import { lazy, Suspense, useEffect, useState, type ReactNode } from 'react'
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom'
import { ThemeProvider } from '../context/ThemeContext'
import { useAuthStore } from '../store/authStore'
import { authApi } from '../api/auth'
import { Spinner } from '../components/ui/Spinner'
import { Toaster } from '../components/ui/Toast'
import { WmsLogin } from './WmsLogin'
import { entraAWms, RUTA_INICIO_WMS } from './acceso'

// Las mismas pantallas que `/bodega` en la app principal, con las mismas rutas
// (sus enlaces internos apuntan a `/bodega/...`).
const Bodega = lazy(() => import('../pages/bodega/Bodega').then((m) => ({ default: m.Bodega })))
const DocumentoBodega = lazy(() => import('../pages/bodega/DocumentoBodega').then((m) => ({ default: m.DocumentoBodega })))

function Armazon({ children }: { children: ReactNode }) {
  const user = useAuthStore((s) => s.user)
  const branch = useAuthStore((s) => s.branch)
  const logout = useAuthStore((s) => s.logout)

  const salir = async () => {
    await authApi.logout()
    logout()
    window.location.href = '/login'
  }

  return (
    <div className="min-h-screen bg-dax-bg text-dax-text">
      <header className="flex items-center justify-between gap-3 px-4 sm:px-6 h-14 border-b border-dax-border bg-dax-surface">
        <p className="font-semibold tracking-tight whitespace-nowrap">
          Atlas ONE <span className="text-dax-accent-text">WMS</span>
        </p>
        <div className="flex items-center gap-3 min-w-0">
          <p className="text-sm text-dax-muted truncate">
            {user?.full_name || user?.username}
            {branch?.name ? ` · ${branch.name}` : ''}
          </p>
          <button type="button" className="dax-btn-ghost" onClick={salir}>
            <i className="fa-solid fa-right-from-bracket" aria-hidden="true" /> Salir
          </button>
        </div>
      </header>
      <main className="p-4 sm:p-6 max-w-7xl mx-auto">{children}</main>
    </div>
  )
}

function SinAcceso() {
  return (
    <div className="max-w-md mx-auto mt-16 text-center space-y-2">
      <h1 className="text-xl font-semibold">Tu usuario no tiene acceso a Bodega</h1>
      <p className="text-sm text-dax-muted">
        Entran administración, gerencia y bodegueros. Si deberías entrar, pídele a tu administrador que revise tu rol.
      </p>
    </div>
  )
}

function Protegida({ children }: { children: ReactNode }) {
  const isAuthenticated = useAuthStore((s) => s.isAuthenticated)
  const rol = useAuthStore((s) => s.user?.role)
  if (!isAuthenticated) return <Navigate to="/login" replace />
  return (
    <Armazon>
      {entraAWms(rol) ? <Suspense fallback={<Spinner size="lg" text="Cargando…" />}>{children}</Suspense> : <SinAcceso />}
    </Armazon>
  )
}

export function WmsApp() {
  const hydrate = useAuthStore((s) => s.hydrate)
  const [lista, setLista] = useState(false)

  useEffect(() => {
    hydrate()
    setLista(true)
  }, [hydrate])

  if (!lista) return <div className="flex items-center justify-center h-screen bg-dax-bg"><Spinner size="lg" /></div>

  return (
    <ThemeProvider>
      <BrowserRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
        <Routes>
          <Route path="/login" element={<WmsLogin />} />
          <Route path="/bodega" element={<Protegida><Bodega /></Protegida>} />
          <Route path="/bodega/movimientos/:id" element={<Protegida><DocumentoBodega /></Protegida>} />
          <Route path="*" element={<Navigate to={RUTA_INICIO_WMS} replace />} />
        </Routes>
        <Toaster />
      </BrowserRouter>
    </ThemeProvider>
  )
}
