import { useEffect, useMemo, useState } from 'react'
import { BrowserRouter, Routes, Route, Navigate, useParams } from 'react-router-dom'
import { useAuthStore } from './store/authStore'
import { useEnabledModulesStore } from './store/enabledModulesStore'
import { ThemeProvider } from './context/ThemeContext'
import { useKeyboardShortcuts } from './hooks/useKeyboardShortcuts'
import { useEsTelefono } from './hooks/useIsMobile'
import { rutaInicioPorRol } from './utils/rutaInicio'

// Aplicar tema inicial antes del primer render — evita flash
const _savedTheme = localStorage.getItem('atlas_theme') ?? 'dark'
document.documentElement.classList.add(_savedTheme)
import { Layout } from './components/layout/Layout'
import { RequireRole, RequiereModulo, RutaPorRol } from './components/layout/RequireRole'
import { SoloMovil } from './components/layout/SoloMovil'
import { RedirigirConQuery, RedirigirASucursal } from './components/layout/RedirigirConQuery'

import { LoginPage } from './pages/Login'
import { CuentaSuspendida } from './pages/CuentaSuspendida'

// Lazy imports — cada grupo de páginas se carga bajo demanda
import { lazy, Suspense } from 'react'
import { Spinner } from './components/ui/Spinner'

// Armazón móvil y 404: no son parte de login → POS.
const MobileLayout = lazy(() => import('./components/layout/MobileLayout').then(m => ({ default: m.MobileLayout })))
const NotFoundPage = lazy(() => import('./pages/NotFound').then(m => ({ default: m.NotFoundPage })))

// HQ / Admin
// Reportes (Fase 2 del admin): una sola pantalla para HQ y sucursal; chart.js va en su chunk, no en el de entrada.
const Reportes        = lazy(() => import('./pages/reports/Reportes').then(m => ({ default: m.Reportes })))
const HQValorInventario = lazy(() => import('./pages/hq/HQValorInventario').then(m => ({ default: m.HQValorInventario })))
// Inicio del dueño (SP6): chunk propio sin chart.js; básico y completo son la misma pantalla.
const Inicio          = lazy(() => import('./pages/hq/Inicio').then(m => ({ default: m.Inicio })))

// Catalog / Core
const Conteos       = lazy(() => import('./pages/inventory/conteos/Conteos').then(m => ({ default: m.Conteos })))
const ConteoSesion  = lazy(() => import('./pages/inventory/conteos/ConteoSesion').then(m => ({ default: m.ConteoSesion })))
const Cargas        = lazy(() => import('./pages/inventory/cargas/Cargas').then(m => ({ default: m.Cargas })))
const CargaPlan     = lazy(() => import('./pages/inventory/cargas/CargaPlan'))
const ConteoReporte = lazy(() => import('./pages/inventory/conteos/ConteoReporte').then(m => ({ default: m.ConteoReporte })))
const FotosProductos  = lazy(() => import('./pages/products/FotosProductos').then(m => ({ default: m.FotosProductos })))
const Labels          = lazy(() => import('./pages/labels/Labels').then(m => ({ default: m.Labels })))
const Departments     = lazy(() => import('./pages/core/Departments').then(m => ({ default: m.Departments })))
const Brands          = lazy(() => import('./pages/core/Brands').then(m => ({ default: m.Brands })))
const Users           = lazy(() => import('./pages/core/Users').then(m => ({ default: m.Users })))
const Startup         = lazy(() => import('./pages/core/Startup').then(m => ({ default: m.Startup })))
const ProductForm = lazy(() => import('./pages/products/ProductForm').then(m => ({ default: m.ProductForm })))

// `key={id}` fuerza remount al navegar entre ediciones de productos distintos
// (y, junto con la ruta `products/new` que usa key="new", entre editar y
// crear) — sin esto React Router reutiliza la instancia de ProductForm y el
// formulario hereda los datos del producto anterior.
function ProductFormEditRoute() {
  const { id } = useParams<{ id: string }>()
  return <ProductForm key={id} />
}

// Ventas
const SalesHistory    = lazy(() => import('./pages/sales/SalesHistory').then(m => ({ default: m.SalesHistory })))
const Quotes          = lazy(() => import('./pages/sales/Quotes').then(m => ({ default: m.Quotes })))
const QuoteMaker      = lazy(() => import('./pages/sales/QuoteMaker').then(m => ({ default: m.QuoteMaker })))
const Returns         = lazy(() => import('./pages/sales/Returns').then(m => ({ default: m.Returns })))
const Vales           = lazy(() => import('./pages/sales/Vales').then(m => ({ default: m.Vales })))
const Seguimiento     = lazy(() => import('./pages/sales/Seguimiento').then(m => ({ default: m.Seguimiento })))

