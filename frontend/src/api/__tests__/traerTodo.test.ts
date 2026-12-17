import { beforeEach, describe, expect, it, vi } from 'vitest'
import client from '../client'
import { PAGINA_LISTA, platformApi, traerTodo } from '../platform'

vi.mock('../client', () => ({ default: { get: vi.fn(), post: vi.fn() } }))

const filas = (n: number, desde = 0) => Array.from({ length: n }, (_, i) => ({ id: desde + i }))

describe('traerTodo (listas de plataforma sin recorte)', () => {
  beforeEach(() => vi.mocked(client.get).mockReset())

  it('pide páginas hasta la primera incompleta', async () => {
    vi.mocked(client.get)
      .mockResolvedValueOnce({ data: filas(PAGINA_LISTA) })
      .mockResolvedValueOnce({ data: filas(3, PAGINA_LISTA) })
    const todo = await traerTodo<{ id: number }>('/platform/users', { include_inactive: true })
    expect(todo).toHaveLength(PAGINA_LISTA + 3)
    expect(client.get).toHaveBeenNthCalledWith(1, '/platform/users',
      { params: { include_inactive: true, skip: 0, limit: PAGINA_LISTA } })
    expect(client.get).toHaveBeenNthCalledWith(2, '/platform/users',
      { params: { include_inactive: true, skip: PAGINA_LISTA, limit: PAGINA_LISTA } })
  })

  it('una lista corta es una sola petición', async () => {
    vi.mocked(client.get).mockResolvedValueOnce({ data: filas(42) })
    expect(await platformApi.getUsers()).toHaveLength(42)
    expect(client.get).toHaveBeenCalledTimes(1)
  })

  it('acepta la forma {items}', async () => {
    vi.mocked(client.get).mockResolvedValueOnce({ data: { items: filas(2) } })
    expect(await traerTodo('/platform/branches')).toHaveLength(2)
  })

  it('si el backend ignorara skip, para en el tope de páginas', async () => {
    vi.mocked(client.get).mockResolvedValue({ data: filas(PAGINA_LISTA) })
    await traerTodo('/platform/organizations', {}, 3)
    expect(client.get).toHaveBeenCalledTimes(3)
  })
})
