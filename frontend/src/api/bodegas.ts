import client from './client'

/**
 * Bodega (`/api/bodegas`): entradas de proveedor, salidas con autorización,
 * traspasos entre ubicaciones y la bitácora del día.
 * Contratos en `app/modules/bodegas/schemas.py`. Las cantidades llegan como
 * cadena sin ceros de relleno ("10", "2.5"): convertir con `num()` de
 * pages/bodega/documento.ts, nunca con `Number()` a ciegas.
 */

export type TipoMovimiento = 'ENTRADA_PROVEEDOR' | 'MERMA' | 'DEVOLUCION_PROVEEDOR' | 'USO_INTERNO' | 'TRASPASO'
export type EstadoMovimiento =
  | 'BORRADOR' | 'PENDIENTE' | 'APROBADA' | 'RECHAZADA' | 'APLICADA' | 'CANCELADA'
  | 'EN_TRANSITO' | 'RECIBIDO' | 'CON_DIFERENCIA'
/** Cómo se aclara un renglón de traspaso que no cuadró. */
export type Resolucion = 'MERMA' | 'REGRESO' | 'ERROR_CONTEO' | 'RECHAZO'

export interface Ubicacion {
  id: number
  nombre: string
  /** HQ | STORE | WAREHOUSE | OFFICE */
  tipo: string
  vende: boolean
}

/** Sin costos ni precios: es lo que ve el bodeguero. */
export interface Existencia {
  variant_id: string
  nombre: string
  sku: string | null
  barcode: string | null
  talla: string | null
  color: string | null
  existencia: string
  apartado: string
  disponible: string
}

export interface ExistenciasPagina { total: number; items: Existencia[] }

export interface LineaIn {
  variant_id: string
  /** Cadena decimal ("3", "2.5"): así no se pierde precisión en el camino. */
  cantidad: string
  costo_unitario?: string | null
}

export interface LineaMovimiento {
  id: number
  variant_id: string
  nombre: string
  sku: string | null
  barcode: string | null
  cantidad: string
  /** `null` para el bodeguero: el servidor no le manda costos. */
  costo_unitario: string | null
  /** Lo que hay hoy; solo viene mientras el documento es borrador o está pendiente. */
  existencia: string | null
  /** Traspaso: lo que contó el destino; `null` mientras no se recibe. */
  cantidad_recibida: string | null
  resolucion: Resolucion | string | null
}

export interface Movimiento {
  id: number
  folio: string
  tipo: TipoMovimiento | string
  estado: EstadoMovimiento | string
  branch_id: number
  ubicacion: string
  /** Solo traspaso. */
  destino_branch_id: number | null
  destino: string | null
  motivo: string | null
  proveedor: string | null
  notas: string | null
  piezas: string
  renglones: number
  creado_por: string | null
  creado_por_user_id: number | null
  created_at: string | null
  enviado_at: string | null
  recibido_por: string | null
  recibido_at: string | null
  resuelto_por: string | null
  resuelto_at: string | null
  nota_resolucion: string | null
}

export interface MovimientoDetalle extends Movimiento { lineas: LineaMovimiento[] }

export interface MovimientosPagina { total: number; items: Movimiento[] }

export interface FiltrosExistencias {
  branch_id?: number
  q?: string
  /** Busca en todo el catálogo, no solo en lo que hay en la ubicación (para entradas). */
  todas?: boolean
  limit?: number
  offset?: number
}

export interface FiltrosMovimientos {
  branch_id?: number
  tipo?: string
  estado?: string
  /** AAAA-MM-DD, día de México. */
  desde?: string
  hasta?: string
  /** Traspasos en tránsito hacia la ubicación del usuario (o hacia cualquiera, para quien elige). */
  por_recibir?: boolean
  /** Lo que espera a oficina: salidas pendientes y traspasos con diferencia. */
  por_autorizar?: boolean
  limit?: number
  offset?: number
}

export interface Pendientes {
  salidas_por_aprobar: number
  diferencias_por_resolver: number
  por_recibir: number
}

export interface RenglonBitacora {
  movimiento_id: number
  folio: string
  concepto: string
  nombre: string
  sku: string | null
  cantidad: string
}

/** La tarjeta de papel: una por tienda (traspasos) o por persona de bodega, y por día. */
export interface TarjetaBitacora {
  clave: string
  titulo: string
  subtitulo: string
  entradas: RenglonBitacora[]
  salidas: RenglonBitacora[]
  total_entradas: string
  total_salidas: string
}

export interface Bitacora {
  fecha: string
  branch_id: number
  ubicacion: string
  tarjetas: TarjetaBitacora[]
  total_entradas: string
  total_salidas: string
}