// Finance
const Purchases       = lazy(() => import('./pages/finance/Purchases').then(m => ({ default: m.Purchases })))
const Expenses        = lazy(() => import('./pages/finance/Expenses').then(m => ({ default: m.Expenses })))
const CashHistory     = lazy(() => import('./pages/finance/CashHistory').then(m => ({ default: m.CashHistory })))

// Inventory
const Inventory       = lazy(() => import('./pages/inventory/Inventory').then(m => ({ default: m.Inventory })))
const Logistics       = lazy(() => import('./pages/inventory/Logistics').then(m => ({ default: m.Logistics })))
// Bodega: entradas y salidas con autorización (módulo `logistics`); inicio del bodeguero.
const Bodega          = lazy(() => import('./pages/bodega/Bodega').then(m => ({ default: m.Bodega })))
const DocumentoBodega = lazy(() => import('./pages/bodega/DocumentoBodega').then(m => ({ default: m.DocumentoBodega })))
const Boxes           = lazy(() => import('./pages/inventory/Boxes').then(m => ({ default: m.Boxes })))
const Products        = lazy(() => import('./pages/inventory/Products').then(m => ({ default: m.Products })))

// CRM / HR
const Customers       = lazy(() => import('./pages/crm/Customers').then(m => ({ default: m.Customers })))
const Cobranza        = lazy(() => import('./pages/crm/Cobranza').then(m => ({ default: m.Cobranza })))
const HR              = lazy(() => import('./pages/hr/HR').then(m => ({ default: m.HR })))
const HRMe            = lazy(() => import('./pages/hr/HRMe').then(m => ({ default: m.HRMe })))

// POS / Branch
const AtlasPOS        = lazy(() => import('./pages/pos/AtlasPOS').then(m => ({ default: m.AtlasPOS })))
const POS             = lazy(() => import('./pages/pos/POS').then(m => ({ default: m.POS })))
// Gerente, admin y dueño: pantalla completa; caja: impresora, prueba y cajón (utils/vistaDeConfiguracion).
const Configuracion   = lazy(() => import('./pages/pos/Configuracion').then(m => ({ default: m.Configuracion })))

// Mobile
const MobileDashboard = lazy(() => import('./pages/mobile/MobileDashboard').then(m => ({ default: m.MobileDashboard })))
// Consultar: el buscador de precios y el escáner de tienda son la misma pantalla.
const MobileQuery     = lazy(() => import('./pages/scanner/StoreScanner').then(m => ({ default: m.StoreScanner })))
const MobileSales     = lazy(() => import('./pages/mobile/MobileSales').then(m => ({ default: m.MobileSales })))
const MobileProfile   = lazy(() => import('./pages/mobile/MobileProfile').then(m => ({ default: m.MobileProfile })))
const MobileOwnerDashboard = lazy(() => import('./pages/mobile/MobileOwnerDashboard').then(m => ({ default: m.MobileOwnerDashboard })))

// Atlas One preset-aware home (2026-05-14)
const PresetHome = lazy(() => import('./pages/home/PresetHome').then(m => ({ default: m.PresetHome })))

// Gastro modules (2026-06-22) — Mesas, Cocina/KDS, Recetas
const FloorPlan       = lazy(() => import('./pages/tables/FloorPlan').then(m => ({ default: m.FloorPlan })))
const KDS             = lazy(() => import('./pages/kitchen/KDS').then(m => ({ default: m.KDS })))
const Recipes         = lazy(() => import('./pages/recipes/Recipes').then(m => ({ default: m.Recipes })))
const RecipeForm      = lazy(() => import('./pages/recipes/RecipeForm').then(m => ({ default: m.RecipeForm })))
const ComandaTables   = lazy(() => import('./pages/mobile/ComandaTables').then(m => ({ default: m.ComandaTables })))
const ComandaOrder    = lazy(() => import('./pages/mobile/ComandaOrder').then(m => ({ default: m.ComandaOrder })))
const Meseros         = lazy(() => import('./pages/reports/Meseros').then(m => ({ default: m.Meseros })))
const Botellas        = lazy(() => import('./pages/bar/Botellas').then(m => ({ default: m.Botellas })))
const MenuVisual      = lazy(() => import('./pages/menu/MenuVisual').then(m => ({ default: m.MenuVisual })))

