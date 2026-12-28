// frontend/src/pages/__tests__/Login.test.tsx
// @vitest-environment jsdom
import { describe, it, expect, vi, afterEach, beforeEach } from 'vitest'
import { MemoryRouter } from 'react-router-dom'
import { render, screen, cleanup, fireEvent, waitFor } from '@testing-library/react'

const { login, loginConCodigo, navigate } = vi.hoisted(() => ({
  login: vi.fn(), loginConCodigo: vi.fn(), navigate: vi.fn(),
}))
// Solo se simulan las llamadas; los ayudantes (pideCodigo, mensajeDeAcceso) son los reales.
vi.mock('../../api/auth', async (original) => ({
  ...(await original<typeof import('../../api/auth')>()),
  authApi: { login, loginConCodigo },
}))
vi.mock('react-router-dom', async (original) => ({
  ...(await original<typeof import('react-router-dom')>()),
  useNavigate: () => navigate,
}))

import { LoginPage } from '../Login'
import { ThemeProvider } from '../../context/ThemeContext'

/** jsdom no trae matchMedia: `telefono` decide si `(max-width: 767px)` coincide (useEsTelefono). */
const anchoDePantalla = (telefono: boolean) => {
  window.matchMedia = ((query: string) => ({
    matches: telefono && query === '(max-width: 767px)', media: query, onchange: null,
    addEventListener: () => {}, removeEventListener: () => {}, addListener: () => {}, removeListener: () => {},
    dispatchEvent: () => false,
  })) as unknown as typeof window.matchMedia
}
/** Una sola escena para los dos temas: Horizon en oscuro, Niebla en claro. */
const pintar = (tema: 'dark' | 'light' = 'dark') => {
  localStorage.setItem('atlas_theme', tema)
  return render(<MemoryRouter><ThemeProvider><LoginPage /></ThemeProvider></MemoryRouter>)
}

const entrar = (usuario: string, clave: string) => {
  fireEvent.change(screen.getByLabelText('Usuario'), { target: { value: usuario } })
  fireEvent.change(screen.getByLabelText('Contraseña'), { target: { value: clave } })
  fireEvent.click(screen.getByRole('button', { name: 'Entrar' }))
}

const cajero = {
  access_token: 't', organization: null, branch: null,
  user: { id: 1, username: 'caja', role: 'CAJERO', platform_role: null },
}

beforeEach(() => {
  anchoDePantalla(false)
  login.mockReset()
  loginConCodigo.mockReset()
  navigate.mockReset()
})
afterEach(cleanup)

