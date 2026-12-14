import { describe, expect, it } from 'vitest'
import type { InstanceSafeResponse } from '../../types/api'
import { estadoDeInstancia, syncsOfInstance, validarInstancia } from '../instancias'

function instancia(extra: Partial<InstanceSafeResponse> = {}): InstanceSafeResponse {
  return {
    id: 1, type: 'radarr', name: 'Radarr', url: 'http://radarr', api_key_masked: 'abcd...wxyz', enabled: true,
    is_4k: false, is_anime: false, last_test_status: null, last_test_at: null, created_at: '2026-11-01 10:00:00', updated_at: null,
    ...extra,
  }
}

describe('Instancias: estado de cada tarjeta', () => {
  it('una desactivada lo es aunque la vigilancia la vea caída', () => {
    const e = estadoDeInstancia(instancia({ enabled: false }), [{ id: 1, nombre: 'Radarr', tipo: 'radarr', ultima_sincronizacion: null }])
    expect(e).toEqual({ tono: 'neutro', etiqueta: 'Desactivada' })
  })

  it('la vigilancia manda sobre una prueba antigua que salió bien', () => {
    const e = estadoDeInstancia(
      instancia({ last_test_status: 'ok', last_test_at: '2026-11-01 10:00:00' }),
      [{ id: 1, nombre: 'Radarr', tipo: 'radarr', ultima_sincronizacion: null }],
    )
    expect(e.tono).toBe('error')
    expect(e.etiqueta).toBe('No responde')
    expect(e.detalle).toEqual({ titulo: 'Última sincronización', valor: 'nunca' })
  })

  it('sin vigilancia dice lo que sabe de la última prueba, y sin prueba no afirma nada', () => {
    expect(estadoDeInstancia(instancia({ last_test_status: 'ok', last_test_at: '2026-11-01 10:00:00' }), []))
      .toMatchObject({ tono: 'ok', etiqueta: 'Prueba correcta' })
    const fallida = estadoDeInstancia(instancia({ last_test_status: 'error: Connection refused', last_test_at: '2026-11-01 10:00:00' }), [])
    expect(fallida).toMatchObject({ tono: 'error', etiqueta: 'Prueba fallida' })
    expect(fallida.detalle?.valor).toContain('Connection refused')
    expect(fallida.detalle?.valor).not.toContain('error:')
    expect(estadoDeInstancia(instancia(), [])).toEqual({ tono: 'neutro', etiqueta: 'Sin probar' })
  })

  it('una caída de otra instancia no cuenta', () => {
    const e = estadoDeInstancia(instancia({ id: 2 }), [{ id: 1, nombre: 'Radarr', tipo: 'radarr', ultima_sincronizacion: null }])
    expect(e.etiqueta).toBe('Sin probar')
  })
})

describe('Instancias: validar el formulario', () => {
  it('Radarr y Sonarr piden URL http(s) y, al crearlas, la API key', () => {
    expect(validarInstancia({ type: 'radarr', name: 'R', url: 'radarr:7878', api_key: '' }, true)).toEqual({
      url: 'La URL debe empezar por http:// o https:// e incluir un host válido.',
      api_key: 'Pega la API key de la instancia.',
    })
  })

  it('una carpeta manual pide una ruta absoluta y nada de clave', () => {
    expect(validarInstancia({ type: 'carpeta', name: 'Manual', url: '/data/manual', api_key: '' }, true)).toEqual({})
    expect(validarInstancia({ type: 'carpeta', name: 'Manual', url: 'data/manual' }, true))
      .toEqual({ url: 'La ruta tiene que ser absoluta: empieza por /.' })
    expect(validarInstancia({ type: 'carpeta', name: '', url: ' ' }, false))
      .toEqual({ name: 'Escribe un nombre.', url: 'Escribe la ruta de la carpeta.' })
  })
})

describe('Instancias: sus líneas en las sincronizaciones de biblioteca', () => {
  const runs = [
    { id: 3, started_at: '2026-12-14 09:29:46', details: 'radarr:Radarr: 148 importados, 14 faltantes\nradarr:Radarr 4K: 13 importados, 1 faltantes' },
    { id: 2, started_at: '2026-12-14 08:59:46', details: 'ERROR — radarr:Radarr 4K: No responde (timeout)\nradarr:Radarr: 147 imported, 15 missing' },
    { id: 1, started_at: '2026-12-14 08:29:46', details: null },
  ]

  it('reads the numbers in either language and tells «Radarr» from «Radarr 4K»', () => {
    expect(syncsOfInstance({ type: 'radarr', name: 'Radarr' }, runs)).toEqual([
      { id: 3, at: '2026-12-14 09:29:46', ok: true, imported: 148, missing: 14 },
      { id: 2, at: '2026-12-14 08:59:46', ok: true, imported: 147, missing: 15 },
    ])
  })

  it('an error line carries its reason; a run without the instance leaves nothing', () => {
    expect(syncsOfInstance({ type: 'radarr', name: 'Radarr 4K' }, runs)).toEqual([
      { id: 3, at: '2026-12-14 09:29:46', ok: true, imported: 13, missing: 1 },
      { id: 2, at: '2026-12-14 08:59:46', ok: false, error: 'No responde (timeout)' },
    ])
    expect(syncsOfInstance({ type: 'sonarr', name: 'Sonarr' }, runs)).toEqual([])
  })
})