// Portal (CLIENTE)
const Portal          = lazy(() => import('./pages/portal/Portal').then(m => ({ default: m.Portal })))

// Dev-only preview (never included in production bundle)
const AtlasOnePreview = lazy(() => import('./pages/__dev__/AtlasOnePreview'))

// Platform (SUPERADMIN)
const PlatformLayout       = lazy(() => import('./pages/platform/PlatformLayout').then(m => ({ default: m.PlatformLayout })))
const PlatformMetrics      = lazy(() => import('./pages/platform/PlatformMetrics').then(m => ({ default: m.PlatformMetrics })))
const PlatformHealth       = lazy(() => import('./pages/platform/PlatformHealth').then(m => ({ default: m.PlatformHealth })))
const PlatformOrganizations= lazy(() => import('./pages/platform/PlatformOrganizations').then(m => ({ default: m.PlatformOrganizations })))
const PlatformOrgDetail    = lazy(() => import('./pages/platform/PlatformOrgDetail').then(m => ({ default: m.PlatformOrgDetail })))
const PlatformSuscripciones = lazy(() => import('./pages/platform/PlatformSuscripciones').then(m => ({ default: m.PlatformSuscripciones })))
const PlatformUsers        = lazy(() => import('./pages/platform/PlatformUsers').then(m => ({ default: m.PlatformUsers })))
const PlatformBranches     = lazy(() => import('./pages/platform/PlatformBranches').then(m => ({ default: m.PlatformBranches })))
const PlatformAuditLog     = lazy(() => import('./pages/platform/PlatformAuditLog').then(m => ({ default: m.PlatformAuditLog })))
const PlatformPresets      = lazy(() => import('./pages/platform/PlatformPresets').then(m => ({ default: m.PlatformPresets })))
const PlatformReports      = lazy(() => import('./pages/platform/PlatformReports').then(m => ({ default: m.PlatformReports })))
const PlatformCashAudit    = lazy(() => import('./pages/platform/PlatformCashAudit').then(m => ({ default: m.PlatformCashAudit })))
const PlatformModules      = lazy(() => import('./pages/platform/PlatformModules').then(m => ({ default: m.PlatformModules })))
const PlatformAdmins       = lazy(() => import('./pages/platform/PlatformAdmins').then(m => ({ default: m.PlatformAdmins })))
const PlatformAlerts       = lazy(() => import('./pages/platform/PlatformAlerts').then(m => ({ default: m.PlatformAlerts })))
const PlatformAnnouncements = lazy(() => import('./pages/platform/PlatformAnnouncements').then(m => ({ default: m.PlatformAnnouncements })))
const PlatformFlags        = lazy(() => import('./pages/platform/PlatformFlags').then(m => ({ default: m.PlatformFlags })))
const PlatformIncidents    = lazy(() => import('./pages/platform/PlatformIncidents').then(m => ({ default: m.PlatformIncidents })))
const PlatformApiKeys      = lazy(() => import('./pages/platform/PlatformApiKeys').then(m => ({ default: m.PlatformApiKeys })))
const MobilePlatformMonitor = lazy(() => import('./pages/platform/MobilePlatformMonitor').then(m => ({ default: m.MobilePlatformMonitor })))
const MobileOrgDetail       = lazy(() => import('./pages/platform/MobileOrgDetail').then(m => ({ default: m.MobileOrgDetail })))

function PrivateRoute({ children }: { children: React.ReactNode }) {
  const isAuthenticated = useAuthStore((s) => s.isAuthenticated)
  const hydrated = useAuthStore((s) => s.hydrated)
  if (!hydrated) return <div className="flex items-center justify-center h-screen bg-slate-950"><Spinner size="lg" /></div>
  return isAuthenticated ? <>{children}</> : <Navigate to="/login" replace />
}

function SuperAdminRoute({ children }: { children: React.ReactNode }) {
  const user = useAuthStore((s) => s.user)
  const isAuthenticated = useAuthStore((s) => s.isAuthenticated)
  const hydrated = useAuthStore((s) => s.hydrated)
  if (!hydrated) return <div className="flex items-center justify-center h-screen bg-slate-950"><Spinner size="lg" /></div>
  if (!isAuthenticated) return <Navigate to="/login" replace />
  if (user?.platform_role !== 'SUPERADMIN') return <Navigate to="/hq/operations" replace />
  return <>{children}</>
}

