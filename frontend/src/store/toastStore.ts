import { create } from 'zustand'
import { errorDetailText } from '../utils/errorDetail'

export type ToastType = 'success' | 'error' | 'warning' | 'info'

export interface ToastItem {
  id: string
  message: string
  type: ToastType
}

interface ToastStore {
  toasts: ToastItem[]
  push: (message: unknown, type?: ToastType) => void
  dismiss: (id: string) => void
}

export const useToastStore = create<ToastStore>((set) => ({
  toasts: [],
  push: (crudo, type = 'info') => {
    // Siempre texto: un 422 de Pydantic trae `detail` como arreglo de objetos y
    // pintarlo directo tiraba toda la SPA ("Objects are not valid as a React
    // child"). Hay ~60 llamadas `toast.error(err?.response?.data?.detail || …)`.
    const message = textoDeToast(crudo)
    const id = Math.random().toString(36).slice(2)
    set(s => ({ toasts: [...s.toasts, { id, message, type }] }))
    setTimeout(() => set(s => ({ toasts: s.toasts.filter(t => t.id !== id) })), 4000)
  },
  dismiss: (id) => set(s => ({ toasts: s.toasts.filter(t => t.id !== id) })),
}))

export function textoDeToast(crudo: unknown): string {
  if (typeof crudo === 'string') return crudo
  if (crudo instanceof Error) return crudo.message || 'Ocurrió un error.'
  return errorDetailText(crudo, 'Ocurrió un error.')
}

export const toast = {
  success: (msg: unknown) => useToastStore.getState().push(msg, 'success'),
  error:   (msg: unknown) => useToastStore.getState().push(msg, 'error'),
  warning: (msg: unknown) => useToastStore.getState().push(msg, 'warning'),
  info:    (msg: unknown) => useToastStore.getState().push(msg, 'info'),
}