describe.each([['dark', 'login--horizon'], ['light', 'login--niebla']] as const)('LoginPage en tema %s', (tema, clase) => {
  it('abre con el formulario a la vista, sin portada ni paso previo', () => {
    const { container } = pintar(tema)
    expect(container.querySelector(`.login.${clase}`)).not.toBeNull()
    expect(screen.queryByRole('button', { name: 'Iniciar sesión' })).toBeNull()
    expect(container.querySelector('[inert]')).toBeNull()
    expect(screen.getByLabelText('Usuario').getAttribute('autocomplete')).toBe('username')
    expect(screen.getByLabelText('Contraseña').getAttribute('autocomplete')).toBe('current-password')
    expect(screen.getByRole('button', { name: 'Entrar' })).toBeTruthy()
  })

  it('lleva los copys del sitio', () => {
    pintar(tema)
    expect(screen.getByText('Punto de venta · Inventario · Caja')).toBeTruthy()
    const h1 = screen.getByRole('heading', { level: 1 })
    expect(h1.textContent).toContain('Tu negocio,')
    expect(h1.textContent).toContain('al día.')
    expect(screen.getByRole('heading', { name: 'Entra a tu tienda' })).toBeTruthy()
    expect(screen.getByRole('link', { name: /Conoce Atlas ONE/ }).getAttribute('href')).toBe('https://atlasone.com.mx')
    expect(screen.getByText('Atlas ONE — Atlas Tech')).toBeTruthy()
  })

  it('el horizonte es decorativo: no estorba al lector de pantalla, tampoco en teléfono', () => {
    const { container, unmount } = pintar(tema)
    const planeta = container.querySelector('.login-planeta')
    expect(planeta).not.toBeNull()
    expect(planeta!.closest('[aria-hidden="true"]')).not.toBeNull()
    expect(container.querySelector('.login-faro')!.closest('[aria-hidden="true"]')).not.toBeNull()
    unmount()
    anchoDePantalla(true)
    const r = pintar(tema)
    expect(r.container.querySelector('.login-planeta')).not.toBeNull()
    expect(screen.getByLabelText('Usuario')).toBeTruthy()
  })

  it('CAJERO entra al POS', async () => {
    login.mockResolvedValue(cajero)
    pintar(tema)
    entrar('caja', 'secreta')
    expect(login).toHaveBeenCalledWith('caja', 'secreta')
    await waitFor(() => expect(navigate).toHaveBeenCalledWith('/atlas-pos'), { timeout: 2000 })
  })

  it('muestra el error cuando el login falla y la tarjeta lo acusa', async () => {
    login.mockRejectedValue({ response: { data: { detail: 'Credenciales inválidas' } } })
    const { container } = pintar(tema)
    entrar('caja', 'mala')
    const alerta = await screen.findByRole('alert')
    expect(alerta.textContent).toBe('Usuario o contraseña incorrectos. Intenta de nuevo.')
    expect(container.querySelector('.login-tarjeta.is-error')).not.toBeNull()
    expect(navigate).not.toHaveBeenCalled()
  })

  it('con verificación en dos pasos pide el código y luego entra', async () => {
    login.mockResolvedValue({ requires_2fa: true, challenge: 'reto-1' })
    loginConCodigo.mockResolvedValue({
      access_token: 't', organization: null, branch: null,
      user: { id: 1, username: 'jefa', role: 'ADMINISTRADOR', platform_role: 'SUPERADMIN' },
    })
    pintar()
    entrar('jefa', 'secreta')
    const campo = await screen.findByLabelText('Código de verificación')
    expect(navigate).not.toHaveBeenCalled()
    fireEvent.change(campo, { target: { value: '123456' } })
    fireEvent.click(screen.getByRole('button', { name: 'Confirmar' }))
    await waitFor(() => expect(loginConCodigo).toHaveBeenCalledWith('reto-1', '123456'))
    await waitFor(() => expect(navigate).toHaveBeenCalledWith('/platform/metrics'), { timeout: 2000 })
  })

  it('«Volver» regresa del código a usuario y contraseña', async () => {
    login.mockResolvedValue({ requires_2fa: true, challenge: 'reto-1' })
    pintar()
    entrar('jefa', 'secreta')
    fireEvent.click(await screen.findByRole('button', { name: 'Volver' }))
    expect(screen.getByLabelText('Contraseña')).not.toBeNull()
  })

  it('demasiados intentos: muestra el motivo del servidor', async () => {
    login.mockRejectedValue({
      isAxiosError: true,
      response: { status: 429, data: { detail: 'Demasiados intentos fallidos. Espera 3 minutos y vuelve a intentar.' } },
    })
    pintar()
    entrar('caja', 'mala')
    const alerta = await screen.findByRole('alert')
    expect(alerta.textContent).toContain('Espera 3 minutos')
  })

  it('el ojo alterna el tipo de la contraseña', () => {
    pintar(tema)
    const clave = screen.getByLabelText('Contraseña')
    expect(clave.getAttribute('type')).toBe('password')
    fireEvent.click(screen.getByRole('button', { name: 'Mostrar contraseña' }))
    expect(clave.getAttribute('type')).toBe('text')
    fireEvent.click(screen.getByRole('button', { name: 'Ocultar contraseña' }))
    expect(clave.getAttribute('type')).toBe('password')
  })

  it('mientras verifica gira el aro; al entrar el botón dice Bienvenido y la escena amanece', async () => {
    let resolver: (v: unknown) => void = () => {}
    login.mockReturnValue(new Promise((r) => { resolver = r }))
    const { container } = pintar(tema)
    entrar('caja', 'secreta')
    expect(await screen.findByText('Verificando…')).toBeTruthy()
    expect(container.querySelector('.login-boton__giro')).not.toBeNull()
    expect(container.querySelector('.login.is-success')).toBeNull()
    resolver(cajero)
    expect(await screen.findByText('Bienvenido')).toBeTruthy()
    expect(container.querySelector('.login.is-success .login-amanecer')).not.toBeNull()
    expect(container.querySelector('.login-boton__giro')).toBeNull()
    await waitFor(() => expect(navigate).toHaveBeenCalledWith('/atlas-pos'), { timeout: 2000 })
  })

  it('con contraseña mala no hay animación de entrada y el botón vuelve a Entrar', async () => {
    login.mockRejectedValue(new Error('401'))
    const { container } = pintar(tema)
    entrar('caja', 'mala')
    expect(await screen.findByRole('alert')).toBeTruthy()
    expect(container.querySelector('.login.is-success')).toBeNull()
    expect(screen.getByRole('button', { name: 'Entrar' })).toBeTruthy()
  })
})

describe('LoginPage: tema y reloj', () => {
  it('el botón de tema cambia la paleta sin perder lo escrito', () => {
    const { container } = pintar('light')
    fireEvent.change(screen.getByLabelText('Usuario'), { target: { value: 'caja' } })
    fireEvent.click(screen.getByRole('button', { name: 'Cambiar a tema oscuro' }))
    expect(container.querySelector('.login--horizon')).not.toBeNull()
    expect((screen.getByLabelText('Usuario') as HTMLInputElement).value).toBe('caja')
    fireEvent.click(screen.getByRole('button', { name: 'Cambiar a tema claro' }))
    expect(container.querySelector('.login--niebla')).not.toBeNull()
  })

  it('la barra lleva la fecha y la hora de hoy', () => {
    const { container } = pintar()
    expect(container.querySelector('.login-reloj')!.textContent).toMatch(/\d{1,2} \S+ · \d{2}:\d{2}$/)
  })
})