export interface MovimientoNuevo {
  tipo: TipoMovimiento
  /** Solo lo manda quien elige ubicación (administrador y dueño). */
  branch_id?: number
  destino_branch_id?: number | null
  motivo?: string | null
  proveedor?: string | null
  notas?: string | null
  lineas?: LineaIn[]
}

/** `lineas`, si viene, REEMPLAZA los renglones del borrador. */
export interface MovimientoCambios {
  destino_branch_id?: number | null
  motivo?: string | null
  proveedor?: string | null
  notas?: string | null
  lineas?: LineaIn[]
}

export const bodegasApi = {
  ubicaciones: async (): Promise<Ubicacion[]> => {
    const { data } = await client.get<Ubicacion[]>('/bodegas/ubicaciones')
    return data
  },
  existencias: async (params: FiltrosExistencias, signal?: AbortSignal): Promise<ExistenciasPagina> => {
    const { data } = await client.get<ExistenciasPagina>('/bodegas/existencias', { params, signal })
    return data
  },
  /** A dónde se puede mandar un traspaso: todas las sucursales activas. */
  destinos: async (): Promise<Ubicacion[]> => {
    const { data } = await client.get<Ubicacion[]>('/bodegas/destinos')
    return data
  },
  pendientes: async (): Promise<Pendientes> => {
    const { data } = await client.get<Pendientes>('/bodegas/pendientes')
    return data
  },
  /** `fecha` AAAA-MM-DD (día de México); sin fecha, hoy. */
  bitacora: async (params: { branch_id?: number; fecha?: string }, signal?: AbortSignal): Promise<Bitacora> => {
    const { data } = await client.get<Bitacora>('/bodegas/bitacora', { params, signal })
    return data
  },
  movimientos: async (params: FiltrosMovimientos): Promise<MovimientosPagina> => {
    const { data } = await client.get<MovimientosPagina>('/bodegas/movimientos', { params })
    return data
  },
  crear: async (body: MovimientoNuevo): Promise<MovimientoDetalle> => {
    const { data } = await client.post<MovimientoDetalle>('/bodegas/movimientos', body)
    return data
  },
  ver: async (id: number): Promise<MovimientoDetalle> => {
    const { data } = await client.get<MovimientoDetalle>(`/bodegas/movimientos/${id}`)
    return data
  },
  editar: async (id: number, body: MovimientoCambios): Promise<MovimientoDetalle> => {
    const { data } = await client.put<MovimientoDetalle>(`/bodegas/movimientos/${id}`, body)
    return data
  },
  /** Cancela el borrador (no borra el documento: queda como «Cancelado»). */
  cancelar: async (id: number): Promise<MovimientoDetalle> => {
    const { data } = await client.delete<MovimientoDetalle>(`/bodegas/movimientos/${id}`)
    return data
  },
  /** Entrada de proveedor: suma a la existencia. */
  aplicar: async (id: number): Promise<MovimientoDetalle> => {
    const { data } = await client.post<MovimientoDetalle>(`/bodegas/movimientos/${id}/aplicar`)
    return data
  },
  /** Salida: aparta las piezas y la deja pendiente de autorización. */
  solicitar: async (id: number): Promise<MovimientoDetalle> => {
    const { data } = await client.post<MovimientoDetalle>(`/bodegas/movimientos/${id}/solicitar`)
    return data
  },
  aprobar: async (id: number, nota?: string): Promise<MovimientoDetalle> => {
    const { data } = await client.post<MovimientoDetalle>(`/bodegas/movimientos/${id}/aprobar`, nota ? { nota } : {})
    return data
  },
  rechazar: async (id: number, nota: string): Promise<MovimientoDetalle> => {
    const { data } = await client.post<MovimientoDetalle>(`/bodegas/movimientos/${id}/rechazar`, { nota })
    return data
  },
  /** Traspaso: sale del origen y queda en tránsito. */
  enviar: async (id: number): Promise<MovimientoDetalle> => {
    const { data } = await client.post<MovimientoDetalle>(`/bodegas/movimientos/${id}/enviar`)
    return data
  },
  /** Traspaso: el destino manda lo que contó por renglón. */
  recibir: async (id: number, lineas: { linea_id: number; cantidad_recibida: string }[]): Promise<MovimientoDetalle> => {
    const { data } = await client.post<MovimientoDetalle>(`/bodegas/movimientos/${id}/recibir`, { lineas })
    return data
  },
  /** Traspaso con diferencia: oficina dice qué pasó con cada renglón que no cuadró. */
  resolver: async (id: number, lineas: { linea_id: number; resolucion: Resolucion }[], nota?: string): Promise<MovimientoDetalle> => {
    const { data } = await client.post<MovimientoDetalle>(`/bodegas/movimientos/${id}/resolver`, { lineas, nota: nota || null })
    return data
  },
}
