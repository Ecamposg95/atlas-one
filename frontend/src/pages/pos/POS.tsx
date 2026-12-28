import { lazy, Suspense, useEffect, useState, useCallback, useRef } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { cashApi } from '../../api/cash'
import { salesApi, parkedTicketsApi } from '../../api/sales'
import type { CartItem } from '../../types/sales'
import { saleLabel } from '../../types/sales'
import { buildSaleItems } from './saleItems'
import { customerFields, customerFromCartJson } from './customerPayload'
import { printerApi } from '../../api/printer'
import { requierePin } from '../../utils/reimpresion'
import { debeAbrirCajonSinTicket, guardarCajonAlCobrar, leerCajonAlCobrar } from '../../utils/cajon'
import client from '../../api/client'
import { usePOSStore } from '../../store/posStore'
import { useAuthStore } from '../../store/authStore'
import { useCapacidad, useEnabledModulesStore } from '../../store/enabledModulesStore'
import { saneaCobro } from '../../utils/capacidades'
import { useEsTelefono } from '../../hooks/useIsMobile'
import { useExchangeRateStore } from '../../store/exchangeRateStore'
import { useCardSurchargeStore } from '../../store/cardSurchargeStore'
import { isCardSurchargeError, surchargeFor } from './cardSurcharge'
import type { CashSession } from '../../types/cash'

import { ProductSearch } from '../../components/pos/ProductSearch'
import { CartPanel } from '../../components/pos/CartPanel'
import { PendingOrders } from '../../components/pos/PendingOrders'
import { SessionModal } from '../../components/pos/modals/SessionModal'
import { CashPaymentModal } from '../../components/pos/modals/CashPaymentModal'
import { CardPaymentModal } from '../../components/pos/modals/CardPaymentModal'
import { TransferPaymentModal } from '../../components/pos/modals/TransferPaymentModal'
import { MixedPaymentModal } from '../../components/pos/modals/MixedPaymentModal'
import { ReturnModal } from '../../components/pos/modals/ReturnModal'
import { ValeModal } from '../../components/pos/modals/ValeModal'
import { repartoConVale, useValeStore } from '../../store/valeStore'
import { referenciaDeVale } from '../../api/vales'
import { CashMovementModal } from '../../components/pos/modals/CashMovementModal'
import { CloseSessionModal } from '../../components/pos/modals/CloseSessionModal'
import { TicketWhatsappModal } from '../../components/pos/modals/TicketWhatsappModal'
import type { SalesDocument } from '../../types/sales'
import { formatCurrency } from '../../utils/currency'
import { errorDetailText } from '../../utils/errorDetail'
import {
  enqueueSale,
  listPending,
  paidAmountOf,
  removePending,
  retryRejected,
  flushPending,
  isNetworkError,
  esRechazoDefinitivo,
  type DuenoVenta,
  type PendingSale,
} from '../../utils/offlineQueue'
import { confirm } from '../../components/ui/ConfirmDialog'
import { LimiteDeError } from '../../components/ui/LimiteDeError'
import { toast as toastGlobal } from '../../store/toastStore'

// Alta con el formulario único (SP1-c): chunk propio, no viaja en POS-*.js.
const AltaRapidaProducto = lazy(() => import('../../components/pos/AltaRapidaProducto'))

type PayMethod = 'CASH' | 'CARD' | 'TRANSFER' | 'MIXED'
type LeftTab = 'products' | 'pending'
// `sticky`: el aviso NO se va solo. Se reserva para el dinero que se perdió
// (una venta encolada que el backend descartó): un toast de 3.5 s se lo puede
// comer el ruido del mostrador y nadie se entera del descuadre.
type Toast = { msg: string; type: 'success' | 'error'; sticky?: boolean }

