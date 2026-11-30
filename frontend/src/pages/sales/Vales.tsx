// frontend/src/pages/sales/Vales.tsx
import { useCallback, useEffect, useRef, useState, type FormEvent } from 'react'
import { valesApi, type FiltrosVales, type Vale } from '../../api/vales'
import { useAuthStore } from '../../store/authStore'
import { toast } from '../../store/toastStore'
import { DaxCard } from '../../components/ui/DaxCard'
import { Modal } from '../../components/ui/Modal'
import { TablaDesplazable } from '../../components/ui/TablaDesplazable'
import { Badge } from '../../components/ui/Badge'
import { Spinner } from '../../components/ui/Spinner'
import { CabeceraPagina } from '../../components/ui/CabeceraPagina'
import { BarraFiltros, ParFechas } from '../../components/ui/BarraFiltros'
import { ListaTarjetas } from '../../components/ui/ListaTarjetas'
import { TarjetaFila } from '../../components/ui/TarjetaFila'
import { useEsTelefono } from '../../hooks/useIsMobile'
import { useSucursalesVendibles } from '../../hooks/useSucursalesVendibles'
import { esRolHq } from '../../utils/rolesHq'
import { formatCurrency } from '../../utils/currency'
import { errorDetailText } from '../../utils/errorDetail'

/**
 * Vales de tienda (`/vales`, 2026-11-29). El vale nace en una devolución y se
 * cobra en el POS; aquí la gerencia los consulta y el administrador o el dueño
 * los cancela. Reglas del backend (`app/routers/vales.py`): la caja no ve la
 * lista (403) y cancelar es `require_admin_or_owner`. La lista es de toda la
 * organización (el vale se cobra en cualquier sucursal); el selector solo
 * filtra por la sucursal que lo emitió. Solo tokens `dax-*` (coloresPorTokens).
 */

