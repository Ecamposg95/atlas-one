import { Children, isValidElement, useEffect, type ReactElement, type ReactNode } from 'react'
import { Link, Navigate } from 'react-router-dom'
import { useEnabledModulesStore, useModulosNoDisponibles } from '../../store/enabledModulesStore'
import { useAuthStore } from '../../store/authStore'
import { rolesConAcceso } from '../../components/layout/navConfig'
import type { PlanOrg } from '../../types/auth'
import { GastroHomeDay, type QuickAction } from './GastroHomeDay'
import { moduloDisponible, type ModulosNoDisponibles } from '../../utils/estadoModulos'
import { separarWidgets } from './widgetsPorPlan'

/**
 * Home distinta por preset (Atlas One verticals).
 *
 * - ATLAS_ONE_BEAUTY     → BeautyHome
 * - ATLAS_ONE_GASTRO     → GastroHome
 * - ATLAS_ONE_RETAIL     → RetailHome
 * - ATLAS_ONE_SERVICES   → ServicesHome
 * - ATLAS_ONE_ENTERPRISE → EnterpriseHome
 * - Anything else (incl. ATLAS_POS, null) → redirect to /hq/operations
 *
 * Widgets are intentionally lightweight placeholders that CTA into the
 * relevant modules. Real KPIs land when each vertical builds its own widget.
 *
 * Un widget (o acción rápida) cuyo `module` no está construido no se pinta ni
 * entra a la tarjeta de plan: no se anuncia lo que no existe
 * (utils/estadoModulos.ts). Al terminar el módulo reaparece solo.
 */
export function PresetHome() {
  const { user, org } = useAuthStore()
  const { preset, loaded, load, plan, enabledModules } = useEnabledModulesStore()
  const noDisponibles = useModulosNoDisponibles()

  useEffect(() => {
    if (!loaded) load()
  }, [loaded, load])

  if (!loaded) {
    return (
      <div style={{ padding: '3rem', textAlign: 'center', color: 'var(--p-muted)' }}>
        <i className="fa-solid fa-spinner fa-spin" style={{ fontSize: 22 }} />
        <p style={{ marginTop: 12, fontSize: 13 }}>Cargando inicio...</p>
      </div>
    )
  }

  const greeting = user?.full_name?.split(' ')[0] || user?.username || ''
  const orgName = org?.name || ''
  // Cobrar es de la cajera: el administrador ya no tiene `/pos` y ofrecerle
  // "Ir al POS" aquí lo mandaría a una ruta que su propia guarda le rebota.
  // Se deriva de ROLE_ROUTES para no tener una segunda lista que mantener.
  const puedeCobrar = !!user?.role && rolesConAcceso('/pos').includes(user.role)
  const home = { greeting, orgName, puedeCobrar, plan, enabledModules, noDisponibles }

  switch (preset) {
    // Taxonomy v2 (2026-05-15)
    case 'ATLAS_ONE_BARBER':
      return <BarberHome {...home} />
    case 'ATLAS_ONE_BEAUTY_WELLNESS':
      return <BeautyWellnessHome {...home} />
    case 'ATLAS_ONE_HEALTH':
      return <HealthHome {...home} />
    case 'ATLAS_ONE_RESTAURANT':
      return <RestaurantHome {...home} />
    case 'ATLAS_ONE_CAFE':
      return <CafeHome {...home} />
    case 'ATLAS_ONE_BAR':
      return <BarHome {...home} />
    // Atlas One verticals (v1)
    case 'ATLAS_ONE_RETAIL':
      return <RetailHome {...home} />
    case 'ATLAS_ONE_SERVICES':
      return <ServicesHome {...home} />
    case 'ATLAS_ONE_ENTERPRISE':
      return <EnterpriseHome {...home} />
    // Legacy aliases — orgs created before taxonomy v2 still land on
    // a coherent home instead of redirecting to /hq/operations.
    case 'ATLAS_ONE_BEAUTY':
      return <BeautyWellnessHome {...home} />
    case 'ATLAS_ONE_GASTRO':
      return <RestaurantHome {...home} />
    default:
      return <Navigate to="/hq/operations" replace />
  }
}

