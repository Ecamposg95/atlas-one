// frontend/src/pages/sales/SalesHistory.tsx
import { useEffect, useState, useCallback, useMemo, useRef } from 'react'
import { salesApi, type ResumenProducto, type SalesStats } from '../../api/sales'
import { printerApi } from '../../api/printer'
import { usePOSStore } from '../../store/posStore'
import { useAuthStore } from '../../store/authStore'
import { useEnabledModulesStore } from '../../store/enabledModulesStore'
import { DaxCard } from '../../components/ui/DaxCard'
import { Modal } from '../../components/ui/Modal'
import { TablaDesplazable } from '../../components/ui/TablaDesplazable'
import { Spinner } from '../../components/ui/Spinner'
import { Badge } from '../../components/ui/Badge'
import { KpiCard } from '../../components/ui/KpiCard'
import { TarjetaFila } from '../../components/ui/TarjetaFila'
import { ListaTarjetas } from '../../components/ui/ListaTarjetas'
import { BarraFiltros, ParFechas } from '../../components/ui/BarraFiltros'
import { CabeceraPagina } from '../../components/ui/CabeceraPagina'
import { useEsTelefono } from '../../hooks/useIsMobile'
import { useSucursalesVendibles } from '../../hooks/useSucursalesVendibles'
import { esRolCaja } from '../../utils/rolesCaja'
import { esRolHq } from '../../utils/rolesHq'
import type { SalesDocument } from '../../types/sales'
import { saleLabel } from '../../types/sales'
import { ReturnModal } from '../../components/pos/modals/ReturnModal'
import { ReprintPinModal } from '../../components/pos/modals/ReprintPinModal'
import { TicketWhatsappModal } from '../../components/pos/modals/TicketWhatsappModal'
import { formatCurrency } from '../../utils/currency'
import { toast } from '../../store/toastStore'
import { errorDetailText } from '../../utils/errorDetail'
import { mensajeReimpresion, pinBloqueado, pinIncorrecto, requierePin } from '../../utils/reimpresion'
import { formatPct } from '../pos/cardSurcharge'
import { FiltroProducto, type ProductoFiltrado } from './FiltroProducto'
import { desgloseDevolucion } from './desgloseDevolucion'
import { PRESETS, presetActivo, rangoPreset, type ClavePreset, type Rango } from '../reports/presetsReportes'

/**
 * Ventas (`/sales`). Una sola pantalla para todos los roles (Fase 3 del admin,
 * spec 2026-10-23 §4.1): cajera y gerente ven su sucursal (el backend la
 * impone); administrador y dueño ven toda la organización y, con más de una
 * sucursal que vende, un selector. Sustituye a `pages/hq/HQSalesLog.tsx`.
 * Solo tokens `dax-*` (coloresPorTokens.test.ts, LIMPIOS).
 */

const STATUS_LABELS: Record<string, string> = {
  PAID:             'Pagado',
  CANCELLED:        'Cancelado',
  REFUNDED_PARTIAL: 'Dev. parcial',
  REFUNDED_TOTAL:   'Dev. total',
  PENDING:          'Pendiente',
  DRAFT:            'Borrador',
}

const METHOD_LABELS: Record<string, string> = {
  CASH:         'Efectivo',
  CARD:         'Tarjeta',
  TRANSFER:     'Transferencia',
  STORE_CREDIT: 'Crédito tienda',
  CHECK:        'Cheque',
  OTHER:        'Otro',
  MIXED:        'Mixto',
}

// Por defecto solo ventas realizadas (PAID, REFUNDED_*) y CANCELLED: PENDING y
// DRAFT son créditos abiertos / borradores que confunden a la cajera ("¿vendí o no?").
const ESTADOS_CERRADOS = 'PAID,REFUNDED_PARTIAL,REFUNDED_TOTAL,CANCELLED'
const LIMIT = 100

