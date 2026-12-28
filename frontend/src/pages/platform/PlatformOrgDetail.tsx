import { useEffect, useMemo, useState } from 'react'
import { usePeticionVigente } from '../../hooks/usePeticionVigente'
import { Link, useNavigate, useParams } from 'react-router-dom'
import {
  platformApi,
  IndustryPreset,
  Module,
  OrgDependencies,
  OrgModule,
  PlatformBranch,
  PlatformOrg,
  PlatformUser,
  Plan,
  PlanUso,
  nombrePlan,
  UpsellResponse,
} from '../../api/platform'
import { toast } from '../../store/toastStore'
import { useImpersonationStore } from '../../store/impersonationStore'
import { alternarSuspension } from './suspenderOrg'
import { PlatformPageShell } from '../../components/platform/PlatformPageShell'
import { StatusBadge } from '../../components/platform/StatusBadge'
import { SideDrawer } from '../../components/platform/SideDrawer'
import { ConfirmModal } from '../../components/platform/ConfirmModal'
import { SeccionSuscripcion } from './org/SeccionSuscripcion'
import { PestanasSucursalesUsuarios } from './org/PestanasSucursalesUsuarios'
import { SeccionModulosDisponibles } from './org/SeccionModulosDisponibles'
import { DepsBlockedModal, SimpleConfirm } from './org/ConfirmacionesOrg'
import { card, sectionTitle, inputStyle, labelStyle, buttonPrimary, buttonSecondary, buttonDanger, tableHeadCell, tableCell } from './org/estilosDetalle'
import { errorDetailText } from '../../utils/errorDetail'
import { rotuloNoDisponible } from '../../utils/estadoModulos'
import { SelectorPerfilUi, PerfilEfectivoHint } from './SelectorPerfilUi'
import { TablaDesplazable } from '../../components/ui/TablaDesplazable'

type EditFormState = {
  name: string
  legal_name: string
  tax_id: string
  email: string
  phone: string
  address: string
  timezone: string
}

const EMPTY_EDIT: EditFormState = {
  name: '',
  legal_name: '',
  tax_id: '',
  email: '',
  phone: '',
  address: '',
  timezone: 'America/Mexico_City',
}