// ── Shared shell ────────────────────────────────────────────────────────────

interface HomeProps {
  greeting: string
  orgName: string
  /** ¿Este rol puede abrir el punto de venta? (ver ROLE_ROUTES). */
  puedeCobrar: boolean
  plan: PlanOrg | null
  enabledModules: string[]
  noDisponibles: ModulosNoDisponibles
}

/** Acción rápida de un inicio gastro; con `module`, solo si ese módulo ya está
 *  construido y la tienda lo tiene encendido (sin módulos cargados: fail-open). */
type AccionConModulo = QuickAction & { module?: string }

function accionesDisponibles(
  acciones: AccionConModulo[],
  noDisponibles: ModulosNoDisponibles,
  enabledModules: string[],
): QuickAction[] {
  const encendido = (m?: string) => !m || enabledModules.length === 0 || enabledModules.includes(m)
  return acciones
    .filter((a) => moduloDisponible(a.module, noDisponibles))
    .filter((a) => encendido(a.module))
    .map(({ module: _modulo, ...accion }) => accion)
}

function HomeShell({
  greeting,
  orgName,
  title,
  subtitle,
  accent,
  plan,
  enabledModules,
  noDisponibles,
  children,
}: Omit<HomeProps, 'puedeCobrar'> & {
  title: string
  subtitle: string
  accent: string
  children: ReactNode
}) {
  // Los widgets llegan como hijos; se reparten aquí para que cada home siga
  // siendo una lista legible de tarjetas y no una tabla de datos.
  const hijos = Children.toArray(children)
  // Lo no construido se cae antes del reparto: ni visible ni «no incluido en tu plan».
  const widgets = hijos.filter(esWidget).filter((w) => moduloDisponible(w.props.module, noDisponibles))
  const otros = hijos.filter((h) => !esWidget(h))
  const { visibles, ocultos } = separarWidgets(
    widgets.map((w) => ({ module: w.props.module, title: w.props.title, nodo: w })),
    plan,
    enabledModules,
  )
  return (
    <div style={{ padding: '2rem', maxWidth: 1200, margin: '0 auto' }}>
      <header style={{ marginBottom: 24 }}>
        <p style={{
          margin: 0,
          fontSize: 11,
          color: 'var(--p-muted)',
          textTransform: 'uppercase',
          letterSpacing: '0.08em',
          fontWeight: 600,
        }}>
          {orgName} · {title}
        </p>
        <h1 style={{ margin: '4px 0 8px', fontSize: '1.6rem', fontWeight: 600 }}>
          {greeting ? `Hola, ${greeting}` : 'Bienvenido'}
        </h1>
        <p style={{ margin: 0, color: 'var(--p-muted)', fontSize: 14 }}>{subtitle}</p>
        <span style={{
          display: 'inline-block',
          marginTop: 8,
          padding: '2px 10px',
          borderRadius: 4,
          background: `${accent}22`,
          color: accent,
          fontSize: 11,
          fontWeight: 600,
          letterSpacing: '0.04em',
          textTransform: 'uppercase',
        }}>
          {title}
        </span>
      </header>
      <div style={{
        display: 'grid',
        gridTemplateColumns: 'repeat(auto-fill, minmax(280px, 1fr))',
        gap: 16,
      }}>
        {visibles.map((w) => w.nodo)}
        {otros}
        {plan && ocultos.length > 0 && (
          <TarjetaPlan plan={plan} ocultos={ocultos.map((w) => w.title)} />
        )}
      </div>
    </div>
  )
}

interface WidgetProps {
  icon: string
  title: string
  description: string
  cta: string
  ctaUrl: string
  beta?: boolean
  /** Módulo que la pantalla destino necesita. En FREE, sin el módulo el widget no se pinta. */
  module?: string
}