const TOPE = 200
type Estado = Vale['status']
const ESTADOS: Record<Estado, string> = { ACTIVO: 'Con saldo', AGOTADO: 'Agotado', CANCELADO: 'Cancelado' }
const MOVIMIENTOS: Record<string, string> = {
  EMISION: 'Emisión', USO: 'Cobro en venta', RESTITUCION: 'Regresó (venta cancelada)', CANCELACION: 'Cancelación',
}
const varianteEstado = (s: Estado): 'green' | 'red' | 'slate' => (s === 'ACTIVO' ? 'green' : s === 'CANCELADO' ? 'red' : 'slate')
const badgeEstado = (s: Estado) => <Badge variant={varianteEstado(s)}>{ESTADOS[s] ?? s}</Badge>
const fecha = (iso?: string) => (iso ? new Date(iso).toLocaleDateString('es-MX', { day: '2-digit', month: 'short', year: 'numeric' }) : '—')
const fechaHora = (iso?: string) => (iso ? new Date(iso).toLocaleString('es-MX', { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' }) : '—')
const detalle = (err: unknown, respaldo: string) =>
  errorDetailText((err as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail, respaldo)

interface Aplicados { estado: Estado | ''; q: string; desde: string; hasta: string; sucursal: number | '' }

const parametros = (f: Aplicados, skip = 0): FiltrosVales => ({
  ...(f.estado ? { estado: f.estado } : {}),
  ...(f.q ? { q: f.q } : {}),
  ...(f.desde ? { start_date: f.desde } : {}),
  ...(f.hasta ? { end_date: f.hasta } : {}),
  ...(f.sucursal !== '' ? { branch_id: f.sucursal } : {}),
  ...(skip ? { skip } : {}),
  limit: TOPE,
})

export function Vales() {
  const role = useAuthStore((s) => s.user?.role)
  const puedeCancelar = esRolHq(role)
  const esTelefono = useEsTelefono()
  const sucursales = useSucursalesVendibles(esRolHq(role))
  const conSucursales = sucursales.length > 1
  // El gerente recibe toda la organización: la columna le dice quién lo emitió.
  const muestraSucursal = conSucursales || role === 'GERENTE'

  // Lo que se escribe y lo que ya se pidió van aparte: el texto y las fechas
  // se aplican con «Buscar»; el estado y la sucursal, al elegirlos.
  const [texto, setTexto] = useState('')
  const [desde, setDesde] = useState('')
  const [hasta, setHasta] = useState('')
  const [filtros, setFiltros] = useState<Aplicados>({ estado: 'ACTIVO', q: '', desde: '', hasta: '', sucursal: '' })

  const [items, setItems] = useState<Vale[]>([])
  const [total, setTotal] = useState(0)
  const [cargando, setCargando] = useState(true)
  const [cargandoMas, setCargandoMas] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const pedido = useRef(0)

  const [abierto, setAbierto] = useState<Vale | null>(null)
  const [movs, setMovs] = useState<NonNullable<Vale['movimientos']> | null>(null)
  const [errorMovs, setErrorMovs] = useState<string | null>(null)
  const [aCancelar, setACancelar] = useState<Vale | null>(null)
  const [cancelando, setCancelando] = useState(false)
  const [errorCancelar, setErrorCancelar] = useState<string | null>(null)

  const cargar = useCallback(async (f: Aplicados) => {
    const mio = ++pedido.current
    setCargando(true)
    setError(null)
    try {
      const data = await valesApi.listar(parametros(f))
      if (mio !== pedido.current) return
      setItems(data.items)
      setTotal(data.total)
    } catch (err) {
      if (mio !== pedido.current) return
      // Un fallo no se disfraza de "sin vales".
      setItems([]); setTotal(0)
      setError(detalle(err, 'No se pudieron cargar los vales. Vuelve a intentar en unos segundos.'))
    } finally {
      if (mio === pedido.current) setCargando(false)
    }
  }, [])

  useEffect(() => { cargar(filtros) }, [cargar, filtros])

  const cargarMas = async () => {
    const mio = pedido.current
    setCargandoMas(true)
    try {
      const data = await valesApi.listar(parametros(filtros, items.length))
      if (mio !== pedido.current) return
      setItems((prev) => [...prev, ...data.items])
      setTotal(data.total)
    } catch (err) {
      toast.error(detalle(err, 'No se pudieron cargar más vales.'))
    } finally { setCargandoMas(false) }
  }

  const buscar = (e?: FormEvent) => {
    e?.preventDefault()
    if (desde && hasta && desde > hasta) { toast.error('La fecha inicial no puede ser mayor que la final.'); return }
    setFiltros((f) => ({ ...f, q: texto.trim(), desde, hasta }))
  }

  const abrir = async (v: Vale) => {
    setAbierto(v); setMovs(null); setErrorMovs(null)
    try {
      const d = await valesApi.consultar(v.code)
      setMovs(d.movimientos ?? [])
    } catch (err) {
      setErrorMovs(detalle(err, 'No se pudieron cargar los movimientos del vale.'))
    }
  }

  const pedirCancelar = (v: Vale) => { setACancelar(v); setErrorCancelar(null) }

  const confirmarCancelar = async () => {
    if (!aCancelar) return
    setCancelando(true)
    setErrorCancelar(null)
    try {
      const nuevo = await valesApi.cancelar(aCancelar.id)
      setItems((prev) => prev.map((v) => (v.id === nuevo.id ? { ...v, ...nuevo } : v)))
      if (abierto?.id === nuevo.id) { setAbierto(null) }
      setACancelar(null)
      toast.success(`Vale ${nuevo.code} cancelado`)
    } catch (err) {
      setErrorCancelar(detalle(err, 'No se pudo cancelar el vale.'))
    } finally { setCancelando(false) }
  }

  const cancelable = (v: Vale) => puedeCancelar && v.status === 'ACTIVO'
  const sucursalDe = (v: Vale) => v.branch_name ?? '—'
  const textoVacio = filtros.q || filtros.desde || filtros.hasta || filtros.estado || filtros.sucursal !== ''
    ? 'Ningún vale coincide con los filtros' : 'Todavía no hay vales'

  const mensajeError = error && (
    <div role="alert" className="p-8 text-center space-y-3">
      <p className="text-sm text-dax-danger">{error}</p>
      <button type="button" onClick={() => { cargar(filtros) }} className="dax-btn-secondary text-xs">
        <i className="fa-solid fa-rotate-right" aria-hidden="true" /> Reintentar
      </button>
    </div>
  )

  const botonCancelar = (v: Vale, chico = true) => (
    <button
      type="button"
      onClick={() => pedirCancelar(v)}
      className={`dax-btn-danger ${chico ? 'text-xs' : 'flex-1 justify-center'}`}
      aria-label={`Cancelar vale ${v.code}`}
    >
      <i className="fa-solid fa-ban" aria-hidden="true" /> Cancelar
    </button>
  )

  return (
    <div className="space-y-5">
      <CabeceraPagina
        titulo={<h1 className="dax-titulo-pagina">Vales</h1>}
        descripcion="Saldo a favor que se entrega al devolver y se cobra en caja."
        acciones={
          <button type="button" onClick={() => { cargar(filtros) }} className="dax-btn-secondary text-xs">
            <i className="fa-solid fa-rotate-right" aria-hidden="true" /> Actualizar
          </button>
        }
      />

      <form onSubmit={buscar}>
        <BarraFiltros accion={<button type="submit" className="dax-btn-primary text-xs">Buscar</button>}>
          <input
            type="search"
            aria-label="Buscar por código o cliente"
            placeholder="Código o cliente"
            value={texto}
            onChange={(e) => setTexto(e.target.value)}
            className="dax-input w-56 text-xs"
          />
          <select
            aria-label="Estado"
            value={filtros.estado}
            onChange={(e) => setFiltros((f) => ({ ...f, estado: e.target.value as Estado | '' }))}
            className="dax-input w-36 text-xs"
          >
            <option value="">Todos los estados</option>
            {(Object.keys(ESTADOS) as Estado[]).map((s) => <option key={s} value={s}>{ESTADOS[s]}</option>)}
          </select>
          {conSucursales && (
            <select
              aria-label="Sucursal que lo emitió"
              value={filtros.sucursal}
              onChange={(e) => setFiltros((f) => ({ ...f, sucursal: e.target.value ? Number(e.target.value) : '' }))}
              className="dax-input w-44 text-xs"
            >
              <option value="">Todas las sucursales</option>
              {sucursales.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
            </select>
          )}
          <ParFechas>
            <input type="date" aria-label="Emitido desde" value={desde} onChange={(e) => setDesde(e.target.value)} className="dax-input w-36 text-xs" />
            <input type="date" aria-label="Emitido hasta" value={hasta} onChange={(e) => setHasta(e.target.value)} className="dax-input w-36 text-xs" />
          </ParFechas>
        </BarraFiltros>
      </form>

      {esTelefono ? (
        error && !cargando ? <DaxCard padding={false}>{mensajeError}</DaxCard> : (
          <ListaTarjetas cargando={cargando} vacio={items.length === 0} textoVacio={textoVacio}>
            {items.map((v) => (
              <TarjetaFila
                key={v.id}
                titulo={<span className="font-mono">{v.code}</span>}
                subtitulo={[v.customer_name || 'Sin cliente', fecha(v.created_at), muestraSucursal ? sucursalDe(v) : null].filter(Boolean).join(' · ')}
                importe={formatCurrency(v.balance)}
                estado={badgeEstado(v.status)}
                datos={[{ etiqueta: 'Monto original', valor: formatCurrency(v.initial_amount) }]}
                onClick={() => abrir(v)}
                acciones={
                  <>
                    <button type="button" onClick={() => abrir(v)} className="dax-btn-secondary text-xs">
                      <i className="fa-solid fa-eye" aria-hidden="true" /> Ver movimientos
                    </button>
                    {cancelable(v) && botonCancelar(v)}
                  </>
                }
              />
            ))}
          </ListaTarjetas>
        )
      ) : (
        <DaxCard padding={false}>
          {cargando ? <Spinner text="Cargando..." /> : error ? mensajeError : items.length === 0 ? (
            <div className="p-12 text-center text-dax-faint">{textoVacio}</div>
          ) : (
            <TablaDesplazable sangrado={false}>
              <table className="dax-table w-full">
                <thead>
                  <tr>
                    <th>Código</th>
                    <th>Cliente</th>
                    <th className="text-right">Monto original</th>
                    <th className="text-right">Saldo</th>
                    <th>Estado</th>
                    {muestraSucursal && <th>Sucursal</th>}
                    <th>Emitido</th>
                    <th></th>
                  </tr>
                </thead>
                <tbody>
                  {items.map((v) => (
                    <tr key={v.id}>
                      <td className="font-mono text-dax-accent-text text-xs whitespace-nowrap">{v.code}</td>
                      <td className="text-sm text-dax-text">{v.customer_name || <span className="text-dax-faint">Sin cliente</span>}</td>
                      <td className="text-right text-sm text-dax-muted whitespace-nowrap">{formatCurrency(v.initial_amount)}</td>
                      <td className="text-right text-sm font-medium text-dax-text whitespace-nowrap">{formatCurrency(v.balance)}</td>
                      <td>{badgeEstado(v.status)}</td>
                      {muestraSucursal && <td className="text-xs text-dax-muted">{sucursalDe(v)}</td>}
                      <td className="text-xs text-dax-muted whitespace-nowrap">{fecha(v.created_at)}</td>
                      <td className="whitespace-nowrap">
                        <button
                          type="button"
                          onClick={() => abrir(v)}
                          className="dax-btn-ghost dax-btn-icon !p-0 w-8 h-8 justify-center text-xs"
                          aria-label={`Ver movimientos de ${v.code}`}
                        >
                          <i className="fa-solid fa-eye" aria-hidden="true" />
                        </button>
                        {cancelable(v) && (
                          <button
                            type="button"
                            onClick={() => pedirCancelar(v)}
                            className="dax-btn-ghost dax-btn-icon !p-0 w-8 h-8 justify-center text-xs text-dax-danger"
                            aria-label={`Cancelar vale ${v.code}`}
                          >
                            <i className="fa-solid fa-ban" aria-hidden="true" />
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </TablaDesplazable>
          )}
        </DaxCard>
      )}

      {!cargando && !error && items.length < total && (
        <div className="flex items-center justify-center gap-3 text-xs text-dax-muted">
          <span>Mostrando {items.length} de {total}</span>
          <button type="button" onClick={cargarMas} disabled={cargandoMas} className="dax-btn-secondary text-xs">
            {cargandoMas ? <i className="fa-solid fa-spinner fa-spin" aria-hidden="true" /> : 'Cargar más'}
          </button>
        </div>
      )}

      {/* Detalle con los movimientos (GET /vales/{código}). */}
      {abierto && (
        <Modal
          open
          onClose={() => setAbierto(null)}
          size="md"
          title={`Vale ${abierto.code}`}
          footer={cancelable(abierto) ? botonCancelar(abierto, false) : undefined}
        >
          <div className="space-y-2 text-sm mb-4">
            <div className="flex justify-between"><span className="text-dax-muted">Cliente</span><span>{abierto.customer_name || 'Sin cliente'}</span></div>
            <div className="flex justify-between"><span className="text-dax-muted">Monto original</span><span>{formatCurrency(abierto.initial_amount)}</span></div>
            <div className="flex justify-between"><span className="text-dax-muted">Saldo</span><span className="font-medium text-dax-text">{formatCurrency(abierto.balance)}</span></div>
            <div className="flex justify-between"><span className="text-dax-muted">Estado</span>{badgeEstado(abierto.status)}</div>
            <div className="flex justify-between"><span className="text-dax-muted">Emitido</span><span>{fecha(abierto.created_at)}{abierto.branch_name ? ` · ${abierto.branch_name}` : ''}</span></div>
          </div>
          <div className="border-t border-dax-border-dim pt-4">
            <p className="text-[10px] font-bold text-dax-muted uppercase tracking-widest mb-2">Movimientos</p>
            {errorMovs ? (
              <p role="alert" className="text-sm text-dax-danger">{errorMovs}</p>
            ) : movs === null ? (
              <Spinner text="Cargando..." />
            ) : movs.length === 0 ? (
              <p className="text-sm text-dax-faint">Sin movimientos</p>
            ) : (
              <ul className="space-y-1.5 text-sm">
                {movs.map((m, i) => (
                  <li key={i} className="flex justify-between gap-3">
                    <span>
                      <span className="text-dax-text">{MOVIMIENTOS[m.kind] ?? m.kind}</span>
                      <span className="block text-xs text-dax-muted">{fechaHora(m.created_at)}</span>
                    </span>
                    <span className={`tabular-nums whitespace-nowrap ${m.kind === 'USO' || m.kind === 'CANCELACION' ? 'text-dax-danger' : 'text-dax-text'}`}>
                      {m.kind === 'USO' || m.kind === 'CANCELACION' ? '−' : '+'}{formatCurrency(m.amount)}
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </Modal>
      )}

      {/* Confirmación de la cancelación. El endpoint no pide motivo. */}
      {aCancelar && (
        <Modal
          open
          onClose={() => { if (!cancelando) setACancelar(null) }}
          size="sm"
          title={<span><i className="fa-solid fa-circle-exclamation mr-2 text-dax-danger" aria-hidden="true" />Cancelar vale</span>}
          footer={
            <>
              <button type="button" onClick={() => setACancelar(null)} className="dax-btn-secondary flex-1" disabled={cancelando}>
                No, conservarlo
              </button>
              <button type="button" onClick={confirmarCancelar} className="dax-btn-danger flex-1 justify-center" disabled={cancelando}>
                {cancelando ? <i className="fa-solid fa-spinner fa-spin" aria-hidden="true" /> : <><i className="fa-solid fa-ban" aria-hidden="true" /> Sí, cancelar</>}
              </button>
            </>
          }
        >
          <p className="text-sm text-dax-text">
            El vale <span className="font-mono text-dax-accent-text">{aCancelar.code}</span>
            {aCancelar.customer_name ? ` de ${aCancelar.customer_name}` : ''} pierde su saldo de{' '}
            <strong>{formatCurrency(aCancelar.balance)}</strong> y ya no se podrá cobrar en caja. No se puede deshacer.
          </p>
          {errorCancelar && <p role="alert" className="mt-3 text-sm text-dax-danger">{errorCancelar}</p>}
        </Modal>
      )}
    </div>
  )
}