function PlatformRoute({ children }: { children: React.ReactNode }) {
  const user = useAuthStore((s) => s.user)
  const isAuthenticated = useAuthStore((s) => s.isAuthenticated)
  const hydrated = useAuthStore((s) => s.hydrated)
  if (!hydrated) return <div className="flex items-center justify-center h-screen bg-slate-950"><Spinner size="lg" /></div>
  if (!isAuthenticated) return <Navigate to="/login" replace />
  if (user?.platform_role !== 'SUPERADMIN' && user?.platform_role !== 'SUPPORT') {
    return <Navigate to="/hq/operations" replace />
  }
  return <>{children}</>
}

function RoleHomeRedirect() {
  const user = useAuthStore((s) => s.user)
  // Ancho de TELÉFONO (< 768), no el del armazón: en tablet el dueño entra al
  // armazón de escritorio (ya con cajón) y llega al panel móvil desde el menú.
  const isMobile = useEsTelefono()
  const { preset, loaded, load } = useEnabledModulesStore()
  useEffect(() => {
    if (!loaded) load()
  }, [loaded, load])

  // While the context is loading, hold off the redirect so HQ-role users with
  // an Atlas One preset don't briefly land on /hq/operations and flicker over
  // to /home.
  if ((user?.role === 'ADMINISTRADOR' || user?.role === 'DUEÑO') && !loaded) {
    return <div style={{ padding: '3rem', textAlign: 'center', color: 'var(--p-muted)' }}>
      <i className="fa-solid fa-spinner fa-spin" style={{ fontSize: 22 }} />
    </div>
  }
  return <Navigate to={rutaInicioPorRol(user?.role, isMobile, preset)} replace />
}

function AtlasPOSGate({ children }: { children: React.ReactNode }) {
  const user = useAuthStore((s) => s.user)
  if (user?.role === 'ADMINISTRADOR' || user?.role === 'DUEÑO') {
    return <Navigate to="/hq/operations" replace />
  }
  // «Mi día» es de caja: al bodeguero el servidor le niega ventas y turno. Aquí cae
  // también cuando `RequireRole` lo rebota de una pantalla que no es suya.
  if (user?.role === 'BODEGUERO') return <Navigate to="/bodega" replace />
  return <>{children}</>
}

function PageLoader() {
  return (
    <div className="flex items-center justify-center h-full">
      <Spinner size="lg" text="Cargando..." />
    </div>
  )
}