function esWidget(nodo: ReactNode): nodo is ReactElement<WidgetProps> {
  return isValidElement(nodo) && nodo.type === Widget
}

/** Una sola tarjeta para todo lo que el plan no cubre: el upsell no se repite en cada widget. */
function TarjetaPlan({ plan, ocultos }: { plan: PlanOrg; ocultos: string[] }) {
  return (
    <div
      data-testid="tarjeta-plan"
      style={{
        background: 'var(--dax-card)',
        border: '1px dashed var(--dax-border)',
        borderRadius: 16,
        padding: 16,
        display: 'flex',
        flexDirection: 'column',
        gap: 8,
      }}
    >
      <strong style={{ fontSize: 13 }}>Tu plan: {plan.nombre}</strong>
      <p style={{ margin: 0, fontSize: 12, color: 'var(--p-muted)', lineHeight: 1.5 }}>
        No incluidos en tu configuración actual: {ocultos.join(', ')}. Pregunta por los planes de Atlas One.
      </p>
      <p style={{ margin: 0, fontSize: 12, color: 'var(--p-muted)' }}>
        Pídelos a tu asesor de Atlas Tech; el cambio de plan lo hace la plataforma.
      </p>
    </div>
  )
}

function Widget({ icon, title, description, cta, ctaUrl, beta }: WidgetProps) {
  return (
    <div style={{
      background: 'var(--dax-card)',
      border: '1px solid var(--dax-border-dim)',
      borderRadius: 16,
      padding: 16,
      display: 'flex',
      flexDirection: 'column',
      gap: 10,
    }}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
        <span style={{
          width: 32, height: 32, borderRadius: 6,
          background: 'rgba(196, 69, 5,0.12)',
          color: 'var(--dax-accent-text)',
          display: 'inline-flex',
          alignItems: 'center',
          justifyContent: 'center',
          fontSize: 14,
        }}>
          <i className={`fa-solid ${icon}`} />
        </span>
        <strong style={{ fontSize: 13, color: 'var(--dax-text)' }}>{title}</strong>
        {beta && (
          <span style={{
            marginLeft: 'auto',
            fontSize: 9,
            padding: '1px 6px',
            borderRadius: 3,
            fontWeight: 600,
            letterSpacing: '0.04em',
            background: 'rgba(245,158,11,0.18)',
            color: 'var(--p-warning)',
          }}>
            BETA
          </span>
        )}
      </div>
      <p style={{ margin: 0, fontSize: 12, color: 'var(--p-muted)', lineHeight: 1.5, flex: 1 }}>{description}</p>
      <Link
        to={ctaUrl}
        style={{
          fontSize: 12,
          color: 'var(--dax-accent-text)',
          textDecoration: 'none',
          fontWeight: 600,
          marginTop: 'auto',
        }}
      >
        {cta} <i className="fa-solid fa-arrow-right" style={{ fontSize: 10, marginLeft: 4 }} />
      </Link>
    </div>
  )
}

// ── Per-preset homes ────────────────────────────────────────────────────────

function BarberHome({ greeting, orgName, puedeCobrar, plan, enabledModules, noDisponibles }: HomeProps) {
  return (
    <HomeShell
      greeting={greeting}
      orgName={orgName}
      plan={plan}
      enabledModules={enabledModules}
      noDisponibles={noDisponibles}
      title="Atlas One Barber"
      subtitle="Clientes, cobro y reportes de tu barbería."
      accent="#B24108"
    >
      <Widget module="appointments" icon="fa-calendar" title="Agenda de hoy" description="Cortes y barbas agendadas, sillas disponibles." cta="Abrir agenda" ctaUrl="/appointments" beta />
      <Widget module="memberships" icon="fa-id-card" title="Paquetes prepagados" description="Bonos de N cortes y vencimientos próximos." cta="Ver paquetes" ctaUrl="/memberships" beta />
      <Widget module="commissions" icon="fa-percent" title="Comisiones del turno" description="Resumen por barbero al cierre del día." cta="Ver comisiones" ctaUrl="/commissions" beta />
      <Widget module="crm" icon="fa-address-book" title="Clientes recurrentes" description="Historial de cortes y preferencias." cta="Ver clientes" ctaUrl="/customers" />
      {puedeCobrar && <Widget module="pos" icon="fa-cash-register" title="Cobrar" description="Cobrar servicio o paquete en silla." cta="Ir al POS" ctaUrl="/pos" />}
      <Widget module="reports" icon="fa-chart-pie" title="Reportes" description="Ingreso por barbero, servicios top." cta="Ver reportes" ctaUrl="/reports" />
    </HomeShell>
  )
}

