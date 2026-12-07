// frontend/src/pages/bodega/Bodega.tsx
import { useCallback, useEffect, useRef, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'

import {
  bodegasApi, type Bitacora, type Existencia, type ExistenciasPagina, type Movimiento, type MovimientosPagina,
  type Pendientes, type RenglonBitacora, type TipoMovimiento, type Ubicacion,
} from '../../api/bodegas'
import { Badge } from '../../components/ui/Badge'
import { BarraFiltros, ParFechas } from '../../components/ui/BarraFiltros'
import { CabeceraPagina } from '../../components/ui/CabeceraPagina'
import { DaxCard } from '../../components/ui/DaxCard'
import { ListaTarjetas } from '../../components/ui/ListaTarjetas'
import { Modal } from '../../components/ui/Modal'
import { Spinner } from '../../components/ui/Spinner'
import { TablaDesplazable } from '../../components/ui/TablaDesplazable'
import { TarjetaFila } from '../../components/ui/TarjetaFila'
import { useEsTelefono } from '../../hooks/useIsMobile'
import { useAuthStore } from '../../store/authStore'
import { toast } from '../../store/toastStore'
import { errorDetailText } from '../../utils/errorDetail'
import {
  AYUDA_SALIDA, ESTADOS, TIPOS, TIPOS_SALIDA, cantidadTexto, esOficina, etiquetaEstado, etiquetaTipo, varianteEstado,
} from './documento'

/**
 * Bodega (`/bodega`, 2026-12-03): lo que hay en una ubicación, sus entradas,
 * salidas y traspasos, lo que viene en camino («Por recibir»), la bitácora del
 * día en tarjetas (la hoja de papel de la bodega) y —para oficina— lo que
 * espera autorización o aclaración. Es la pantalla de inicio del bodeguero.
 *
 * El servidor confina: bodeguero y gerente solo ven su sucursal; administrador
 * y dueño eligen ubicación (se recuerda en el dispositivo). Aquí no hay costos
 * ni precios. Reglas de botones y etiquetas: `documento.ts`. Solo tokens
 * `dax-*`. Diseño: docs/superpowers/specs/2026-12-03-bodegas-design.md §7.
 */

const CLAVE_UBICACION = 'atlas_bodega_ubicacion'
const POR_PAGINA = 50

type Pestana = 'existencias' | 'movimientos' | 'recibir' | 'bitacora' | 'autorizaciones'
/** Qué lista de documentos se pide: el historial, lo que viene en camino o lo que espera a oficina. */
type Bandeja = 'historial' | 'recibir' | 'autorizar'
const SIN_PENDIENTES: Pendientes = { salidas_por_aprobar: 0, diferencias_por_resolver: 0, por_recibir: 0 }

/** Hoy en México, AAAA-MM-DD (el servidor corta el día con esa zona). */
const hoyMx = () => new Date().toLocaleDateString('en-CA', { timeZone: 'America/Mexico_City' })

const detalle = (err: unknown, respaldo: string) =>
  errorDetailText((err as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail, respaldo)

const fechaHora = (iso: string | null) =>
  (iso ? new Date(iso).toLocaleString('es-MX', { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' }) : '—')

const TIPO_UBICACION: Record<string, string> = { WAREHOUSE: 'Bodega', STORE: 'Tienda', HQ: 'Matriz', OFFICE: 'Oficina' }

function leerUbicacionGuardada(): number | null {
  try {
    const n = Number(localStorage.getItem(CLAVE_UBICACION))
    return Number.isInteger(n) && n > 0 ? n : null
  } catch {
    return null
  }
}

function guardarUbicacion(id: number) {
  try {
    localStorage.setItem(CLAVE_UBICACION, String(id))
  } catch {
    /* modo privado o almacenamiento lleno: solo no se recuerda */
  }
}

// ── Paginación simple ────────────────────────────────────────────────────────
function Paginacion({ offset, total, mostrados, onCambiar }: {
  offset: number; total: number; mostrados: number; onCambiar: (offset: number) => void
}) {
  if (total <= POR_PAGINA && offset === 0) return null
  return (
    <div className="flex items-center justify-center gap-3 text-xs text-dax-muted">
      <button type="button" className="dax-btn-secondary text-xs min-h-[44px]" disabled={offset === 0}
        onClick={() => onCambiar(Math.max(0, offset - POR_PAGINA))}>
        <i className="fa-solid fa-chevron-left" aria-hidden="true" /> Anterior
      </button>
      <span aria-live="polite">{mostrados === 0 ? 0 : offset + 1}–{offset + mostrados} de {total}</span>
      <button type="button" className="dax-btn-secondary text-xs min-h-[44px]" disabled={offset + mostrados >= total}
        onClick={() => onCambiar(offset + POR_PAGINA)}>
        Siguiente <i className="fa-solid fa-chevron-right" aria-hidden="true" />
      </button>
    </div>
  )
}

function AvisoError({ texto, onReintentar }: { texto: string; onReintentar: () => void }) {
  return (
    <DaxCard padding={false}>
      <div role="alert" className="p-8 text-center space-y-3">
        <p className="text-sm text-dax-danger">{texto}</p>
        <button type="button" onClick={onReintentar} className="dax-btn-secondary text-xs min-h-[44px]">
          <i className="fa-solid fa-rotate-right" aria-hidden="true" /> Reintentar
        </button>
      </div>
    </DaxCard>
  )
}

// ── Existencias ──────────────────────────────────────────────────────────────
function Existencias({ ubicacionId, esTelefono }: { ubicacionId: number; esTelefono: boolean }) {
  const [texto, setTexto] = useState('')
  const [q, setQ] = useState('')
  const [offset, setOffset] = useState(0)
  const [datos, setDatos] = useState<ExistenciasPagina | null>(null)
  const [cargando, setCargando] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [intento, setIntento] = useState(0)

  // Se busca al dejar de escribir, no en cada tecla.
  useEffect(() => {
    const t = window.setTimeout(() => { setQ(texto.trim()); setOffset(0) }, 300)
    return () => window.clearTimeout(t)
  }, [texto])

  useEffect(() => { setOffset(0) }, [ubicacionId])

  useEffect(() => {
    const control = new AbortController()
    setCargando(true)
    setError(null)
    bodegasApi.existencias({ branch_id: ubicacionId, q: q || undefined, limit: POR_PAGINA, offset }, control.signal)
      .then((d) => { setDatos(d); setCargando(false) })
      .catch((err) => {
        if (control.signal.aborted) return
        // Un fallo no se disfraza de "no hay nada".
        setDatos(null)
        setError(detalle(err, 'No se pudieron cargar las existencias. Vuelve a intentar en unos segundos.'))
        setCargando(false)
      })
    return () => control.abort()
  }, [ubicacionId, q, offset, intento])

  const items = datos?.items ?? []
  const textoVacio = q ? 'Ningún producto coincide con la búsqueda' : 'Todavía no hay mercancía en esta ubicación'
  const variante = (e: Existencia) => [e.talla, e.color].filter(Boolean).join(' · ')

  return (
    <div className="space-y-4">
      <BarraFiltros>
        <input
          type="search"
          aria-label="Buscar por nombre, SKU o código de barras"
          placeholder="Nombre, SKU o código de barras"
          value={texto}
          onChange={(e) => setTexto(e.target.value)}
          className="dax-input w-80 text-sm min-h-[44px]"
        />
      </BarraFiltros>

      {error && !cargando ? <AvisoError texto={error} onReintentar={() => setIntento((n) => n + 1)} /> : esTelefono ? (
        <ListaTarjetas cargando={cargando} vacio={items.length === 0} textoVacio={textoVacio}>
          {items.map((e) => (
            <TarjetaFila
              key={e.variant_id}
              titulo={e.nombre}
              subtitulo={[e.sku, variante(e)].filter(Boolean).join(' · ')}
              importe={cantidadTexto(e.disponible)}
              datos={[
                { etiqueta: 'Existencia', valor: cantidadTexto(e.existencia) },
                { etiqueta: 'Apartado', valor: cantidadTexto(e.apartado) },
              ]}
            />
          ))}
        </ListaTarjetas>
      ) : (
        <DaxCard padding={false}>
          {cargando ? <Spinner text="Cargando..." /> : items.length === 0 ? (
            <div className="p-12 text-center text-dax-faint">{textoVacio}</div>
          ) : (
            <TablaDesplazable sangrado={false}>
              <table className="dax-table w-full">
                <thead>
                  <tr>
                    <th>Producto</th>
                    <th>SKU</th>
                    <th className="text-right">Existencia</th>
                    <th className="text-right">Apartado</th>
                    <th className="text-right">Disponible</th>
                  </tr>
                </thead>
                <tbody>
                  {items.map((e) => (
                    <tr key={e.variant_id}>
                      <td className="text-sm text-dax-text">{e.nombre}</td>
                      <td className="font-mono text-xs whitespace-nowrap">{e.sku || '—'}</td>
                      <td className="text-right whitespace-nowrap">{cantidadTexto(e.existencia)}</td>
                      <td className="text-right whitespace-nowrap">{cantidadTexto(e.apartado)}</td>
                      <td className="text-right font-medium text-dax-text whitespace-nowrap">{cantidadTexto(e.disponible)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </TablaDesplazable>
          )}
        </DaxCard>
      )}

      {esTelefono && !cargando && !error && items.length > 0 && (
        <p className="text-xs text-center text-dax-faint">El número grande es lo disponible: existencia menos apartado.</p>
      )}
      {!cargando && !error && datos && (
        <Paginacion offset={offset} total={datos.total} mostrados={items.length} onCambiar={setOffset} />
      )}
    </div>
  )
}

// ── Movimientos y autorizaciones ─────────────────────────────────────────────
/**
 * Lista de documentos. Las bandejas «recibir» y «autorizar» van sin filtros y
 * sin ubicación: cada quien ve lo que le toca (al gerente y al bodeguero el
 * servidor ya los limita a su sucursal).
 */
function Movimientos({ ubicacionId, bandeja, muestraUbicacion, esTelefono, onTotal }: {
  ubicacionId: number | null
  bandeja: Bandeja
  muestraUbicacion: boolean
  esTelefono: boolean
  onTotal?: (total: number) => void
}) {
  const navigate = useNavigate()
  const [tipo, setTipo] = useState('')
  const [estado, setEstado] = useState('')
  const [desde, setDesde] = useState('')
  const [hasta, setHasta] = useState('')
  const [offset, setOffset] = useState(0)
  const [datos, setDatos] = useState<MovimientosPagina | null>(null)
  const [cargando, setCargando] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [intento, setIntento] = useState(0)
  const pedido = useRef(0)
  const avisarTotal = useRef(onTotal)
  useEffect(() => { avisarTotal.current = onTotal }, [onTotal])

  const soloPendientes = bandeja !== 'historial'
  const fechasAlReves = !!desde && !!hasta && desde > hasta

  useEffect(() => {
    if (fechasAlReves) return
    const mio = ++pedido.current
    setCargando(true)
    setError(null)
    const filtros = bandeja === 'autorizar' ? { por_autorizar: true, limit: POR_PAGINA, offset }
      : bandeja === 'recibir' ? { por_recibir: true, limit: POR_PAGINA, offset }
      : {
          branch_id: ubicacionId ?? undefined, tipo: tipo || undefined, estado: estado || undefined,
          desde: desde || undefined, hasta: hasta || undefined, limit: POR_PAGINA, offset,
        }
    bodegasApi.movimientos(filtros)
      .then((d) => {
        if (mio !== pedido.current) return
        setDatos(d)
        avisarTotal.current?.(d.total)
      })
      .catch((err) => {
        if (mio !== pedido.current) return
        setDatos(null)
        setError(detalle(err, 'No se pudieron cargar los movimientos. Vuelve a intentar en unos segundos.'))
      })
      .finally(() => { if (mio === pedido.current) setCargando(false) })
  }, [bandeja, ubicacionId, tipo, estado, desde, hasta, offset, intento, fechasAlReves])

  const cambiar = (fijar: (v: string) => void) => (v: string) => { fijar(v); setOffset(0) }
  const abrir = (m: Movimiento) => navigate(`/bodega/movimientos/${m.id}`)
  const items = datos?.items ?? []
  const hayFiltros = !!(tipo || estado || desde || hasta)
  const textoVacio = bandeja === 'autorizar' ? 'No hay nada por autorizar ni por aclarar'
    : bandeja === 'recibir' ? 'No viene ningún traspaso en camino'
    : hayFiltros ? 'Ningún movimiento coincide con los filtros' : 'Todavía no hay movimientos'
  const insignia = (m: Movimiento) => <Badge variant={varianteEstado(m.estado)}>{etiquetaEstado(m.estado)}</Badge>
  /** De dónde a dónde va un traspaso; vacío para lo demás. */
  const ruta = (m: Movimiento) => (m.tipo === 'TRASPASO' ? `${m.ubicacion} → ${m.destino ?? 'sin destino'}` : '')

  return (
    <div className="space-y-4">
      {!soloPendientes && (
        <BarraFiltros
          accion={hayFiltros ? (
            <button type="button" className="dax-btn-ghost text-xs"
              onClick={() => { setTipo(''); setEstado(''); setDesde(''); setHasta(''); setOffset(0) }}>
              Quitar filtros
            </button>
          ) : undefined}
        >
          <select aria-label="Tipo de movimiento" value={tipo} onChange={(e) => cambiar(setTipo)(e.target.value)}
            className="dax-input w-52 text-xs min-h-[44px]">
            <option value="">Todos los tipos</option>
            {Object.entries(TIPOS).map(([clave, rotulo]) => <option key={clave} value={clave}>{rotulo}</option>)}
          </select>
          <select aria-label="Estado" value={estado} onChange={(e) => cambiar(setEstado)(e.target.value)}
            className="dax-input w-40 text-xs min-h-[44px]">
            <option value="">Todos los estados</option>
            {Object.entries(ESTADOS).map(([clave, rotulo]) => <option key={clave} value={clave}>{rotulo}</option>)}
          </select>
          <ParFechas>
            <input type="date" aria-label="Desde" value={desde} onChange={(e) => cambiar(setDesde)(e.target.value)}
              className="dax-input w-36 text-xs min-h-[44px]" />
            <input type="date" aria-label="Hasta" value={hasta} onChange={(e) => cambiar(setHasta)(e.target.value)}
              className="dax-input w-36 text-xs min-h-[44px]" />
          </ParFechas>
        </BarraFiltros>
      )}

      {fechasAlReves ? (
        <p role="alert" className="text-sm text-dax-danger">La fecha inicial no puede ser mayor que la final.</p>
      ) : error && !cargando ? <AvisoError texto={error} onReintentar={() => setIntento((n) => n + 1)} /> : esTelefono ? (
        <ListaTarjetas cargando={cargando} vacio={items.length === 0} textoVacio={textoVacio}>
          {items.map((m) => (
            <TarjetaFila
              key={m.id}
              titulo={<span className="font-mono">{m.folio}</span>}
              subtitulo={[etiquetaTipo(m.tipo), ruta(m) || (muestraUbicacion ? m.ubicacion : null)].filter(Boolean).join(' · ')}
              estado={insignia(m)}
              datos={[
                { etiqueta: 'Piezas', valor: cantidadTexto(m.piezas) },
                { etiqueta: 'Capturó', valor: m.creado_por ?? '—' },
                { etiqueta: 'Fecha', valor: fechaHora(m.created_at) },
                ...(m.motivo ? [{ etiqueta: 'Motivo', valor: m.motivo }] : []),
              ]}
              onClick={() => abrir(m)}
            />
          ))}
        </ListaTarjetas>
      ) : (
        <DaxCard padding={false}>
          {cargando ? <Spinner text="Cargando..." /> : items.length === 0 ? (
            <div className="p-12 text-center text-dax-faint">{textoVacio}</div>
          ) : (
            <TablaDesplazable sangrado={false}>
              <table className="dax-table w-full">
                <thead>
                  <tr>
                    <th>Folio</th>
                    <th>Tipo</th>
                    <th>Estado</th>
                    {muestraUbicacion && <th>Ubicación</th>}
                    <th className="text-right">Piezas</th>
                    <th>Capturó</th>
                    <th>Fecha</th>
                    <th><span className="sr-only">Abrir</span></th>
                  </tr>
                </thead>
                <tbody>
                  {items.map((m) => (
                    <tr key={m.id} className="cursor-pointer" onClick={() => abrir(m)}>
                      <td className="font-mono text-xs whitespace-nowrap">
                        {/* El enlace da el camino por teclado; el clic en la fila es el atajo con ratón. */}
                        <Link to={`/bodega/movimientos/${m.id}`} onClick={(e) => e.stopPropagation()}
                          className="text-dax-accent-text hover:underline">{m.folio}</Link>
                      </td>
                      <td className="text-sm text-dax-text">
                        {etiquetaTipo(m.tipo)}
                        {ruta(m) && <span className="block text-xs text-dax-muted">{ruta(m)}</span>}
                        {soloPendientes && m.motivo && <span className="block text-xs text-dax-muted">{m.motivo}</span>}
                      </td>
                      <td>{insignia(m)}</td>
                      {muestraUbicacion && <td className="text-xs">{m.ubicacion}</td>}
                      <td className="text-right whitespace-nowrap">{cantidadTexto(m.piezas)}</td>
                      <td className="text-xs">{m.creado_por ?? '—'}</td>
                      <td className="text-xs whitespace-nowrap">{fechaHora(m.created_at)}</td>
                      <td className="text-right"><i className="fa-solid fa-chevron-right text-dax-faint" aria-hidden="true" /></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </TablaDesplazable>
          )}
        </DaxCard>
      )}

      {!cargando && !error && !fechasAlReves && datos && (
        <Paginacion offset={offset} total={datos.total} mostrados={items.length} onCambiar={setOffset} />
      )}
    </div>
  )
}

// ── Bitácora del día ─────────────────────────────────────────────────────────
function ColumnaBitacora({ titulo, renglones, total, vacio }: {
  titulo: string; renglones: RenglonBitacora[]; total: string; vacio: string
}) {
  return (
    <div className="min-w-0">
      <div className="flex items-baseline justify-between gap-2 px-3 py-2 rounded-lg bg-dax-elevated">
        <h4 className="text-xs font-semibold tracking-wide uppercase text-dax-text">{titulo}</h4>
        <span className="text-sm font-semibold text-dax-text">{cantidadTexto(total)}</span>
      </div>
      {renglones.length === 0 ? <p className="px-3 py-3 text-xs text-dax-faint">{vacio}</p> : (
        <ul>
          {renglones.map((r, i) => (
            <li key={`${r.movimiento_id}-${i}`} className="border-b border-dax-border-dim last:border-b-0">
              <Link to={`/bodega/movimientos/${r.movimiento_id}`}
                className="flex items-start justify-between gap-3 px-3 py-2 min-h-[44px] hover:bg-dax-elevated transition-colors">
                <span className="min-w-0">
                  <span className="block text-sm text-dax-text">{r.nombre}</span>
                  <span className="block text-xs text-dax-muted">{r.concepto} · <span className="font-mono">{r.folio}</span></span>
                </span>
                <span className="text-sm font-medium text-dax-text whitespace-nowrap">{cantidadTexto(r.cantidad)}</span>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

/**
 * La hoja de papel de la bodega: una tarjeta por tienda con la que hubo
 * traspaso y una por persona de bodega, con lo que entró y lo que salió ese
 * día. Solo cuenta lo que ya movió existencia.
 */
function BitacoraDia({ ubicacionId }: { ubicacionId: number }) {
  const [fecha, setFecha] = useState(hoyMx)
  const [datos, setDatos] = useState<Bitacora | null>(null)
  const [cargando, setCargando] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [intento, setIntento] = useState(0)

  useEffect(() => {
    if (!fecha) return
    const control = new AbortController()
    setCargando(true)
    setError(null)
    bodegasApi.bitacora({ branch_id: ubicacionId, fecha }, control.signal)
      .then((d) => { setDatos(d); setCargando(false) })
      .catch((err) => {
        if (control.signal.aborted) return
        setDatos(null)
        setError(detalle(err, 'No se pudo cargar la bitácora. Vuelve a intentar en unos segundos.'))
        setCargando(false)
      })
    return () => control.abort()
  }, [ubicacionId, fecha, intento])

  const tarjetas = datos?.tarjetas ?? []
  const esHoy = fecha === hoyMx()

  return (
    <div className="space-y-4">
      <BarraFiltros
        accion={!esHoy ? (
          <button type="button" className="dax-btn-ghost text-xs" onClick={() => setFecha(hoyMx())}>Hoy</button>
        ) : undefined}
      >
        <input type="date" aria-label="Día de la bitácora" value={fecha} max={hoyMx()}
          onChange={(e) => setFecha(e.target.value || hoyMx())} className="dax-input w-44 text-sm min-h-[44px]" />
      </BarraFiltros>

      {error && !cargando ? <AvisoError texto={error} onReintentar={() => setIntento((n) => n + 1)} />
        : cargando ? <Spinner text="Cargando..." />
        : tarjetas.length === 0 ? (
          <DaxCard padding={false}>
            <div className="p-12 text-center text-dax-faint">
              {esHoy ? 'Hoy todavía no entra ni sale mercancía' : 'Ese día no entró ni salió mercancía'}
            </div>
          </DaxCard>
        ) : (
          <>
            <div className="grid grid-cols-2 gap-3 max-w-md">
              <DaxCard>
                <p className="text-xs text-dax-muted">Entraron</p>
                <p className="text-2xl font-semibold text-dax-text">{cantidadTexto(datos?.total_entradas)}</p>
              </DaxCard>
              <DaxCard>
                <p className="text-xs text-dax-muted">Salieron</p>
                <p className="text-2xl font-semibold text-dax-text">{cantidadTexto(datos?.total_salidas)}</p>
              </DaxCard>
            </div>
            <div className="grid grid-cols-1 xl:grid-cols-2 gap-4">
              {tarjetas.map((t) => (
                <DaxCard key={t.clave}>
                  <div className="flex items-baseline justify-between gap-3 mb-3">
                    <h3 className="text-base font-semibold text-dax-text">{t.titulo}</h3>
                    <span className="text-xs text-dax-muted whitespace-nowrap">{t.subtitulo}</span>
                  </div>
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    <ColumnaBitacora titulo="Entradas" renglones={t.entradas} total={t.total_entradas} vacio="Sin entradas" />
                    <ColumnaBitacora titulo="Salidas" renglones={t.salidas} total={t.total_salidas} vacio="Sin salidas" />
                  </div>
                </DaxCard>
              ))}
            </div>
            <p className="text-xs text-dax-faint">
              Solo aparece lo que ya movió existencia: un borrador o una salida sin autorizar no cuentan.
            </p>
          </>
        )}
    </div>
  )
}

// ── Pantalla ─────────────────────────────────────────────────────────────────
export function Bodega() {
  const navigate = useNavigate()
  const esTelefono = useEsTelefono()
  const user = useAuthStore((s) => s.user)
  const oficina = esOficina(user?.role)
  const [params, setParams] = useSearchParams()

  const [ubicaciones, setUbicaciones] = useState<Ubicacion[] | null>(null)
  const [errorUbicaciones, setErrorUbicaciones] = useState<string | null>(null)
  const [ubicacionId, setUbicacionId] = useState<number | null>(null)
  const [pendientes, setPendientes] = useState<Pendientes>(SIN_PENDIENTES)
  const [eligeSalida, setEligeSalida] = useState(false)
  const [creando, setCreando] = useState(false)

  // La pestaña vive en la URL para que «atrás» desde un documento regrese a donde estabas.
  const pedida = params.get('tab')
  const pestana: Pestana = pedida === 'movimientos' || pedida === 'recibir' || pedida === 'bitacora' ? pedida
    : pedida === 'autorizaciones' && oficina ? 'autorizaciones' : 'existencias'
  const irA = (p: Pestana) => setParams(p === 'existencias' ? {} : { tab: p }, { replace: true })

  const cargarUbicaciones = useCallback(async () => {
    setErrorUbicaciones(null)
    try {
      const lista = await bodegasApi.ubicaciones()
      setUbicaciones(lista)
      // La última que se usó en este dispositivo, si sigue existiendo; si no, la propia o la primera.
      const guardada = leerUbicacionGuardada()
      const elegida = lista.find((u) => u.id === guardada) ?? lista.find((u) => u.id === user?.branch_id) ?? lista[0]
      setUbicacionId(elegida ? elegida.id : null)
    } catch (err) {
      setUbicaciones([])
      setErrorUbicaciones(detalle(err, 'No se pudo abrir Bodega. Vuelve a intentar en unos segundos.'))
    }
  }, [user?.branch_id])

  useEffect(() => { void cargarUbicaciones() }, [cargarUbicaciones])

  // Contadores de «Por recibir» y «Autorizaciones». Si fallan, las pestañas salen sin número.
  // Se vuelven a pedir al cambiar de pestaña: recibir o autorizar en un documento los mueve.
  useEffect(() => {
    let vigente = true
    bodegasApi.pendientes().then((p) => { if (vigente) setPendientes(p) }).catch(() => { /* sin contador */ })
    return () => { vigente = false }
  }, [pestana])

  const elegirUbicacion = (id: number) => { setUbicacionId(id); guardarUbicacion(id) }

  const crear = async (tipo: TipoMovimiento) => {
    if (!ubicacionId) { toast.warning('Elige la ubicación'); return }
    setCreando(true)
    try {
      const mov = await bodegasApi.crear({ tipo, branch_id: ubicacionId })
      setEligeSalida(false)
      navigate(`/bodega/movimientos/${mov.id}`)
    } catch (err) {
      toast.error(detalle(err, 'No se pudo crear el documento'))
    } finally {
      setCreando(false)
    }
  }

  const variasUbicaciones = (ubicaciones?.length ?? 0) > 1
  const actual = ubicaciones?.find((u) => u.id === ubicacionId) ?? null
  const rotuloUbicacion = (u: Ubicacion) => {
    const tipo = TIPO_UBICACION[u.tipo]
    return tipo && !u.nombre.toLowerCase().includes(tipo.toLowerCase()) ? `${u.nombre} · ${tipo}` : u.nombre
  }

  const porAutorizar = pendientes.salidas_por_aprobar + pendientes.diferencias_por_resolver
  const pestanas: { clave: Pestana; rotulo: string; aviso?: number; queAvisa?: string }[] = [
    { clave: 'existencias', rotulo: 'Existencias' },
    { clave: 'movimientos', rotulo: 'Movimientos' },
    { clave: 'recibir', rotulo: 'Por recibir', aviso: pendientes.por_recibir, queAvisa: 'por recibir' },
    { clave: 'bitacora', rotulo: 'Bitácora' },
    ...(oficina ? [{ clave: 'autorizaciones' as const, rotulo: 'Autorizaciones', aviso: porAutorizar, queAvisa: 'por autorizar' }] : []),
  ]

  return (
    <div className="space-y-5">
      <CabeceraPagina
        titulo={<h1 className="dax-titulo-pagina">Bodega</h1>}
        descripcion={actual && !variasUbicaciones ? rotuloUbicacion(actual) : 'Lo que hay, lo que entra, lo que sale y lo que va en camino.'}
        acciones={ubicacionId ? (
          <>
            <button type="button" onClick={() => crear('TRASPASO')} disabled={creando} className="dax-btn-secondary text-sm">
              <i className="fa-solid fa-truck" aria-hidden="true" /> Traspaso
            </button>
            <button type="button" onClick={() => setEligeSalida(true)} disabled={creando} className="dax-btn-secondary text-sm">
              <i className="fa-solid fa-minus" aria-hidden="true" /> Salida
            </button>
          </>
        ) : undefined}
        accionPrincipal={ubicacionId ? (
          <button type="button" onClick={() => crear('ENTRADA_PROVEEDOR')} disabled={creando} className="dax-btn-primary text-sm justify-center">
            {creando && !eligeSalida
              ? <i className="fa-solid fa-spinner fa-spin" aria-hidden="true" />
              : <i className="fa-solid fa-plus" aria-hidden="true" />} Entrada
          </button>
        ) : undefined}
      />

      {ubicaciones === null ? <Spinner text="Cargando..." /> : errorUbicaciones ? (
        <AvisoError texto={errorUbicaciones} onReintentar={() => { setUbicaciones(null); void cargarUbicaciones() }} />
      ) : ubicaciones.length === 0 ? (
        <DaxCard>
          <p className="text-sm text-dax-text">Tu usuario no tiene una sucursal asignada.</p>
          <p className="text-sm text-dax-muted mt-1">Pide a quien administra el sistema que te asigne una para usar Bodega.</p>
        </DaxCard>
      ) : (
        <>
          {variasUbicaciones && (
            <label className="block max-w-sm">
              <span className="block text-xs text-dax-muted mb-1">Ubicación</span>
              <select className="dax-input w-full min-h-[44px]" value={ubicacionId ?? ''}
                onChange={(e) => elegirUbicacion(Number(e.target.value))}>
                {ubicaciones.map((u) => <option key={u.id} value={u.id}>{rotuloUbicacion(u)}</option>)}
              </select>
            </label>
          )}

          <div role="tablist" aria-label="Secciones de Bodega" className="flex gap-1 border-b border-dax-border-dim overflow-x-auto">
            {pestanas.map((p) => {
              const activa = p.clave === pestana
              return (
                <button
                  key={p.clave}
                  type="button"
                  role="tab"
                  id={`bodega-tab-${p.clave}`}
                  aria-selected={activa}
                  aria-controls="bodega-panel"
                  onClick={() => irA(p.clave)}
                  className={`min-h-[44px] px-4 -mb-px border-b-2 text-sm font-medium whitespace-nowrap transition-colors ${
                    activa ? 'border-dax-accent text-dax-text' : 'border-transparent text-dax-muted hover:text-dax-text'
                  }`}
                >
                  {p.rotulo}
                  {!!p.aviso && (
                    <span className="ml-2 inline-flex items-center justify-center min-w-[20px] h-5 px-1.5 rounded-full text-[11px] font-semibold bg-dax-accent text-dax-on-accent"
                      aria-label={`${p.aviso} ${p.queAvisa ?? ''}`}>
                      {p.aviso > 99 ? '99+' : p.aviso}
                    </span>
                  )}
                </button>
              )
            })}
          </div>

          <div role="tabpanel" id="bodega-panel" aria-labelledby={`bodega-tab-${pestana}`}>
            {pestana === 'existencias' && ubicacionId && (
              <Existencias ubicacionId={ubicacionId} esTelefono={esTelefono} />
            )}
            {pestana === 'movimientos' && (
              <Movimientos key="movimientos" ubicacionId={ubicacionId} bandeja="historial"
                muestraUbicacion={false} esTelefono={esTelefono} />
            )}
            {pestana === 'recibir' && (
              <Movimientos key="recibir" ubicacionId={null} bandeja="recibir"
                muestraUbicacion={false} esTelefono={esTelefono}
                onTotal={(n) => setPendientes((p) => ({ ...p, por_recibir: n }))} />
            )}
            {pestana === 'bitacora' && ubicacionId && <BitacoraDia ubicacionId={ubicacionId} />}
            {pestana === 'autorizaciones' && (
              <Movimientos key="autorizaciones" ubicacionId={null} bandeja="autorizar"
                muestraUbicacion={variasUbicaciones} esTelefono={esTelefono} />
            )}
          </div>
        </>
      )}

      <Modal open={eligeSalida} onClose={() => { if (!creando) setEligeSalida(false) }} title="¿Qué tipo de salida es?" size="sm">
        <div className="space-y-2">
          {TIPOS_SALIDA.map((tipo) => (
            <button
              key={tipo}
              type="button"
              disabled={creando}
              onClick={() => crear(tipo as TipoMovimiento)}
              className="dax-btn-secondary w-full min-h-[56px] flex-col !items-start !rounded-xl !gap-0.5 text-left disabled:opacity-40"
            >
              <span className="text-sm font-semibold text-dax-text">{TIPOS[tipo]}</span>
              <span className="text-xs font-normal text-dax-muted">{AYUDA_SALIDA[tipo]}</span>
            </button>
          ))}
          <p className="text-xs text-dax-faint pt-1">Las piezas se descuentan cuando alguien autoriza la salida.</p>
        </div>
      </Modal>
    </div>
  )
}
