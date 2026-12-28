import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { platformApi } from '../../api/platform'
import { suscripcionesApi, fechaCorta, num, type FilaCorte, type TableroCorte } from '../../api/suscripciones'
import { formatCurrency } from '../../utils/currency'
import { toast } from '../../store/toastStore'

const TONO: Record<FilaCorte['situacion'], { color: string; etiqueta: string }> = {
  por_suspender: { color: 'var(--p-danger)', etiqueta: 'Por suspender' },
  en_gracia: { color: 'var(--p-warning, #d97706)', etiqueta: 'En gracia' },
  en_prorroga: { color: 'var(--p-accent)', etiqueta: 'Con prórroga' },
  suspendida: { color: 'var(--p-muted)', etiqueta: 'Suspendida' },
}

const boton = (lleno: boolean, color = 'var(--p-danger)'): React.CSSProperties => ({
  minHeight: 40, padding: '0 14px', borderRadius: 6, fontSize: 13, fontWeight: 600, cursor: 'pointer',
  border: `1px solid ${color}`, background: lleno ? color : 'transparent', color: lleno ? '#fff' : color,
})

const rotulo: React.CSSProperties = {
  fontSize: 11, fontWeight: 600, textTransform: 'uppercase', letterSpacing: '0.04em', color: 'var(--p-muted)',
}

/** AAAA-MM-DD de hoy + n días, en la fecha local del navegador. */
export function fechaEnDias(n: number, base = new Date()): string {
  const d = new Date(base.getFullYear(), base.getMonth(), base.getDate() + n)
  const dos = (x: number) => String(x).padStart(2, '0')
  return `${d.getFullYear()}-${dos(d.getMonth() + 1)}-${dos(d.getDate())}`
}

function Cifra({ titulo, monto, pie, color }: { titulo: string; monto: string; pie: string; color?: string }) {
  return (
    <div style={{ border: '1px solid var(--p-border)', borderRadius: 6, padding: '10px 12px', minWidth: 0 }}>
      <div style={rotulo}>{titulo}</div>
      <div style={{ fontSize: 'clamp(17px, 5vw, 22px)', fontWeight: 300, color: color ?? 'var(--p-text)', fontVariantNumeric: 'tabular-nums', marginTop: 2, overflowWrap: 'anywhere' }}>
        {formatCurrency(num(monto))}
      </div>
      <div style={{ fontSize: 12, color: 'var(--p-muted)' }}>{pie}</div>
    </div>
  )
}

const tiendas = (n: number) => `${n} tienda${n === 1 ? '' : 's'}`

/**
 * Cobranza (fases 3 y 4): cuánto vence esta semana, cuánto está vencido y
 * cuánto deben las suspendidas; quién ya venció, cuántos días lleva y qué día
 * procede suspender. Suspender, dar prórroga y reactivar son un toque (la
 * tienda también se reactiva sola al registrar su pago). Pensado para el
 * teléfono: tarjetas, no tabla. `alCambiar` avisa a la pantalla para que
 * recargue su cartera.
 */
