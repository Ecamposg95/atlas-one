import client from './client'

/**
 * `/api/impresion/*` — centro de impresión: qué impresoras tiene ESTA
 * computadora y con qué papel. La identifica el `X-Device-ID` que `client.ts`
 * ya manda en cada petición.
 *
 * Contrato: `app/modules/impresion/router.py`. Diseño:
 * `docs/impresion/centro-de-impresion.md`.
 */

export type RolImpresora = 'tickets' | 'etiquetas'
export type MedioEtiqueta = 'gap' | 'marca' | 'continuo'

export interface PapelEtiqueta {
  ancho_mm: number
  alto_mm: number
  dpi: 203 | 300
  medio: MedioEtiqueta
  /** Desplazamiento en dots (^LH). */
  dx: number
  dy: number
  /** Ajuste de tono relativo (^MD, -30..30); null = el de la impresora. */
  tono: number | null
  /** Pulgadas por segundo (^PR); null = la de la impresora. */
  velocidad: number | null
}

export interface PapelTicket {
  ancho_mm: 58 | 80
}

export interface ImpresoraEstacion {
  rol: RolImpresora
  cola: string
  papel_etiqueta?: PapelEtiqueta | null
  papel_ticket?: PapelTicket | null
}

export interface Estacion {
  id: string
  device_id: string
  branch_id: number | null
  branch_name: string | null
  nombre: string
  impresoras: ImpresoraEstacion[]
  es_esta_computadora: boolean
  updated_at: string | null
  updated_by: string | null
}

export interface EstacionIn {
  nombre: string
  impresoras: ImpresoraEstacion[]
}

export const PAPEL_ETIQUETA_DEFAULT: PapelEtiqueta = {
  ancho_mm: 51, alto_mm: 25, dpi: 203, medio: 'gap', dx: 0, dy: 0, tono: null, velocidad: null,
}

export const impresionApi = {
  /** GET /api/impresion/estacion — la configuración de esta computadora o null. */
  miEstacion: async (): Promise<Estacion | null> => {
    const { data } = await client.get<{ estacion: Estacion | null }>('/impresion/estacion')
    return data?.estacion ?? null
  },

  /** PUT /api/impresion/estacion — guarda la de esta computadora (crea o reemplaza). */
  guardarMiEstacion: async (body: EstacionIn): Promise<Estacion> => {
    const { data } = await client.put<Estacion>('/impresion/estacion', body)
    return data
  },

  /** GET /api/impresion/estaciones — oficina: todas; gerente: su sucursal. */
  listar: async (): Promise<Estacion[]> => {
    const { data } = await client.get<Estacion[]>('/impresion/estaciones')
    return data ?? []
  },

  /** PUT /api/impresion/estaciones/{id} — la oficina configura otra computadora. */
  guardar: async (id: string, body: EstacionIn): Promise<Estacion> => {
    const { data } = await client.put<Estacion>(`/impresion/estaciones/${encodeURIComponent(id)}`, body)
    return data
  },

  borrar: async (id: string): Promise<void> => {
    await client.delete(`/impresion/estaciones/${encodeURIComponent(id)}`)
  },
}
