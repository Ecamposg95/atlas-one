/**
 * Quién entra a Atlas ONE WMS. Es la misma lista que `ROLES_BODEGA` del
 * backend (`app/modules/bodegas/services.py`); aquí solo evita enseñar una
 * pantalla que la API va a rechazar. El candado real es el backend.
 */
export const ROLES_WMS: readonly string[] = ['ADMINISTRADOR', 'DUEÑO', 'GERENTE', 'BODEGUERO']

export const entraAWms = (rol: string | null | undefined): boolean => ROLES_WMS.includes(rol ?? '')

/** Rutas que existen en WMS. Las de la app principal no viven aquí. */
export const RUTA_INICIO_WMS = '/bodega'