// Simple (non-typed) confirm modal — used for low-risk confirms (apply / reset preset).
export function PlatformOrgDetail() {
  const { orgId } = useParams<{ orgId: string }>()
  const id = Number(orgId)
  const navigate = useNavigate()

  const [org, setOrg] = useState<PlatformOrg | null>(null)
  const [modules, setModules] = useState<OrgModule[]>([])
  const [catalog, setCatalog] = useState<Module[]>([])
  const [users, setUsers] = useState<PlatformUser[]>([])
  const [branches, setBranches] = useState<PlatformBranch[]>([])
  const [presets, setPresets] = useState<IndustryPreset[]>([])
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState(false)

  // Upsell recommendations
  const [upsell, setUpsell] = useState<UpsellResponse | null>(null)
  const [plans, setPlans] = useState<Plan[]>([])
  const [planUso, setPlanUso] = useState<PlanUso | null>(null)
  const [planPendiente, setPlanPendiente] = useState<string | null>(null)
  // Apagar un módulo de una tienda viva (p. ej. `pos`) puede dejarla sin vender:
  // se confirma. Encenderlo sigue siendo un clic.
  const [moduloPorApagar, setModuloPorApagar] = useState<string | null>(null)
  const [cambiandoPlan, setCambiandoPlan] = useState(false)
  const [cambiandoPerfil, setCambiandoPerfil] = useState(false)
  const [upsellLoading, setUpsellLoading] = useState(false)


  // Module toggle busy
  const [togglingModule, setTogglingModule] = useState<string | null>(null)

  // Edit drawer
  const [editOpen, setEditOpen] = useState(false)
  const [editForm, setEditForm] = useState<EditFormState>(EMPTY_EDIT)
  const [savingEdit, setSavingEdit] = useState(false)

  // Preset section
  const [selectedPresetId, setSelectedPresetId] = useState<number | null>(null)
  const [applyingPreset, setApplyingPreset] = useState(false)
  const [applyTypedConfirm, setApplyTypedConfirm] = useState(false)
  const [applySimpleConfirm, setApplySimpleConfirm] = useState(false)
  const [resettingPreset, setResettingPreset] = useState(false)
  const [resetConfirmOpen, setResetConfirmOpen] = useState(false)

  // Danger zone — archive
  const [archiveOpen, setArchiveOpen] = useState(false)
  const [archiving, setArchiving] = useState(false)

  // Danger zone — delete
  const [deleteOpen, setDeleteOpen] = useState(false)
  const [deleteDeps, setDeleteDeps] = useState<OrgDependencies | null>(null)
  const [depsBlockedOpen, setDepsBlockedOpen] = useState(false)
  const [deleting, setDeleting] = useState(false)

  // Impersonation (preserved from prior version, moved to header secondary action).
  const [impersonateOpen, setImpersonateOpen] = useState(false)
  const [impersonateReason, setImpersonateReason] = useState('')
  const [impersonating, setImpersonating] = useState(false)
  const startImpersonation = useImpersonationStore((s) => s.start)

  const loadUpsell = async () => {
    setUpsellLoading(true)
    try {
      const data = await platformApi.getUpsellRecommendations(id)
      setUpsell(data)
    } catch {
      setUpsell(null)
    } finally {
      setUpsellLoading(false)
    }
  }

  // Pasar de una organización a otra (o recargar) a media carga: lo de la
  // organización anterior no se pinta encima de la nueva.
  const nuevoTurno = usePeticionVigente()
  const load = async () => {
    const vigente = nuevoTurno()
    setLoading(true)
    setLoadError(false)
    try {
      const [o, m, u, b, p, cat, pl, uso] = await Promise.all([
        platformApi.getOrg(id),
        platformApi.getOrgModules(id),
        platformApi.getUsers({ organization_id: id }),
        platformApi.getBranches(id),
        platformApi.getPresets(),
        platformApi.getModulesCatalog().catch(() => [] as Module[]),
        platformApi.getPlans().catch(() => [] as Plan[]),
        platformApi.getPlanUso(id).catch(() => null),
      ])
      if (!vigente()) return
      loadUpsell()
      setOrg(o)
      setModules(m)
      setUsers(u)
      setBranches(b)
      setPresets(p)
      setCatalog(cat)
      setPlans(pl)
      setPlanUso(uso)
      setEditForm({
        name: o.name || '',
        legal_name: o.legal_name || '',
        tax_id: o.tax_id || '',
        email: o.email || '',
        phone: o.phone || '',
        address: o.address || '',
        timezone: o.timezone || 'America/Mexico_City',
      })
      // Preselect current preset
      const current = p.find((pr: IndustryPreset) => pr.industry_type === o.industry_type)
      setSelectedPresetId(current?.id ?? (p[0]?.id ?? null))
    } catch (err: any) {
      if (!vigente()) return
      const status = err?.response?.status
      if (status !== 404) {
        toast.error(err?.response?.data?.detail || 'Error cargando la organización')
      }
      setLoadError(true)
    } finally {
      if (vigente()) setLoading(false)
    }
  }

  useEffect(() => { load() /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, [id])

  // ── Module catalog map for BETA/STABLE badges ───────────────────────────
  const catalogByKey = useMemo(() => {
    const m = new Map<string, Module>()
    catalog.forEach(c => m.set(c.key, c))
    return m
  }, [catalog])

  const enabledModules = useMemo(() => modules.filter(m => m.is_enabled).map(m => m.key), [modules])

  const selectedPreset = useMemo(
    () => presets.find(p => p.id === selectedPresetId) || null,
    [presets, selectedPresetId]
  )

  // Modules currently enabled but NOT in selected preset (will be deactivated)
  const willDeactivate = useMemo(() => {
    if (!selectedPreset) return []
    const presetSet = new Set(selectedPreset.modules)
    return enabledModules.filter(k => !presetSet.has(k))
  }, [enabledModules, selectedPreset])

  // ── Module toggle ──────────────────────────────────────────────────────
  const toggleModule = async (key: string, current: boolean) => {
    if (togglingModule) return
    if (current && moduloPorApagar !== key) { setModuloPorApagar(key); return }
    setModuloPorApagar(null)
    setTogglingModule(key)
    setModules(prev => prev.map(m => m.key === key ? { ...m, is_enabled: !current } : m))
    try {
      await platformApi.toggleModule(id, key, !current)
      toast.success(`Módulo ${key} ${!current ? 'activado' : 'desactivado'}`)
    } catch (err: any) {
      setModules(prev => prev.map(m => m.key === key ? { ...m, is_enabled: current } : m))
      toast.error(err?.response?.data?.detail || `No se pudo cambiar el módulo ${key}`)
    } finally {
      setTogglingModule(null)
    }
  }

  // ── Cambio de plan ─────────────────────────────────────────────────────
  const aplicarPlan = async (nuevo: string) => {
    setCambiandoPlan(true)
    try {
      await platformApi.updateOrg(id, { plan: nuevo })
      toast.success('Plan actualizado')
      setPlanPendiente(null)
      await load()
    } catch (err: any) {
      toast.error(err?.response?.data?.detail || 'No se pudo cambiar el plan')
    } finally {
      setCambiandoPlan(false)
    }
  }

  const onSelectPlan = (nuevo: string) => {
    const actual = org?.plan ?? 'FREE'
    if (nuevo === actual) return
    // Todo cambio de plan se confirma: subir también mueve la suscripción.
    setPlanPendiente(nuevo)
  }
  const idxPlan = (k: string | null | undefined) => plans.findIndex(p => p.clave === k)
  const sentidoPlan: 'baja' | 'sube' | 'cambia' = (() => {
    const a = idxPlan(org?.plan ?? 'FREE'), n = idxPlan(planPendiente)
    if (a < 0 || n < 0) return 'cambia'
    return n < a ? 'baja' : 'sube'
  })()
  const nombrePlan = (k: string | null) => plans.find(p => p.clave === k)?.nombre ?? k ?? ''

  // ── Perfil de interfaz (modo básico) ───────────────────────────────────
  // Solo cambia qué se MUESTRA; la tienda lo ve al recargar (vuelve a pedir /me/context).
  const aplicarPerfilUi = async (nuevo: string) => {
    if (nuevo === (org?.perfil_ui ?? 'auto')) return
    setCambiandoPerfil(true)
    try {
      await platformApi.updateOrg(id, { perfil_ui: nuevo })
      toast.success('Perfil de interfaz actualizado')
      await load()
    } catch (err: any) {
      toast.error(errorDetailText(err?.response?.data?.detail, 'No se pudo cambiar el perfil de interfaz'))
    } finally {
      setCambiandoPerfil(false)
    }
  }

  // ── Edit drawer save ───────────────────────────────────────────────────
  const handleSaveEdit = async () => {
    if (!editForm.name.trim()) {
      toast.error('El nombre es requerido')
      return
    }
    setSavingEdit(true)
    try {
      await platformApi.updateOrg(id, editForm)
      toast.success('Organización actualizada')
      setEditOpen(false)
      load()
    } catch (err: any) {
      toast.error(err?.response?.data?.detail || 'No se pudo actualizar')
    } finally {
      setSavingEdit(false)
    }
  }

  // ── Preset apply ───────────────────────────────────────────────────────
  const triggerApplyPreset = () => {
    if (!selectedPreset) {
      toast.warning('Selecciona un preset primero')
      return
    }
    if (willDeactivate.length > 0) setApplyTypedConfirm(true)
    else setApplySimpleConfirm(true)
  }

  const doApplyPreset = async () => {
    if (!selectedPreset || !org) return
    setApplyingPreset(true)
    try {
      // setIndustry first if it changed; backend apply-preset uses org.industry_type
      if (org.industry_type !== selectedPreset.industry_type) {
        await platformApi.setIndustry(id, selectedPreset.industry_type)
      }
      const res = await platformApi.applyPreset(id)
      toast.success(res?.message || `Preset "${selectedPreset.display_name}" aplicado`)
      setApplyTypedConfirm(false)
      setApplySimpleConfirm(false)
      load()
    } catch (err: any) {
      toast.error(err?.response?.data?.detail || 'No se pudo aplicar el preset')
    } finally {
      setApplyingPreset(false)
    }
  }

  const doResetPreset = async () => {
    setResettingPreset(true)
    try {
      const res = await platformApi.resetPreset(id)
      toast.success(res?.message || 'Preset reseteado')
      setResetConfirmOpen(false)
      load()
    } catch (err: any) {
      toast.error(err?.response?.data?.detail || 'No se pudo resetear el preset')
    } finally {
      setResettingPreset(false)
    }
  }

  // ── Archive / delete ───────────────────────────────────────────────────
  const doArchive = async () => {
    if (!org) return
    setArchiving(true)
    try {
      await platformApi.archiveOrg(id)
      toast.success(`Organización "${org.name}" archivada`)
      setArchiveOpen(false)
      load()
    } catch (err: any) {
      toast.error(err?.response?.data?.detail || 'No se pudo archivar')
    } finally {
      setArchiving(false)
    }
  }

  const openDelete = async () => {
    setDeleteDeps(null)
    try {
      const deps = await platformApi.getOrgDependencies(id)
      setDeleteDeps(deps)
      const blocking = (deps.branches ?? 0) + (deps.users ?? 0) > 0
      if (blocking) {
        setDepsBlockedOpen(true)
      } else {
        setDeleteOpen(true)
      }
    } catch {
      // If deps fetch fails, allow attempting; backend will validate.
      setDeleteOpen(true)
    }
  }

  const doDelete = async () => {
    if (!org) return
    setDeleting(true)
    try {
      // Sin force: el backend valida dependencias (igual que el borrado
      // desde la lista). El borrado en cascada no debe ser el default.
      await platformApi.deleteOrg(id)
      toast.success(`Organización "${org.name}" eliminada`)
      navigate('/platform/organizations')
    } catch (err: any) {
      toast.error(err?.response?.data?.detail || 'No se pudo eliminar')
    } finally {
      setDeleting(false)
    }
  }

  // ── Impersonation ──────────────────────────────────────────────────────
  const handleImpersonate = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!org) return
    if (impersonateReason.trim().length < 3) {
      toast.warning('Ingresa una razón (mínimo 3 caracteres)')
      return
    }
    setImpersonating(true)
    try {
      const res = await platformApi.impersonate(id, impersonateReason.trim())
      startImpersonation(id, org.name)
      toast.success(`Modo auditoría activado para ${org.name}`)
      setImpersonateOpen(false)
      setImpersonateReason('')
      navigate(res?.redirect_url && typeof res.redirect_url === 'string'
        ? res.redirect_url.replace('/command-center', '/hq/operations')
        : '/hq/operations')
    } catch (err: any) {
      toast.error(err?.response?.data?.detail || 'No se pudo iniciar el modo auditoría')
    } finally {
      setImpersonating(false)
    }
  }

  // ── Render guards ──────────────────────────────────────────────────────
  if (loading) {
    return (
      <div style={{
        background: 'var(--p-bg)', minHeight: '100vh',
        display: 'flex', alignItems: 'center', justifyContent: 'center',
        fontFamily: 'var(--font-sans)',
      }}>
        <div style={{ color: 'var(--p-muted)', fontSize: 13 }}>
          <i className="fa-solid fa-spinner fa-spin" style={{ marginRight: 8 }} />
          Cargando organización…
        </div>
      </div>
    )
  }

  if (loadError || !org) {
    return (
      <PlatformPageShell
        breadcrumb="Platform / Organizaciones"
        title="Organización"
        actions={
          <Link to="/platform/organizations" style={buttonSecondary}>
            <i className="fa-solid fa-arrow-left" /> Volver
          </Link>
        }
      >
        <div style={{ ...card, textAlign: 'center', padding: '3rem' }}>
          <p style={{ color: 'var(--p-muted)', marginBottom: 12 }}>
            {loadError ? 'Error cargando la organización' : 'Organización no encontrada'}
          </p>
          <button onClick={load} style={buttonPrimary}>
            <i className="fa-solid fa-rotate" /> Reintentar
          </button>
        </div>
      </PlatformPageShell>
    )
  }

  // ── Header counts ──────────────────────────────────────────────────────
  const counts = {
    branches: branches.length,
    users: users.length,
    activeModules: enabledModules.length,
  }

  const headerActions = (
    <>
      <Link to="/platform/organizations" style={buttonSecondary}>
        <i className="fa-solid fa-arrow-left" /> Volver
      </Link>
      <button onClick={() => setImpersonateOpen(true)} style={buttonSecondary} title="Modo auditoría — registra el acceso y navega al dashboard HQ">
        <i className="fa-solid fa-eye" /> Audit
      </button>
      {org.is_active && (
        <button
          onClick={async () => { if (await alternarSuspension(org)) load() }}
          style={org.status === 'SUSPENDED' ? buttonPrimary : buttonSecondary}
          title={org.status === 'SUSPENDED' ? 'Devuelve el acceso a la tienda' : 'Bloquea a toda la tienda hasta reactivarla'}
        >
          <i className={`fa-solid ${org.status === 'SUSPENDED' ? 'fa-circle-play' : 'fa-circle-pause'}`} />
          {org.status === 'SUSPENDED' ? ' Reactivar' : ' Suspender'}
        </button>
      )}
      <button onClick={() => setEditOpen(true)} style={buttonPrimary}>
        <i className="fa-solid fa-pen" /> Editar
      </button>
    </>
  )

  // ── Render ─────────────────────────────────────────────────────────────
  return (
    <PlatformPageShell
      breadcrumb={
        <>
          <Link to="/platform" style={{ color: 'inherit', textDecoration: 'none' }}>Platform</Link>
          {' / '}
          <Link to="/platform/organizations" style={{ color: 'inherit', textDecoration: 'none' }}>Organizaciones</Link>
          {' / '}
          <span style={{ color: 'var(--p-text)' }}>{org.name}</span>
        </>
      }
      title={org.name}
      actions={headerActions}
    >
      {/* ── Header card ───────────────────────────────────────────────── */}
      <div style={{ ...card, display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: 16 }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 12, flexWrap: 'wrap' }}>
          <span style={{
            background: 'rgba(190, 95, 47,0.12)',
            color: 'var(--p-purple)',
            padding: '4px 10px',
            borderRadius: 4,
            fontSize: 11,
            fontFamily: 'monospace',
            fontWeight: 600,
          }}>
            {org.industry_type || 'SIN INDUSTRIA'}
          </span>
          <span style={{
            background: 'rgba(184, 75, 20,0.12)',
            color: 'var(--p-teal)',
            padding: '4px 10px',
            borderRadius: 4,
            fontSize: 11,
            fontWeight: 600,
          }}>
            {nombrePlan(org.plan)}
          </span>
          {!org.is_active ? (
            <StatusBadge status="archived" />
          ) : org.status === 'SUSPENDED' ? (
            <StatusBadge status="beta" label="Suspendida" />
          ) : (
            <StatusBadge status="active" />
          )}
          <span style={{ fontSize: 12, color: 'var(--p-muted)' }}>
            <i className="fa-solid fa-calendar" style={{ marginRight: 6 }} />
            Creada {new Date(org.created_at).toLocaleDateString('es-MX', { year: 'numeric', month: 'short', day: '2-digit' })}
          </span>
          <span style={{ fontSize: 11, color: 'var(--p-hint)', fontFamily: 'monospace' }}>#{org.id}</span>
        </div>
        <div style={{ display: 'flex', gap: 18, flexWrap: 'wrap', fontSize: 12, color: 'var(--p-muted)' }}>
          <div><strong style={{ color: 'var(--p-text)' }}>{counts.branches}</strong> sucursales</div>
          <div><strong style={{ color: 'var(--p-text)' }}>{counts.users}</strong> usuarios</div>
          <div><strong style={{ color: 'var(--p-text)' }}>{counts.activeModules}</strong> módulos activos</div>
        </div>
      </div>

      {org.is_active && org.status === 'SUSPENDED' && (
        <div role="status" style={{ ...card, borderColor: 'var(--p-danger)', display: 'flex', gap: 12, alignItems: 'flex-start' }}>
          <i className="fa-solid fa-circle-pause" style={{ color: 'var(--p-danger)', marginTop: 3 }} />
          <div style={{ minWidth: 0, fontSize: 13 }}>
            <strong style={{ color: 'var(--p-text)' }}>
              Tienda suspendida{org.suspendida_en ? ` desde el ${new Date(org.suspendida_en).toLocaleDateString('es-MX', { day: 'numeric', month: 'long', year: 'numeric' })}` : ''}: su gente no puede entrar.
            </strong>
            <div style={{ color: 'var(--p-muted)', marginTop: 4 }}>
              Mensaje que ve la tienda: «{org.suspension_motivo || 'Tu cuenta está suspendida. Comunícate con Atlas para reactivarla.'}»
            </div>
          </div>
        </div>
      )}

      {/* ── Sección Plan y uso ────────────────────────────────────────── */}
      <section style={card}>
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 12, flexWrap: 'wrap', gap: 8 }}>
          <p style={sectionTitle}>Plan y uso</p>
          <select
            value={org.plan ?? 'FREE'}
            onChange={e => onSelectPlan(e.target.value)}
            disabled={cambiandoPlan || plans.length === 0}
            aria-label="Plan de la organización"
            style={{ ...inputStyle, width: 'auto', minWidth: 'min(220px, 100%)', maxWidth: '100%' }}
          >
            {plans.map(p => (
              <option key={p.clave} value={p.clave}>
                {`${p.nombre} · ${p.precio_desde ? 'desde ' : ''}$${p.precio_mxn.toLocaleString('es-MX')}/mes`}
              </option>
            ))}
          </select>
        </div>
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 12, flexWrap: 'wrap', gap: 8 }}>
          <span style={{ fontSize: 12, color: 'var(--p-muted)' }}>Perfil de interfaz</span>
          <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'flex-end', gap: 2 }}>
            <SelectorPerfilUi
              valor={org.perfil_ui}
              onCambio={aplicarPerfilUi}
              deshabilitado={cambiandoPerfil}
              estilo={{ ...inputStyle, width: 'auto', minWidth: 'min(220px, 100%)', maxWidth: '100%' }}
            />
            <PerfilEfectivoHint perfilUi={org.perfil_ui} plan={org.plan} />
          </div>
        </div>
        {!planUso ? (
          <p style={{ margin: 0, fontSize: 12, color: 'var(--p-muted)' }}>Sin datos de plan</p>
        ) : (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 6, fontSize: 13, color: 'var(--p-text)' }}>
            <div style={{ color: planUso.plan.max_usuarios != null && planUso.usuarios_activos > planUso.plan.max_usuarios ? 'var(--p-danger)' : undefined }}>
              Usuarios activos <strong>{planUso.usuarios_activos}</strong> de {planUso.plan.max_usuarios ?? 'sin tope'}
            </div>
            <div style={{ color: planUso.plan.max_sucursales_venta != null && planUso.sucursales_venta > planUso.plan.max_sucursales_venta ? 'var(--p-danger)' : undefined }}>
              Sucursales que venden <strong>{planUso.sucursales_venta}</strong> de {planUso.plan.max_sucursales_venta ?? 'sin tope'}
            </div>
            {planUso.plan.modulos_crecimiento.length > 0 && (() => {
              const sinConstruir = new Set(planUso.plan.modulos_no_disponibles ?? [])
              const ofrece = planUso.plan.modulos_crecimiento.filter(k => !sinConstruir.has(k))
              return (
                <div style={{ fontSize: 12, color: 'var(--p-muted)' }}>
                  El plan ofrece hoy: {ofrece.length > 0 ? ofrece.join(', ') : 'solo los módulos base'}
                  {sinConstruir.size > 0 && (
                    <> · Sin construir (no se ofrece ni se muestra a la tienda): {[...sinConstruir].join(', ')}</>
                  )}
                </div>
              )
            })()}
            {planUso.modulos_fuera_de_plan.length > 0 && (
              <div style={{ fontSize: 12, color: 'var(--p-muted)' }}>
                Fuera de plan (heredados, siguen activos): {planUso.modulos_fuera_de_plan.join(', ')}
              </div>
            )}
          </div>
        )}
      </section>

      {/* ── Sección Suscripción (cobro de la mensualidad, megaplan F3) ── */}
      <SeccionSuscripcion orgId={id} plans={plans} onPlanCambiado={load} />

      {/* ── Sección Módulos ───────────────────────────────────────────── */}
      <section style={card}>
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 12, flexWrap: 'wrap', gap: 8 }}>
          <p style={sectionTitle}>Módulos activos</p>
          <span style={{ fontSize: 11, color: 'var(--p-muted)' }}>
            {counts.activeModules} de {modules.length} habilitados
          </span>
        </div>
        {modules.length === 0 ? (
          <div style={{ textAlign: 'center', color: 'var(--p-muted)', padding: '2rem 0', fontSize: 13 }}>
            Sin módulos configurados
          </div>
        ) : (
          <div style={{
            display: 'grid',
            gridTemplateColumns: 'repeat(auto-fit, minmax(280px, 1fr))',
            gap: 12,
          }}>
            {modules.map(m => {
              const cat = catalogByKey.get(m.key)
              const moduleStatus = (cat?.status || m.status || '').toUpperCase()
              const isBeta = moduleStatus === 'BETA'
              const isStable = moduleStatus === 'STABLE'
              const busy = togglingModule === m.key
              // Sin construir: la tienda no lo ve aunque se encienda; aquí se marca.
              const sinConstruir = rotuloNoDisponible(m.key, m.estado)
              return (
                <div
                  key={m.key}
                  style={{
                    background: 'var(--p-surface-2)',
                    border: '1px solid var(--p-border)',
                    borderRadius: 4,
                    padding: '12px 14px',
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'space-between',
                    gap: 10,
                  }}
                  title={sinConstruir
                    ? `${sinConstruir}: se puede encender, pero la tienda no verá ninguna pantalla`
                    : isBeta ? 'Módulo en beta: úsalo bajo tu responsabilidad' : undefined}
                >
                  <div style={{ minWidth: 0, flex: 1 }}>
                    <div style={{ display: 'flex', alignItems: 'center', gap: 6, marginBottom: 4 }}>
                      <span style={{ fontSize: 13, fontWeight: 600, color: 'var(--p-text)' }}>
                        {cat?.name || m.name || m.key}
                      </span>
                      {sinConstruir && <StatusBadge status="inactive" label={sinConstruir} />}
                      {!sinConstruir && isBeta && <StatusBadge status="beta" />}
                      {!sinConstruir && isStable && <StatusBadge status="stable" />}
                      {!m.permitido_por_plan && !m.is_enabled && m.plan_minimo && (
                        <StatusBadge status="beta" label={`Requiere ${nombrePlan(m.plan_minimo)}`} />
                      )}
                      {!m.permitido_por_plan && !m.is_enabled && !m.plan_minimo && (
                        <StatusBadge status="beta" label="Fuera del preset" />
                      )}
                      {!m.permitido_por_plan && m.is_enabled && (
                        <StatusBadge status="archived" label="Fuera de plan" />
                      )}
                    </div>
                    <div style={{ fontSize: 11, color: 'var(--p-muted)', fontFamily: 'monospace' }}>
                      {m.key} · {m.scope}
                    </div>
                  </div>
                  <button
                    onClick={() => toggleModule(m.key, m.is_enabled)}
                    disabled={busy}
                    aria-label={`Toggle ${m.key}`}
                    style={{
                      position: 'relative',
                      width: 38,
                      height: 20,
                      borderRadius: 999,
                      border: 'none',
                      background: m.is_enabled ? 'var(--p-teal)' : 'var(--p-border)',
                      cursor: busy ? 'wait' : 'pointer',
                      transition: 'background 0.2s',
                      opacity: busy ? 0.6 : 1,
                      flexShrink: 0,
                    }}
                  >
                    <span style={{
                      position: 'absolute',
                      top: 2,
                      left: m.is_enabled ? 20 : 2,
                      width: 16,
                      height: 16,
                      borderRadius: '50%',
                      background: '#fff',
                      transition: 'left 0.2s',
                    }} />
                  </button>
                </div>
              )
            })}
          </div>
        )}
      </section>

      <SeccionModulosDisponibles id={id} upsell={upsell} upsellLoading={upsellLoading}
        onActivado={() => Promise.all([loadUpsell(), load()])} />

      {/* ── Sección Preset ────────────────────────────────────────────── */}
      <section style={card}>
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 12, flexWrap: 'wrap', gap: 8 }}>
          <p style={sectionTitle}>Preset de industria</p>
          <span style={{ fontSize: 11, color: 'var(--p-muted)' }}>
            Actual: <strong style={{ color: 'var(--p-text)' }}>{org.industry_type || '—'}</strong>
          </span>
        </div>

        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(min(220px, 100%), 1fr))', gap: 16, alignItems: 'start' }}>
          <div>
            <label style={labelStyle}>Seleccionar preset</label>
            <select
              value={selectedPresetId ?? ''}
              onChange={(e) => setSelectedPresetId(Number(e.target.value) || null)}
              style={inputStyle}
            >
              {presets.length === 0 && <option value="">Sin presets disponibles</option>}
              {presets.map(p => (
                <option key={p.id} value={p.id}>
                  {p.display_name} ({p.industry_type})
                </option>
              ))}
            </select>
            {selectedPreset?.description && (
              <p style={{ fontSize: 11, color: 'var(--p-muted)', margin: '8px 0 0' }}>
                {selectedPreset.description}
              </p>
            )}
          </div>

          <div>
            <label style={labelStyle}>Módulos que se activarán ({selectedPreset?.modules.length ?? 0})</label>
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6 }}>
              {(selectedPreset?.modules ?? []).map(k => {
                const cat = catalogByKey.get(k)
                const isBeta = (cat?.status || '').toUpperCase() === 'BETA'
                return (
                  <span
                    key={k}
                    style={{
                      background: 'rgba(196, 69, 5,0.10)',
                      color: 'var(--p-teal)',
                      border: '1px solid rgba(196, 69, 5,0.3)',
                      padding: '3px 8px',
                      borderRadius: 999,
                      fontSize: 11,
                      fontFamily: 'monospace',
                      display: 'inline-flex',
                      alignItems: 'center',
                      gap: 4,
                    }}
                  >
                    {k}
                    {isBeta && <i className="fa-solid fa-flask" style={{ fontSize: 9, color: 'var(--p-warning)' }} title="BETA" />}
                  </span>
                )
              })}
              {(selectedPreset?.modules.length ?? 0) === 0 && (
                <span style={{ color: 'var(--p-muted)', fontSize: 12 }}>Preset vacío</span>
              )}
            </div>
            {willDeactivate.length > 0 && (
              <div style={{
                marginTop: 12, padding: 10, borderRadius: 4,
                background: 'rgba(245,158,11,0.06)', border: '1px solid rgba(245,158,11,0.3)',
              }}>
                <p style={{ fontSize: 11, color: 'var(--p-warning)', fontWeight: 600, margin: '0 0 6px' }}>
                  <i className="fa-solid fa-triangle-exclamation" style={{ marginRight: 6 }} />
                  Módulos que se desactivarán ({willDeactivate.length}):
                </p>
                <div style={{ display: 'flex', flexWrap: 'wrap', gap: 4 }}>
                  {willDeactivate.map(k => (
                    <span key={k} style={{
                      fontFamily: 'monospace', fontSize: 11,
                      color: 'var(--p-warning)', background: 'rgba(245,158,11,0.10)',
                      border: '1px solid rgba(245,158,11,0.3)',
                      padding: '2px 6px', borderRadius: 4,
                    }}>{k}</span>
                  ))}
                </div>
              </div>
            )}
          </div>
        </div>

        <div style={{ display: 'flex', gap: 8, marginTop: 16, flexWrap: 'wrap' }}>
          <button
            onClick={triggerApplyPreset}
            disabled={!selectedPreset || applyingPreset}
            style={{ ...buttonPrimary, opacity: !selectedPreset || applyingPreset ? 0.5 : 1 }}
          >
            <i className="fa-solid fa-wand-magic-sparkles" />
            {applyingPreset ? 'Aplicando…' : 'Aplicar preset'}
          </button>
          <button
            onClick={() => setResetConfirmOpen(true)}
            style={buttonSecondary}
          >
            <i className="fa-solid fa-rotate-left" /> Reset preset
          </button>
        </div>
      </section>

      <PestanasSucursalesUsuarios id={id} branches={branches} users={users} />

      {/* ── Danger Zone ───────────────────────────────────────────────── */}
      <section style={{
        background: 'rgba(239,68,68,0.05)',
        border: '1px solid var(--p-danger)',
        borderRadius: 6,
        padding: '1rem 1.25rem',
      }}>
        <p style={{
          ...sectionTitle,
          color: 'var(--p-danger)',
          margin: '0 0 12px',
        }}>
          <i className="fa-solid fa-triangle-exclamation" style={{ marginRight: 8 }} />
          Zona peligrosa
        </p>

        <div style={{ display: 'grid', gridTemplateColumns: '1fr', gap: 12 }}>
          {/* Archive */}
          <div style={{
            display: 'flex', alignItems: 'center', justifyContent: 'space-between',
            gap: 12, padding: '10px 0', borderBottom: '1px solid rgba(239,68,68,0.15)',
          }}>
            <div style={{ flex: 1, minWidth: 0 }}>
              <div style={{ fontSize: 13, fontWeight: 600, color: 'var(--p-text)' }}>Archivar organización</div>
              <div style={{ fontSize: 12, color: 'var(--p-muted)', marginTop: 2 }}>
                Queda oculta por default y se puede restaurar después. No elimina datos.
              </div>
            </div>
            <button onClick={() => setArchiveOpen(true)} style={buttonDanger} disabled={!org.is_active}>
              <i className="fa-solid fa-box-archive" />
              {org.is_active ? 'Archivar' : 'Ya archivada'}
            </button>
          </div>

          {/* Delete */}
          <div style={{
            display: 'flex', alignItems: 'center', justifyContent: 'space-between',
            gap: 12, padding: '10px 0',
          }}>
            <div style={{ flex: 1, minWidth: 0 }}>
              <div style={{ fontSize: 13, fontWeight: 600, color: 'var(--p-text)' }}>Eliminar permanentemente</div>
              <div style={{ fontSize: 12, color: 'var(--p-muted)', marginTop: 2 }}>
                Borra la organización y todos sus datos asociados. <strong style={{ color: 'var(--p-danger)' }}>No reversible.</strong>
              </div>
            </div>
            <button onClick={openDelete} style={buttonDanger}>
              <i className="fa-solid fa-trash" /> Eliminar
            </button>
          </div>
        </div>
      </section>

      {/* ── Edit drawer ───────────────────────────────────────────────── */}
      <SideDrawer
        open={editOpen}
        title={`Editar ${org.name}`}
        onClose={() => setEditOpen(false)}
        onSave={handleSaveEdit}
        saving={savingEdit}
        saveLabel="Guardar"
      >
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(180px, 1fr))', gap: 12 }}>
          <div style={{ gridColumn: '1 / -1' }}>
            <label style={labelStyle}>Nombre comercial *</label>
            <input value={editForm.name} onChange={e => setEditForm({ ...editForm, name: e.target.value })} required style={inputStyle} />
          </div>
          <div>
            <label style={labelStyle}>Razón social</label>
            <input value={editForm.legal_name} onChange={e => setEditForm({ ...editForm, legal_name: e.target.value })} style={inputStyle} />
          </div>
          <div>
            <label style={labelStyle}>RFC</label>
            <input value={editForm.tax_id} onChange={e => setEditForm({ ...editForm, tax_id: e.target.value })} style={inputStyle} />
          </div>
          <div>
            <label style={labelStyle}>Email</label>
            <input type="email" value={editForm.email} onChange={e => setEditForm({ ...editForm, email: e.target.value })} style={inputStyle} />
          </div>
          <div>
            <label style={labelStyle}>Teléfono</label>
            <input value={editForm.phone} onChange={e => setEditForm({ ...editForm, phone: e.target.value })} style={inputStyle} />
          </div>
          <div style={{ gridColumn: '1 / -1' }}>
            <label style={labelStyle}>Dirección</label>
            <input value={editForm.address} onChange={e => setEditForm({ ...editForm, address: e.target.value })} style={inputStyle} />
          </div>
          <div>
            <label style={labelStyle}>Timezone</label>
            <input value={editForm.timezone} onChange={e => setEditForm({ ...editForm, timezone: e.target.value })} style={inputStyle} />
          </div>
        </div>
      </SideDrawer>

      {/* ── Apply preset confirms ─────────────────────────────────────── */}
      <SimpleConfirm
        open={planPendiente !== null}
        title={`${sentidoPlan === 'baja' ? 'Bajar' : sentidoPlan === 'sube' ? 'Subir' : 'Cambiar'} a ${nombrePlan(planPendiente)} — ${org?.name ?? ''}`}
        message={sentidoPlan === 'baja'
          ? 'No se apaga ningún módulo; solo cambian los topes para altas nuevas. Los módulos que el plan nuevo no cubre quedarán marcados como fuera de plan. Si tiene suscripción, su plan se mueve junto (el precio pactado no cambia).'
          : 'Cambian los topes de usuarios y sucursales y los módulos que el plan permite. Si tiene suscripción, su plan se mueve junto (el precio pactado no cambia).'}
        confirmLabel={cambiandoPlan ? 'Cambiando…' : 'Cambiar plan'}
        busy={cambiandoPlan}
        onClose={() => setPlanPendiente(null)}
        onConfirm={() => planPendiente && aplicarPlan(planPendiente)}
      />

      <SimpleConfirm
        open={moduloPorApagar !== null}
        title={`Apagar ${modules.find(m => m.key === moduloPorApagar)?.name ?? moduloPorApagar ?? ''} en ${org?.name ?? ''}`}
        message="La tienda deja de ver esta parte en cuanto recargue. Los datos no se borran y se puede volver a encender."
        confirmLabel={togglingModule ? 'Apagando…' : 'Apagar módulo'}
        busy={togglingModule !== null}
        onClose={() => setModuloPorApagar(null)}
        onConfirm={() => moduloPorApagar && toggleModule(moduloPorApagar, true)}
      />

      <SimpleConfirm
        open={applySimpleConfirm}
        title={`Aplicar preset "${selectedPreset?.display_name ?? ''}"`}
        message={
          <>
            Se habilitarán {selectedPreset?.modules.length ?? 0} módulos del preset
            <strong style={{ color: 'var(--p-text)' }}> {selectedPreset?.industry_type}</strong>.
            Ningún módulo activo será desactivado.
          </>
        }
        confirmLabel={applyingPreset ? 'Aplicando…' : 'Aplicar'}
        busy={applyingPreset}
        onClose={() => setApplySimpleConfirm(false)}
        onConfirm={doApplyPreset}
      />

      <ConfirmModal
        open={applyTypedConfirm}
        title="Aplicar preset y desactivar módulos"
        message={`Esta acción desactivará ${willDeactivate.length} módulo(s) actualmente habilitados que no están en el preset "${selectedPreset?.display_name ?? ''}": ${willDeactivate.join(', ')}. Para confirmar, escribe DESACTIVAR.`}
        resourceName="DESACTIVAR"
        destructive
        busy={applyingPreset}
        onClose={() => setApplyTypedConfirm(false)}
        onConfirm={doApplyPreset}
      />

      <SimpleConfirm
        open={resetConfirmOpen}
        title="Resetear preset"
        message={
          <>
            Esto limpiará <strong style={{ color: 'var(--p-text)' }}>industry_type</strong> y
            <strong style={{ color: 'var(--p-text)' }}> todos los módulos habilitados</strong> de
            <strong style={{ color: 'var(--p-text)' }}> {org.name}</strong>. El siguiente login del admin entrará al
            flujo de bienvenida.
          </>
        }
        confirmLabel={resettingPreset ? 'Reseteando…' : 'Confirmar reset'}
        destructive
        busy={resettingPreset}
        onClose={() => setResetConfirmOpen(false)}
        onConfirm={doResetPreset}
      />

      {/* ── Archive confirm (typed-name) ──────────────────────────────── */}
      <ConfirmModal
        open={archiveOpen}
        title={`Archivar ${org.name}`}
        message="La organización quedará oculta por default. No se eliminan datos y puede restaurarse después."
        resourceName={org.name}
        destructive
        busy={archiving}
        onClose={() => setArchiveOpen(false)}
        onConfirm={doArchive}
      />

      {/* ── Delete deps blocker ───────────────────────────────────────── */}
      <DepsBlockedModal
        open={depsBlockedOpen}
        orgName={org.name}
        deps={deleteDeps}
        canArchive={org.is_active}
        onArchive={() => { setDepsBlockedOpen(false); setArchiveOpen(true) }}
        onClose={() => setDepsBlockedOpen(false)}
      />

      {/* ── Delete confirm (typed-name) ───────────────────────────────── */}
      <ConfirmModal
        open={deleteOpen}
        title={`Eliminar ${org.name}`}
        message="Esta acción es permanente y no reversible. Se eliminará la organización y toda su configuración."
        resourceName={org.name}
        destructive
        busy={deleting}
        onClose={() => setDeleteOpen(false)}
        onConfirm={doDelete}
      />

      {/* ── Impersonation modal ───────────────────────────────────────── */}
      {impersonateOpen && (
        <div onClick={() => !impersonating && setImpersonateOpen(false)} style={{
          position: 'fixed', inset: 0, background: 'rgba(0,0,0,0.7)',
          zIndex: 1100, display: 'flex', alignItems: 'center', justifyContent: 'center',
        }}>
          <div onClick={e => e.stopPropagation()} style={{
            background: 'var(--p-surface)', border: '1px solid var(--p-cyan)',
            borderRadius: 6, padding: 20, width: 460, maxWidth: '90vw',
          }}>
            <h3 style={{ margin: 0, color: 'var(--p-text)', fontSize: '1rem', fontWeight: 600 }}>
              <i className="fa-solid fa-eye" style={{ color: 'var(--p-cyan)', marginRight: 8 }} />
              Modo auditoría — {org.name}
            </h3>
            <p style={{ color: 'var(--p-muted)', fontSize: '0.85rem', margin: '8px 0' }}>
              Esta acción queda registrada en <code style={{ background: 'var(--p-surface-2)', padding: '1px 4px', borderRadius: 3 }}>PlatformAuditLog</code>.
              Tu sesión sigue siendo SUPERADMIN; accedes a la org vía <code style={{ background: 'var(--p-surface-2)', padding: '1px 4px', borderRadius: 3 }}>X-Organization-ID</code>.
            </p>
            <form onSubmit={handleImpersonate}>
              <label style={labelStyle}>Razón (mínimo 3 caracteres) *</label>
              <input
                value={impersonateReason}
                onChange={(e) => setImpersonateReason(e.target.value)}
                required
                minLength={3}
                placeholder="Ej. Soporte ticket #1234"
                style={inputStyle}
              />
              <div style={{ display: 'flex', gap: 8, justifyContent: 'flex-end', marginTop: 16 }}>
                <button
                  type="button"
                  onClick={() => { setImpersonateOpen(false); setImpersonateReason('') }}
                  disabled={impersonating}
                  style={buttonSecondary}
                >
                  Cancelar
                </button>
                <button
                  type="submit"
                  disabled={impersonating}
                  style={{ ...buttonPrimary, background: 'var(--p-cyan)', opacity: impersonating ? 0.5 : 1 }}
                >
                  {impersonating ? 'Entrando…' : 'Entrar'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </PlatformPageShell>
  )
}
