import { platformApi, type PlatformOrg } from '../../api/platform'
import { toast } from '../../store/toastStore'

export const MOTIVO_SUGERIDO = 'Tu mensualidad de Atlas ONE está vencida. Regulariza tu pago para reactivar la cuenta.'

/**
 * Suspender o reactivar una tienda desde la lista o la ficha. Suspender pide
 * el motivo (lo lee la tienda en su pantalla «Cuenta suspendida»); cancelar el
 * cuadro no hace nada. Devuelve true si hubo cambio, para recargar.
 */
export async function alternarSuspension(org: Pick<PlatformOrg, 'id' | 'name' | 'status'>): Promise<boolean> {
  const suspendida = org.status === 'SUSPENDED'
  try {
    if (suspendida) {
      if (!window.confirm(`¿Reactivar "${org.name}"? Su gente vuelve a entrar de inmediato.`)) return false
      await platformApi.activateOrg(org.id)
      toast.success(`"${org.name}" reactivada`)
    } else {
      const motivo = window.prompt(
        `Suspender "${org.name}": nadie de la tienda podrá entrar hasta que la reactives.\n\nMensaje que verá la tienda:`,
        MOTIVO_SUGERIDO,
      )
      if (motivo === null) return false
      await platformApi.suspendOrg(org.id, motivo.trim())
      toast.success(`"${org.name}" suspendida`)
    }
    return true
  } catch (err: any) {
    toast.error(err?.response?.data?.detail || (suspendida ? 'No se pudo reactivar' : 'No se pudo suspender'))
    return false
  }
}