function BeautyWellnessHome({ greeting, orgName, puedeCobrar, plan, enabledModules, noDisponibles }: HomeProps) {
  return (
    <HomeShell
      greeting={greeting}
      orgName={orgName}
      plan={plan}
      enabledModules={enabledModules}
      noDisponibles={noDisponibles}
      title="Atlas One Beauty & Wellness"
      subtitle="Servicios, clientes y cobro en un solo lugar."
      accent="#ec4899"
    >
      <Widget module="appointments" icon="fa-calendar" title="Citas de hoy" description="Agenda del día por profesional y cabina." cta="Abrir agenda" ctaUrl="/appointments" beta />
      <Widget module="memberships" icon="fa-id-card" title="Membresías activas" description="Saldo de paquetes y vencimientos próximos." cta="Ver membresías" ctaUrl="/memberships" beta />
      <Widget module="commissions" icon="fa-percent" title="Comisiones del turno" description="Resumen de comisiones al cierre." cta="Ver comisiones" ctaUrl="/commissions" beta />
      <Widget module="crm" icon="fa-address-book" title="Clientes" description="Historial, preferencias y frecuencia." cta="Ver clientes" ctaUrl="/customers" />
      {puedeCobrar && <Widget module="pos" icon="fa-cash-register" title="Vender" description="Cobrar servicio o producto." cta="Ir al POS" ctaUrl="/pos" />}
      <Widget module="reports" icon="fa-chart-pie" title="Reportes" description="Servicios top, ticket promedio." cta="Ver reportes" ctaUrl="/reports" />
    </HomeShell>
  )
}

function HealthHome({ greeting, orgName, puedeCobrar, plan, enabledModules, noDisponibles }: HomeProps) {
  return (
    <HomeShell
      greeting={greeting}
      orgName={orgName}
      plan={plan}
      enabledModules={enabledModules}
      noDisponibles={noDisponibles}
      title="Atlas One Health"
      subtitle="Pacientes, cobros y reportes."
      accent="#D44B06"
    >
      <Widget module="appointments" icon="fa-calendar" title="Consultas de hoy" description="Agenda por consultorio y profesional." cta="Abrir agenda" ctaUrl="/appointments" beta />
      <Widget module="crm" icon="fa-user-injured" title="Pacientes" description="Historial clínico, notas y contactos." cta="Ver pacientes" ctaUrl="/customers" />
      <Widget module="memberships" icon="fa-id-card" title="Planes de tratamiento" description="Paquetes prepagados y avance por paciente." cta="Ver planes" ctaUrl="/memberships" beta />
      <Widget module="commissions" icon="fa-percent" title="Comisiones" description="Pago por consulta o sesión." cta="Ver comisiones" ctaUrl="/commissions" beta />
      {puedeCobrar && <Widget module="pos" icon="fa-cash-register" title="Cobrar" description="Cobro de consulta o paquete." cta="Ir al POS" ctaUrl="/pos" />}
      <Widget module="reports" icon="fa-chart-pie" title="Reportes" description="Consultas atendidas, ingresos por profesional." cta="Ver reportes" ctaUrl="/reports" />
    </HomeShell>
  )
}