export function POS() {
  const { user } = useAuthStore()
  const store = usePOSStore()
  const clientUuidRef = useRef<string | null>(null)
  // Carrito vacío = cobro nuevo: nunca reusar la llave del anterior (el
  // backend devolvería la venta pasada en vez de registrar esta).
  useEffect(() => { if (store.cart.length === 0) clientUuidRef.current = null }, [store.cart.length])
  // Dueño de una venta encolada: solo su sesión la reenvía.
  const duenoActual = (): DuenoVenta | undefined => {
    const a = useAuthStore.getState()
    return a.user ? { user_id: a.user.id, org_id: a.org?.id ?? null, branch_id: a.branch?.id ?? null } : undefined
  }
  const total = usePOSStore((s) => s.total())
  const itemCount = usePOSStore((s) => s.itemCount())
  const pendingCount = usePOSStore((s) => s.parkedTickets.length)
  const savedPrinterName = usePOSStore((s) => s.printerName)
  const hayPropina = useCapacidad('propina')
  const hayFactura = useCapacidad('factura')
  // `capacidades` arranca vacia y se llena cuando responde /users/me/context. Sin
  // esta bandera, "todavia no se" es indistinguible de "no lo tiene contratado", y
  // todo lo que decide con esa respuesta se equivoca en la primera carga.
  const capsListas = useEnabledModulesStore((s) => s.loaded)

  // El estado del carrito no puede contradecir a la capacidad: si no, la pantalla
  // suma el 16 % de un IVA que el servidor no va a cobrar y la terminal cobra de
  // mas. Entra por reanudar un ticket pausado antes del despliegue, y tambien por
  // una sesion que cambio de organizacion sin recargar.
  useEffect(() => {
    if (!capsListas) return
    if (!hayFactura && store.requiresInvoice) store.setRequiresInvoice(false)
    if (!hayPropina && store.tip) store.setTip(0)
  }, [capsListas, hayFactura, hayPropina, store.requiresInvoice, store.tip])

  // En teléfono (< md) el POS es de una sola columna: el buscador ocupa la
  // pantalla y el carrito vive en una hoja inferior. El corte se decide en JS
  // —y no solo con clases— para que el `CartPanel` exista UNA vez en el árbol:
  // duplicarlo con `hidden`/`md:flex` montaría dos veces sus modales internos
  // (ficha de producto, cliente) y dos suscripciones al store.
  const esTelefono = useEsTelefono()
  const [carritoAbierto, setCarritoAbierto] = useState(false)
  // Ticket por WhatsApp: en teléfono no hay agente de impresión. Tras cobrar
  // queda un aviso con el botón; se va solo al empezar la siguiente venta.
  const [ticketWa, setTicketWa] = useState<{ id: string; venta?: SalesDocument } | null>(null)
  const [avisoVenta, setAvisoVenta] = useState<{ id: string; folio: string } | null>(null)
  useEffect(() => { if (itemCount > 0) setAvisoVenta(null) }, [itemCount])

  const [checkingSession, setCheckingSession] = useState(true)
  const [showSessionModal, setShowSessionModal] = useState(false)
  const [payModal, setPayModal] = useState<PayMethod | null>(null)
  // Vale de tienda cargado en esta venta (cambio de producto o código tecleado):
  // cubre lo que alcance del total y el resto se cobra por el medio de siempre.
  const vale = useValeStore((s) => s.vale)
  const usarVale = useValeStore((s) => s.usar)
  const quitarVale = useValeStore((s) => s.quitar)
  const [valeModal, setValeModal] = useState(false)
  const { aplica: valeAplica, porCobrar } = repartoConVale(total, vale)
  const [returnModal, setReturnModal] = useState(false)
  const [leftTab, setLeftTab] = useState<LeftTab>('products')
  const [toast, setToast] = useState<Toast | null>(null)
  const [cashMovement, setCashMovement] = useState<'IN' | 'OUT' | null>(null)
  const [closingSession, setClosingSession] = useState(false)
  const [lastSaleId, setLastSaleId] = useState<string | null>(null)
  const [createProductOpen, setCreateProductOpen] = useState(false)
  const [productRefreshKey, setProductRefreshKey] = useState(0)
  const [offlineQueue, setOfflineQueue] = useState<PendingSale[]>([])
  const [showOfflineModal, setShowOfflineModal] = useState(false)
  const barraRef = useRef<HTMLDivElement>(null)
  const panelIzquierdoRef = useRef<HTMLDivElement>(null)
  const panelDerechoRef = useRef<HTMLDivElement>(null)
  const barraInferiorRef = useRef<HTMLDivElement>(null)

  const canEditProducts = !!user?.role && ['ADMINISTRADOR', 'DUEÑO', 'GERENTE', 'CAJERO'].includes(user.role)
  // Precarga de los chunks de alta y edición (formulario único): si quedaron
  // viejos tras un deploy, fallan aquí y no al abrirlos con el carrito lleno.
  useEffect(() => {
    if (!canEditProducts) return
    void import('../../components/pos/AltaRapidaProducto').catch(() => {})
    void import('../../components/pos/EditarProductoPos').catch(() => {})
  }, [canEditProducts])
  const { branch } = useAuthStore()
  const isBranch = !!branch && branch.branch_type !== 'HQ'

  // El temporizador del toast anterior se cancela SIEMPRE: si no, el `setTimeout`
  // de un aviso normal borraba a los 3.5 s el aviso `sticky` que llegó después
  // — justo el de la venta descartada, que es el que no se puede perder.
  const toastTimer = useRef<ReturnType<typeof setTimeout> | null>(null)
  const showToast = (msg: string, type: Toast['type'] = 'success', sticky = false) => {
    if (toastTimer.current !== null) {
      clearTimeout(toastTimer.current)
      toastTimer.current = null
    }
    setToast({ msg, type, sticky })
    if (!sticky) {
      toastTimer.current = setTimeout(() => {
        toastTimer.current = null
        setToast(null)
      }, 3500)
    }
  }
  useEffect(() => () => { if (toastTimer.current !== null) clearTimeout(toastTimer.current) }, [])

  // ----- Session check -----
  const checkSession = useCallback(async () => {
    setCheckingSession(true)
    try {
      const s = await cashApi.getStatus()
      store.setSession(s && s.status === 'OPEN' ? s : null)
    } catch {
      store.setSession(null)
    } finally {
      setCheckingSession(false)
    }
  }, [])

  useEffect(() => { checkSession() }, [checkSession])

  // Tipo de cambio USD: se carga al entrar al POS y se refresca cada 30 min.
  // El store es neutro si la organización no lo configuró (`rate = null`), así
  // que el carrito y las tarjetas simplemente no pintan nada.
  const loadUsdRate = useExchangeRateStore((s) => s.load)
  useEffect(() => {
    loadUsdRate()
    const id = setInterval(() => loadUsdRate(true), 30 * 60 * 1000)
    return () => clearInterval(id)
  }, [loadUsdRate])

  // Comisión por pago con tarjeta. Se carga al entrar al POS y se refresca cada
  // 30 min, igual que el tipo de cambio: un POS que lleva todo el día abierto
  // conservaba el porcentaje viejo y cobraba de menos hasta que el backend lo
  // rechazaba con un 422 en CADA venta con tarjeta. `pct = 0` (toda
  // organización que no la configuró) deja los modales exactamente como antes.
  const surchargePct = useCardSurchargeStore((s) => s.pct)
  const loadSurcharge = useCardSurchargeStore((s) => s.load)
  useEffect(() => {
    loadSurcharge()
    const id = setInterval(() => loadSurcharge(true), 30 * 60 * 1000)
    return () => clearInterval(id)
  }, [loadSurcharge])

  // Con el dinero ya contado, nada de lo que hay detrás del modal puede mover
  // el ticket: el total que el modal está cobrando se lee del store EN VIVO
  // (`usePOSStore(s => s.total())`), así que cualquier cambio al carrito
  // altera el monto debajo de los billetes. Se vuelven inertes los tres
  // contenedores: la barra superior (un Tab a las pestañas cambiaba de panel a
  // media cobranza), el panel de productos (Tab hasta la rejilla + Enter
  // agregaba una línea) y el panel del carrito (cantidad, precio, descuento,
  // quitar línea). Es el equivalente a `payFlowActive` de Rmazh; cerrar el
  // modal lo reactiva todo.
  //
  // `inert` los saca del orden de tabulación y del árbol de accesibilidad, cosa
  // que `pointer-events-none` no hace. Se aplica sobre el nodo porque react-dom
  // 18 descarta el atributo si se pasa como prop de JSX (mismo motivo
  // documentado en Layout.tsx para el cajón móvil). Los modales se renderizan
  // como hermanos de estos contenedores, así que no se vuelven inertes.
  useEffect(() => {
    const nodos = [
      barraRef.current,
      panelIzquierdoRef.current,
      panelDerechoRef.current,
      // Teléfono: la barra de "Ver carrito" es el cuarto contenedor de
      // controles vivos detrás del modal de cobro.
      barraInferiorRef.current,
    ]
    for (const el of nodos) {
      if (!el) continue
      if (payModal !== null) {
        el.setAttribute('inert', '')
      } else {
        el.removeAttribute('inert')
      }
    }
  }, [payModal])

  // Teléfono: la hoja del carrito se cierra sola cuando el ticket se vacía
  // (venta cobrada, ticket pausado o carrito limpiado) para devolver la
  // pantalla al buscador. Solo en la transición >0 → 0: abrir a propósito un
  // carrito vacío no debe cerrarse en el acto.
  const itemCountPrevio = useRef(itemCount)
  useEffect(() => {
    const antes = itemCountPrevio.current
    itemCountPrevio.current = itemCount
    if (antes > 0 && itemCount === 0) setCarritoAbierto(false)
  }, [itemCount])

  // ----- Parked tickets polling — siempre activo sin importar el tab -----
  // Track 2 (POS bug-fix): pausados están en `parked_tickets`, NO crean
  // SalesDocument PENDING — pausar no descuenta stock ni consume folio.
  useEffect(() => {
    const fetchParked = async () => {
      try {
        const list = await parkedTicketsApi.list()
        store.setParkedTickets(list)
      } catch {}
    }
    fetchParked()
    const id = setInterval(fetchParked, 10_000)
    return () => clearInterval(id)
  }, [])

  /** Imprimir ticket nuevo vía agente local (fire-and-forget, no bloquea el POS) */
  const printViaAgent = (saleId: string) => {
    if (!savedPrinterName) return
    printerApi.getNewTicketBase64(saleId)
      .then(b64 => { if (b64) return printerApi.printViaAgent(savedPrinterName, b64) })
      .catch(() => {
        // La venta ya quedó registrada — solo avisamos al cajero para reimprimir manual.
        showToast('Ticket guardado pero no se pudo imprimir — verifica que el agente esté corriendo', 'error')
      })
  }

  // El interruptor del cajón de la sucursal, recordado para cuando no haya red.
  useEffect(() => {
    const id = branch?.id
    if (!id) return
    client.get(`/branches/${id}`)
      .then(({ data }) => guardarCajonAlCobrar(id, data?.open_drawer_on_print ?? true))
      .catch(() => {})
  }, [branch?.id])

  /**
   * La orden de abrir el cajón viaja dentro de los bytes del ticket: sin ticket
   * hay que pedirla aparte o la cajera se queda con el billete en la mano.
   * Nunca bloquea: la venta ya quedó registrada.
   */
  const abrirCajonSinTicket = (pagos: { method?: string | null }[]) => {
    if (!savedPrinterName) return
    if (!debeAbrirCajonSinTicket({ pagos, impresora: savedPrinterName, abreAlCobrar: leerCajonAlCobrar(branch?.id) })) return
    printerApi.openDrawerViaAgent(savedPrinterName).catch(() => {
      showToast('No se pudo abrir el cajón — ábrelo manualmente', 'error')
    })
  }

  /**
   * Aviso común a los tres botones de reimprimir del POS.
   *
   * Pasada la ventana de "venta propia reciente", el backend exige el PIN de un
   * supervisor (428). El POS no lo pide —el historial de ventas es donde se
   * teclea—, así que ahí se manda al cajero en vez de culpar al agente local.
   */
  const avisarFalloReimpresion = (e: unknown) => {
    showToast(
      requierePin(e)
        ? 'Esta reimpresión necesita autorización: hazla desde Historial de ventas'
        : 'Ticket guardado pero no se pudo imprimir — verifica que el agente esté corriendo',
      'error',
    )
  }

  /** Reimprimir último ticket (incluye leyenda COPIA). Propaga el fallo. */
  const reprintViaAgent = async (saleId: string) => {
    if (!savedPrinterName) return
    const b64 = await printerApi.getTicketBase64(saleId)
    if (b64) await printerApi.printViaAgent(savedPrinterName, b64)
  }

  // ----- Sale submission -----
  const submitSale = async (
    payments: { method: string; amount: number; reference?: string }[],
    opts: { print?: boolean } = {}
  ) => {
    const shouldPrint = opts.print ?? true
    if (store.isProcessing || store.cart.length === 0) return
    store.setIsProcessing(true)
    // El vale viaja como un pago OTHER con su código de referencia; el backend
    // le baja el saldo en la misma transacción del cobro.
    const valeUsado = vale && valeAplica > 0 ? { code: vale.code, monto: valeAplica, resto: vale.balance - valeAplica } : null
    if (valeUsado) {
      payments = [{ method: 'OTHER', amount: valeUsado.monto, reference: referenciaDeVale(valeUsado.code) }, ...payments]
    }
    // Idempotencia: un identificador por CARRITO, no por clic. Si el servidor
    // guardó la venta pero la respuesta se perdió (502/504 del proxy), el
    // segundo «Cobrar» llega con el mismo valor y el backend devuelve la venta
    // original en vez de cobrarla otra vez. Se suelta al vaciar el carrito o
    // ante un rechazo definitivo (la venta no se guardó). La cola offline
    // reenvía este mismo payload.
    if (!clientUuidRef.current) {
      clientUuidRef.current =
        typeof crypto !== 'undefined' && 'randomUUID' in crypto
          ? crypto.randomUUID()
          : `${Date.now()}-${Math.random().toString(36).slice(2)}`
    }
    const clientUuid = clientUuidRef.current
    const payload = {
      client_uuid: clientUuid,
      ...customerFields(store.customerId, store.customerName),
      items: buildSaleItems(store.cart, store.globalDiscount),
      payments,
      doc_type: 'SALE',
      // Una función que la tienda no contrató nunca sale en el cobro, venga de
      // donde venga: un ticket pausado antes del despliegue trae `requires_invoice`
      // dentro de su cart_json y la casilla ya no se dibuja para desmarcarlo. Sin
      // esto ese ticket queda atascado en 403.
      requires_invoice: hayFactura && store.requiresInvoice,
      // Wave-1: backend audita el descuento global y marca el parked CONVERTED.
      global_discount_pct: store.globalDiscount || 0,
      tip_amount: hayPropina ? store.tip || 0 : 0,
      parked_ticket_id: store.currentParkedId ?? undefined,
    }
    try {
      const sale = await salesApi.create(payload)
      clientUuidRef.current = null
      store.clearCart()
      const parkedId = store.currentParkedId
      if (parkedId) {
        parkedTicketsApi.remove(parkedId).catch(() => {})
        store.setCurrentParkedId(null)
        // Refrescar lista de pausados
        parkedTicketsApi.list().then((l) => store.setParkedTickets(l)).catch(() => {})
      }
      setPayModal(null)
      const saleId = sale.sale_id ?? null
      setLastSaleId(saleId)
      const folio = sale.folio ?? '—'
      const change = sale.change ?? 0
      const changeStr = change > 0 ? ` · Cambio: ${formatCurrency(change)}` : ''
      const fiado = sale.credit_debt ?? 0
      const fiadoStr = fiado > 0 ? ` · Queda a crédito: ${formatCurrency(fiado)}` : ''
      const valeStr = valeUsado
        ? ` · Vale ${valeUsado.code}: ${valeUsado.resto > 0.005 ? `le quedan ${formatCurrency(valeUsado.resto)}` : 'agotado'}`
        : ''
      if (valeUsado) quitarVale()
      showToast(`Venta ${folio} registrada${changeStr}${fiadoStr}${valeStr}`)
      if (esTelefono && saleId) setAvisoVenta({ id: saleId, folio })
      // Auto-imprimir vía agente local si hay impresora configurada,
      // salvo que el cajero haya apagado "Imprimir Ticket" en el modal.
      if (saleId && shouldPrint) printViaAgent(saleId)
      else if (!shouldPrint) abrirCajonSinTicket(payments)
    } catch (err: unknown) {
      // Red caída: encolar en IndexedDB y liberar el carrito para seguir operando.
      if (isNetworkError(err)) {
        try {
          await enqueueSale(payload, duenoActual())
          clientUuidRef.current = null
          store.clearCart()
          // El vale ya va dentro de la venta encolada: si se queda puesto, la
          // siguiente venta lo vuelve a usar.
          if (valeUsado) quitarVale()
          setPayModal(null)
          const updated = await listPending()
          setOfflineQueue(updated)
          showToast('Venta guardada — se enviará al reconectar')
          // Sin red no hay ticket, pero el agente es local y sí responde.
          abrirCajonSinTicket(payments)
        } catch (e) {
          console.error('[POS] enqueueSale failed:', e)
          showToast('No se pudo guardar la venta offline', 'error')
        }
      } else {
        const status = (err as { response?: { status?: number } })?.response?.status
        if (esRechazoDefinitivo(status)) clientUuidRef.current = null
        // El motivo del rechazo es lo único que la cajera puede accionar con el
        // dinero ya en la mano, así que se muestra tal cual. `detail` llega como
        // texto en los HTTPException de create_sale y como arreglo en los 422 de
        // validación de Pydantic: pintarlo crudo daba "[object Object]".
        const detail = (err as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail
        if (isCardSurchargeError(detail)) {
          // El servidor cobró una comisión que este POS no conocía: su caché
          // del porcentaje quedó vieja. Sin recargarla, la cajera reintenta el
          // mismo cobro y recibe el mismo 422 indefinidamente.
          //
          // El `detail` del backend va COMPLETO y primero: trae el recibido y
          // el total esperado. Sustituirlo por la pista tapaba el otro motivo
          // del mismo 422 — que el cliente simplemente pagó de menos—, y la
          // cajera no tenía cómo saber cuánto faltaba.
          loadSurcharge(true)
          showToast(
            `${errorDetailText(detail, 'Error al procesar la venta')}. Se actualizó el porcentaje; vuelve a intentar`,
            'error',
          )
        } else {
          showToast(errorDetailText(detail, 'Error al procesar la venta'), 'error')
        }
      }
    } finally {
      store.setIsProcessing(false)
    }
  }

  // ----- Offline queue: flush + polling + online listener -----
  const refreshOfflineQueue = useCallback(async () => {
    try {
      setOfflineQueue(await listPending())
    } catch {}
  }, [])

  const runFlush = useCallback(async () => {
    // Nunca reenviar antes de saber que contrato la tienda: el saneo de abajo
    // borraria la propina de una venta ya cobrada, y el cambio de identidad de
    // este callback al resolver el contexto dispararia un segundo reenvio
    // encimado con el primero. Al cargar, el efecto vuelve a correr y manda una
    // sola vez, ya con los valores buenos.
    if (!capsListas) return
    try {
      // El porcentaje de comisión primero: una venta con tarjeta encolada trae
      // el importe que el POS calculó ANTES de perder la red. Si el
      // administrador lo cambió mientras tanto, el backend la rechaza con 422
      // y se queda en pendientes como rechazada. Refrescarlo no arregla el payload ya encolado,
      // pero sí evita que las ventas SIGUIENTES caigan en lo mismo.
      //
      // Solo con red y solo si hay algo que mandar: este `runFlush` corre cada
      // 30 s, y pedirlo a ciegas significaba pegarle al endpoint 120 veces por
      // hora en un POS sin cola. Nada de eso es gratis sin conexión.
      if (navigator.onLine !== false && (await listPending()).length > 0) {
        await loadSurcharge(true)
      }
      const result = await flushPending((payload) =>
        salesApi.create(saneaCobro(payload as Parameters<typeof salesApi.create>[0],
                                   hayPropina, hayFactura)), duenoActual())
      if (result.rejectedMessages.length > 0) {
        // Prioridad sobre el "enviadas": esto es dinero cobrado que no quedó
        // registrado, y el aviso se queda en pantalla hasta que lo cierren.
        showToast(result.rejectedMessages.join(' · '), 'error', true)
      } else if (result.sent > 0) {
        showToast(`${result.sent} venta(s) offline enviada(s)`)
      }
      await refreshOfflineQueue()
    } catch (e) {
      console.warn('[POS] flushPending error:', e)
    }
  }, [refreshOfflineQueue, loadSurcharge, capsListas, hayPropina, hayFactura])

  // Una venta rechazada no se reenvía sola: o se reintenta (ya se corrigió la
  // causa) o se quita, y quitarla pide confirmar porque ese dinero ya se cobró.
  const reintentarRechazada = async (p: PendingSale) => {
    await retryRejected(p).catch(() => {})
    await runFlush()
  }
  const quitarRechazada = async (p: PendingSale) => {
    const ok = await confirm({
      title: 'Quitar venta sin registrar',
      message: `La venta de ${formatCurrency(paidAmountOf(p.payload))} no quedó registrada en Atlas ONE. Quítala solo si ya la capturaste de nuevo o devolviste el dinero.`,
      confirmText: 'Quitar venta',
      variant: 'danger',
    })
    if (!ok) return
    await removePending(p.id).catch(() => showToast('No se pudo quitar la venta', 'error'))
    await refreshOfflineQueue()
  }

  useEffect(() => {
    // Initial flush + queue snapshot on mount
    refreshOfflineQueue()
    runFlush()
    const id = setInterval(runFlush, 30_000)
    const onOnline = () => runFlush()
    window.addEventListener('online', onOnline)
    return () => {
      clearInterval(id)
      window.removeEventListener('online', onOnline)
    }
  }, [runFlush, refreshOfflineQueue])

  // ----- Park (Pausar) -----
  // Snapshot del carrito a tabla `parked_tickets`. NO crea SalesDocument,
  // NO descuenta stock, NO consume folio. Hand-off entre PCs vía
  // `parkedTicketsApi.list/resume`.
  const parkSale = useCallback(async () => {
    if (store.isProcessing || store.cart.length === 0) return
    store.setIsProcessing(true)
    try {
      // Si veníamos editando un pausado existente, eliminamos el viejo y
      // creamos uno nuevo con el cart actual (más simple que un PATCH).
      const existingId = store.currentParkedId
      const cartJson: Record<string, unknown> = {
        items: store.cart,
        requires_invoice: store.requiresInvoice,
        global_discount: store.globalDiscount,
        // El nombre no cabe en `parked_tickets.customer_id`: un cliente sin CRM
        // se perdía al reanudar. Viaja en el snapshot.
        customer_name: store.customerName?.trim() || undefined,
      }
      await parkedTicketsApi.park(cartJson, store.customerId, undefined)
      if (existingId) {
        parkedTicketsApi.remove(existingId).catch(() => {})
      }
      store.clearCart()
      showToast('Ticket pausado')
      // Refrescar lista inmediatamente
      parkedTicketsApi.list().then((l) => store.setParkedTickets(l)).catch(() => {})
    } catch (err: unknown) {
      const detail = (err as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail
      showToast(errorDetailText(detail, 'Error al pausar el ticket'), 'error')
    } finally {
      store.setIsProcessing(false)
    }
  }, [store])

  // ----- Reprint last ticket -----
  const handleReprint = async () => {
    if (!lastSaleId) return
    try {
      if (savedPrinterName) await reprintViaAgent(lastSaleId)
      else await printerApi.reprintTicket(lastSaleId)
      // El aviso va DESPUÉS: antes se anunciaba "Imprimiendo…" y el rechazo se
      // tragaba en un catch vacío, así que un 428 se veía como un éxito.
      showToast('Imprimiendo último ticket...')
    } catch (e: unknown) {
      avisarFalloReimpresion(e)
    }
  }

  // ----- Payment handlers -----
  const handleCashPay = async (received: number, printTicket: boolean) => {
    await submitSale([{ method: 'CASH', amount: received }], { print: printTicket })
  }

  const handleCardPay = async (reference: string) => {
    // El importe que pasa por la terminal incluye la comisión. El backend lo
    // recalcula y rechaza cualquier otro con un 422 en español: el cajero no
    // puede quitarla.
    const { totalDue } = surchargeFor(porCobrar, 0, surchargePct)
    await submitSale([{ method: 'CARD', amount: totalDue, reference }])
  }

  const handleTransferPay = async (reference: string) => {
    await submitSale([{ method: 'TRANSFER', amount: porCobrar, reference }])
  }

  const handleMixedPay = async (payments: { method: string; amount: number; reference?: string }[]) => {
    await submitSale(payments)
  }

  // ----- Load parked ticket into cart -----
  // El cart_json contiene `items` (lista completa de CartItems con
  // prices/packaging_units/cart_key/unit_kind), `requires_invoice` y
  // `global_discount`. Rehidratar tal cual para preservar caja-pricing,
  // tiers, descuentos y override manual de precio.
  const loadOrder = useCallback(async (parkedId: string) => {
    try {
      const parked = await parkedTicketsApi.resume(parkedId)
      const cartJson = (parked.cart_json ?? {}) as {
        items?: CartItem[]
        requires_invoice?: boolean
        global_discount?: number
      }
      const items = Array.isArray(cartJson.items) ? cartJson.items : []
      store.clearCart()
      for (const it of items) store.addItem(it)
      if (typeof cartJson.requires_invoice === 'boolean') {
        store.setRequiresInvoice(cartJson.requires_invoice)
      }
      if (typeof cartJson.global_discount === 'number') {
        store.setGlobalDiscount(cartJson.global_discount)
      }
      const cliente = customerFromCartJson(cartJson, parked.customer_id ?? null)
      if (cliente) store.setCustomer(cliente.id, cliente.name)
      store.setCurrentParkedId(parkedId)
      setLeftTab('products')
      showToast('Ticket reanudado')
    } catch (err: unknown) {
      const detail = (err as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail
      showToast(errorDetailText(detail, 'Error al reanudar el ticket'), 'error')
    }
  }, [store])

  // Mesa → cobro: el plano de mesas navega a /pos?parked=<ticket> y aquí se
  // carga la cuenta directo al carrito (una sola vez; luego se limpia la URL).
  const [searchParams, setSearchParams] = useSearchParams()
  const parkedParamHandled = useRef(false)
  useEffect(() => {
    const pid = searchParams.get('parked')
    if (!pid || parkedParamHandled.current) return
    parkedParamHandled.current = true
    loadOrder(pid)
    const next = new URLSearchParams(searchParams)
    next.delete('parked')
    setSearchParams(next, { replace: true })
  }, [searchParams, setSearchParams, loadOrder])

  // En `< md` los botones de la barra son solo icono (la etiqueta va en
  // `aria-label`): con texto son seis botones de ~120 px que se apilaban en
  // cinco renglones y se comían el 40 % del alto del teléfono (C6).
  // `dax-btn-icon` los deja en 44×44 exactos por debajo de `md`.
  const actionBtn = 'dax-btn-icon flex items-center gap-2 text-sm font-bold px-2.5 md:px-3.5 rounded-xl min-h-[44px] transition-colors active:scale-95 disabled:opacity-40 disabled:cursor-not-allowed border'
  const actionLabel = 'hidden md:inline'

  // Una sola instancia del carrito: en `≥ md` vive en la columna derecha, en
  // teléfono dentro de la hoja inferior.
  const carrito = (
    <CartPanel
      onPay={(method) => {
        // El vale cubre todo: no hay nada que cobrar por otro medio.
        if (valeAplica > 0 && porCobrar <= 0.005) submitSale([])
        else setPayModal(method)
      }}
      onPark={parkSale}
      customerName={store.customerName}
      onClearCustomer={() => store.setCustomer(null, null)}
      sessionLocked={!store.activeSession}
      onOpenSession={() => setShowSessionModal(true)}
    />
  )

  // ----- No session / loading -----
  if (checkingSession) {
    return (
      <div className="flex items-center justify-center h-full min-h-[60vh]">
        <div className="text-center">
          <i className="fa-solid fa-spinner fa-spin text-purple-400 text-3xl mb-3 block" />
          <p className="text-slate-400 text-sm">Verificando turno...</p>
        </div>
      </div>
    )
  }

  return (
    <div className="flex flex-col h-full relative">
      {/* Toast */}
      {toast && (
        <div className={`fixed top-4 inset-x-4 sm:inset-x-auto sm:right-4 z-50 px-4 py-2.5 rounded-xl shadow-xl text-sm font-semibold flex items-center gap-2 transition-all ${
          toast.type === 'success' ? 'bg-emerald-600 text-white' : 'bg-red-600 text-white'
        }`}>
          <i className={`fa-solid ${toast.type === 'success' ? 'fa-check' : 'fa-xmark'}`} />
          <span className="max-w-xs">{toast.msg}</span>
          {toast.sticky && (
            <button
              onClick={() => setToast(null)}
              className="ml-1 opacity-70 hover:opacity-100"
              aria-label="Cerrar aviso"
            >
              <i className="fa-solid fa-xmark" />
            </button>
          )}
        </div>
      )}

      {vale && (
        <div
          data-testid="vale-en-cobro"
          className="flex items-center gap-2 px-3 py-2 text-sm bg-dax-warning-soft text-dax-text border-b border-dax-border-dim"
        >
          <i className="fa-solid fa-ticket" aria-hidden="true" />
          <span className="flex-1 min-w-0">
            Vale <span className="font-mono font-bold">{vale.code}</span> · saldo {formatCurrency(vale.balance)}
            {total > 0 && <> · cubre {formatCurrency(valeAplica)}{porCobrar > 0.005 ? `, faltan ${formatCurrency(porCobrar)}` : ''}</>}
          </span>
          <button type="button" onClick={quitarVale} className="dax-btn-ghost text-xs" aria-label="Quitar el vale de esta venta">
            Quitar
          </button>
        </div>
      )}

      {/* Consolidated header — single bar. Inerte durante el cobro (ver efecto). */}
      <div
        ref={barraRef}
        className={`flex items-center gap-2 flex-wrap px-4 py-2.5 flex-shrink-0 ${
          payModal !== null ? 'opacity-50' : ''
        }`}
        style={{ background: 'var(--dax-surface)', borderBottom: '1px solid var(--dax-border-dim)' }}
      >
        {/* ← Mi día — solo en sucursal */}
        {isBranch && (
          <>
            <Link
              to="/atlas-pos"
              className="flex items-center gap-1.5 text-sm font-semibold transition-colors"
              style={{ color: 'var(--dax-text-muted)' }}
            >
              <i className="fa-solid fa-chevron-left text-[10px]" />
              Mi día
            </Link>
            <div className="w-px h-4 flex-shrink-0" style={{ background: 'var(--dax-border-dim)' }} />
          </>
        )}

        {/* Tabs: Productos / Pendientes — moved up from left panel */}
        <button
          onClick={() => setLeftTab('products')}
          className={`flex items-center gap-2 text-sm font-semibold px-4 rounded-xl min-h-[44px] transition-colors border ${
            leftTab === 'products'
              ? 'border-dax-accent bg-dax-accent-soft text-dax-accent-text'
              : 'border-transparent text-dax-muted hover:bg-dax-elevated'
          }`}
        >
          <i className="fa-solid fa-barcode text-xs" aria-hidden="true" /> Productos
        </button>
        <button
          onClick={() => setLeftTab('pending')}
          className={`flex items-center gap-2 text-sm font-semibold px-4 rounded-xl min-h-[44px] transition-colors border ${
            leftTab === 'pending'
              ? 'border-dax-warning bg-dax-warning-soft text-dax-text'
              : 'border-transparent text-dax-muted hover:bg-dax-elevated'
          }`}
        >
          <i className="fa-solid fa-clock text-xs" aria-hidden="true" /> Pendientes
          {pendingCount > 0 && (
            <span className="bg-dax-warning text-black text-[11px] font-black px-2 py-0.5 rounded-full">{pendingCount}</span>
          )}
        </button>

        {/* Spacer */}
        <div className="flex-1" />

        {/* Botones de acción */}
        <div className="flex items-center gap-1.5 flex-wrap">
          <button
            onClick={() => setCashMovement('IN')}
            className={actionBtn}
            style={{ background: 'var(--dax-success-soft)', borderColor: 'var(--dax-success)', color: 'var(--dax-success-ink)' }}
            title="Entrada de efectivo"
            aria-label="Entrada de efectivo"
          >
            <i className="fa-solid fa-arrow-down text-xs" aria-hidden="true" /> <span className={actionLabel}>Entrada</span>
          </button>
          <button
            onClick={() => setCashMovement('OUT')}
            className={actionBtn}
            style={{ background: 'var(--dax-danger-soft)', borderColor: 'var(--dax-danger)', color: 'var(--dax-danger)' }}
            title="Salida de efectivo"
            aria-label="Salida de efectivo"
          >
            <i className="fa-solid fa-arrow-up text-xs" aria-hidden="true" /> <span className={actionLabel}>Salida</span>
          </button>
          <button
            onClick={() => setValeModal(true)}
            className={actionBtn}
            style={{ background: 'var(--dax-elevated)', borderColor: 'var(--dax-border)', color: 'var(--dax-text)' }}
            title="Cobrar con vale de tienda"
            aria-label="Vale de tienda"
          >
            <i className="fa-solid fa-ticket text-xs" aria-hidden="true" /> <span className={actionLabel}>Vale</span>
          </button>
          <button
            onClick={() => setReturnModal(true)}
            className={actionBtn}
            style={{ background: 'var(--dax-warning-soft)', borderColor: 'var(--dax-warning)', color: 'var(--dax-warning-ink)' }}
            title="Devoluciones"
            aria-label="Devoluciones"
          >
            <i className="fa-solid fa-rotate-left text-xs" aria-hidden="true" /> <span className={actionLabel}>Devolución</span>
          </button>
          {canEditProducts && (
            <button
              onClick={() => setCreateProductOpen(true)}
              className={actionBtn}
              style={{ background: 'var(--dax-elevated)', borderColor: 'var(--dax-border-dim)', color: 'var(--dax-text-muted)' }}
              title="Crear nuevo producto"
              aria-label="Crear nuevo producto"
            >
              <i className="fa-solid fa-plus text-xs" aria-hidden="true" /> <span className={actionLabel}>Producto</span>
            </button>
          )}
          {offlineQueue.length > 0 && (
            <button
              onClick={() => setShowOfflineModal(true)}
              className={actionBtn}
              style={{ background: 'var(--dax-warning-soft)', borderColor: 'var(--dax-warning)', color: 'var(--dax-warning-ink)' }}
              title="Ventas pendientes de enviar"
              aria-label="Ventas pendientes de enviar"
            >
              <i className="fa-solid fa-cloud-arrow-up text-xs" aria-hidden="true" />
              <span className={actionLabel}>Offline</span>
              <span className="bg-dax-warning text-black text-[11px] font-black px-2 py-0.5 rounded-full ml-0.5">
                {offlineQueue.length}
              </span>
            </button>
          )}
          <button
            onClick={async () => {
              if (!savedPrinterName) {
                // Sin impresora (el teléfono nunca tiene agente): el último
                // ticket se manda por WhatsApp en vez de fallar.
                try {
                  const ultima = await salesApi.getMyLast()
                  if (ultima) setTicketWa({ id: ultima.id, venta: ultima })
                  else showToast('No hay venta reciente', 'error')
                } catch {
                  showToast('No se pudo leer la última venta', 'error')
                }
                return
              }
              let last
              try {
                last = await salesApi.getMyLast()
                if (!last) {
                  showToast('No hay venta reciente', 'error')
                  return
                }
              } catch (e: unknown) {
                const detail = (e as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail
                showToast(errorDetailText(detail, 'Error al reimprimir'), 'error')
                return
              }
              try {
                await reprintViaAgent(last.id)
                showToast(`Reimprimiendo ${saleLabel(last)}`)
              } catch (e: unknown) {
                // El error puede venir del backend (falta autorización, sin
                // bytes) o del agente local. En todos los casos la venta
                // original existe — solo falla la impresión.
                avisarFalloReimpresion(e)
              }
            }}
            className={actionBtn}
            style={{ background: 'var(--dax-elevated)', borderColor: 'var(--dax-border-dim)', color: 'var(--dax-text-muted)' }}
            title={savedPrinterName ? 'Reimprimir último ticket' : 'Enviar último ticket por WhatsApp'}
            aria-label={savedPrinterName ? 'Reimprimir último ticket' : 'Enviar último ticket por WhatsApp'}
          >
            {savedPrinterName
              ? <><i className="fa-solid fa-print text-xs" aria-hidden="true" /> <span className={actionLabel}>Reimprimir último</span></>
              : <><i className="fa-brands fa-whatsapp text-sm" aria-hidden="true" /> <span className={actionLabel}>Enviar último</span></>}
          </button>
          <div className="w-px h-4 flex-shrink-0" style={{ background: 'var(--dax-border-dim)' }} />
          <button
            onClick={() => setClosingSession(true)}
            className="dax-btn-icon flex items-center gap-2 text-sm font-semibold px-2.5 md:px-3.5 rounded-xl min-h-[44px] text-dax-muted hover:text-dax-danger transition-colors"
            title="Cerrar turno"
            aria-label="Cerrar turno"
          >
            <i className="fa-solid fa-lock text-xs" aria-hidden="true" /> <span className={actionLabel}>Cerrar turno</span>
          </button>
        </div>
      </div>

      {/* Main layout: left | right — 40/60 split (cart dominant) en `≥ md`.
          En teléfono el carrito sale de la fila y se abre como hoja inferior. */}
      <div className="flex flex-1 overflow-hidden min-h-0">
        {/* Left panel — productos + búsqueda. Inerte durante el cobro (ver efecto). */}
        <div
          ref={panelIzquierdoRef}
          className={`flex-1 md:flex-[40] flex flex-col min-w-0 overflow-hidden ${
            payModal !== null ? 'opacity-50' : ''
          }`}
        >
          {/* Tab content — tabs live in the consolidated header above */}
          <div className="flex-1 overflow-hidden">
            {leftTab === 'products' ? (
              <ProductSearch refreshKey={productRefreshKey} />
            ) : (
              <PendingOrders onLoadOrder={loadOrder} />
            )}
          </div>
        </div>

        {/* Right panel — cart 60% (dominante, atención del cajero).
            Inerte durante el cobro (ver efecto), pero SIN atenuar: el velo del
            modal ya oscurece la pantalla y el cajero necesita poder leer el
            ticket que está cobrando. El atenuado de los otros dos contenedores
            señala "controles apagados"; aquí no hay controles que señalar. */}
        {!esTelefono && (
          <div
            ref={panelDerechoRef}
            className="flex-[60] min-w-[420px] flex-shrink-0 flex flex-col overflow-hidden"
          >
            <div className="flex-1 overflow-hidden">{carrito}</div>
          </div>
        )}
      </div>

      {/* ── Teléfono: aviso de la venta recién cobrada, con su ticket por WhatsApp ── */}
      {esTelefono && avisoVenta && (
        <div className="flex-shrink-0 flex items-center gap-2 px-4 py-2 bg-dax-success-soft border-t border-dax-border-dim">
          <i className="fa-solid fa-circle-check text-dax-success" aria-hidden="true" />
          <span className="flex-1 min-w-0 truncate text-sm font-semibold text-dax-text">Venta {avisoVenta.folio}</span>
          <button type="button" onClick={() => setTicketWa({ id: avisoVenta.id })} className="dax-btn-primary text-xs flex-shrink-0"
                  aria-label={`Enviar ticket ${avisoVenta.folio} por WhatsApp`}>
            <i className="fa-brands fa-whatsapp" aria-hidden="true" /> WhatsApp
          </button>
          <button type="button" onClick={() => setAvisoVenta(null)} className="dax-btn-icon dax-btn-ghost" aria-label="Cerrar aviso de venta">
            <i className="fa-solid fa-xmark" aria-hidden="true" />
          </button>
        </div>
      )}

      {/* ── Teléfono: barra fija de ticket + hoja inferior del carrito ── */}
      {esTelefono && (
        <div
          ref={barraInferiorRef}
          className="flex-shrink-0 flex items-center gap-3 px-4 py-2 pb-[calc(0.5rem+env(safe-area-inset-bottom,0px))]"
          style={{ background: 'var(--dax-surface)', borderTop: '1px solid var(--dax-border-dim)' }}
        >
          <div className="min-w-0">
            <p className="text-[10px] font-bold uppercase tracking-wider" style={{ color: 'var(--dax-text-faint)' }}>
              {itemCount === 1 ? '1 artículo' : `${itemCount} artículos`}
            </p>
            <p className="text-2xl font-black tabular-nums leading-tight" style={{ color: 'var(--dax-text)' }}>
              {formatCurrency(total)}
            </p>
          </div>
          {/* Sin turno abierto el velo de "Caja cerrada" vive DENTRO del
              carrito: en teléfono quedaría escondido detrás de la hoja, así
              que la barra ofrece directamente la apertura. */}
          {!store.activeSession ? (
            <button
              onClick={() => setShowSessionModal(true)}
              className="ml-auto flex items-center gap-2 min-h-[48px] px-5 rounded-2xl font-black text-sm bg-dax-accent text-dax-on-accent shadow-lg shadow-black/10 active:scale-95 transition"
            >
              <i className="fa-solid fa-lock-open" aria-hidden="true" />
              Abrir turno
            </button>
          ) : (
            <button
              onClick={() => setCarritoAbierto(true)}
              className="ml-auto flex items-center gap-2 min-h-[48px] px-5 rounded-2xl font-black text-sm bg-dax-accent text-dax-on-accent shadow-lg shadow-black/10 active:scale-95 transition"
            >
              <i className="fa-solid fa-shopping-cart" aria-hidden="true" />
              Ver carrito
              {itemCount > 0 && (
                <span className="text-[11px] font-black px-2 py-0.5 rounded-full" style={{ background: 'var(--dax-on-accent)', color: 'var(--dax-accent)' }}>
                  {itemCount}
                </span>
              )}
            </button>
          )}
        </div>
      )}

      {esTelefono && carritoAbierto && (
        <div
          className="fixed inset-0 z-50 flex items-end justify-center backdrop-blur-sm"
          style={{ background: 'var(--dax-modal-backdrop)' }}
          onClick={() => setCarritoAbierto(false)}
        >
          {/* `.dax-modal` = hoja inferior con tope de 90dvh y safe-area. El alto
              fijo le da al CartPanel un contenedor medible: así conserva su
              reparto de siempre (cabecera arriba, líneas con scroll propio,
              totales y botones de pago abajo) en vez de convertirse en una
              tira larga donde "Efectivo" queda al final del desplazamiento. */}
          {/* Sin `dax-card` A PROPÓSITO: su `backdrop-filter` convertiría a la
              hoja en bloque contenedor de todo descendiente `position: fixed`,
              y los modales que el carrito abre por dentro (ficha de producto,
              cliente) quedarían anclados y recortados dentro de la hoja en vez
              de cubrir la pantalla. El fondo va en línea, sin blur. */}
          <div
            ref={panelDerechoRef}
            className="dax-modal w-full max-w-lg h-[85dvh] flex flex-col rounded-t-2xl"
            style={{ background: 'var(--dax-card-solid)', border: '1px solid var(--dax-border-dim)' }}
            role="dialog"
            aria-modal="true"
            aria-label="Carrito"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="relative flex-shrink-0 flex items-center justify-center px-4 pt-2 pb-1">
              <span className="h-1 w-10 rounded-full" style={{ background: 'var(--dax-border)' }} />
              <button
                onClick={() => setCarritoAbierto(false)}
                className="dax-btn-icon absolute right-2 top-0 rounded-lg text-dax-muted hover:text-dax-text"
                aria-label="Cerrar carrito"
              >
                <i className="fa-solid fa-chevron-down" aria-hidden="true" />
              </button>
            </div>
            <div className="flex-1 min-h-0 overflow-hidden">{carrito}</div>
          </div>
        </div>
      )}

      {/* Payment modals */}
      {payModal === 'CASH' && (
        <CashPaymentModal
          total={porCobrar}
          onClose={() => setPayModal(null)}
          onConfirm={handleCashPay}
        />
      )}
      {payModal === 'CARD' && (
        <CardPaymentModal
          total={porCobrar}
          surchargePct={surchargePct}
          onClose={() => setPayModal(null)}
          onConfirm={handleCardPay}
        />
      )}
      {payModal === 'TRANSFER' && (
        <TransferPaymentModal
          total={porCobrar}
          onClose={() => setPayModal(null)}
          onConfirm={handleTransferPay}
        />
      )}
      {payModal === 'MIXED' && (
        <MixedPaymentModal
          total={porCobrar}
          surchargePct={surchargePct}
          customerId={store.customerId}
          customerName={store.customerName}
          onClose={() => setPayModal(null)}
          onConfirm={handleMixedPay}
        />
      )}
      {valeModal && <ValeModal onClose={() => setValeModal(false)} onUsar={usarVale} />}
      {returnModal && (
        <ReturnModal
          onClose={() => setReturnModal(false)}
          onSuccess={() => { setReturnModal(false); showToast('Devolución registrada') }}
          activeSessionId={store.activeSession?.id}
        />
      )}
      <TicketWhatsappModal saleId={ticketWa?.id ?? null} venta={ticketWa?.venta} onClose={() => setTicketWa(null)} />
      {cashMovement && (
        <CashMovementModal
          type={cashMovement}
          onClose={() => setCashMovement(null)}
          onSuccess={(msg) => { setCashMovement(null); showToast(msg) }}
        />
      )}
      {closingSession && (
        <CloseSessionModal
          onClose={() => setClosingSession(false)}
          onConfirm={async (amount, notes) => {
            let closed
            try {
              closed = await cashApi.close(amount, notes || 'Cierre desde POS')
            } catch (err: any) {
              // El turno sigue ABIERTO en el servidor: no marcar la caja
              // como cerrada en la UI ni cerrar el modal en falso.
              const detail = err?.response?.data?.detail
              showToast(
                errorDetailText(
                  detail,
                  'No se pudo cerrar el turno. Sigue abierto; verifica tu conexión e intenta de nuevo.',
                ),
                'error'
              )
              return null
            }
            if (closed?.id) {
              if (savedPrinterName) {
                showToast('Imprimiendo corte de caja...')
                printerApi.getCashCutBase64(closed.id, true)
                  .then(b64 => b64 ? printerApi.printViaAgent(savedPrinterName, b64) : undefined)
                  .catch(() => {
                    showToast('Turno cerrado, pero no pude imprimir el corte. Verifica que el agente esté corriendo.', 'error')
                  })
              } else {
                showToast('Configura tu impresora local para imprimir el corte.', 'error')
              }
            }
            store.setSession(null)
            // El modal NO se cierra aquí: pasa a mostrar el resultado del corte
            // (conteo ciego) y se cierra con su botón "Listo" (onClose).
            return { difference: closed?.difference ?? null }
          }}
        />
      )}
      {showSessionModal && (
        <SessionModal
          onOpened={(s: CashSession) => {
            store.setSession(s)
            setShowSessionModal(false)
          }}
        />
      )}
      {createProductOpen && (
        <LimiteDeError onError={() => {
          setCreateProductOpen(false)
          toastGlobal.error('No se pudo abrir el alta de producto. Termina la venta y recarga la página.')
        }}>
          <Suspense fallback={<div className="text-center text-sm p-4 text-dax-muted">Abriendo…</div>}>
            <AltaRapidaProducto
              onClose={() => setCreateProductOpen(false)}
              onCreado={() => {
                setCreateProductOpen(false)
                setProductRefreshKey(k => k + 1)
              }}
            />
          </Suspense>
        </LimiteDeError>
      )}
      {showOfflineModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4" onClick={() => setShowOfflineModal(false)}>
          <div
            className="w-full max-w-md rounded-xl shadow-2xl overflow-hidden"
            style={{ background: 'var(--dax-surface)', border: '1px solid var(--dax-border-dim)' }}
            onClick={(e) => e.stopPropagation()}
          >
            <div className="px-4 py-3 flex items-center justify-between" style={{ borderBottom: '1px solid var(--dax-border-dim)' }}>
              <div className="flex items-center gap-2 text-sm font-bold" style={{ color: 'var(--dax-text)' }}>
                <i className="fa-solid fa-cloud-arrow-up text-amber-500" />
                Ventas pendientes de enviar
                <span className="bg-amber-500 text-black text-[10px] font-black px-1.5 py-0.5 rounded-full">
                  {offlineQueue.length}
                </span>
              </div>
              <button
                onClick={() => setShowOfflineModal(false)}
                className="text-slate-400 hover:text-white text-sm"
                title="Cerrar"
              >
                <i className="fa-solid fa-xmark" />
              </button>
            </div>
            <div className="max-h-80 overflow-y-auto">
              {offlineQueue.length === 0 ? (
                <div className="p-6 text-center text-xs text-slate-400">Sin pendientes.</div>
              ) : (
                <ul className="divide-y" style={{ borderColor: 'var(--dax-border-dim)' }}>
                  {offlineQueue.map((p) => (
                    <li key={p.id} className="px-4 py-2.5 text-xs flex items-center justify-between gap-3">
                      <div className="min-w-0 flex-1">
                        <div className="font-semibold tabular-nums" style={{ color: 'var(--dax-text)' }}>{formatCurrency(paidAmountOf(p.payload))}</div>
                        <div className="text-slate-500">
                          {new Date(p.enqueued_at).toLocaleString('es-MX')}
                          {p.attempts > 0 && ` · ${p.attempts} intento(s)`}
                        </div>
                        {p.last_error && (
                          <div style={{ color: p.rejected_at ? 'var(--dax-danger)' : 'var(--dax-text-muted)' }}>
                            {p.rejected_at ? 'Rechazada: ' : ''}{p.last_error}
                          </div>
                        )}
                      </div>
                      {p.rejected_at && (
                        <div className="flex flex-col gap-1.5 shrink-0">
                          <button type="button" className="dax-btn-secondary text-xs" onClick={() => reintentarRechazada(p)}>Reintentar</button>
                          <button type="button" className="dax-btn-danger text-xs" onClick={() => quitarRechazada(p)}>Quitar</button>
                        </div>
                      )}
                    </li>
                  ))}
                </ul>
              )}
            </div>
            <div className="px-4 py-3 flex items-center justify-end gap-2" style={{ borderTop: '1px solid var(--dax-border-dim)' }}>
              <button
                onClick={runFlush}
                className="text-xs font-bold px-3 py-1.5 rounded-lg"
                style={{
                  background: 'rgba(255, 106, 31,0.14)',
                  border: '1.5px solid rgba(255, 106, 31,0.50)',
                  color: '#C2410C',
                }}
              >
                <i className="fa-solid fa-rotate mr-1.5" /> Reintentar ahora
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
