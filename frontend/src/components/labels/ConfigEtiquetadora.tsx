import { useEffect, useMemo, useState } from 'react'

import { PAPEL_ETIQUETA_DEFAULT, type MedioEtiqueta, type PapelEtiqueta } from '../../api/impresion'
import { labelsApi, type LabelPreview } from '../../api/labels'
import { AgentUnreachableError, printerApi, type AgentCupsQueue } from '../../api/printer'
import { toast } from '../../store/toastStore'
import { errorDetailText } from '../../utils/errorDetail'
import { Modal } from '../ui/Modal'
import { EtiquetaSVG } from './EtiquetaSVG'
import type { Etiquetadora } from './useEtiquetadora'

/**
 * Configurar la impresora de etiquetas de esta computadora: qué cola, qué rollo
 * y los ajustes finos, con la etiqueta dibujada en vivo y las herramientas para
 * calibrar la Zebra sin terminal (alineación, prueba, guardar en la impresora).
 *
 * Nada se guarda hasta "Guardar"; las herramientas imprimen con lo que está en
 * pantalla, así se prueba antes de comprometer la configuración.
 */

export const PRESETS: { etiqueta: string; ancho_mm: number; alto_mm: number }[] = [
  { etiqueta: '51 × 25', ancho_mm: 51, alto_mm: 25 },
  { etiqueta: '51 × 51', ancho_mm: 51, alto_mm: 51 },
  { etiqueta: '38 × 25', ancho_mm: 38, alto_mm: 25 },
  { etiqueta: '40 × 25', ancho_mm: 40, alto_mm: 25 },
  { etiqueta: '50 × 30', ancho_mm: 50, alto_mm: 30 },
  { etiqueta: '57 × 32', ancho_mm: 57, alto_mm: 32 },
  { etiqueta: '76 × 51', ancho_mm: 76, alto_mm: 51 },
  { etiqueta: '102 × 51', ancho_mm: 102, alto_mm: 51 },
  { etiqueta: '102 × 152', ancho_mm: 102, alto_mm: 152 },
]

const MEDIOS: { value: MedioEtiqueta; label: string }[] = [
  { value: 'gap', label: 'Con separación entre etiquetas' },
  { value: 'marca', label: 'Con marca negra atrás' },
  { value: 'continuo', label: 'Continuo (sin separación)' },
]

/** Lo que el agente sabe de una cola y amerita aviso. */
export function avisosDeCola(cola: string, colas: AgentCupsQueue[] | null): string[] {
  if (!cola || !colas) return []
  const propia = colas.find((q) => q.name === cola)
  if (!propia) return []
  const avisos: string[] = []
  if (!propia.is_raw) {
    avisos.push(`La cola "${cola}" usa un driver: la Zebra puede imprimir en blanco o basura. Usa una cola raw.`)
  }
  if (!propia.enabled || !propia.accepting) {
    avisos.push(`La cola "${cola}" está pausada o no acepta trabajos.`)
  }
  const gemelas = propia.device_uri
    ? colas.filter((q) => q.name !== cola && q.device_uri === propia.device_uri).map((q) => q.name)
    : []
  if (gemelas.length > 0) {
    avisos.push(
      `La misma impresora aparece también como ${gemelas.map((g) => `"${g}"`).join(', ')}. `
      + 'Dos colas para un cable se pelean la impresora: borra la que no uses.',
    )
  }
  return avisos
}

interface Props {
  open: boolean
  onClose: () => void
  actual: Etiquetadora | null
  colas: string[]
  onRecargarColas: () => void
  onGuardar: (nueva: Etiquetadora) => Promise<unknown>
}

function Numero({ label, value, onChange, min, max, step = 1, sufijo }: {
  label: string; value: number; onChange: (v: number) => void; min: number; max: number; step?: number; sufijo?: string
}) {
  return (
    <label className="block">
      <span className="block text-[10px] font-bold uppercase tracking-wider text-dax-muted mb-1">{label}</span>
      <div className="flex items-center gap-1">
        <input
          type="number" inputMode="decimal" min={min} max={max} step={step}
          className="dax-input w-full text-sm"
          value={Number.isFinite(value) ? value : ''}
          onChange={(e) => onChange(Number(e.target.value))}
        />
        {sufijo && <span className="text-xs text-dax-muted">{sufijo}</span>}
      </div>
    </label>
  )
}

