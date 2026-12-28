import axios from 'axios'
import client from './client'
import type { User, Organization, Branch } from '../types/auth'

export interface LoginResponse {
  access_token: string
  token_type: string
  user: User
  organization: Organization
  branch: Branch | null
}

/** Contraseña correcta con verificación en dos pasos: falta el código de la app. */
export interface Desafio2FA {
  requires_2fa: true
  challenge: string
}

export function pideCodigo(r: LoginResponse | Desafio2FA): r is Desafio2FA {
  return (r as Desafio2FA).requires_2fa === true
}

/**
 * Mensaje para la pantalla de acceso. El 401 y el 429 traen un motivo
 * accionable del backend (clave mala, demasiados intentos, código vencido);
 * sin respuesta (red caída) se dice eso, no "clave incorrecta".
 */
export function mensajeDeAcceso(err: unknown): string {
  if (axios.isAxiosError(err)) {
    const detail = err.response?.data?.detail
    if (!err.response) return 'No hay conexión con el servidor. Revisa tu internet e intenta de nuevo.'
    if (typeof detail === 'string' && [400, 401, 403, 429].includes(err.response.status)) return detail
  }
  return 'Usuario o contraseña incorrectos. Intenta de nuevo.'
}

export const authApi = {
  login: async (username: string, password: string): Promise<LoginResponse | Desafio2FA> => {
    // El endpoint de auth usa form data, no JSON
    const form = new URLSearchParams()
    form.append('username', username)
    form.append('password', password)

    const { data } = await axios.post<LoginResponse | Desafio2FA>('/api/auth/login', form, {
      headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
    })
    return data
  },

  /** Segundo paso: el `challenge` del login + el código de 6 dígitos. */
  loginConCodigo: async (challenge: string, code: string): Promise<LoginResponse> => {
    const { data } = await axios.post<LoginResponse>('/api/auth/login/2fa', { challenge, code })
    return data
  },

  estado2fa: async (): Promise<{ activo: boolean; pendiente: boolean }> => {
    const { data } = await client.get('/auth/2fa')
    return data
  },

  iniciar2fa: async (password: string): Promise<{ secreto: string; uri: string }> => {
    const { data } = await client.post('/auth/2fa/iniciar', { password })
    return data
  },

  activar2fa: async (code: string): Promise<void> => {
    await client.post('/auth/2fa/activar', { code })
  },

  desactivar2fa: async (password: string, code: string): Promise<void> => {
    await client.post('/auth/2fa/desactivar', { password, code })
  },

  /** Cierra todas las sesiones de la cuenta, esta incluida. */
  cerrarTodasLasSesiones: async (): Promise<void> => {
    await client.post('/auth/logout-all')
  },

  me: async (): Promise<User> => {
    const { data } = await client.get<User>('/auth/me')
    return data
  },

  logout: async (): Promise<void> => {
    await client.post('/auth/logout').catch(() => {})
  },
}
