import type { LabelFormato } from '../../api/labels'

/** Tamaños de rollo que sabe componer el backend (`FORMATOS` de `zpl.py`). */
export const FORMATOS_ETIQUETA: { value: LabelFormato; label: string }[] = [
  { value: '51x25', label: '51 × 25 mm' },
  { value: '51x51', label: '51 × 51 mm' },
]