// Formatos de la fila: los comparten la tabla (escritorio) y la tarjeta (teléfono).
const fechaVenta = (s: SalesDocument) =>
  new Date(s.created_at).toLocaleString('es-MX', { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' })
const clienteVenta = (s: SalesDocument) =>
  s.customer_name ?? <span className="text-dax-faint italic">Público general</span>
const pagosVenta = (s: SalesDocument) =>
  s.payments?.map((p, i) => (
    <span key={i} className="dax-badge dax-badge-slate mr-1">{METHOD_LABELS[p.method] ?? p.method}</span>
  ))
const sePuedeDevolver = (s: SalesDocument) => s.status === 'PAID' || s.status === 'REFUNDED_PARTIAL'
// Estados reales del backend: PAID / CANCELLED / REFUNDED_* / PENDING / DRAFT
const statusVariant = (s: string): 'green' | 'red' | 'blue' | 'yellow' =>
  s === 'PAID' ? 'green' : s === 'CANCELLED' ? 'red' : s.startsWith('REFUNDED') ? 'blue' : 'yellow'
const badgeEstado = (s: SalesDocument) => <Badge variant={statusVariant(s.status)}>{STATUS_LABELS[s.status] ?? s.status}</Badge>

export function SalesHistory() {
  const printerName = usePOSStore((s) => s.printerName)
  const rol = useAuthStore((s) => s.user?.role)
  const esHq = esRolHq(rol)
  // La cajera ve las ventas de su sucursal dentro del plazo de la tienda, sin totales
  // (el backend lo impone). Con plazo 0 solo ve hoy y no hay fechas que elegir.
  const esCajera = esRolCaja(rol)
  const diasCaja = useEnabledModulesStore((s) => s.diasVentasCaja)
  const cajaConPasadas = esCajera && diasCaja > 0
  const cajaSoloHoy = esCajera && diasCaja === 0
  // Primer día que la caja puede consultar (el servidor recorta igual).
  const minCaja = useMemo(() => {
    const d = new Date(`${rangoPreset('hoy').inicio}T12:00:00`)
    d.setDate(d.getDate() - diasCaja)
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
  }, [diasCaja])
  const textoSinVentasBase = cajaSoloHoy ? 'Sin ventas hoy' : 'Sin ventas en este periodo'
  const esTelefono = useEsTelefono()
  // Solo los roles de oficina piden la lista; el selector sale con más de una sucursal que vende.
  const sucursales = useSucursalesVendibles(esHq)
  const conSucursales = esHq && sucursales.length > 1
  const [sucursal, setSucursal] = useState<number | ''>('')

  const [sales, setSales] = useState<SalesDocument[]>([])
  const [stats, setStats] = useState<SalesStats | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  // Contador de peticiones: una respuesta vieja (otro periodo o sucursal) no pisa a la nueva.
  const reqId = useRef(0)
  // Arranca en Hoy, como la pantalla HQ que sustituye.
  const [rango, setRango] = useState<Rango>(() => rangoPreset('hoy'))
  const [desde, setDesde] = useState(rango.inicio)
  const [hasta, setHasta] = useState(rango.fin)
  // En el día 1 del mes «Este mes» y «Hoy» son el mismo rango: se recuerda cuál se pulsó.
  const [presetElegido, setPresetElegido] = useState<ClavePreset | null>('hoy')
  const [page, setPage] = useState(0)
  const [total, setTotal] = useState(0)
  const [busqueda, setBusqueda] = useState('')
  // La caja busca en el servidor (folio, cliente o producto) sobre todo su plazo;
  // se espera a que deje de teclear.
  const [busquedaServidor, setBusquedaServidor] = useState('')
  useEffect(() => {
    if (!esCajera) return
    const t = setTimeout(() => { setBusquedaServidor(busqueda.trim()); setPage(0) }, 350)
    return () => clearTimeout(t)
  }, [busqueda, esCajera])
  // HQ veía PENDING/DRAFT por defecto (HQSalesLog); la cajera no (SalesHistory). Cada rol conserva su costumbre.
  // Producto vendido: deja solo los tickets que lo llevan; se combina con fechas y sucursal.
  const [producto, setProducto] = useState<ProductoFiltrado | null>(null)
  const [resumenProducto, setResumenProducto] = useState<ResumenProducto | null>(null)
  const textoSinVentas = producto ? `Sin ventas de ${producto.nombre} en este periodo` : textoSinVentasBase
  const [includeOpenStates, setIncludeOpenStates] = useState(esHq && !esCajera)
  const [selected, setSel] = useState<SalesDocument | null>(null)
  const devolucionSel = useMemo(() => (selected ? desgloseDevolucion(selected) : null), [selected])
  const [returnSale, setReturnSale] = useState<SalesDocument | null>(null)
  const [ticketWa, setTicketWa] = useState<SalesDocument | null>(null)
  const [reprinting, setReprinting] = useState(false)
  // Venta cuya reimpresión espera el PIN de un supervisor (428 del backend).
  const [ventaPorAutorizar, setVentaPorAutorizar] = useState<SalesDocument | null>(null)

  /**
   * Reimprime un ticket. El backend exige rol gerencial o el PIN de un
   * supervisor (428) salvo que sea una venta propia recién cobrada, así que el
   * primer intento va sin PIN y solo se pide cuando hace falta.
   *
   * Devuelve el mensaje de error si el PIN no sirvió —el modal lo muestra y
   * deja reintentar— o null cuando ya no hay nada pendiente.
   */
  const reprintTicket = async (sale: SalesDocument, pin?: string): Promise<string | null> => {
    if (!printerName) {
      toast.error('Elige tu impresora en Configuración primero')
      return null
    }
    setReprinting(true)
    try {
      const b64 = await printerApi.getTicketBase64(sale.id, pin)
      if (b64) await printerApi.printViaAgent(printerName, b64)
      toast.success('Ticket enviado a la impresora')
      setVentaPorAutorizar(null)
      return null
    } catch (e: unknown) {
      if (requierePin(e)) {
        setVentaPorAutorizar(sale)
        return null
      }
      // Un PIN equivocado deja el modal abierto para reintentar. El bloqueo por
      // intentos lo cierra: hay que esperar, insistir no sirve. Y cualquier otro
      // conflicto (venta cancelada, sin acceso) también lo cierra con aviso.
      if (pin && pinIncorrecto(e) && !pinBloqueado(e)) return mensajeReimpresion(e)
      toast.error(mensajeReimpresion(e))
      setVentaPorAutorizar(null)
      return null
    } finally {
      setReprinting(false)
    }
  }

  const load = useCallback(async (r: Rango, pg: number, bid: number | '') => {
    const mio = ++reqId.current
    setLoading(true)
    setError(null)
    try {
      const params: Record<string, unknown> = { limit: LIMIT, skip: pg * LIMIT }
      if (esCajera && busquedaServidor) {
        // Buscando, la caja recorre todo su plazo: un folio (540, a-540) o texto libre.
        if (/^[a-z]*-?\d+$/i.test(busquedaServidor)) params.folio_search = busquedaServidor
        else params.search = busquedaServidor
      } else if (!cajaSoloHoy) { params.start_date = r.inicio; params.end_date = r.fin }
      // Se manda por si el backend lo respeta; el filtro de abajo (en cliente) siempre aplica.
      if (!includeOpenStates) params.statuses = ESTADOS_CERRADOS
      // `branch_id` solo cuando un rol de oficina eligió sucursal. Sin él, el backend
      // da toda la organización a HQ y su sucursal a cajera y gerente (regla de la Fase 1).
      if (bid !== '') params.branch_id = bid
      if (producto) {
        params.product_id = producto.productId
        if (producto.variantId) params.variant_id = producto.variantId
      }
      const [listRes, statsRes] = await Promise.allSettled([
        salesApi.list(params),
        esCajera ? Promise.resolve(null) : salesApi.getStats({ start_date: r.inicio, end_date: r.fin, ...(bid !== '' ? { branch_id: bid } : {}) }),
      ])
      if (mio !== reqId.current) return
      if (listRes.status === 'fulfilled') {
        let items = listRes.value?.items ?? []
        // El backend no filtra por `statuses`: aquí se quitan abiertas y borradores.
        if (!includeOpenStates) items = items.filter((s) => !['PENDING', 'DRAFT'].includes(String(s.status)))
        setSales(items)
        setTotal(listRes.value?.total ?? items.length)
        setResumenProducto(listRes.value?.resumen_producto ?? null)
      } else {
        setResumenProducto(null)
        // Un fallo no se disfraza de "sin ventas".
        setSales([])
        setTotal(0)
        const e = listRes.reason as { response?: { data?: { detail?: unknown } } } | undefined
        setError(errorDetailText(e?.response?.data?.detail, 'No se pudieron cargar las ventas. Vuelve a intentar en unos segundos.'))
      }
      setStats(statsRes.status === 'fulfilled' ? statsRes.value : null)
    } finally {
      if (mio === reqId.current) setLoading(false)
    }
  }, [includeOpenStates, esCajera, cajaSoloHoy, busquedaServidor, producto])

  useEffect(() => { load(rango, page, sucursal) }, [load, rango, page, sucursal])

  const aplicar = (r: Rango, clave: ClavePreset | null) => {
    setRango(r); setDesde(r.inicio); setHasta(r.fin); setPresetElegido(clave); setPage(0)
  }
  const aplicarFechas = () => {
    if (!desde || !hasta) { toast.error('Elige la fecha inicial y la final.'); return }
    if (desde > hasta) { toast.error('La fecha inicial no puede ser mayor que la final.'); return }
    aplicar({ inicio: desde, fin: hasta }, null)
  }
  const activo: ClavePreset | null = presetActivo(rango) && presetElegido ? presetElegido : presetActivo(rango)

  // Buscador de folio/cliente sobre la página cargada (venía de la pantalla HQ; sirve a todos).
  const visibles = useMemo(() => {
    const q = busqueda.trim().toLowerCase()
    if (!q || esCajera) return sales        // a la caja ya se lo filtró el servidor
    return sales.filter((s) => saleLabel(s).toLowerCase().includes(q) || (s.customer_name ?? '').toLowerCase().includes(q))
  }, [sales, busqueda, esCajera])
  const pages = Math.ceil(total / LIMIT)
  const metodoTop = useMemo(
    () => Object.entries(stats?.payment_methods ?? {}).sort((a, b) => b[1] - a[1])[0]?.[0],
    [stats],
  )

  // Ver / Reimprimir / Devolver: los mismos botones en la fila y en la tarjeta.
  // En la tabla van `compactas` (solo icono, con su nombre en `aria-label`) para
  // que las columnas de datos no se partan en varios renglones.
  // `stopPropagation` evita que el toque abra además el detalle de la fila.
  const accionesVenta = (s: SalesDocument, compactas = false) => {
    const clase = (base: string, extra = '') =>
      compactas ? `dax-btn-ghost dax-btn-icon !p-0 w-8 h-8 justify-center ${extra}` : `${base} text-xs`
    const rotulo = (texto: string) => (compactas ? null : <> {texto}</>)
    return (
      <>
        <button type="button" onClick={(e) => { e.stopPropagation(); setSel(s) }} className={clase('dax-btn-secondary')} title="Ver detalle" aria-label="Ver">
          <i className="fa-solid fa-eye" aria-hidden="true" />{rotulo('Ver')}
        </button>
        <button
          type="button"
          onClick={(e) => { e.stopPropagation(); reprintTicket(s) }}
          disabled={reprinting || !printerName}
          className={`${clase('dax-btn-secondary')} disabled:opacity-40 disabled:cursor-not-allowed`}
          title={printerName ? 'Reimprimir ticket' : 'Configura una impresora'}
          aria-label="Reimprimir"
        >
          <i className="fa-solid fa-print" aria-hidden="true" />{rotulo('Reimprimir')}
        </button>
        <button type="button" onClick={(e) => { e.stopPropagation(); setTicketWa(s) }} className={clase('dax-btn-secondary')} title="Enviar ticket por WhatsApp" aria-label="WhatsApp">
          <i className="fa-brands fa-whatsapp" aria-hidden="true" />{rotulo('WhatsApp')}
        </button>
        {sePuedeDevolver(s) && (
          <button type="button" onClick={(e) => { e.stopPropagation(); setReturnSale(s) }} className={clase('dax-btn-danger', 'text-dax-danger')} title="Iniciar devolución" aria-label="Devolver">
            <i className="fa-solid fa-undo" aria-hidden="true" />{rotulo('Devolver')}
          </button>
        )}
      </>
    )
  }

  // Paginación: una sola, debajo de la tabla (escritorio) o de las tarjetas (teléfono).
  const paginacion = pages > 1 && (
    <div className={`flex items-center justify-between px-4 py-3 ${esTelefono ? '' : 'border-t border-dax-border-dim'}`}>
      <button type="button" onClick={() => setPage(page - 1)} disabled={page === 0} className="dax-btn-secondary text-xs disabled:opacity-40 max-md:min-h-[44px]">← Anterior</button>
      <span className="text-dax-muted text-xs">Pág. {page + 1} / {pages} · {total} registros</span>
      <button type="button" onClick={() => setPage(page + 1)} disabled={page >= pages - 1} className="dax-btn-secondary text-xs disabled:opacity-40 max-md:min-h-[44px]">Siguiente →</button>
    </div>
  )

  // Mensaje de error con reintento (en lugar de la lista vacía).
  const mensajeError = error && (
    <div role="alert" className="p-8 text-center space-y-3">
      <p className="text-sm text-dax-danger">{error}</p>
      <button type="button" onClick={() => load(rango, page, sucursal)} className="dax-btn-secondary text-xs">
        <i className="fa-solid fa-rotate-right" aria-hidden="true" /> Reintentar
      </button>
    </div>
  )

  return (
    <div className="space-y-5">
      <CabeceraPagina
        titulo={
          <div>
            <h1 className="dax-titulo-pagina">
              {cajaSoloHoy
                ? `Ventas de hoy · ${new Date().toLocaleDateString('es-MX', { weekday: 'long', day: 'numeric', month: 'short' })}`
                : 'Ventas'}
            </h1>
            {cajaConPasadas && (
              <p className="text-xs text-dax-muted mt-1">
                Tu sucursal, últimos {diasCaja} días. Busca por folio, cliente o producto.
              </p>
            )}
          </div>
        }
      />

      {stats && (
        <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-3">
          <KpiCard etiqueta="Total" icono="fa-sack-dollar" destacada valor={formatCurrency(stats.total_sales)} data-testid="kpi-total" />
          <KpiCard etiqueta="Transacciones" icono="fa-receipt" valor={String(stats.total_transactions)} />
          <KpiCard etiqueta="Ticket promedio" icono="fa-scale-balanced" valor={formatCurrency(stats.average_ticket)} />
          <KpiCard etiqueta="Método top" icono="fa-credit-card" valor={metodoTop ? (METHOD_LABELS[metodoTop] ?? metodoTop) : '—'} />
          <KpiCard etiqueta="Devoluciones" icono="fa-rotate-left" valor={`${stats.refund_count ?? 0} · ${formatCurrency(stats.refund_total ?? 0)}`} tono="danger" />
          <KpiCard etiqueta="Hora pico" icono="fa-clock" valor={stats.peak_hour ?? '—'} />
        </div>
      )}

      {/* Cajera: fechas dentro de su plazo y el buscador; periodo, sucursal y abiertas no aplican. */}
      {/* `!items-center` conserva la alineación de hoy (BarraFiltros trae items-end). */}
      <BarraFiltros
        className="!items-center"
        accion={cajaSoloHoy ? undefined : (
          <button type="button" onClick={aplicarFechas} className="dax-btn-primary text-xs">
            <i className="fa-solid fa-search" aria-hidden="true" /> Filtrar
          </button>
        )}
      >
        {!esCajera && <div className="flex flex-wrap gap-1" role="group" aria-label="Periodo">
          {PRESETS.map((p) => (
            <button
              key={p.clave}
              type="button"
              onClick={() => aplicar(rangoPreset(p.clave), p.clave)}
              aria-pressed={activo === p.clave}
              className={`${activo === p.clave ? 'dax-btn-primary' : 'dax-btn-secondary'} text-xs max-sm:min-h-[44px]`}
            >
              {p.etiqueta}
            </button>
          ))}
        </div>}
        {!cajaSoloHoy && <ParFechas>
          <input type="date" aria-label="Desde" value={desde} min={esCajera ? minCaja : undefined} max={esCajera ? rangoPreset('hoy').fin : undefined} onChange={(e) => setDesde(e.target.value)} className="dax-input w-36 text-xs" />
          <input type="date" aria-label="Hasta" value={hasta} min={esCajera ? minCaja : undefined} max={esCajera ? rangoPreset('hoy').fin : undefined} onChange={(e) => setHasta(e.target.value)} className="dax-input w-36 text-xs" />
        </ParFechas>}
        {conSucursales && (
          <select
            aria-label="Sucursal"
            value={sucursal}
            onChange={(e) => { setSucursal(e.target.value ? Number(e.target.value) : ''); setPage(0) }}
            className="dax-input text-xs max-w-[180px]"
          >
            <option value="">Todas las sucursales</option>
            {sucursales.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
          </select>
        )}
        <input
          type="search"
          aria-label={esCajera ? 'Buscar folio, cliente o producto' : 'Buscar folio o cliente'}
          placeholder={esCajera ? 'Folio, cliente o producto...' : 'Buscar folio o cliente...'}
          value={busqueda}
          onChange={(e) => setBusqueda(e.target.value)}
          className={`dax-input text-xs ${esCajera ? 'w-56' : 'w-44'}`}
        />
        <FiltroProducto valor={producto} onCambio={(p) => { setProducto(p); setPage(0) }} />
        {!esCajera && <label className="flex items-center gap-1.5 text-[10px] text-dax-muted cursor-pointer max-md:min-h-[44px]">
          <input type="checkbox" checked={includeOpenStates} onChange={(e) => { setIncludeOpenStates(e.target.checked); setPage(0) }} className="rounded" />
          Incluir abiertas/borradores
        </label>}
      </BarraFiltros>

      {producto && resumenProducto && (
        <DaxCard>
          <div className="flex flex-wrap items-baseline gap-x-6 gap-y-2" data-testid="resumen-producto">
            <p className="text-sm font-semibold text-dax-text w-full sm:w-auto">{producto.nombre}</p>
            <p className="text-sm text-dax-muted"><span className="text-lg font-semibold text-dax-text">{resumenProducto.piezas}</span> piezas vendidas</p>
            <p className="text-sm text-dax-muted"><span className="text-lg font-semibold text-dax-success">{formatCurrency(resumenProducto.importe)}</span> importe</p>
            <p className="text-sm text-dax-muted"><span className="text-lg font-semibold text-dax-text">{resumenProducto.tickets}</span> tickets</p>
            {resumenProducto.piezas_devueltas > 0 && (
              <p className="text-sm text-dax-muted"><span className="text-lg font-semibold text-dax-danger">{resumenProducto.piezas_devueltas}</span> devueltas</p>
            )}
          </div>
          <p className="mt-2 text-[11px] text-dax-faint">Solo los renglones de este producto en ventas del periodo; sin canceladas ni cotizaciones. Los totales de arriba son de todas las ventas.</p>
        </DaxCard>
      )}

      {/* Teléfono: tarjetas; escritorio: la tabla de siempre (nunca ambos) */}
      {esTelefono ? (
        <>
          {error && !loading ? <DaxCard padding={false}>{mensajeError}</DaxCard> : (
          <ListaTarjetas cargando={loading} vacio={visibles.length === 0} textoVacio={textoSinVentas}>
            {visibles.map((s) => (
              <TarjetaFila
                key={s.id}
                titulo={<span className="font-mono text-dax-accent-text">{saleLabel(s)}</span>}
                subtitulo={[fechaVenta(s), conSucursales ? s.branch_name : null].filter(Boolean).join(' · ')}
                importe={<span className="text-dax-success">{formatCurrency(s.total_amount)}</span>}
                estado={badgeEstado(s)}
                datos={[
                  { etiqueta: 'Cliente', valor: clienteVenta(s) },
                  { etiqueta: 'Pago', valor: s.payments?.length ? pagosVenta(s) : '—' },
                ]}
                acciones={accionesVenta(s)}
                onClick={() => setSel(s)}
              />
            ))}
          </ListaTarjetas>
          )}
          {paginacion && <DaxCard padding={false}>{paginacion}</DaxCard>}
        </>
      ) : (
        <DaxCard padding={false}>
          {loading ? <Spinner text="Cargando ventas..." /> : error ? mensajeError : visibles.length === 0 ? (
            <div className="p-12 text-center text-dax-faint">{textoSinVentas}</div>
          ) : (
            <TablaDesplazable sangrado={false}>
              <table className="dax-table w-full">
                <thead>
                  <tr>
                    <th>Folio</th>
                    {conSucursales && <th>Sucursal</th>}
                    <th>Fecha</th>
                    <th>Cliente</th>
                    <th className="text-right">Total</th>
                    <th>Pago</th>
                    <th>Estado</th>
                    <th></th>
                  </tr>
                </thead>
                <tbody>
                  {visibles.map((s) => (
                    <tr key={s.id} onClick={() => setSel(s)} className="cursor-pointer">
                      <td className="font-mono text-dax-accent-text text-xs whitespace-nowrap">{saleLabel(s)}</td>
                      {conSucursales && <td className="text-xs text-dax-muted">{s.branch_name ?? '—'}</td>}
                      <td className="text-xs text-dax-muted whitespace-nowrap">{fechaVenta(s)}</td>
                      <td className="text-sm text-dax-text">{clienteVenta(s)}</td>
                      <td className="text-right text-sm font-medium text-dax-text whitespace-nowrap">{formatCurrency(s.total_amount)}</td>
                      <td>{pagosVenta(s)}</td>
                      <td>{badgeEstado(s)}</td>
                      <td className="w-px">
                        <div className="flex items-center justify-start gap-1">{accionesVenta(s, true)}</div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </TablaDesplazable>
          )}
          {paginacion}
        </DaxCard>
      )}

      {/* Detalle de la venta: Modal del kit (Escape, foco, hoja inferior en teléfono). */}
      {selected && (
        <Modal
          open
          onClose={() => setSel(null)}
          size="lg"
          title={
            <span>
              <span className="block text-[10px] text-dax-muted uppercase tracking-widest">Folio</span>
              <span className="text-xl font-black text-dax-accent-text font-mono">{saleLabel(selected)}</span>
            </span>
          }
          footer={
            <>
              <button
                type="button"
                disabled={reprinting || !printerName}
                onClick={() => reprintTicket(selected)}
                className="dax-btn-secondary flex-1 justify-center disabled:opacity-40"
                title={printerName ? 'Reimprimir vía agente local' : 'Elige tu impresora en Configuración primero'}
              >
                {reprinting
                  ? <i className="fa-solid fa-spinner fa-spin" aria-hidden="true" />
                  : <><i className="fa-solid fa-print" aria-hidden="true" /> {printerName ? 'Reimprimir ticket' : 'Sin impresora configurada'}</>}
              </button>
              <button type="button" onClick={() => { setSel(null); setTicketWa(selected) }} className="dax-btn-secondary flex-1 justify-center">
                <i className="fa-brands fa-whatsapp" aria-hidden="true" /> WhatsApp
              </button>
              {sePuedeDevolver(selected) && (
                <button type="button" onClick={() => { setSel(null); setReturnSale(selected) }} className="dax-btn-danger flex-1 justify-center">
                  <i className="fa-solid fa-undo" aria-hidden="true" /> Registrar devolución
                </button>
              )}
            </>
          }
        >
          <div className="space-y-3 text-sm">
            {conSucursales && <div className="flex justify-between"><span className="text-dax-muted">Sucursal</span><span>{selected.branch_name ?? '—'}</span></div>}
            <div className="flex justify-between"><span className="text-dax-muted">Cliente</span><span>{selected.customer_name ?? 'Público general'}</span></div>
            <div className="flex justify-between"><span className="text-dax-muted">Fecha</span><span>{new Date(selected.created_at).toLocaleString('es-MX')}</span></div>
            <div className="flex justify-between"><span className="text-dax-muted">Estado</span>{badgeEstado(selected)}</div>
          </div>

          <div className="mt-4 border-t border-dax-border-dim pt-4">
            <p className="text-[10px] font-bold text-dax-muted uppercase tracking-widest mb-2">Artículos</p>
            {/* Sin envoltorio, la tabla arrastraba de lado todo el modal. */}
            <TablaDesplazable sangrado={false}>
              <table className="dax-table w-full text-xs">
                <thead><tr><th>Producto</th><th className="text-right">Cant.</th><th className="text-right">Precio</th><th className="text-right">Total</th></tr></thead>
                <tbody>
                  {selected.lines?.map((line, i) => (
                    <tr key={i}>
                      <td>{line.description ?? line.sku ?? '—'}</td>
                      <td className="text-right">{line.quantity}</td>
                      <td className="text-right">{formatCurrency(Number(line.unit_price))}</td>
                      <td className="text-right font-semibold">{formatCurrency(Number(line.total_line))}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </TablaDesplazable>
          </div>

          <div className="mt-4 border-t border-dax-border-dim pt-4 space-y-1 text-sm">
            {/* Las partidas de arriba son las originales y los totales de abajo
                ya vienen netos de devoluciones: este par de renglones dice qué
                pasó en medio (artículos − devuelto). */}
            {devolucionSel?.hayDevolucion && (
              <>
                <div className="flex justify-between text-dax-muted" data-testid="detalle-articulos">
                  <span>Artículos</span><span>{formatCurrency(devolucionSel.importeArticulos)}</span>
                </div>
                <div className="flex justify-between text-dax-danger" data-testid="detalle-devuelto">
                  <span>Devuelto</span><span>−{formatCurrency(devolucionSel.devuelto)}</span>
                </div>
              </>
            )}
            <div className="flex justify-between text-dax-muted"><span>Subtotal</span><span>{formatCurrency(Number(selected.subtotal))}</span></div>
            {Number(selected.tax_amount) > 0 && <div className="flex justify-between text-dax-muted"><span>IVA</span><span>{formatCurrency(Number(selected.tax_amount))}</span></div>}
            <div className="flex justify-between font-black text-dax-text text-base pt-1"><span>{devolucionSel?.hayDevolucion ? 'Total neto' : 'Total'}</span><span data-testid="detalle-total">{formatCurrency(selected.total_amount)}</span></div>
            {Number(selected.card_surcharge_amount ?? 0) > 0 && (
              <>
                <div className="flex justify-between text-dax-muted">
                  <span>Comisión tarjeta {formatPct(selected.card_surcharge_pct)}%</span>
                  <span>{formatCurrency(Number(selected.card_surcharge_amount))}</span>
                </div>
                <div className="flex justify-between font-black text-dax-success text-base">
                  <span>Total cobrado</span>
                  <span>{formatCurrency(Number(selected.total_amount) + Number(selected.card_surcharge_amount))}</span>
                </div>
              </>
            )}
          </div>
        </Modal>
      )}
      <TicketWhatsappModal saleId={ticketWa?.id ?? null} venta={ticketWa} onClose={() => setTicketWa(null)} />
      {returnSale && (
        <ReturnModal
          initialSale={returnSale}
          onClose={() => setReturnSale(null)}
          onSuccess={() => { setReturnSale(null); load(rango, page, sucursal) }}
        />
      )}
      {ventaPorAutorizar && (
        <ReprintPinModal
          etiqueta={saleLabel(ventaPorAutorizar)}
          onCancel={() => setVentaPorAutorizar(null)}
          onSubmit={(pin) => reprintTicket(ventaPorAutorizar, pin)}
        />
      )}
    </div>
  )
}
