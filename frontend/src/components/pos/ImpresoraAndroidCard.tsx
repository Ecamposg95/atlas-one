import { useState } from 'react'
import { printerApi } from '../../api/printer'
import { usePOSStore } from '../../store/posStore'
import { toast } from '../../store/toastStore'
import {
  IMPRESORA_ANDROID, RAWBT_PLAY_STORE, esImpresoraAndroid,
  guardarAnchoPapelDispositivo, leerAnchoPapelDispositivo, type AnchoPapel,
} from '../../utils/impresionAndroid'
import { DaxCard } from '../ui/DaxCard'

/**
 * Impresora Bluetooth de una tablet o teléfono Android.
 *
 * Aquí no hay agente local: el ticket se entrega a la app RawBT, que es la que
 * habla con la impresora. Activarla solo guarda la elección en este navegador
 * (`posStore.printerName`), igual que "Mi impresora" en una PC.
 */
export function ImpresoraAndroidCard() {
  const printerName = usePOSStore((s) => s.printerName)
  const setPrinterName = usePOSStore((s) => s.setPrinterName)
  const [probando, setProbando] = useState(false)
  const activa = esImpresoraAndroid(printerName)
  // Las portátiles Bluetooth casi siempre son de 58 mm.
  const [ancho, setAncho] = useState<AnchoPapel>(() => leerAnchoPapelDispositivo() ?? 58)

  const cambiarAncho = (valor: AnchoPapel) => {
    setAncho(valor)
    if (activa) guardarAnchoPapelDispositivo(valor)
  }
  const activar = () => {
    guardarAnchoPapelDispositivo(ancho)
    setPrinterName(IMPRESORA_ANDROID)
  }
  // Al dejarla, el ticket vuelve al ancho de la sucursal.
  const desactivar = () => {
    guardarAnchoPapelDispositivo(null)
    setPrinterName(null)
  }

  const probar = async () => {
    setProbando(true)
    try {
      const b64 = await printerApi.testPrintBase64({ paperWidthMm: ancho })
      if (!b64) throw new Error('Sin datos del servidor')
      await printerApi.printViaAgent(IMPRESORA_ANDROID, b64)
    } catch (e: unknown) {
      toast.error((e as Error).message ?? 'No se pudo imprimir.')
    } finally { setProbando(false) }
  }

  return (
    <DaxCard>
      <div className="p-4 space-y-3">
        <h2 className="text-sm font-black" style={{ color: 'var(--dax-text)' }}>
          <i className="fa-solid fa-tablet-screen-button mr-2" aria-hidden="true" />Impresora de esta tablet
        </h2>
        <p className="text-sm" style={{ color: 'var(--dax-text-muted)' }}>
          En Android el ticket sale por la app RawBT hacia tu impresora Bluetooth.
        </p>
        <ol className="text-sm space-y-1 list-decimal pl-5" style={{ color: 'var(--dax-text)' }}>
          <li>Empareja la impresora en los ajustes de Bluetooth de la tablet.</li>
          <li>
            Instala{' '}
            <a href={RAWBT_PLAY_STORE} target="_blank" rel="noreferrer" className="underline font-semibold">RawBT</a>
            {' '}y elige ahí tu impresora.
          </li>
          <li>Actívala aquí y manda una prueba.</li>
        </ol>
        <div className="flex items-center gap-3 text-sm" style={{ color: 'var(--dax-text)' }} role="radiogroup" aria-label="Ancho del papel">
          <span className="font-semibold">Papel</span>
          {([58, 80] as const).map((mm) => (
            <label key={mm} className="flex items-center gap-1.5 cursor-pointer min-h-[44px]">
              <input type="radio" name="ancho-papel-android" checked={ancho === mm} onChange={() => cambiarAncho(mm)} />
              {mm} mm
            </label>
          ))}
        </div>
        <div className="flex flex-wrap gap-2">
          {activa ? (
            <button onClick={desactivar} className="dax-btn-secondary text-xs min-h-[44px]">
              <i className="fa-solid fa-xmark" aria-hidden="true" /> Dejar de usarla
            </button>
          ) : (
            <button onClick={activar} className="dax-btn-primary text-xs min-h-[44px]">
              <i className="fa-solid fa-check" aria-hidden="true" /> Usar esta impresora
            </button>
          )}
          <button onClick={probar} disabled={probando} className="dax-btn-secondary text-xs min-h-[44px] disabled:opacity-40">
            {probando
              ? <i className="fa-solid fa-spinner fa-spin" aria-hidden="true" />
              : <><i className="fa-solid fa-paper-plane" aria-hidden="true" /> Probar</>}
          </button>
        </div>
        {activa && (
          <p className="text-xs font-semibold" style={{ color: 'var(--dax-text)' }}>
            <i className="fa-solid fa-circle-check mr-1" aria-hidden="true" />
            Activa: el punto de venta imprime aquí al cobrar y al reimprimir.
          </p>
        )}
      </div>
    </DaxCard>
  )
}