function RestaurantHome({ greeting, orgName, puedeCobrar, enabledModules, noDisponibles }: HomeProps) {
  return (
    <GastroHomeDay
      greeting={greeting}
      orgName={orgName}
      title="Atlas One Restaurant"
      subtitle="Cocina en vivo, mesas, recetas y meseros — el pulso del día."
      accent="#e2531b"
      topLabel="Platillos top"
      actions={accionesDisponibles([
        { icon: 'fa-utensils', label: 'Cocina · KDS', to: '/kitchen', module: 'kitchen' },
        { icon: 'fa-chair', label: 'Plano de mesas', to: '/tables', module: 'tables' },
        ...(puedeCobrar ? [{ icon: 'fa-cash-register', label: 'Cobrar mesa', to: '/pos' }] : []),
        { icon: 'fa-book', label: 'Recetas', to: '/recipes', beta: true, module: 'recipes' },
        { icon: 'fa-percent', label: 'Comisiones', to: '/commissions', beta: true, module: 'commissions' },
        { icon: 'fa-chart-pie', label: 'Reportes', to: '/reports', module: 'reports' },
      ], noDisponibles, enabledModules)}
    />
  )
}

function CafeHome({ greeting, orgName, puedeCobrar, enabledModules, noDisponibles }: HomeProps) {
  return (
    <GastroHomeDay
      greeting={greeting}
      orgName={orgName}
      title="Atlas One Café"
      subtitle="Mostrador rápido, cocina y caja para café/bakery."
      accent="#8b4a2b"
      topLabel="Productos top"
      actions={accionesDisponibles([
        { icon: 'fa-coffee', label: 'Mostrador · KDS', to: '/kitchen', module: 'kitchen' },
        ...(puedeCobrar ? [{ icon: 'fa-cash-register', label: 'Cobrar', to: '/pos' }] : []),
        { icon: 'fa-vault', label: 'Caja del día', to: '/cash-history', module: 'cash_management' },
        { icon: 'fa-boxes', label: 'Inventario', to: '/inventory', module: 'inventory' },
        { icon: 'fa-address-book', label: 'Frecuentes', to: '/customers', module: 'crm' },
        { icon: 'fa-chart-pie', label: 'Reportes', to: '/reports', module: 'reports' },
      ], noDisponibles, enabledModules)}
    />
  )
}

function BarHome({ greeting, orgName, puedeCobrar, enabledModules, noDisponibles }: HomeProps) {
  return (
    <GastroHomeDay
      greeting={greeting}
      orgName={orgName}
      title="Atlas One Bar"
      subtitle="Barra, mesas, turnos e inventario líquido — control de la noche."
      accent="#EA580C"
      topLabel="Bebidas top"
      actions={accionesDisponibles([
        { icon: 'fa-martini-glass', label: 'Barra · comandas', to: '/tables', module: 'tables' },
        ...(puedeCobrar ? [{ icon: 'fa-cash-register', label: 'Cobrar tab', to: '/pos' }] : []),
        { icon: 'fa-boxes', label: 'Inventario líquido', to: '/inventory', module: 'inventory' },
        { icon: 'fa-book', label: 'Cocteles · recetas', to: '/recipes', beta: true, module: 'recipes' },
        { icon: 'fa-percent', label: 'Comisiones', to: '/commissions', beta: true, module: 'commissions' },
        { icon: 'fa-chart-pie', label: 'Reportes', to: '/reports', module: 'reports' },
      ], noDisponibles, enabledModules)}
    />
  )
}

