/**
 * Impresión desde una tablet o teléfono Android.
 *
 * En Android no existe el agente local (https://localhost:9100). El ticket
 * sale por RawBT, una app puente que recibe los mismos bytes ESC/POS que el
 * backend ya genera y los manda a la impresora Bluetooth/USB emparejada con
 * el dispositivo. El navegador se los entrega con una URL `intent:`; si la app
 * no está instalada, Chrome abre su ficha en Play Store.
 *
 * La "impresora" se guarda como cualquier otra en `posStore.printerName` (solo
 * en este navegador), con el nombre fijo `IMPRESORA_ANDROID`. Así ningún punto
 * del POS cambia: `printerApi.printViaAgent` ve el nombre y desvía aquí.
 */

export const IMPRESORA_ANDROID = 'ANDROID:RawBT'

export const RAWBT_PAQUETE = 'ru.a402d.rawbtprinter'
export const RAWBT_PLAY_STORE = `https://play.google.com/store/apps/details?id=${RAWBT_PAQUETE}`

export function esImpresoraAndroid(nombre: string | null | undefined): boolean {
  return !!nombre && nombre.startsWith('ANDROID:')
}

/**
 * ¿Este navegador corre en Android? Las tablets grandes piden el sitio de
 * escritorio por omisión y su user agent dice "X11; Linux" sin "Android". Ahí
 * se distingue de una PC Linux táctil porque la tablet no tiene puntero fino
 * (ratón o trackpad).
 */
export function esAndroid(
  ua: string = navigator.userAgent,
  puntosTactiles: number = navigator.maxTouchPoints ?? 0,
  punteroFino: boolean = typeof matchMedia === 'function' && matchMedia('(any-pointer: fine)').matches,
): boolean {
  if (/android/i.test(ua)) return true
  return /linux/i.test(ua) && puntosTactiles > 1 && !punteroFino
}

/** URL que entrega a RawBT los bytes del ticket (base64 tal cual llega del backend). */
export function urlRawbt(base64: string): string {
  return `intent:base64,${base64}#Intent;scheme=rawbt;package=${RAWBT_PAQUETE};end;`
}

/**
 * Entrega el ticket a RawBT. No hay respuesta: el navegador no sabe si la app
 * imprimió, solo que se la pasó. Por eso nunca rechaza.
 */
export function imprimirPorRawbt(base64: string): void {
  window.location.href = urlRawbt(base64)
}

/**
 * Ancho de papel de la impresora de ESTE dispositivo. La portátil de la tablet
 * suele ser de 58 mm aunque la sucursal imprima a 80 en la PC; el servidor lo
 * recibe en la cabecera `X-Paper-Width` (la pone `api/client.ts`) y arma el
 * ticket a ese ancho. Sin valor guardado manda el ancho de la sucursal.
 */
const LS_ANCHO_PAPEL = 'atlas_pos_ancho_papel'

export type AnchoPapel = 58 | 80

export function leerAnchoPapelDispositivo(): AnchoPapel | null {
  try {
    const v = localStorage.getItem(LS_ANCHO_PAPEL)
    return v === '58' ? 58 : v === '80' ? 80 : null
  } catch {
    return null
  }
}

export function guardarAnchoPapelDispositivo(ancho: AnchoPapel | null): void {
  try {
    if (ancho) localStorage.setItem(LS_ANCHO_PAPEL, String(ancho))
    else localStorage.removeItem(LS_ANCHO_PAPEL)
  } catch { /* sin almacenamiento: manda la sucursal */ }
}
