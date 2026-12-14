import { describe, expect, it } from 'vitest'
import type { InstanceSafeResponse } from '../../types/api'
import { estadoDeInstancia, itemCountLabel, syncCountsLabel, validarInstancia } from '../instancias'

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
    expect(e.source).toBe('watch')
    expect(e.detalle).toEqual({ titulo: 'Vigilancia', valor: 'No respondió en su última comprobación.' })
  })

  it('sin vigilancia dice lo que sabe de la última prueba, y sin prueba no afirma nada', () => {
    expect(estadoDeInstancia(instancia({ last_test_status: 'ok', last_test_at: '2026-11-01 10:00:00' }), []))
      .toMatchObject({ tono: 'ok', etiqueta: 'Prueba correcta' })
    const fallida = estadoDeInstancia(instancia({ last_test_status: 'error: Connection refused', last_test_at: '2026-11-01 10:00:00' }), [])
    expect(fallida).toMatchObject({ tono: 'error', etiqueta: 'Prueba fallida' })
    expect(fallida.detalle).toEqual({ titulo: 'Última prueba', valor: 'Connection refused' })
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

describe('Instances: health from the newest evidence', () => {
  const ago = (min: number) => new Date(Date.now() - min * 60_000).toISOString()
  const failedSync = (min: number) => ({ at: ago(min), imported: 0, missing: 0, error: 'radarr rechaza la conexión' })

  it('a failed sync newer than a passed test turns it red, with the sync\'s reason', () => {
    const e = estadoDeInstancia(instancia({ last_test_status: 'ok', last_test_at: ago(60), last_sync: failedSync(5) }), [])
    expect(e).toEqual({
      tono: 'error', etiqueta: 'Error al sincronizar', source: 'sync',
      detalle: { titulo: 'Última sincronización', valor: 'radarr rechaza la conexión' },
    })
  })

  it('a test that passed after a failed sync turns it green again', () => {
    const e = estadoDeInstancia(instancia({ last_test_status: 'ok', last_test_at: ago(1), last_sync: failedSync(30) }), [])
    expect(e).toMatchObject({ tono: 'ok', etiqueta: 'Prueba correcta', source: 'test' })
    expect(e.detalle).toBeUndefined()
  })

  it('a test passed from the page counts as the newest', () => {
    const e = estadoDeInstancia(instancia({ last_sync: failedSync(5) }), [], { pageTest: { ok: true, at: Date.now(), text: 'Responde' } })
    expect(e.tono).toBe('ok')
  })

  it('a partial sync is a warning that keeps its reason', () => {
    const e = estadoDeInstancia(instancia({ last_sync: { at: ago(2), imported: 40, missing: 1, error: 'timeout en la página 3' } }), [])
    expect(e).toMatchObject({ tono: 'aviso', etiqueta: 'Sincronizada con errores', detalle: { valor: 'timeout en la página 3' } })
  })

  it('a clean sync newer than a failed test is green', () => {
    const e = estadoDeInstancia(instancia({
      last_test_status: 'error: timeout', last_test_at: ago(90), last_sync: { at: ago(3), imported: 12, missing: 0, error: null },
    }), [])
    expect(e).toMatchObject({ tono: 'ok', etiqueta: 'Sincronizada' })
  })
})

describe('Instances: counts with their nouns', () => {
  it('films for Radarr, series for Sonarr, titles for a folder, singular at one', () => {
    expect(itemCountLabel('radarr', 1)).toBe('1 película')
    expect(itemCountLabel('radarr', 142)).toBe('142 películas')
    expect(itemCountLabel('sonarr', 1)).toBe('1 serie')
    expect(itemCountLabel('sonarr', 0)).toBe('0 series')
    expect(itemCountLabel('carpeta', 1)).toBe('1 título')
    expect(itemCountLabel('carpeta', 7)).toBe('7 títulos')
  })

  it('what a sync brought, singular at one', () => {
    expect(syncCountsLabel(1, 1)).toBe('1 importado, 1 no disponible')
    expect(syncCountsLabel(148, 14)).toBe('148 importados, 14 no disponibles')
  })
})
