// frontend/src/pages/bodega/DocumentoBodega.tsx
import { useCallback, useEffect, useRef, useState, type KeyboardEvent } from 'react'
import { Link, useParams } from 'react-router-dom'

import { bodegasApi, type Existencia, type MovimientoDetalle, type Resolucion, type Ubicacion } from '../../api/bodegas'
import { Badge } from '../../components/ui/Badge'
import { CabeceraPagina } from '../../components/ui/CabeceraPagina'
import { confirm } from '../../components/ui/ConfirmDialog'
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
  aLineasIn, accionesPermitidas, agregarRenglon, cantidadTexto, coincidenciaUnica, diferencia, esEntrada, esOficina,
  esSalida, esTraspaso, etiquetaEstado, etiquetaResolucion, etiquetaTipo, faltaExistencia, leerRecepcion,
  llevaProveedor, muestraCosto, opcionesResolucion, renglonDeLinea, textoDiferencia, totalPiezas, validarEnvio,
  validarRenglones, varianteEstado, type Renglon,
} from './documento'

/**
 * Documento de bodega (`/bodega/movimientos/:id`): una entrada de proveedor,
 * una salida (merma, devolución a proveedor, uso interno) o un traspaso.
 *
 * Traspaso: el origen lo envía (sale de su existencia y queda en tránsito), el
 * destino cuenta lo que llegó y, si no cuadra, oficina aclara cada renglón.
 *
 * Solo el borrador se edita. La entrada se aplica directo y suma existencia;
 * la salida se manda a autorizar (aparta las piezas) y se descuenta hasta que
 * oficina la autoriza. Qué botones salen lo decide `accionesPermitidas`
 * (documento.ts); el servidor es quien autoriza de verdad y su `detail` se
 * muestra tal cual. El bodeguero no ve costos: el servidor no se los manda.
 */

type Accion = 'guardar' | 'cancelar' | 'aplicar' | 'solicitar' | 'aprobar' | 'rechazar' | 'enviar' | 'recibir' | 'resolver'

