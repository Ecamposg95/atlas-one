import { describe, expect, it } from 'vitest'
import { textoDeToast, toast, useToastStore } from '../toastStore'

// Un 422 de Pydantic trae `detail` como arreglo de objetos; pintarlo directo en
// el toast tiraba la SPA ("Objects are not valid as a React child").
describe('toast siempre guarda texto', () => {
  it('convierte el detail de un 422 en su mensaje', () => {
    const detail = [{ loc: ['body', 'email'], msg: 'value is not a valid email address', type: 'value_error' }]
    expect(textoDeToast(detail)).toBe('value is not a valid email address')
  })

  it('deja pasar texto, usa el mensaje de un Error y cae a un genérico', () => {
    expect(textoDeToast('Listo')).toBe('Listo')
    expect(textoDeToast(new Error('falló'))).toBe('falló')
    expect(textoDeToast({ raro: true })).toBe('Ocurrió un error.')
    expect(textoDeToast(undefined)).toBe('Ocurrió un error.')
  })

  it('toast.error con un objeto deja una cadena en el store', () => {
    toast.error([{ msg: 'campo requerido' }])
    const ultimo = useToastStore.getState().toasts.at(-1)
    expect(typeof ultimo?.message).toBe('string')
    expect(ultimo?.message).toBe('campo requerido')
  })
})