function RetailHome({ greeting, orgName, plan, enabledModules, noDisponibles }: HomeProps) {
  return (
    <HomeShell
      greeting={greeting}
      orgName={orgName}
      plan={plan}
      enabledModules={enabledModules}
      noDisponibles={noDisponibles}
      title="Atlas One Retail"
      subtitle="Inventario, compras, sucursales y caja multi-tienda."
      accent="#FA7938"
    >
      <Widget module="inventory" icon="fa-boxes" title="Inventario" description="Stock por sucursal y movimientos del día." cta="Ver inventario" ctaUrl="/inventory" />
      <Widget module="purchasing" icon="fa-truck" title="Compras" description="Órdenes a proveedores y recepciones." cta="Ver compras" ctaUrl="/purchases" />
      <Widget icon="fa-store" title="Sucursales" description="Resumen de cada sucursal y catálogo habilitado." cta="Ver sucursales" ctaUrl="/configuracion?tab=sucursales" />
      <Widget module="promotions" icon="fa-tag" title="Promociones" description="Promos activas, descuentos por temporada." cta="Ver promos" ctaUrl="/products" />
      <Widget module="quotes" icon="fa-file-invoice-dollar" title="Cotizaciones" description="Presupuestos abiertos y conversión a venta." cta="Ver cotizaciones" ctaUrl="/quotes" />
      <Widget module="reports" icon="fa-chart-pie" title="Reportes" description="Margen, rotación, productos top." cta="Ver reportes" ctaUrl="/hq/reports-hub" />
    </HomeShell>
  )
}

function ServicesHome({ greeting, orgName, plan, enabledModules, noDisponibles }: HomeProps) {
  return (
    <HomeShell
      greeting={greeting}
      orgName={orgName}
      plan={plan}
      enabledModules={enabledModules}
      noDisponibles={noDisponibles}
      title="Atlas One Services"
      subtitle="Órdenes de trabajo, cotizaciones y clientes."
      accent="#33cc99"
    >
      <Widget module="quotes" icon="fa-screwdriver-wrench" title="Órdenes de trabajo" description="OT abiertas, en proceso y entregadas." cta="Ver OT" ctaUrl="/seguimiento" />
      <Widget module="appointments" icon="fa-calendar" title="Agenda de servicio" description="Citas de hoy y disponibilidad de técnicos." cta="Abrir agenda" ctaUrl="/appointments" beta />
      <Widget module="quotes" icon="fa-file-invoice-dollar" title="Cotizaciones" description="Presupuestos pendientes de aprobación." cta="Ver cotizaciones" ctaUrl="/quotes" />
      <Widget module="commissions" icon="fa-percent" title="Comisiones" description="Comisiones por técnico y servicio." cta="Ver comisiones" ctaUrl="/commissions" beta />
      <Widget module="crm" icon="fa-address-book" title="Clientes" description="Historial de servicios por cliente." cta="Ver clientes" ctaUrl="/customers" />
      <Widget module="reports" icon="fa-chart-pie" title="Reportes" description="Tiempos, OT por técnico, ingresos." cta="Ver reportes" ctaUrl="/reports" />
    </HomeShell>
  )
}

function EnterpriseHome({ greeting, orgName, plan, enabledModules, noDisponibles }: HomeProps) {
  return (
    <HomeShell
      greeting={greeting}
      orgName={orgName}
      plan={plan}
      enabledModules={enabledModules}
      noDisponibles={noDisponibles}
      title="Atlas One Enterprise"
      subtitle="Toda la operación a la vista: multi-sucursal, compras, personal y reportes."
      accent="#FA8449"
    >
      <Widget icon="fa-gauge-high" title="Control Tower" description="KPIs ejecutivos y salud de la plataforma." cta="Ir a operaciones" ctaUrl="/hq/operations" />
      <Widget module="ai" icon="fa-microchip" title="Copiloto IA" description="Predicciones, automatizaciones y resúmenes." cta="Abrir IA" ctaUrl="/ai" beta />
      <Widget module="purchasing" icon="fa-truck" title="Compras" description="OC, proveedores y cuentas por pagar." cta="Ver compras" ctaUrl="/purchases" />
      <Widget module="manufacturing" icon="fa-industry" title="Manufactura" description="Producción y consumo de insumos." cta="Ver manufactura" ctaUrl="/inventory" />
      <Widget module="hr" icon="fa-users-gear" title="RRHH" description="Asistencia, nómina, vacaciones." cta="Ir a RRHH" ctaUrl="/hr" />
      <Widget module="reports" icon="fa-chart-line" title="Reportes ejecutivos" description="Vista global multi-sucursal." cta="Ver reportes" ctaUrl="/hq/reports-hub" />
    </HomeShell>
  )
}
