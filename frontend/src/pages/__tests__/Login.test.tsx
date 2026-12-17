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
/** El login tiene dos caras: Horizon (portada del atardecer) en tema oscuro y
 *  Niebla (formulario a la vista) en claro. Las pruebas de siempre son de Horizon. */
const pintar = (tema: 'dark' | 'light' = 'dark') => {
  localStorage.setItem('atlas_theme', tema)
  return render(<MemoryRouter><ThemeProvider><LoginPage /></ThemeProvider></MemoryRouter>)
}

const entrar = (usuario: string, clave: string) => {
  fireEvent.click(screen.getByRole('button', { name: 'Iniciar sesión' }))
  fireEvent.change(screen.getByLabelText('Usuario'), { target: { value: usuario } })
  fireEvent.change(screen.getByLabelText('Contraseña'), { target: { value: clave } })
  fireEvent.click(screen.getByRole('button', { name: 'Entrar' }))
}

beforeEach(() => {
  anchoDePantalla(false)
  login.mockReset()
  loginConCodigo.mockReset()
  navigate.mockReset()
})
afterEach(cleanup)

describe('LoginPage en tema oscuro (Horizon)', () => {
  it('abre con la portada; «Iniciar sesión» trae el formulario y un clic fuera regresa', () => {
    const { container } = pintar()
    const raiz = container.querySelector('.login')!
    expect(raiz.classList.contains('is-revealed')).toBe(false)
    expect(container.querySelector('.login-panel')!.hasAttribute('inert')).toBe(true)
    fireEvent.click(screen.getByRole('button', { name: 'Iniciar sesión' }))
    expect(raiz.classList.contains('is-revealed')).toBe(true)
    expect(container.querySelector('.login-panel')!.hasAttribute('inert')).toBe(false)
    expect(container.querySelector('.login-portada')!.hasAttribute('inert')).toBe(true)
    fireEvent.click(screen.getByLabelText('Usuario'))
    expect(raiz.classList.contains('is-revealed')).toBe(true)
    fireEvent.click(raiz)
    expect(raiz.classList.contains('is-revealed')).toBe(false)
  })

  it('el formulario está montado desde el inicio (autocompletado del navegador)', () => {
    pintar()
    expect(screen.getByLabelText('Usuario')).toBeTruthy()
    expect(screen.getByLabelText('Contraseña')).toBeTruthy()
    expect(screen.getByLabelText('Usuario').getAttribute('autocomplete')).toBe('username')
    expect(screen.getByLabelText('Contraseña').getAttribute('autocomplete')).toBe('current-password')
  })

  it('lleva los copys del sitio', () => {
    pintar()
    expect(screen.getByText('Software de operación')).toBeTruthy()
    const h1 = screen.getByRole('heading', { level: 1 })
    expect(h1.textContent).toContain('Un punto de venta por')
    expect(h1.textContent).toContain('cada giro.')
    expect(screen.getByRole('heading', { name: 'Entra a tu tienda' })).toBeTruthy()
    const enlace = screen.getByRole('link', { name: /Conoce Atlas ONE/ })
    expect(enlace.getAttribute('href')).toBe('https://atlasone.com.mx')
    expect(screen.getByText('Atlas ONE — Atlas Tech')).toBeTruthy()
  })

  it('pinta la terminal decorativa sin estorbar al lector de pantalla, también en teléfono', () => {
    const { container, unmount } = pintar()
    const terminal = container.querySelector('.login-terminal')
    expect(terminal).not.toBeNull()
    expect(terminal!.closest('[aria-hidden="true"]')).not.toBeNull()
    unmount()
    anchoDePantalla(true)
    const r = pintar()
    expect(r.container.querySelector('.login-terminal')).not.toBeNull()
    expect(screen.getByLabelText('Usuario')).toBeTruthy()
  })

  it('CAJERO entra al POS', async () => {
    login.mockResolvedValue({
      access_token: 't', organization: null, branch: null,
      user: { id: 1, username: 'caja', role: 'CAJERO', platform_role: null },
    })
    pintar()
    entrar('caja', 'secreta')
    expect(login).toHaveBeenCalledWith('caja', 'secreta')
    await waitFor(() => expect(navigate).toHaveBeenCalledWith('/atlas-pos'), { timeout: 2000 })
  })

  it('muestra el error cuando el login falla', async () => {
    login.mockRejectedValue({ response: { data: { detail: 'Credenciales inválidas' } } })
    pintar()
    entrar('caja', 'mala')
    const alerta = await screen.findByRole('alert')
    expect(alerta.textContent).toBe('Usuario o contraseña incorrectos. Intenta de nuevo.')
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
    pintar()
    const clave = screen.getByLabelText('Contraseña')
    expect(clave.getAttribute('type')).toBe('password')
    fireEvent.click(screen.getByRole('button', { name: 'Mostrar contraseña' }))
    expect(clave.getAttribute('type')).toBe('text')
    fireEvent.click(screen.getByRole('button', { name: 'Ocultar contraseña' }))
    expect(clave.getAttribute('type')).toBe('password')
  })
})