function Ajuste({ label, value, onChange, paso, titulo }: {
  label: string; value: number; onChange: (v: number) => void; paso: number; titulo: string
}) {
  return (
    <div>
      <span className="block text-[10px] font-bold uppercase tracking-wider text-dax-muted mb-1" title={titulo}>{label}</span>
      <div className="flex items-center gap-1">
        <button type="button" className="dax-btn-secondary px-2 text-sm" onClick={() => onChange(value - paso)} aria-label={`${label} menos`}>−</button>
        <input
          type="number" className="dax-input w-16 text-sm text-center" value={value}
          onChange={(e) => onChange(Math.round(Number(e.target.value) || 0))}
        />
        <button type="button" className="dax-btn-secondary px-2 text-sm" onClick={() => onChange(value + paso)} aria-label={`${label} más`}>+</button>
      </div>
    </div>
  )
}

export function ConfigEtiquetadora({ open, onClose, actual, colas, onRecargarColas, onGuardar }: Props) {
  const [cola, setCola] = useState(actual?.cola ?? '')
  const [papel, setPapel] = useState<PapelEtiqueta>(actual?.papel ?? PAPEL_ETIQUETA_DEFAULT)
  const [previa, setPrevia] = useState<LabelPreview | null>(null)
  const [errorPrevia, setErrorPrevia] = useState<string | null>(null)
  const [colasAgente, setColasAgente] = useState<AgentCupsQueue[] | null>(null)
  const [ocupado, setOcupado] = useState(false)

  // Al abrir se parte de lo guardado.
  useEffect(() => {
    if (!open) return
    setCola(actual?.cola ?? colas[0] ?? '')
    setPapel(actual?.papel ?? PAPEL_ETIQUETA_DEFAULT)
    void printerApi.getDiagnostics().then((d) => setColasAgente(d?.queues ?? null)).catch(() => setColasAgente(null))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open])

  // Vista previa en vivo, con un respiro para no pedir una por tecla.
  useEffect(() => {
    if (!open) return
    const t = setTimeout(() => {
      labelsApi.previewEjemplo(papel)
        .then((p) => { setPrevia(p); setErrorPrevia(null) })
        .catch((e: any) => { setPrevia(null); setErrorPrevia(errorDetailText(e?.response?.data?.detail, 'Ese papel no es válido.')) })
    }, 350)
    return () => clearTimeout(t)
  }, [open, papel])

  const avisos = useMemo(() => avisosDeCola(cola, colasAgente), [cola, colasAgente])
  const cambiar = (parcial: Partial<PapelEtiqueta>) => setPapel((p) => ({ ...p, ...parcial }))
  const dotsPorMm = papel.dpi / 25.4

  const herramienta = async (h: 'prueba' | 'alineacion' | 'guardar_en_impresora', queEs: string) => {
    if (!cola) { toast.error('Elige la cola de la impresora.'); return }
    setOcupado(true)
    try {
      const b64 = await labelsApi.calibracion(h, papel)
      await printerApi.printViaAgent(cola, b64)
      toast.success(`${queEs} enviado a ${cola}.`)
    } catch (e: any) {
      toast.error(e instanceof AgentUnreachableError ? e.message : errorDetailText(e?.response?.data?.detail, e?.message ?? 'No se pudo imprimir.'))
    } finally {
      setOcupado(false)
    }
  }

  const guardar = async () => {
    if (!cola) { toast.error('Elige la cola de la impresora.'); return }
    if (errorPrevia) { toast.error(errorPrevia); return }
    setOcupado(true)
    try {
      await onGuardar({ cola, papel })
      toast.success('Impresora de etiquetas guardada para esta computadora.')
      onClose()
    } catch (e: any) {
      toast.error(errorDetailText(e?.response?.data?.detail, 'No se pudo guardar.'))
    } finally {
      setOcupado(false)
    }
  }

  const presetActivo = PRESETS.find((p) => p.ancho_mm === papel.ancho_mm && p.alto_mm === papel.alto_mm)

  return (
    <Modal
      open={open}
      onClose={onClose}
      size="xl"
      closeOnEscape={false}
      title="Impresora de etiquetas de esta computadora"
      footer={(
        <>
          <button type="button" className="dax-btn-secondary" onClick={onClose} disabled={ocupado}>Cancelar</button>
          <button type="button" className="dax-btn-primary" onClick={() => void guardar()} disabled={ocupado || !cola}>
            Guardar
          </button>
        </>
      )}
    >
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
        <div className="space-y-4">
          <div>
            <span className="block text-[10px] font-bold uppercase tracking-wider text-dax-muted mb-1">Cola en el agente</span>
            <div className="flex gap-2">
              <select className="dax-input w-full text-sm" value={cola} onChange={(e) => setCola(e.target.value)}>
                {colas.length === 0 && <option value="">Sin colas (¿el agente está encendido?)</option>}
                {cola && !colas.includes(cola) && <option value={cola}>{cola} (no aparece en el agente)</option>}
                {colas.map((c) => <option key={c} value={c}>{c}</option>)}
              </select>
              <button type="button" className="dax-btn-icon" onClick={onRecargarColas} title="Volver a preguntarle al agente" aria-label="Recargar colas">
                <i className="fa-solid fa-rotate" />
              </button>
            </div>
            {avisos.map((a) => (
              <p key={a} className="mt-2 rounded-lg border border-amber-500/30 bg-amber-500/10 p-2 text-[11px] text-amber-200">
                <i className="fa-solid fa-triangle-exclamation mr-1.5" />{a}
              </p>
            ))}
          </div>

          <div>
            <span className="block text-[10px] font-bold uppercase tracking-wider text-dax-muted mb-1">Tamaño del rollo</span>
            <div className="flex flex-wrap gap-1.5">
              {PRESETS.map((p) => (
                <button
                  key={p.etiqueta} type="button"
                  className={presetActivo === p ? 'dax-btn-primary text-xs px-2 py-1' : 'dax-btn-secondary text-xs px-2 py-1'}
                  onClick={() => cambiar({ ancho_mm: p.ancho_mm, alto_mm: p.alto_mm })}
                >
                  {p.etiqueta}
                </button>
              ))}
            </div>
            <div className="grid grid-cols-2 sm:grid-cols-3 gap-2 mt-2">
              <Numero label="Ancho" sufijo="mm" value={papel.ancho_mm} min={20} max={120} step={0.5} onChange={(v) => cambiar({ ancho_mm: v })} />
              <Numero label="Alto" sufijo="mm" value={papel.alto_mm} min={10} max={300} step={0.5} onChange={(v) => cambiar({ alto_mm: v })} />
              <label className="block">
                <span className="block text-[10px] font-bold uppercase tracking-wider text-dax-muted mb-1">Resolución</span>
                <select className="dax-input w-full text-sm" value={papel.dpi} onChange={(e) => cambiar({ dpi: Number(e.target.value) as 203 | 300 })}>
                  <option value={203}>203 dpi (8 puntos/mm)</option>
                  <option value={300}>300 dpi (12 puntos/mm)</option>
                </select>
              </label>
            </div>
            <label className="block mt-2">
              <span className="block text-[10px] font-bold uppercase tracking-wider text-dax-muted mb-1">Tipo de rollo</span>
              <select className="dax-input w-full text-sm" value={papel.medio} onChange={(e) => cambiar({ medio: e.target.value as MedioEtiqueta })}>
                {MEDIOS.map((m) => <option key={m.value} value={m.value}>{m.label}</option>)}
              </select>
            </label>
          </div>

          <div>
            <span className="block text-[10px] font-bold uppercase tracking-wider text-dax-muted mb-1">Ajuste fino</span>
            <div className="flex flex-wrap gap-4">
              <Ajuste label="→ Derecha" titulo="Mueve todo a la derecha (negativo: a la izquierda)" value={papel.dx} paso={8} onChange={(v) => cambiar({ dx: Math.max(-200, Math.min(200, v)) })} />
              <Ajuste label="↓ Abajo" titulo="Mueve todo hacia abajo (negativo: hacia arriba)" value={papel.dy} paso={8} onChange={(v) => cambiar({ dy: Math.max(-200, Math.min(200, v)) })} />
            </div>
            <p className="text-[10px] text-dax-muted mt-1">En puntos: {Math.round(dotsPorMm)} puntos ≈ 1 mm a {papel.dpi} dpi.</p>
            <div className="grid grid-cols-2 gap-2 mt-2">
              <label className="block">
                <span className="block text-[10px] font-bold uppercase tracking-wider text-dax-muted mb-1">Tono</span>
                <select className="dax-input w-full text-sm" value={papel.tono ?? ''} onChange={(e) => cambiar({ tono: e.target.value === '' ? null : Number(e.target.value) })}>
                  <option value="">El de la impresora</option>
                  {[-10, -5, 5, 10, 15].map((t) => <option key={t} value={t}>{t > 0 ? `Más oscuro (+${t})` : `Más claro (${t})`}</option>)}
                </select>
              </label>
              <label className="block">
                <span className="block text-[10px] font-bold uppercase tracking-wider text-dax-muted mb-1">Velocidad</span>
                <select className="dax-input w-full text-sm" value={papel.velocidad ?? ''} onChange={(e) => cambiar({ velocidad: e.target.value === '' ? null : Number(e.target.value) })}>
                  <option value="">La de la impresora</option>
                  {[2, 3, 4, 5, 6].map((v) => <option key={v} value={v}>{v} pulgadas/s</option>)}
                </select>
              </label>
            </div>
          </div>
        </div>

        <div className="space-y-3">
          <span className="block text-[10px] font-bold uppercase tracking-wider text-dax-muted">Así sale (datos de ejemplo)</span>
          {errorPrevia && (
            <p className="rounded-lg border border-amber-500/30 bg-amber-500/10 p-2 text-xs text-amber-200">
              <i className="fa-solid fa-triangle-exclamation mr-1.5" />{errorPrevia}
            </p>
          )}
          {previa && !errorPrevia && (
            <div className="flex flex-col items-center gap-1">
              <EtiquetaSVG preview={previa} />
              <p className="text-[10px] text-dax-muted">
                {previa.descripcion} · {previa.width} × {previa.height} puntos{previa.formato ? ' · diseño validado' : ' · diseño automático'}
              </p>
            </div>
          )}
          <div className="rounded-xl border border-dax-border p-3 space-y-2">
            <p className="text-xs text-dax-muted">
              Para calibrar: imprime la <b>alineación</b>. Si el marco sale cortado o corrido, corrige el ajuste fino y
              vuelve a imprimirla. Cuando salga completo, <b>guarda los ajustes en la Zebra</b> y luego aquí.
            </p>
            <div className="flex flex-wrap gap-2">
              <button type="button" className="dax-btn-secondary text-sm" disabled={ocupado || !cola || Boolean(errorPrevia)} onClick={() => void herramienta('alineacion', 'Alineación')}>
                <i className="fa-solid fa-crosshairs" /> Imprimir alineación
              </button>
              <button type="button" className="dax-btn-secondary text-sm" disabled={ocupado || !cola || Boolean(errorPrevia)} onClick={() => void herramienta('prueba', 'Etiqueta de prueba')}>
                <i className="fa-solid fa-vial" /> Imprimir prueba
              </button>
              <button type="button" className="dax-btn-secondary text-sm" disabled={ocupado || !cola || Boolean(errorPrevia)} onClick={() => void herramienta('guardar_en_impresora', 'Ajustes')}
                title="Deja ancho, alto, tipo de rollo y ajuste guardados en la memoria de la Zebra">
                <i className="fa-solid fa-floppy-disk" /> Guardar ajustes en la Zebra
              </button>
            </div>
          </div>
        </div>
      </div>
    </Modal>
  )
}
