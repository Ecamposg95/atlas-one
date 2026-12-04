import client from './client'

/**
 * Bodega (`/api/bodegas`): entradas de proveedor y salidas con autorización.
 * Contratos en `app/modules/bodegas/schemas.py`. Las cantidades llegan como
 * cadena sin ceros de relleno ("10", "2.5"): convertir con `num()` de
 * pages/bodega/documento.ts, nunca con `Number()` a ciegas.
 */

export type TipoMovimiento = 'ENTRADA_PROVEEDOR' | 'MERMA' | 'DEVOLUCION_PROVEEDOR' | 'USO_INTERNO'
export type EstadoMovimiento = 'BORRADOR' | 'PENDIENTE' | 'APROBADA' | 'RECHAZADA' | 'APLICADA' | 'CANCELADA'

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
}

export interface Movimiento {
  id: number
  folio: string
  tipo: TipoMovimiento | string
  estado: EstadoMovimiento | string
  branch_id: number
  ubicacion: string
  motivo: string | null
  proveedor: string | null
  notas: string | null
  piezas: string
  renglones: number
  creado_por: string | null
  creado_por_user_id: number | null
  created_at: string | null
  enviado_at: string | null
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
  limit?: number
  offset?: number
}

export interface MovimientoNuevo {
  tipo: TipoMovimiento
  /** Solo lo manda quien elige ubicación (administrador y dueño). */
  branch_id?: number
  motivo?: string | null
  proveedor?: string | null
  notas?: string | null
  lineas?: LineaIn[]
}

/** `lineas`, si viene, REEMPLAZA los renglones del borrador. */
export interface MovimientoCambios {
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
  pendientes: async (): Promise<number> => {
    const { data } = await client.get<{ salidas_por_aprobar: number }>('/bodegas/pendientes')
    return data.salidas_por_aprobar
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
}