export default function App() {
  const hydrate = useAuthStore((s) => s.hydrate)
  const [ready, setReady] = useState(false)

  useEffect(() => {
    hydrate()
    setReady(true)
  }, [hydrate])

  // ESC global: cualquier componente (modal, panel, drawer) puede escuchar
  // `document.addEventListener('atlas:escape', handler)` para auto-cerrarse.
  // ConfirmDialog maneja su propio ESC (no hay conflicto).
  const globalShortcuts = useMemo(() => [
    {
      keys: 'Escape',
      global: true,
      skipInInput: false,
      preventDefault: false,
      handler: () => document.dispatchEvent(new CustomEvent('atlas:escape')),
    },
  ], [])
  useKeyboardShortcuts(globalShortcuts)

  if (!ready) {
    return (
      <div className="flex items-center justify-center h-screen bg-slate-950">
        <Spinner size="lg" text="Iniciando..." />
      </div>
    )
  }

  return (
    <ThemeProvider>
    <BrowserRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}>
      <Routes>
        {/* Público */}
        <Route path="/login" element={<LoginPage />} />
        <Route path="/cuenta-suspendida" element={<CuentaSuspendida />} />

        {/* Dev-only — gated by Vite's import.meta.env.DEV (stripped in prod builds) */}
        {import.meta.env.DEV && (
          <Route
            path="/__dev__/atlas-one-preview"
            element={
              <Suspense fallback={<div style={{ padding: 40 }}>Loading…</div>}>
                <AtlasOnePreview />
              </Suspense>
            }
          />
        )}

        {/* Rutas protegidas — bajo Layout */}
        <Route
          path="/"
          element={
            <PrivateRoute>
              <Layout />
            </PrivateRoute>
          }
        >
          <Route index element={<RoleHomeRedirect />} />

          <Route path="atlas-pos" element={<AtlasPOSGate><Suspense fallback={<PageLoader />}><AtlasPOS /></Suspense></AtlasPOSGate>} />

          {/* HQ */}
          <Route path="hq">
            {/* Inicio: la misma pantalla en básico y completo (decide con perfilUi). Reportes: una para todos; aquí con selector de sucursal. */}
            <Route path="operations" element={<RutaPorRol url="/hq/operations"><Suspense fallback={<PageLoader />}><Inicio /></Suspense></RutaPorRol>} />
            <Route path="reports-hub" element={<RutaPorRol url="/hq/reports-hub"><Suspense fallback={<PageLoader />}><Reportes conSucursales /></Suspense></RutaPorRol>} />
            {/* Fase 3 del admin: Ventas, Devoluciones e Inventario son una sola pantalla en la URL corta; las viejas redirigen con su consulta. */}
            <Route path="sales" element={<RedirigirConQuery a="/sales" />} />
            <Route path="returns" element={<RedirigirConQuery a="/returns" />} />
            <Route path="inventory" element={<RedirigirConQuery a="/inventory" />} />
            <Route path="valor-inventario" element={<RutaPorRol url="/hq/valor-inventario"><Suspense fallback={<PageLoader />}><HQValorInventario /></Suspense></RutaPorRol>} />
            {/* Sucursales vive en Configuración (pestaña Sucursales); el detalle viejo abre ahí mismo. */}
            <Route path="branches" element={<RedirigirConQuery a="/configuracion?tab=sucursales" />} />
            <Route path="branches/:branchId" element={<RedirigirASucursal />} />
          </Route>

          {/* El Catálogo del admin vive en /products desde la Fase 3 (cifras, aprobación y
              archivado para HQ en perfil completo); la URL vieja y su alta redirigen. */}
          <Route path="admin/catalog" element={<RedirigirConQuery a="/products" />} />
          <Route path="admin/products/new" element={<Navigate to="/products/new" replace />} />
          {/* El escáner de tienda vive en Consultar (/mobile/query): cámara, precio y conteo en una sola pantalla. */}
          <Route path="scanner" element={<RedirigirConQuery a="/mobile/query" />} />
          {/* Etiquetas — quien etiqueta es quien acomoda el piso, así que entra
              desde CAJERO. El módulo `labels` gatea el acceso real en el
              backend (`require_module`); aquí solo se filtra por rol. */}
          <Route
            path="labels"
            element={
              <RequireRole roles={['ADMINISTRADOR', 'DUEÑO', 'GERENTE', 'CAJERO']}>
                <RequiereModulo modulo="labels"><Suspense fallback={<PageLoader />}><Labels /></Suspense></RequiereModulo>
              </RequireRole>
            }
          />
          <Route path="departments"   element={<RutaPorRol url="/departments"><Suspense fallback={<PageLoader />}><Departments /></Suspense></RutaPorRol>} />
          <Route path="brands"        element={<RutaPorRol url="/brands"><Suspense fallback={<PageLoader />}><Brands /></Suspense></RutaPorRol>} />
          <Route path="users"         element={<RutaPorRol url="/users"><Suspense fallback={<PageLoader />}><Users /></Suspense></RutaPorRol>} />
          {/* Empresa vive en Configuración (pestañas Empresa, Ventas y caja y Ticket). */}
          <Route path="organization"  element={<RedirigirConQuery a="/configuracion" />} />
          <Route path="startup"       element={<Suspense fallback={<PageLoader />}><Startup /></Suspense>} />

          {/* Ventas */}
          <Route path="sales"         element={<RutaPorRol url="/sales"><Suspense fallback={<PageLoader />}><SalesHistory /></Suspense></RutaPorRol>} />
          <Route path="quotes"        element={<RutaPorRol url="/quotes"><Suspense fallback={<PageLoader />}><Quotes /></Suspense></RutaPorRol>} />
          <Route path="quotes/new"    element={<RutaPorRol url="/quotes/new"><Suspense fallback={<PageLoader />}><QuoteMaker /></Suspense></RutaPorRol>} />
          <Route path="returns"       element={<RutaPorRol url="/returns"><Suspense fallback={<PageLoader />}><Returns /></Suspense></RutaPorRol>} />
          <Route path="vales"         element={<RutaPorRol url="/vales"><Suspense fallback={<PageLoader />}><Vales /></Suspense></RutaPorRol>} />
          <Route path="seguimiento"   element={<RutaPorRol url="/seguimiento"><Suspense fallback={<PageLoader />}><Seguimiento /></Suspense></RutaPorRol>} />

          {/* Finanzas */}
          <Route path="purchases"    element={<RutaPorRol url="/purchases"><Suspense fallback={<PageLoader />}><Purchases /></Suspense></RutaPorRol>} />
          <Route path="expenses"     element={<RutaPorRol url="/expenses"><Suspense fallback={<PageLoader />}><Expenses /></Suspense></RutaPorRol>} />
          <Route path="reports"      element={<RutaPorRol url="/reports"><Suspense fallback={<PageLoader />}><Reportes /></Suspense></RutaPorRol>} />
          <Route path="cash-history" element={<RutaPorRol url="/cash-history"><Suspense fallback={<PageLoader />}><CashHistory /></Suspense></RutaPorRol>} />

          {/* Inventario */}
          {/* Conteo físico con escáner — sesiones por departamento, solo reporte
              (spec 2026-10-22). Admin/dueño; el módulo `inventory` gatea en el backend. */}
          <Route path="inventory/conteos" element={<RutaPorRol url="/inventory/conteos"><Suspense fallback={<PageLoader />}><Conteos /></Suspense></RutaPorRol>} />
          <Route path="inventory/conteos/:id" element={<RutaPorRol url="/inventory/conteos"><Suspense fallback={<PageLoader />}><ConteoSesion /></Suspense></RutaPorRol>} />
          <Route path="inventory/conteos/:id/reporte" element={<RutaPorRol url="/inventory/conteos"><Suspense fallback={<PageLoader />}><ConteoReporte /></Suspense></RutaPorRol>} />
          {/* Cargar mercancía con IA: lista/subida y plan de una carga (módulo `ai`). */}
          <Route path="inventory/cargas" element={<RutaPorRol url="/inventory/cargas"><Suspense fallback={<PageLoader />}><Cargas /></Suspense></RutaPorRol>} />
          <Route path="inventory/cargas/:id" element={<RutaPorRol url="/inventory/cargas"><Suspense fallback={<PageLoader />}><CargaPlan /></Suspense></RutaPorRol>} />
          <Route path="inventory" element={<Suspense fallback={<PageLoader />}><Inventory /></Suspense>} />
          {/* Bodega: existencias, movimientos y autorizaciones; el documento cuelga de la misma guarda. */}
          <Route path="bodega" element={<RutaPorRol url="/bodega"><Suspense fallback={<PageLoader />}><Bodega /></Suspense></RutaPorRol>} />
          <Route path="bodega/movimientos/:id" element={<RutaPorRol url="/bodega"><Suspense fallback={<PageLoader />}><DocumentoBodega /></Suspense></RutaPorRol>} />
          <Route path="logistics" element={<RutaPorRol url="/logistics"><Suspense fallback={<PageLoader />}><Logistics /></Suspense></RutaPorRol>} />
          <Route path="boxes"     element={<RutaPorRol url="/boxes"><Suspense fallback={<PageLoader />}><Boxes /></Suspense></RutaPorRol>} />
          <Route path="fotos" element={<RutaPorRol url="/fotos"><Suspense fallback={<PageLoader />}><FotosProductos /></Suspense></RutaPorRol>} />
          <Route path="products"  element={<RutaPorRol url="/products"><Suspense fallback={<PageLoader />}><Products /></Suspense></RutaPorRol>} />
          <Route path="products/new" element={
            <RequireRole roles={['ADMINISTRADOR', 'DUEÑO', 'GERENTE', 'CAJERO']}>
              {/* key fuerza remount al alternar con products/:id/edit — sin esto
                  React Router reutiliza la instancia y "Nuevo producto" hereda
                  los datos del producto que se estaba editando. */}
              <Suspense fallback={<PageLoader />}><ProductForm key="new" /></Suspense>
            </RequireRole>
          } />
          <Route path="products/:id/edit" element={
            <RequireRole roles={['ADMINISTRADOR', 'DUEÑO', 'GERENTE', 'CAJERO']}>
              <Suspense fallback={<PageLoader />}><ProductFormEditRoute /></Suspense>
            </RequireRole>
          } />

          {/* CRM / HR */}
          <Route path="customers"  element={<RutaPorRol url="/customers"><RequiereModulo modulo="crm"><Suspense fallback={<PageLoader />}><Customers /></Suspense></RequiereModulo></RutaPorRol>} />
          <Route path="customers/cobranza" element={<RutaPorRol url="/customers/cobranza"><RequiereModulo modulo="crm"><Suspense fallback={<PageLoader />}><Cobranza /></Suspense></RequiereModulo></RutaPorRol>} />
          <Route path="hr"         element={<RutaPorRol url="/hr"><Suspense fallback={<PageLoader />}><HR /></Suspense></RutaPorRol>} />
          <Route path="hr/me"      element={<RutaPorRol url="/hr/me"><Suspense fallback={<PageLoader />}><HRMe /></Suspense></RutaPorRol>} />

          {/* Atlas One preset home */}
          <Route path="home"         element={<Suspense fallback={<PageLoader />}><PresetHome /></Suspense>} />
          {/* Módulos sin construir (utils/estadoModulos.ts): la URL manda al inicio de cada rol
              en vez de pintar "Próximamente". Al terminarlos, aquí va su pantalla real. */}
          <Route path="appointments" element={<Navigate to="/" replace />} />
          <Route path="commissions"  element={<Navigate to="/" replace />} />
          <Route path="memberships"  element={<Navigate to="/" replace />} />
          {/* Gastro — Recetas (real), Mesas, Cocina/KDS */}
          <Route path="recipes"      element={<RutaPorRol url="/recipes"><Suspense fallback={<PageLoader />}><Recipes /></Suspense></RutaPorRol>} />
          <Route path="recipes/new"  element={<RutaPorRol url="/recipes"><Suspense fallback={<PageLoader />}><RecipeForm /></Suspense></RutaPorRol>} />
          <Route path="recipes/:id/edit" element={<RutaPorRol url="/recipes"><Suspense fallback={<PageLoader />}><RecipeForm /></Suspense></RutaPorRol>} />
          <Route path="tables"       element={<RutaPorRol url="/tables"><Suspense fallback={<PageLoader />}><FloorPlan /></Suspense></RutaPorRol>} />
          <Route path="kitchen"      element={<RutaPorRol url="/kitchen"><Suspense fallback={<PageLoader />}><KDS /></Suspense></RutaPorRol>} />
          <Route path="meseros"      element={<RutaPorRol url="/meseros"><Suspense fallback={<PageLoader />}><Meseros /></Suspense></RutaPorRol>} />
          <Route path="bar/bottles"  element={<RutaPorRol url="/bar/bottles"><Suspense fallback={<PageLoader />}><Botellas /></Suspense></RutaPorRol>} />
          <Route path="menu"         element={<RutaPorRol url="/menu"><Suspense fallback={<PageLoader />}><MenuVisual /></Suspense></RutaPorRol>} />
          <Route path="ai"           element={<Navigate to="/" replace />} />
          {/* Compras es una sola pantalla (/purchases); la de "Pedidos compras" nunca existió. */}
          <Route path="purchasing"   element={<RedirigirConQuery a="/purchases" />} />

          {/* POS */}
          <Route path="pos"             element={<RutaPorRol url="/pos"><Suspense fallback={<PageLoader />}><POS /></Suspense></RutaPorRol>} />
          <Route path="configuracion" element={<RutaPorRol url="/configuracion"><Suspense fallback={<PageLoader />}><Configuracion /></Suspense></RutaPorRol>} />
          <Route path="printer-settings" element={<RedirigirConQuery a="/configuracion?tab=impresoras" />} />

          <Route path="*" element={<Suspense fallback={<PageLoader />}><NotFoundPage /></Suspense>} />
        </Route>

        {/* Mobile + Portal — shell móvil propio (bottom-nav, sin sidebar) */}
        <Route
          path="/mobile"
          element={
            <PrivateRoute>
              <Suspense fallback={<PageLoader />}><MobileLayout /></Suspense>
            </PrivateRoute>
          }
        >
          <Route path="dashboard" element={<Suspense fallback={<PageLoader />}><MobileDashboard /></Suspense>} />
          <Route path="query"     element={<SoloMovil enEscritorio="/products"><Suspense fallback={<PageLoader />}><MobileQuery /></Suspense></SoloMovil>} />
          <Route path="sales"     element={<Suspense fallback={<PageLoader />}><MobileSales /></Suspense>} />
          <Route path="profile"   element={<Suspense fallback={<PageLoader />}><MobileProfile /></Suspense>} />
          <Route path="comanda"          element={<Suspense fallback={<PageLoader />}><ComandaTables /></Suspense>} />
          <Route path="comanda/:tableId" element={<Suspense fallback={<PageLoader />}><ComandaOrder /></Suspense>} />
          <Route path="owner"     element={
            <RequireRole roles={['DUEÑO', 'ADMINISTRADOR']}>
              <Suspense fallback={<PageLoader />}><MobileOwnerDashboard /></Suspense>
            </RequireRole>
          } />
        </Route>

        {/* Portal CLIENTE — mismo shell móvil */}
        <Route
          path="/portal"
          element={
            <PrivateRoute>
              <Suspense fallback={<PageLoader />}><MobileLayout /></Suspense>
            </PrivateRoute>
          }
        >
          <Route index element={<Suspense fallback={<PageLoader />}><Portal /></Suspense>} />
        </Route>

        {/* Platform — SUPERADMIN only, layout propio */}
        <Route
          path="/platform"
          element={
            <SuperAdminRoute>
              <Suspense fallback={<div className="flex items-center justify-center h-screen bg-slate-950"><Spinner size="lg" /></div>}>
                <PlatformLayout />
              </Suspense>
            </SuperAdminRoute>
          }
        >
          <Route index element={<Navigate to="/platform/metrics" replace />} />
          <Route path="control-tower" element={<Navigate to="/platform/metrics" replace />} />
          <Route path="cash-audit" element={<Suspense fallback={<PageLoader />}><PlatformCashAudit /></Suspense>} />
          <Route path="cash-audit/:sessionId" element={<Suspense fallback={<PageLoader />}><PlatformCashAudit /></Suspense>} />
          <Route path="metrics"       element={<Suspense fallback={<PageLoader />}><PlatformMetrics /></Suspense>} />
          <Route path="metrics-v2"    element={<Navigate to="/platform/metrics" replace />} />
          <Route path="health"        element={<Suspense fallback={<PageLoader />}><PlatformHealth /></Suspense>} />
          <Route path="alerts"        element={<Suspense fallback={<PageLoader />}><PlatformAlerts /></Suspense>} />
          <Route path="organizations" element={<Suspense fallback={<PageLoader />}><PlatformOrganizations /></Suspense>} />
          <Route path="organizations/:orgId" element={<Suspense fallback={<PageLoader />}><PlatformOrgDetail /></Suspense>} />
          <Route path="suscripciones" element={<Suspense fallback={<PageLoader />}><PlatformSuscripciones /></Suspense>} />
          <Route path="users"         element={<Suspense fallback={<PageLoader />}><PlatformUsers /></Suspense>} />
          <Route path="branches"      element={<Suspense fallback={<PageLoader />}><PlatformBranches /></Suspense>} />
          <Route path="presets"       element={<Suspense fallback={<PageLoader />}><PlatformPresets /></Suspense>} />
          <Route path="reportes"      element={<Suspense fallback={<PageLoader />}><PlatformReports /></Suspense>} />
          <Route path="modules"       element={<Suspense fallback={<PageLoader />}><PlatformModules /></Suspense>} />
          <Route path="admins"        element={<Suspense fallback={<PageLoader />}><PlatformAdmins /></Suspense>} />
          <Route path="announcements" element={<Suspense fallback={<PageLoader />}><PlatformAnnouncements /></Suspense>} />
          <Route path="flags"         element={<Suspense fallback={<PageLoader />}><PlatformFlags /></Suspense>} />
          <Route path="incidents"     element={<Suspense fallback={<PageLoader />}><PlatformIncidents /></Suspense>} />
          <Route path="api-keys"      element={<Suspense fallback={<PageLoader />}><PlatformApiKeys /></Suspense>} />
          <Route path="audit"         element={<Suspense fallback={<PageLoader />}><PlatformAuditLog /></Suspense>} />
        </Route>

        {/* Mobile platform monitor — read-only KPIs for SUPERADMIN/SUPPORT */}
        <Route
          path="/mobile/platform"
          element={
            <PlatformRoute>
              <Suspense fallback={<PageLoader />}><MobilePlatformMonitor /></Suspense>
            </PlatformRoute>
          }
        />
        <Route
          path="/mobile/platform/org/:orgId"
          element={
            <PlatformRoute>
              <Suspense fallback={<PageLoader />}><MobileOrgDetail /></Suspense>
            </PlatformRoute>
          }
        />
      </Routes>
    </BrowserRouter>
    </ThemeProvider>
  )
}
