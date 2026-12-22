// @vitest-environment jsdom
/**
 * Qué cuenta como «la sesión ya no vale». Solo un 401: un fallo de red, un 502
 * de un proxy o el 503 de una base ocupada no dicen nada del token, y tratarlos
 * como una sesión caducada cerraba la sesión de quien no había hecho nada.
 */
import { afterEach, describe, it, expect, vi } from 'vitest'
import {
  api, ApiClientError, endSession, esSesionCaducada, extractErrorDetail, releaseClosedSession, retainClosedSession, setToken,
  setUnauthorizedHandler,
} from '../client'

describe('esSesionCaducada', () => {
  it('un 401 es una sesión caducada', () => {
    expect(esSesionCaducada(new ApiClientError('No autorizado', 401, null))).toBe(true)
  })

  it.each([0, 403, 404, 500, 502, 503])('un %i no lo es', status => {
    expect(esSesionCaducada(new ApiClientError('x', status, null))).toBe(false)
  })

  it('un error que no viene de la API tampoco', () => {
    expect(esSesionCaducada(new TypeError('Failed to fetch'))).toBe(false)
    expect(esSesionCaducada(null)).toBe(false)
  })
})

describe('extractErrorDetail', () => {
  it('lee detail como texto', () => {
    expect(extractErrorDetail({ detail: 'Mal' }, 'Bad Request')).toBe('Mal')
  })

  it('lee detail.message cuando detail es un objeto', () => {
    expect(extractErrorDetail({ detail: { message: 'Ya se reintentó' } }, 'Bad Request')).toBe('Ya se reintentó')
  })

  it('cae al texto por defecto si el objeto no trae message', () => {
    expect(extractErrorDetail({ detail: { code: 1 } }, 'Bad Request')).toBe('Bad Request')
  })
})

describe('a request that takes too long', () => {
  afterEach(() => vi.unstubAllGlobals())

  it('says so instead of a connection failure', async () => {
    vi.stubGlobal('fetch', (_url: string, { signal }: RequestInit) => new Promise((_, reject) => {
      signal!.addEventListener('abort', () => reject(signal!.reason))
    }))
    await expect(api.get('/x', { signal: AbortSignal.timeout(5), skipAuth: true })).rejects.toThrow('ha tardado demasiado')
  })
})

describe('a session closed by a restore', () => {
  afterEach(() => { vi.unstubAllGlobals(); setUnauthorizedHandler(null) })

  it('stays on the page on a 401 until the user leaves with endSession', async () => {
    vi.stubGlobal('fetch', async () => new Response('{}', { status: 401 }))
    const salir = vi.fn()
    setUnauthorizedHandler(salir)
    setToken('viejo')
    retainClosedSession()
    await expect(api.get('/x')).rejects.toThrow()
    expect(salir).not.toHaveBeenCalled()

    endSession()
    expect(salir).toHaveBeenCalledTimes(1)
    // Afterwards a 401 leaves again, as always.
    await expect(api.get('/x')).rejects.toThrow()
    expect(salir).toHaveBeenCalledTimes(2)
  })

  it('a restore that closed nothing releases the hold and leaves for a 401 it held', async () => {
    vi.stubGlobal('fetch', async () => new Response('{}', { status: 401 }))
    const salir = vi.fn()
    setUnauthorizedHandler(salir)
    retainClosedSession()
    releaseClosedSession()
    expect(salir).not.toHaveBeenCalled()  // nothing was held

    retainClosedSession()
    await expect(api.get('/x')).rejects.toThrow()
    expect(salir).not.toHaveBeenCalled()
    releaseClosedSession()
    expect(salir).toHaveBeenCalledTimes(1)
    await expect(api.get('/x')).rejects.toThrow()
    expect(salir).toHaveBeenCalledTimes(2)
  })
})