const estadoHttp = (err: unknown) => (err as { response?: { status?: number } })?.response?.status
const detalle = (err: unknown, respaldo: string) =>
  errorDetailText((err as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail, respaldo)

const fechaHora = (iso: string | null) =>
  (iso ? new Date(iso).toLocaleString('es-MX', { day: '2-digit', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' }) : '—')

/** Quién cerró el documento, según cómo terminó. */
const VERBO_CIERRE: Record<string, string> = {
  APROBADA: 'Autorizó', RECHAZADA: 'Rechazó', APLICADA: 'Aplicó', CANCELADA: 'Canceló',
}

export function DocumentoBodega() {
  const { id } = useParams()
  const movId = Number(id)
  const esTelefono = useEsTelefono()
  const user = useAuthStore((s) => s.user)
  const rol = user?.role

  const [mov, setMov] = useState<MovimientoDetalle | null>(null)
  const [errorCarga, setErrorCarga] = useState<string | null>(null)
  const [motivo, setMotivo] = useState('')
  const [proveedor, setProveedor] = useState('')
  const [notas, setNotas] = useState('')
  const [renglones, setRenglones] = useState<Renglon[]>([])
  const [sucio, setSucio] = useState(false)
  const [ocupado, setOcupado] = useState<Accion | null>(null)

  const [texto, setTexto] = useState('')
  const [resultados, setResultados] = useState<Existencia[] | null>(null)
  const [buscando, setBuscando] = useState(false)
  const [ultimo, setUltimo] = useState('')
  const pedido = useRef(0)
  const buscadorRef = useRef<HTMLInputElement | null>(null)
  const cantidadRefs = useRef(new Map<string, HTMLInputElement>())
  const enfocarCantidad = useRef<string | null>(null)

  const [rechazando, setRechazando] = useState(false)
  const [notaRechazo, setNotaRechazo] = useState('')

  // Traspaso: a dónde va, lo que cuenta el destino y cómo aclara oficina cada diferencia.
  const [destinos, setDestinos] = useState<Ubicacion[]>([])
  const [destinoId, setDestinoId] = useState<number | null>(null)
  const [contado, setContado] = useState<Record<number, string>>({})
  const [aclaraciones, setAclaraciones] = useState<Record<number, Resolucion | ''>>({})
  const [notaAclaracion, setNotaAclaracion] = useState('')

  // Lo que manda el servidor pisa lo capturado: se llama al cargar y tras cada acción.
  const sincronizar = useCallback((d: MovimientoDetalle) => {
    setMov(d)
    setMotivo(d.motivo ?? '')
    setProveedor(d.proveedor ?? '')
    setNotas(d.notas ?? '')
    setRenglones(d.lineas.map(renglonDeLinea))
    setDestinoId(d.destino_branch_id)
    setContado({})
    setAclaraciones({})
    setNotaAclaracion('')
    setSucio(false)
  }, [])

  const cargar = useCallback(async () => {
    if (!Number.isInteger(movId) || movId <= 0) { setErrorCarga('Documento no encontrado'); return }
    setErrorCarga(null)
    try {
      sincronizar(await bodegasApi.ver(movId))
    } catch (err) {
      setErrorCarga(detalle(err, 'No se pudo abrir el documento. Vuelve a intentar en unos segundos.'))
    }
  }, [movId, sincronizar])

  useEffect(() => { void cargar() }, [cargar])

  // Tras agregar con un toque, el cursor cae en la cantidad de ese renglón.
  useEffect(() => {
    const pendiente = enfocarCantidad.current
    if (!pendiente) return
    enfocarCantidad.current = null
    const caja = cantidadRefs.current.get(pendiente)
    caja?.focus()
    caja?.select()
  }, [renglones])

  const acciones = accionesPermitidas({
    estado: mov?.estado, tipo: mov?.tipo, rol, esAutor: !!mov && mov.creado_por_user_id === user?.id,
    sucursalUsuario: user?.branch_id, destinoId: mov?.destino_branch_id,
  })
  const editable = acciones.guardar
  const conCosto = muestraCosto(rol, mov?.tipo)
  const entrada = esEntrada(mov?.tipo)
  const salida = esSalida(mov?.tipo)
  const traspaso = esTraspaso(mov?.tipo)
  const pendiente = mov?.estado === 'PENDIENTE'

  // Los destinos solo hacen falta para elegir uno: en el borrador de un traspaso.
  const pideDestinos = traspaso && editable
  useEffect(() => {
    if (!pideDestinos) return
    let vigente = true
    bodegasApi.destinos()
      .then((lista) => { if (vigente) setDestinos(lista) })
      .catch((err) => { if (vigente) toast.error(detalle(err, 'No se pudieron cargar las ubicaciones de destino')) })
    return () => { vigente = false }
  }, [pideDestinos])

  // ── Buscador de producto ───────────────────────────────────────────────────
  // Entrada: todo el catálogo (puede llegar algo que aquí nunca ha existido).
  // Salida: solo lo que hay en la ubicación.
  const buscar = useCallback(async (q: string): Promise<Existencia[] | null> => {
    if (!mov) return null
    const mio = ++pedido.current
    setBuscando(true)
    try {
      const pagina = await bodegasApi.existencias({ branch_id: mov.branch_id, q, todas: entrada || undefined, limit: 8 })
      if (mio !== pedido.current) return null
      setResultados(pagina.items)
      return pagina.items
    } catch (err) {
      if (mio !== pedido.current) return null
      setResultados(null)
      toast.error(detalle(err, 'No se pudo buscar el producto'))
      return null
    } finally {
      if (mio === pedido.current) setBuscando(false)
    }
  }, [mov, entrada])

  // `buscar` se renueva con cada recarga del documento; el efecto solo debe correr al escribir.
  const buscarRef = useRef(buscar)
  useEffect(() => { buscarRef.current = buscar }, [buscar])

  useEffect(() => {
    if (!editable) return
    const q = texto.trim()
    if (q.length < 2) { pedido.current++; setResultados(null); setBuscando(false); return }
    const t = window.setTimeout(() => { void buscarRef.current(q) }, 300)
    return () => window.clearTimeout(t)
  }, [texto, editable])

  const agregar = (p: Existencia, alTerminar: 'buscador' | 'cantidad') => {
    const r = agregarRenglon(renglones, p)
    const cantidad = r.renglones.find((x) => x.variant_id === p.variant_id)?.cantidad ?? '1'
    setRenglones(r.renglones)
    setSucio(true)
    setUltimo(`${p.nombre}: ${cantidadTexto(cantidad)} ${cantidad === '1' ? 'pieza' : 'piezas'}`)
    pedido.current++ // una búsqueda que venga en camino ya no pinta resultados
    setTexto('')
    setResultados(null)
    setBuscando(false)
    if (alTerminar === 'cantidad') enfocarCantidad.current = p.variant_id
    else buscadorRef.current?.focus()
  }

  // Enter (o el escáner, que teclea el código y manda Enter): si queda un solo
  // producto se agrega y el cursor sigue en el buscador para la siguiente pieza.
  const alTeclearBuscador = async (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key !== 'Enter') return
    e.preventDefault()
    const q = texto.trim()
    if (!q) return
    const items = await buscar(q)
    if (!items) return
    const unico = coincidenciaUnica(items, q)
    if (unico) { agregar(unico, 'buscador'); return }
    if (items.length === 0) {
      toast.warning(entrada ? `No hay ningún producto con «${q}»` : `No hay «${q}» en esta ubicación`)
    }
  }

  const cambiarRenglon = (variantId: string, cambio: Partial<Renglon>) => {
    setRenglones((rs) => rs.map((r) => (r.variant_id === variantId ? { ...r, ...cambio } : r)))
    setSucio(true)
  }
  const quitarRenglon = (variantId: string) => {
    setRenglones((rs) => rs.filter((r) => r.variant_id !== variantId))
    setSucio(true)
  }

  // ── Acciones ───────────────────────────────────────────────────────────────
  const cuerpo = () => ({
    notas: notas.trim() || null,
    ...(salida ? { motivo: motivo.trim() || null } : {}),
    ...(llevaProveedor(mov?.tipo) ? { proveedor: proveedor.trim() || null } : {}),
    ...(traspaso && destinoId ? { destino_branch_id: destinoId } : {}),
    lineas: aLineasIn(renglones, conCosto),
  })

  /** Corre una acción, pinta lo que devuelve el servidor y avisa. Devuelve si salió bien. */
  const ejecutar = async (accion: Accion, tarea: () => Promise<MovimientoDetalle>, exito: string): Promise<boolean> => {
    setOcupado(accion)
    try {
      sincronizar(await tarea())
      toast.success(exito)
      return true
    } catch (err) {
      toast.error(detalle(err, 'No se pudo completar. Vuelve a intentar.'))
      // 409/404: el documento cambió por otro lado (alguien más lo aplicó, autorizó
      // o canceló). Se vuelve a leer para no dejar botones que ya no aplican.
      const http = estadoHttp(err)
      if (http === 409 || http === 404) await cargar()
      return false
    } finally {
      setOcupado(null)
    }
  }

  const guardar = () => {
    const problema = validarRenglones(renglones, conCosto)
    if (problema) { toast.warning(problema); return }
    void ejecutar('guardar', () => bodegasApi.editar(movId, cuerpo()), 'Borrador guardado')
  }

  /** Aplicar y solicitar guardan primero lo capturado: lo que se manda es lo que se ve. */
  const enviar = async (accion: 'aplicar' | 'solicitar') => {
    if (!mov) return
    const problema = validarEnvio({ tipo: mov.tipo, motivo, renglones, conCosto })
    if (problema) { toast.warning(problema); return }
    if (accion === 'aplicar') {
      const piezas = cantidadTexto(totalPiezas(renglones))
      const ok = await confirm({
        title: 'Aplicar entrada',
        message: `Se suman ${piezas} piezas a la existencia de ${mov.ubicacion}. Después ya no se puede cambiar.`,
        confirmText: 'Aplicar entrada', cancelText: 'Seguir revisando', variant: 'info',
      })
      if (!ok) return
    }
    await ejecutar(accion, async () => {
      sincronizar(await bodegasApi.editar(movId, cuerpo()))
      return accion === 'aplicar' ? bodegasApi.aplicar(movId) : bodegasApi.solicitar(movId)
    }, accion === 'aplicar' ? 'Entrada aplicada' : 'Salida enviada a autorización')
  }

  // ── Traspaso ───────────────────────────────────────────────────────────────
  const enviarTraspaso = async () => {
    if (!mov) return
    const problema = validarEnvio({ tipo: mov.tipo, motivo, renglones, destinoId })
    if (problema) { toast.warning(problema); return }
    const destino = destinos.find((d) => d.id === destinoId)?.nombre ?? mov.destino ?? 'el destino'
    const ok = await confirm({
      title: 'Enviar traspaso',
      message: `Salen ${cantidadTexto(totalPiezas(renglones))} piezas de ${mov.ubicacion} hacia ${destino}. `
        + 'Quedan en tránsito hasta que el destino las reciba. Después ya no se puede cambiar.',
      confirmText: 'Enviar', cancelText: 'Seguir revisando', variant: 'info',
    })
    if (!ok) return
    await ejecutar('enviar', async () => {
      sincronizar(await bodegasApi.editar(movId, cuerpo()))
      return bodegasApi.enviar(movId)
    }, 'Traspaso enviado')
  }

  const recibirTraspaso = async () => {
    if (!mov) return
    const leido = leerRecepcion(renglones, contado)
    if (leido.problema !== null) { toast.warning(leido.problema); return }
    const distintos = renglones.filter((r) => Number(contado[r.id] ?? r.cantidad) !== Number(r.cantidad)).length
    const ok = await confirm({
      title: 'Confirmar recepción',
      message: distintos === 0
        ? `Llegó completo: entran ${cantidadTexto(mov.piezas)} piezas a ${mov.destino ?? 'tu ubicación'}.`
        : `${distintos} ${distintos === 1 ? 'producto no coincide' : 'productos no coinciden'} con lo enviado. `
          + 'Entra lo que contaste y la diferencia queda para que oficina la aclare.',
      confirmText: 'Confirmar', cancelText: 'Volver a contar', variant: distintos === 0 ? 'info' : 'warning',
    })
    if (ok) void ejecutar('recibir', () => bodegasApi.recibir(movId, leido.lineas), 'Traspaso recibido')
  }

  const porAclarar = renglones.filter((r) => !!diferencia(r))
  const resolverTraspaso = async () => {
    const falta = porAclarar.find((r) => !aclaraciones[r.id])
    if (falta) { toast.warning(`Elige qué pasó con «${falta.nombre}».`); return }
    const lineas = porAclarar.map((r) => ({ linea_id: r.id, resolucion: aclaraciones[r.id] as Resolucion }))
    void ejecutar('resolver', () => bodegasApi.resolver(movId, lineas, notaAclaracion.trim()), 'Diferencias resueltas')
  }

  const cancelar = async () => {
    const ok = await confirm({
      title: 'Cancelar documento',
      message: `El documento ${mov?.folio ?? ''} queda cancelado y ya no se puede usar. No mueve existencias.`,
      confirmText: 'Sí, cancelar', cancelText: 'No, conservarlo', variant: 'danger',
    })
    if (ok) void ejecutar('cancelar', () => bodegasApi.cancelar(movId), 'Documento cancelado')
  }

  const aprobar = async () => {
    if (!mov) return
    const ok = await confirm({
      title: 'Autorizar salida',
      message: `Se descuentan ${cantidadTexto(mov.piezas)} piezas de ${mov.ubicacion}. No se puede deshacer.`,
      confirmText: 'Autorizar', cancelText: 'Todavía no', variant: 'warning',
    })
    if (ok) void ejecutar('aprobar', () => bodegasApi.aprobar(movId), 'Salida autorizada')
  }

  const rechazar = async () => {
    const nota = notaRechazo.trim()
    if (!nota) return
    const listo = await ejecutar('rechazar', () => bodegasApi.rechazar(movId, nota), 'Salida rechazada')
    // Si falló, el diálogo sigue abierto con lo escrito (se cierra solo si el documento ya no está pendiente).
    if (listo) { setRechazando(false); setNotaRechazo('') }
  }

  // ── Pintado ────────────────────────────────────────────────────────────────
  const volver = (
    <Link to="/bodega?tab=movimientos" className="dax-btn-ghost text-xs min-h-[44px]">
      <i className="fa-solid fa-arrow-left" aria-hidden="true" /> Bodega
    </Link>
  )

  if (errorCarga) {
    return (
      <div className="space-y-4">
        {volver}
        <DaxCard>
          <div role="alert" className="text-center space-y-3 py-6">
            <p className="text-sm text-dax-danger">{errorCarga}</p>
            <button type="button" onClick={() => { void cargar() }} className="dax-btn-secondary text-xs min-h-[44px]">
              <i className="fa-solid fa-rotate-right" aria-hidden="true" /> Reintentar
            </button>
          </div>
        </DaxCard>
      </div>
    )
  }
  if (!mov) return <Spinner text="Cargando..." />

  const giro = (accion: Accion, icono: string) =>
    <i className={`fa-solid ${ocupado === accion ? 'fa-spinner fa-spin' : icono}`} aria-hidden="true" />
  const enviado = traspaso && !editable   // ya salió del origen (o se canceló sin salir)
  const rotuloCantidad = pendiente ? 'Pedido' : enviado ? 'Enviado' : 'Cantidad'
  const muestraRecibido = traspaso && (acciones.recibir || renglones.some((r) => r.recibida !== null))
  const muestraAclaracion = traspaso && porAclarar.length > 0
  const hayCostos = conCosto && (editable || renglones.some((r) => r.costo !== ''))
  // La existencia de hoy solo viene mientras el documento está vivo (borrador o pendiente).
  const muestraExistencia = editable || pendiente
  const algunFaltante = pendiente && renglones.some(faltaExistencia)
  const existenciaDe = (r: Renglon) => (r.existencia === null ? '—' : cantidadTexto(r.existencia))

  const cajaCantidad = (r: Renglon) => (
    <input
      ref={(el) => { if (el) cantidadRefs.current.set(r.variant_id, el); else cantidadRefs.current.delete(r.variant_id) }}
      type="text"
      inputMode="decimal"
      aria-label={`Cantidad de ${r.nombre}`}
      value={r.cantidad}
      onChange={(e) => cambiarRenglon(r.variant_id, { cantidad: e.target.value })}
      onFocus={(e) => e.target.select()}
      onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); buscadorRef.current?.focus() } }}
      className="dax-input w-24 text-right min-h-[44px]"
    />
  )
  const cajaCosto = (r: Renglon) => (
    <input
      type="text"
      inputMode="decimal"
      aria-label={`Costo por pieza de ${r.nombre}`}
      placeholder="Costo"
      value={r.costo}
      onChange={(e) => cambiarRenglon(r.variant_id, { costo: e.target.value })}
      className="dax-input w-28 text-right min-h-[44px]"
    />
  )
  const botonQuitar = (r: Renglon) => (
    <button type="button" onClick={() => quitarRenglon(r.variant_id)} aria-label={`Quitar ${r.nombre}`}
      className="dax-btn-ghost dax-btn-icon text-dax-danger min-h-[44px] min-w-[44px] justify-center">
      <i className="fa-solid fa-trash" aria-hidden="true" />
    </button>
  )
  const cajaRecibido = (r: Renglon) => (
    <input
      type="text"
      inputMode="decimal"
      aria-label={`Piezas recibidas de ${r.nombre}`}
      value={contado[r.id] ?? r.cantidad}
      onChange={(e) => setContado((c) => ({ ...c, [r.id]: e.target.value }))}
      onFocus={(e) => e.target.select()}
      className="dax-input w-24 text-right min-h-[44px]"
    />
  )
  const selectorAclaracion = (r: Renglon) => (
    <select
      aria-label={`Qué pasó con ${r.nombre}`}
      value={aclaraciones[r.id] ?? ''}
      onChange={(e) => setAclaraciones((a) => ({ ...a, [r.id]: e.target.value as Resolucion | '' }))}
      className="dax-input w-full sm:w-64 text-sm min-h-[44px]"
    >
      <option value="">¿Qué pasó?</option>
      {opcionesResolucion(r).map((o) => <option key={o.clave} value={o.clave}>{o.rotulo}</option>)}
    </select>
  )
  /** Lo recibido de un renglón: la caja mientras se cuenta; después el número y, si no cuadró, cuánto. */
  const recibidoDe = (r: Renglon) => {
    if (acciones.recibir) return cajaRecibido(r)
    if (r.recibida === null) return '—'
    const dif = textoDiferencia(r)
    return <>{cantidadTexto(r.recibida)}{dif && <span className="block text-xs font-normal text-dax-danger">{dif}</span>}</>
  }
  const aclaracionDe = (r: Renglon) => {
    if (!diferencia(r)) return ''
    if (acciones.resolver) return selectorAclaracion(r)
    return r.resolucion ? etiquetaResolucion(r.resolucion) : 'Por aclarar'
  }
  const textoSinRenglones = editable ? 'Busca un producto para agregarlo.' : 'Este documento no tiene productos.'

  return (
    <div className="space-y-5 pb-8">
      <CabeceraPagina
        titulo={<div className="space-y-1">
          {volver}
          <div className="flex items-center gap-3 flex-wrap">
            <h1 className="dax-titulo-pagina font-mono">{mov.folio}</h1>
            <Badge variant={varianteEstado(mov.estado)}>{etiquetaEstado(mov.estado)}</Badge>
          </div>
        </div>}
        descripcion={`${etiquetaTipo(mov.tipo)} · ${traspaso && mov.destino ? `${mov.ubicacion} → ${mov.destino}` : mov.ubicacion} · Capturó ${mov.creado_por ?? '—'} · ${fechaHora(mov.created_at)}`}
      />

      {/* Qué pasó con el documento: enviado, autorizado, rechazado, aplicado o cancelado. */}
      {(!traspaso || mov.estado === 'CANCELADA') && (pendiente || mov.resuelto_at) && (
        <DaxCard>
          {pendiente ? (
            <p className="text-sm text-dax-text">
              <i className="fa-solid fa-hourglass-half mr-2 text-dax-warning" aria-hidden="true" />
              Espera autorización desde {fechaHora(mov.enviado_at)}. Las piezas están apartadas.
            </p>
          ) : (
            <p className="text-sm text-dax-text">
              {VERBO_CIERRE[mov.estado] ?? 'Cerró'} <strong>{mov.resuelto_por ?? '—'}</strong> · {fechaHora(mov.resuelto_at)}
            </p>
          )}
          {mov.nota_resolucion && <p className="text-sm text-dax-muted mt-1">«{mov.nota_resolucion}»</p>}
          {pendiente && esOficina(rol) && !acciones.aprobar && (
            <p className="text-sm text-dax-muted mt-2">Tú capturaste esta salida: la tiene que autorizar otra persona.</p>
          )}
          {algunFaltante && acciones.aprobar && (
            <p role="alert" className="text-sm text-dax-danger mt-2">
              Ya no hay piezas suficientes de algún producto. Revisa los renglones marcados antes de autorizar.
            </p>
          )}
        </DaxCard>
      )}

      {/* Traspaso: dónde van las piezas ahora mismo. */}
      {traspaso && mov.enviado_at && (
        <DaxCard>
          <p className="text-sm text-dax-text">
            Salió de <strong>{mov.ubicacion}</strong> · {fechaHora(mov.enviado_at)}
          </p>
          {mov.estado === 'EN_TRANSITO' && (
            <p className="text-sm text-dax-text mt-1">
              <i className="fa-solid fa-truck mr-2 text-dax-warning" aria-hidden="true" />
              En tránsito hacia <strong>{mov.destino ?? '—'}</strong>. Todavía no cuenta como existencia de nadie.
              {acciones.recibir ? ' Cuenta lo que llegó y confirma.' : ' Lo recibe quien opera el destino.'}
            </p>
          )}
          {mov.recibido_at && (
            <p className="text-sm text-dax-text mt-1">
              Recibió <strong>{mov.recibido_por ?? '—'}</strong> en {mov.destino ?? '—'} · {fechaHora(mov.recibido_at)}
            </p>
          )}
          {mov.estado === 'CON_DIFERENCIA' && (
            <p role="alert" className="text-sm text-dax-danger mt-1">
              Lo contado no coincide con lo enviado. {acciones.resolver
                ? 'Elige qué pasó con cada producto marcado.'
                : 'Administración o gerencia lo tiene que aclarar.'}
            </p>
          )}
          {mov.estado === 'RECIBIDO' && porAclarar.length > 0 && (
            <p className="text-sm text-dax-text mt-1">
              Aclaró <strong>{mov.resuelto_por ?? '—'}</strong> · {fechaHora(mov.resuelto_at)}
            </p>
          )}
          {mov.nota_resolucion && <p className="text-sm text-dax-muted mt-1">«{mov.nota_resolucion}»</p>}
        </DaxCard>
      )}

      {/* Datos del documento */}
      <DaxCard>
        {editable ? (
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            {salida && (
              <label className="block sm:col-span-2">
                <span className="block text-xs text-dax-muted mb-1">Motivo (obligatorio)</span>
                <input className="dax-input w-full min-h-[44px]" value={motivo} maxLength={300}
                  onChange={(e) => { setMotivo(e.target.value); setSucio(true) }}
                  placeholder="Por qué sale la mercancía" />
              </label>
            )}
            {traspaso && (
              <label className="block">
                <span className="block text-xs text-dax-muted mb-1">Destino (a dónde va)</span>
                <select className="dax-input w-full min-h-[44px]" value={destinoId ?? ''}
                  onChange={(e) => { setDestinoId(e.target.value ? Number(e.target.value) : null); setSucio(true) }}>
                  <option value="">Elige la tienda o bodega</option>
                  {destinos.filter((d) => d.id !== mov.branch_id).map((d) => <option key={d.id} value={d.id}>{d.nombre}</option>)}
                </select>
              </label>
            )}
            {llevaProveedor(mov.tipo) && (
              <label className="block">
                <span className="block text-xs text-dax-muted mb-1">Proveedor</span>
                <input className="dax-input w-full min-h-[44px]" value={proveedor} maxLength={200}
                  onChange={(e) => { setProveedor(e.target.value); setSucio(true) }}
                  placeholder="Quién surte la mercancía" />
              </label>
            )}
            <label className="block">
              <span className="block text-xs text-dax-muted mb-1">Notas (opcional)</span>
              <input className="dax-input w-full min-h-[44px]" value={notas} maxLength={500}
                onChange={(e) => { setNotas(e.target.value); setSucio(true) }}
                placeholder="Número de remisión, quién entregó…" />
            </label>
          </div>
        ) : (
          <dl className="grid grid-cols-1 sm:grid-cols-2 gap-x-6 gap-y-3 text-sm">
            {salida && <div className="sm:col-span-2"><dt className="text-xs text-dax-muted">Motivo</dt><dd className="text-dax-text">{mov.motivo || '—'}</dd></div>}
            {traspaso && <div><dt className="text-xs text-dax-muted">Origen</dt><dd className="text-dax-text">{mov.ubicacion}</dd></div>}
            {traspaso && <div><dt className="text-xs text-dax-muted">Destino</dt><dd className="text-dax-text">{mov.destino || '—'}</dd></div>}
            {llevaProveedor(mov.tipo) && <div><dt className="text-xs text-dax-muted">Proveedor</dt><dd className="text-dax-text">{mov.proveedor || '—'}</dd></div>}
            <div><dt className="text-xs text-dax-muted">Notas</dt><dd className="text-dax-text">{mov.notas || '—'}</dd></div>
          </dl>
        )}
      </DaxCard>

      {/* Buscador de producto: solo en borrador */}
      {editable && (
        <div className="space-y-2">
          <label className="block">
            <span className="block text-xs text-dax-muted mb-1">
              Agregar producto {entrada ? '' : `(solo lo que hay en ${traspaso ? mov.ubicacion : 'esta ubicación'})`}
            </span>
            <span className="relative block">
              <input
                ref={buscadorRef}
                type="search"
                autoFocus={!esTelefono}
                autoComplete="off"
                value={texto}
                onChange={(e) => setTexto(e.target.value)}
                onKeyDown={(e) => { void alTeclearBuscador(e) }}
                placeholder="Nombre, SKU o código de barras"
                className="dax-input w-full min-h-[48px] text-base"
                aria-describedby="bodega-ayuda-buscador"
              />
              {buscando && <i className="fa-solid fa-spinner fa-spin absolute right-3 top-1/2 -translate-y-1/2 text-dax-faint" aria-hidden="true" />}
            </span>
          </label>
          <p id="bodega-ayuda-buscador" className="text-xs text-dax-faint">
            Escanea el código o escribe y presiona Enter. Escanear otra vez la misma pieza suma una.
          </p>
          <p aria-live="polite" className="text-xs text-dax-success min-h-[1rem]">{ultimo && `Agregado · ${ultimo}`}</p>

          {resultados !== null && texto.trim().length >= 2 && (
            <DaxCard padding={false}>
              {resultados.length === 0 ? (
                <p className="p-4 text-sm text-dax-faint">
                  {entrada ? 'Ningún producto coincide.' : 'No hay nada con ese nombre o código en esta ubicación.'}
                </p>
              ) : (
                <ul>
                  {resultados.map((p) => (
                    <li key={p.variant_id} className="border-b border-dax-border-dim last:border-b-0">
                      <button type="button" onClick={() => agregar(p, 'cantidad')}
                        className="w-full min-h-[48px] px-4 py-2 flex items-center justify-between gap-3 text-left hover:bg-dax-elevated transition-colors">
                        <span className="min-w-0">
                          <span className="block text-sm text-dax-text truncate">{p.nombre}</span>
                          <span className="block text-xs text-dax-muted font-mono truncate">{[p.sku, p.barcode].filter(Boolean).join(' · ') || 'Sin código'}</span>
                        </span>
                        <span className="text-xs text-dax-muted whitespace-nowrap">
                          {entrada ? `Hay ${cantidadTexto(p.existencia)}` : `Disponible ${cantidadTexto(p.disponible)}`}
                        </span>
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </DaxCard>
          )}
        </div>
      )}

      {/* Renglones */}
      <div className="space-y-2">
        <div className="flex items-baseline justify-between gap-3">
          <h2 className="text-sm font-semibold text-dax-text">Productos</h2>
          <span className="text-xs text-dax-muted">
            {renglones.length} {renglones.length === 1 ? 'producto' : 'productos'} · {cantidadTexto(totalPiezas(renglones))} piezas
          </span>
        </div>

        {esTelefono ? (
          <ListaTarjetas vacio={renglones.length === 0} textoVacio={textoSinRenglones}>
            {renglones.map((r) => (
              <TarjetaFila
                key={r.variant_id}
                titulo={r.nombre}
                subtitulo={r.sku ?? r.barcode ?? ''}
                importe={editable ? undefined : cantidadTexto(r.cantidad)}
                datos={[
                  ...(muestraRecibido && !acciones.recibir ? [{ etiqueta: 'Recibido', valor: recibidoDe(r) }] : []),
                  ...(muestraAclaracion && !acciones.resolver && diferencia(r) ? [{ etiqueta: 'Aclaración', valor: aclaracionDe(r) }] : []),
                  ...(muestraExistencia ? [{
                    etiqueta: 'Hay hoy',
                    valor: <span className={pendiente && faltaExistencia(r) ? 'text-dax-danger font-semibold' : undefined}>{existenciaDe(r)}</span>,
                  }] : []),
                  ...(!editable && hayCostos ? [{ etiqueta: 'Costo por pieza', valor: r.costo || '—' }] : []),
                ]}
                acciones={editable ? (
                  <>
                    {cajaCantidad(r)}
                    {conCosto && cajaCosto(r)}
                    <span className="flex-1" />
                    {botonQuitar(r)}
                  </>
                ) : acciones.recibir ? (
                  <label className="flex items-center gap-2 text-xs text-dax-muted">Llegaron {cajaRecibido(r)}</label>
                ) : acciones.resolver && diferencia(r) ? (
                  <div className="w-full space-y-1">
                    <span className="block text-xs text-dax-danger">{textoDiferencia(r)}</span>
                    {selectorAclaracion(r)}
                  </div>
                ) : undefined}
              />
            ))}
          </ListaTarjetas>
        ) : (
          <DaxCard padding={false}>
            {renglones.length === 0 ? (
              <div className="p-10 text-center text-dax-faint">{textoSinRenglones}</div>
            ) : (
              <TablaDesplazable sangrado={false}>
                <table className="dax-table w-full">
                  <thead>
                    <tr>
                      <th>Producto</th>
                      <th>SKU</th>
                      {muestraExistencia && <th className="text-right">Hay hoy</th>}
                      <th className="text-right">{rotuloCantidad}</th>
                      {muestraRecibido && <th className="text-right">Recibido</th>}
                      {muestraAclaracion && <th>Aclaración</th>}
                      {hayCostos && <th className="text-right">Costo por pieza</th>}
                      {editable && <th><span className="sr-only">Quitar</span></th>}
                    </tr>
                  </thead>
                  <tbody>
                    {renglones.map((r) => {
                      const falta = pendiente && faltaExistencia(r)
                      return (
                        <tr key={r.variant_id}>
                          <td className="text-sm text-dax-text">{r.nombre}</td>
                          <td className="font-mono text-xs whitespace-nowrap">{r.sku || '—'}</td>
                          {muestraExistencia && (
                            <td className={`text-right whitespace-nowrap ${falta ? 'text-dax-danger font-semibold' : ''}`}>
                              {existenciaDe(r)}
                              {falta && <span className="block text-xs font-normal">No alcanza</span>}
                            </td>
                          )}
                          <td className="text-right whitespace-nowrap font-medium text-dax-text">
                            {editable ? cajaCantidad(r) : cantidadTexto(r.cantidad)}
                          </td>
                          {muestraRecibido && <td className="text-right whitespace-nowrap font-medium text-dax-text">{recibidoDe(r)}</td>}
                          {muestraAclaracion && <td className="text-sm">{aclaracionDe(r)}</td>}
                          {hayCostos && <td className="text-right whitespace-nowrap">{editable ? cajaCosto(r) : (r.costo || '—')}</td>}
                          {editable && <td className="text-right">{botonQuitar(r)}</td>}
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              </TablaDesplazable>
            )}
          </DaxCard>
        )}
      </div>

      {/* Botones según estado y rol */}
      {acciones.resolver && (
        <label className="block max-w-xl">
          <span className="block text-xs text-dax-muted mb-1">Nota de la aclaración (opcional)</span>
          <input className="dax-input w-full min-h-[44px]" value={notaAclaracion} maxLength={300}
            onChange={(e) => setNotaAclaracion(e.target.value)} placeholder="Qué se revisó y con quién" />
        </label>
      )}
      {(editable || acciones.aprobar || acciones.rechazar || acciones.recibir || acciones.resolver) && (
        <div className="flex flex-wrap items-center gap-2">
          {acciones.enviar && (
            <button type="button" onClick={() => { void enviarTraspaso() }} disabled={ocupado !== null}
              className="dax-btn-primary min-h-[44px] justify-center max-sm:w-full disabled:opacity-40">
              {giro('enviar', 'fa-truck')} Enviar traspaso
            </button>
          )}
          {acciones.recibir && (
            <button type="button" onClick={() => { void recibirTraspaso() }} disabled={ocupado !== null}
              className="dax-btn-primary min-h-[44px] justify-center max-sm:w-full disabled:opacity-40">
              {giro('recibir', 'fa-box-open')} Confirmar recepción
            </button>
          )}
          {acciones.resolver && (
            <button type="button" onClick={() => { void resolverTraspaso() }} disabled={ocupado !== null}
              className="dax-btn-primary min-h-[44px] justify-center max-sm:w-full disabled:opacity-40">
              {giro('resolver', 'fa-check')} Resolver diferencias
            </button>
          )}
          {acciones.aplicar && (
            <button type="button" onClick={() => { void enviar('aplicar') }} disabled={ocupado !== null}
              className="dax-btn-primary min-h-[44px] justify-center max-sm:w-full disabled:opacity-40">
              {giro('aplicar', 'fa-check')} Aplicar entrada
            </button>
          )}
          {acciones.solicitar && (
            <button type="button" onClick={() => { void enviar('solicitar') }} disabled={ocupado !== null}
              className="dax-btn-primary min-h-[44px] justify-center max-sm:w-full disabled:opacity-40">
              {giro('solicitar', 'fa-paper-plane')} Pedir autorización
            </button>
          )}
          {acciones.aprobar && (
            <button type="button" onClick={() => { void aprobar() }} disabled={ocupado !== null}
              className="dax-btn-primary min-h-[44px] justify-center max-sm:w-full disabled:opacity-40">
              {giro('aprobar', 'fa-check')} Autorizar
            </button>
          )}
          {acciones.rechazar && (
            <button type="button" onClick={() => setRechazando(true)} disabled={ocupado !== null}
              className="dax-btn-danger min-h-[44px] justify-center max-sm:w-full disabled:opacity-40">
              <i className="fa-solid fa-xmark" aria-hidden="true" /> Rechazar
            </button>
          )}
          {acciones.guardar && (
            <button type="button" onClick={guardar} disabled={ocupado !== null || !sucio}
              className="dax-btn-secondary min-h-[44px] justify-center max-sm:flex-1 disabled:opacity-40">
              {giro('guardar', 'fa-floppy-disk')} Guardar borrador
            </button>
          )}
          {acciones.cancelar && (
            <button type="button" onClick={() => { void cancelar() }} disabled={ocupado !== null}
              className="dax-btn-ghost text-dax-danger min-h-[44px] justify-center max-sm:flex-1 disabled:opacity-40">
              {giro('cancelar', 'fa-ban')} Cancelar documento
            </button>
          )}
          {editable && sucio && <span className="text-xs text-dax-warning" aria-live="polite">Hay cambios sin guardar</span>}
        </div>
      )}

      <Modal
        open={rechazando && acciones.rechazar}
        onClose={() => { if (ocupado === null) setRechazando(false) }}
        title="Rechazar salida"
        size="sm"
        footer={<>
          <button type="button" onClick={() => setRechazando(false)} disabled={ocupado !== null} className="dax-btn-secondary flex-1 justify-center">
            Volver
          </button>
          <button type="button" onClick={() => { void rechazar() }} disabled={ocupado !== null || !notaRechazo.trim()}
            className="dax-btn-danger flex-1 justify-center disabled:opacity-40">
            {giro('rechazar', 'fa-xmark')} Rechazar
          </button>
        </>}
      >
        <label className="block">
          <span className="block text-sm text-dax-text mb-2">¿Por qué se rechaza? Lo va a leer quien la capturó.</span>
          <textarea className="dax-input w-full" rows={3} maxLength={300} value={notaRechazo}
            onChange={(e) => setNotaRechazo(e.target.value)} placeholder="Ejemplo: falta la foto de la pieza dañada" />
        </label>
        <p className="text-xs text-dax-faint mt-2">Las piezas dejan de estar apartadas y no se descuenta nada.</p>
      </Modal>
    </div>
  )
}