describe('LoginPage: animación al entrar', () => {
  it('mientras verifica gira el aro; al entrar el botón dice Bienvenido y la escena amanece', async () => {
    let resolver: (v: unknown) => void = () => {}
    login.mockReturnValue(new Promise((r) => { resolver = r }))
    const { container } = pintar()
    entrar('caja', 'secreta')
    expect(await screen.findByText('Verificando…')).toBeTruthy()
    expect(container.querySelector('.login-boton__giro')).not.toBeNull()
    expect(container.querySelector('.login.is-success')).toBeNull()
    resolver({ access_token: 't', organization: null, branch: null, user: { id: 1, username: 'caja', role: 'CAJERO', platform_role: null } })
    expect(await screen.findByText('Bienvenido')).toBeTruthy()
    expect(container.querySelector('.login.is-success .login-amanecer')).not.toBeNull()
    expect(container.querySelector('.login-boton__giro')).toBeNull()
    await waitFor(() => expect(navigate).toHaveBeenCalledWith('/atlas-pos'), { timeout: 2000 })
  })

  it('con contraseña mala no hay animación de entrada y el botón vuelve a Entrar', async () => {
    login.mockRejectedValue(new Error('401'))
    const { container } = pintar()
    entrar('caja', 'mala')
    expect(await screen.findByRole('alert')).toBeTruthy()
    expect(container.querySelector('.login.is-success')).toBeNull()
    expect(screen.getByRole('button', { name: 'Entrar' })).toBeTruthy()
  })
})

describe('LoginPage en tema claro (Niebla)', () => {
  it('abre con el formulario a la vista, sin portada, con los copys y la ilustración decorativa', () => {
    const { container } = pintar('light')
    expect(container.querySelector('.login-niebla')).not.toBeNull()
    expect(container.querySelector('.login-portada')).toBeNull()
    expect(screen.queryByRole('button', { name: 'Iniciar sesión' })).toBeNull()
    expect(screen.getByLabelText('Usuario').getAttribute('autocomplete')).toBe('username')
    expect(screen.getByLabelText('Contraseña').getAttribute('autocomplete')).toBe('current-password')
    const h1 = screen.getByRole('heading', { level: 1 })
    expect(h1.textContent).toContain('Tu negocio,')
    expect(h1.textContent).toContain('al día.')
    expect(screen.getByRole('heading', { name: 'Entra a tu tienda' })).toBeTruthy()
    expect(screen.getByRole('link', { name: /Conoce Atlas ONE/ }).getAttribute('href')).toBe('https://atlasone.com.mx')
    const mostrador = container.querySelector('.ln-mostrador')
    expect(mostrador).not.toBeNull()
    expect(mostrador!.closest('[aria-hidden="true"]')).not.toBeNull()
  })

  it('CAJERO entra al POS sin pasar por la portada', async () => {
    login.mockResolvedValue({
      access_token: 't', organization: null, branch: null,
      user: { id: 1, username: 'caja', role: 'CAJERO', platform_role: null },
    })
    pintar('light')
    fireEvent.change(screen.getByLabelText('Usuario'), { target: { value: 'caja' } })
    fireEvent.change(screen.getByLabelText('Contraseña'), { target: { value: 'secreta' } })
    fireEvent.click(screen.getByRole('button', { name: 'Entrar' }))
    expect(login).toHaveBeenCalledWith('caja', 'secreta')
    expect(await screen.findByText('Bienvenido')).toBeTruthy()
    await waitFor(() => expect(navigate).toHaveBeenCalledWith('/atlas-pos'), { timeout: 2000 })
  })

  it('muestra el error y el ojo alterna la contraseña', async () => {
    login.mockRejectedValue(new Error('401'))
    pintar('light')
    const clave = screen.getByLabelText('Contraseña')
    fireEvent.click(screen.getByRole('button', { name: 'Mostrar contraseña' }))
    expect(clave.getAttribute('type')).toBe('text')
    fireEvent.change(screen.getByLabelText('Usuario'), { target: { value: 'caja' } })
    fireEvent.change(clave, { target: { value: 'mala' } })
    fireEvent.click(screen.getByRole('button', { name: 'Entrar' }))
    expect((await screen.findByRole('alert')).textContent).toBe('Usuario o contraseña incorrectos. Intenta de nuevo.')
    expect(screen.getByRole('button', { name: 'Entrar' })).toBeTruthy()
  })

  it('el botón de tema cambia de cara: de Niebla a Horizon y de vuelta', () => {
    const { container } = pintar('light')
    fireEvent.click(screen.getByRole('button', { name: 'Cambiar a tema oscuro' }))
    expect(container.querySelector('.login-niebla')).toBeNull()
    expect(container.querySelector('.login-portada')).not.toBeNull()
    expect(container.querySelector('.login')!.classList.contains('is-revealed')).toBe(false)
    fireEvent.click(screen.getByRole('button', { name: 'Cambiar a tema claro' }))
    expect(container.querySelector('.login-niebla')).not.toBeNull()
  })
})
