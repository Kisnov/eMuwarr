/**
 * Qué cuenta como «la sesión ya no vale». Solo un 401: un fallo de red, un 502
 * de un proxy o el 503 de una base ocupada no dicen nada del token, y tratarlos
 * como una sesión caducada cerraba la sesión de quien no había hecho nada.
 */
import { afterEach, describe, it, expect, vi } from 'vitest'
import { api, ApiClientError, esSesionCaducada, extractErrorDetail } from '../client'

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