export function PanelCorte({ alCambiar }: { alCambiar?: () => void }) {
  const [datos, setDatos] = useState<TableroCorte | null>(null)
  const [ocupado, setOcupado] = useState<number | 'revisar' | null>(null)
  const [prorroga, setProrroga] = useState<{ org: number; hasta: string } | null>(null)

  const cargar = useCallback(() => {
    suscripcionesApi.corte().then(setDatos).catch(() => setDatos(null))
  }, [])
  useEffect(() => { cargar() }, [cargar])

  const tras = () => { cargar(); alCambiar?.() }

  const revisar = async () => {
    setOcupado('revisar')
    try {
      const r = await suscripcionesApi.revisarCorte()
      setDatos(r)
      toast.success(`Revisión lista: ${r.cargos_generados} cargo(s) nuevo(s), ${r.por_suspender} por suspender, ${r.suspendidas} suspendida(s).`)
      alCambiar?.()
    } catch (e: any) {
      toast.error(e?.response?.data?.detail || 'No se pudo correr la revisión')
    } finally { setOcupado(null) }
  }

  const suspender = async (f: FilaCorte) => {
    if (!window.confirm(`¿Suspender "${f.organizacion}" por adeudo? Nadie de la tienda podrá entrar hasta que pague o la reactives.\n\nVerán: «${f.motivo_sugerido ?? ''}»`)) return
    setOcupado(f.organization_id)
    try {
      await suscripcionesApi.suspenderPorAdeudo(f.organization_id)
      toast.success(`"${f.organizacion}" suspendida`)
      tras()
    } catch (e: any) {
      toast.error(e?.response?.data?.detail || 'No se pudo suspender')
    } finally { setOcupado(null) }
  }

  const reactivar = async (f: FilaCorte) => {
    if (!window.confirm(`¿Reactivar "${f.organizacion}" aunque siga con adeudo?`)) return
    setOcupado(f.organization_id)
    try {
      await platformApi.activateOrg(f.organization_id)
      toast.success(`"${f.organizacion}" reactivada`)
      tras()
    } catch (e: any) {
      toast.error(e?.response?.data?.detail || 'No se pudo reactivar')
    } finally { setOcupado(null) }
  }

  const guardarProrroga = async (f: FilaCorte, hasta: string | null) => {
    setOcupado(f.organization_id)
    try {
      await suscripcionesApi.darProrroga(f.organization_id, hasta)
      toast.success(hasta ? `"${f.organizacion}" tiene prórroga hasta el ${fechaCorta(hasta)}` : `Prórroga de "${f.organizacion}" retirada`)
      setProrroga(null)
      tras()
    } catch (e: any) {
      toast.error(e?.response?.data?.detail || 'No se pudo guardar la prórroga')
    } finally { setOcupado(null) }
  }

  if (!datos) return null
  const items = datos.items
  const r = datos.resumen
  const porVencer = datos.por_vencer ?? []
  const maxDias = datos.max_dias_prorroga ?? 60

  return (
    <section data-testid="panel-corte" style={{ background: 'var(--p-surface)', border: '1px solid var(--p-border)', borderRadius: 6, padding: 16 }}>
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12, flexWrap: 'wrap' }}>
        <div style={{ minWidth: 0 }}>
          <div style={{ fontSize: 14, fontWeight: 600, color: 'var(--p-text)' }}>Cobranza</div>
          <div style={{ fontSize: 12, color: 'var(--p-muted)', marginTop: 2 }}>
            {datos.dias_de_gracia} día(s) de gracia tras el vencimiento · {datos.suspension_automatica
              ? 'pasada la gracia la tienda se suspende sola'
              : 'pasada la gracia tú decides si se suspende'} · al registrar el pago se reactiva sola
          </div>
        </div>
        <button type="button" onClick={revisar} disabled={ocupado === 'revisar'} style={boton(false, 'var(--p-teal)')}>
          <i className="fa-solid fa-rotate" style={{ marginRight: 6 }} />
          {ocupado === 'revisar' ? 'Revisando…' : 'Revisar ahora'}
        </button>
      </div>

      {r && (
        <div data-testid="resumen-cobranza" style={{ display: 'grid', gap: 10, marginTop: 14, gridTemplateColumns: 'repeat(auto-fit, minmax(min(150px, 100%), 1fr))' }}>
          <Cifra titulo="Vence esta semana" monto={r.vence_esta_semana.monto} pie={tiendas(r.vence_esta_semana.tiendas)} />
          <Cifra titulo="Vencido" monto={r.vencido.monto} pie={tiendas(r.vencido.tiendas)}
                 color={r.vencido.tiendas > 0 ? 'var(--p-danger)' : undefined} />
          <Cifra titulo="Suspendidas" monto={r.suspendidas.monto} pie={tiendas(r.suspendidas.tiendas)} />
          <Cifra titulo="Cobrado este mes" monto={r.cobrado_este_mes} pie="pagos registrados" />
        </div>
      )}

      {porVencer.length > 0 && (
        <div data-testid="por-vencer" style={{ marginTop: 14 }}>
          <div style={rotulo}>Vence esta semana</div>
          <ul style={{ listStyle: 'none', margin: '6px 0 0', padding: 0 }}>
            {porVencer.map((p) => (
              <li key={p.organization_id} style={{ display: 'flex', justifyContent: 'space-between', gap: 10, padding: '8px 0', borderTop: '1px solid var(--p-border)', fontSize: 13 }}>
                <Link to={`/platform/organizations/${p.organization_id}`} style={{ color: 'var(--p-text)', textDecoration: 'none', minWidth: 0, overflowWrap: 'anywhere' }}>
                  {p.organizacion}
                </Link>
                <span style={{ color: 'var(--p-muted)', whiteSpace: 'nowrap', fontVariantNumeric: 'tabular-nums' }}>
                  {fechaCorta(p.vence_el)} · <span style={{ color: 'var(--p-text)' }}>{formatCurrency(num(p.importe))}</span>
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}

      {items.length === 0 ? (
        <p style={{ margin: '14px 0 0', fontSize: 13, color: 'var(--p-muted)' }}>
          Ninguna tienda con suscripción tiene adeudo vencido.
        </p>
      ) : (
        <ul style={{ listStyle: 'none', margin: '14px 0 0', padding: 0, display: 'grid', gap: 10, gridTemplateColumns: 'repeat(auto-fit, minmax(min(280px, 100%), 1fr))' }}>
          {items.map((f) => {
            const tono = TONO[f.situacion]
            const editando = prorroga?.org === f.organization_id
            // A una suspendida por otro motivo la prórroga no la reactiva: no se ofrece.
            const admiteProrroga = f.situacion !== 'suspendida' || f.suspension_origen === 'adeudo'
            return (
              <li key={f.organization_id} data-testid={`corte-${f.organization_id}`}
                  style={{ border: '1px solid var(--p-border)', borderLeft: `3px solid ${tono.color}`, borderRadius: 6, padding: 12, display: 'flex', flexDirection: 'column', gap: 8 }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', gap: 8, alignItems: 'baseline' }}>
                  <Link to={`/platform/organizations/${f.organization_id}`} style={{ color: 'var(--p-text)', fontWeight: 600, fontSize: 14, textDecoration: 'none', minWidth: 0, overflowWrap: 'anywhere' }}>
                    {f.organizacion}
                  </Link>
                  <span style={{ color: tono.color, fontSize: 11, fontWeight: 600, textTransform: 'uppercase', letterSpacing: '0.04em', whiteSpace: 'nowrap' }}>
                    {tono.etiqueta}
                  </span>
                </div>
                <div style={{ fontSize: 12, color: 'var(--p-muted)' }}>
                  Debe <strong style={{ color: 'var(--p-text)', fontWeight: 600, fontVariantNumeric: 'tabular-nums' }}>{formatCurrency(num(f.saldo_vencido))}</strong>
                  {' · '}venció el {fechaCorta(f.vencido_desde)} ({f.dias_atraso} día{f.dias_atraso === 1 ? '' : 's'})
                  {f.situacion === 'en_gracia' && <> · procede suspender el {fechaCorta(f.suspende_el)}</>}
                  {f.situacion === 'en_prorroga' && <> · prórroga hasta el {fechaCorta(f.prorroga_hasta)}</>}
                </div>
                {editando && (
                  <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center' }}>
                    <label style={{ fontSize: 12, color: 'var(--p-muted)', display: 'flex', flexDirection: 'column', gap: 4, flex: '1 1 150px' }}>
                      Tiene hasta el
                      <input type="date" value={prorroga.hasta} min={fechaEnDias(0)} max={fechaEnDias(maxDias)}
                             aria-label={`Prórroga de ${f.organizacion} hasta`}
                             onChange={(e) => setProrroga({ org: f.organization_id, hasta: e.target.value })}
                             style={{ minHeight: 40, padding: '0 10px', borderRadius: 6, border: '1px solid var(--p-border)', background: 'var(--p-surface-2)', color: 'var(--p-text)', fontSize: 14 }} />
                    </label>
                    <button type="button" style={boton(true, 'var(--p-teal)')} disabled={!prorroga.hasta || ocupado === f.organization_id}
                            onClick={() => guardarProrroga(f, prorroga.hasta)}>
                      Guardar prórroga
                    </button>
                    {f.prorroga_hasta && (
                      <button type="button" style={boton(false)} disabled={ocupado === f.organization_id} onClick={() => guardarProrroga(f, null)}>
                        Quitar
                      </button>
                    )}
                  </div>
                )}
                <div style={{ display: 'flex', justifyContent: 'flex-end', gap: 8, flexWrap: 'wrap' }}>
                  {admiteProrroga && (
                    <button type="button" style={boton(false, 'var(--p-muted)')} aria-expanded={editando}
                            onClick={() => setProrroga(editando ? null : { org: f.organization_id, hasta: f.prorroga_hasta ?? fechaEnDias(7) })}>
                      {editando ? 'Cancelar' : 'Prórroga'}
                    </button>
                  )}
                  {f.situacion === 'suspendida' ? (
                    <button type="button" style={boton(false, 'var(--p-teal)')} disabled={ocupado === f.organization_id} onClick={() => reactivar(f)}>
                      Reactivar
                    </button>
                  ) : (
                    <button type="button" style={boton(f.situacion === 'por_suspender')} disabled={ocupado === f.organization_id} onClick={() => suspender(f)}>
                      Suspender
                    </button>
                  )}
                </div>
              </li>
            )
          })}
        </ul>
      )}
    </section>
  )
}
