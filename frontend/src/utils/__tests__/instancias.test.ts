import { describe, expect, it } from 'vitest'
import type { InstanceSafeResponse } from '../../types/api'
import { instanceHealth, itemCountLabel, syncCountsLabel, validarInstancia } from '../instancias'

function instancia(extra: Partial<InstanceSafeResponse> = {}): InstanceSafeResponse {
  return {
    id: 1, type: 'radarr', name: 'Radarr', url: 'http://radarr', api_key_masked: 'abcd...wxyz', enabled: true,
    is_4k: false, is_anime: false, last_test_status: null, last_test_at: null, created_at: '2026-11-01 10:00:00', updated_at: null,
    ...extra,
  }
}

describe('Instancias: estado de cada tarjeta', () => {
  it('una desactivada lo es aunque la vigilancia la vea caída', () => {
    const e = instanceHealth(instancia({ enabled: false }), [{ id: 1, nombre: 'Radarr', tipo: 'radarr', ultima_sincronizacion: null }])
    expect(e).toEqual({ tono: 'neutro', etiqueta: 'Desactivada' })
  })

  it('la vigilancia manda sobre una prueba antigua que salió bien', () => {
    const e = instanceHealth(
      instancia({ last_test_status: 'ok', last_test_at: '2026-11-01 10:00:00' }),
      [{ id: 1, nombre: 'Radarr', tipo: 'radarr', ultima_sincronizacion: null }],
    )
    expect(e.tono).toBe('error')
    expect(e.etiqueta).toBe('No responde')
    expect(e.source).toBe('watch')
    expect(e.detalle).toEqual({ titulo: 'Vigilancia', valor: 'No respondió en su última comprobación.' })
  })

  it('sin vigilancia dice lo que sabe de la última prueba, y sin prueba no afirma nada', () => {
    expect(instanceHealth(instancia({ last_test_status: 'ok', last_test_at: '2026-11-01 10:00:00' }), []))
      .toMatchObject({ tono: 'ok', etiqueta: 'Prueba correcta' })
    const fallida = instanceHealth(instancia({ last_test_status: 'error: Connection refused', last_test_at: '2026-11-01 10:00:00' }), [])
    expect(fallida).toMatchObject({ tono: 'error', etiqueta: 'Prueba fallida' })
    expect(fallida.detalle).toEqual({ titulo: 'Última prueba', valor: 'Connection refused' })
    expect(fallida.detalle?.valor).not.toContain('error:')
    expect(instanceHealth(instancia(), [])).toEqual({ tono: 'neutro', etiqueta: 'Sin probar' })
  })

  it('una caída de otra instancia no cuenta', () => {
    const e = instanceHealth(instancia({ id: 2 }), [{ id: 1, nombre: 'Radarr', tipo: 'radarr', ultima_sincronizacion: null }])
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
    const e = instanceHealth(instancia({ last_test_status: 'ok', last_test_at: ago(60), last_sync: failedSync(5) }), [])
    expect(e).toEqual({
      tono: 'error', etiqueta: 'Error al sincronizar', source: 'sync',
      detalle: { titulo: 'Última sincronización', valor: 'radarr rechaza la conexión' },
    })
  })

  it('a test that passed after a failed sync turns it green again', () => {
    const e = instanceHealth(instancia({ last_test_status: 'ok', last_test_at: ago(1), last_sync: failedSync(30) }), [])
    expect(e).toMatchObject({ tono: 'ok', etiqueta: 'Prueba correcta', source: 'test' })
    expect(e.detalle).toBeUndefined()
  })

  it('a test passed from the page counts as the newest', () => {
    const e = instanceHealth(instancia({ last_sync: failedSync(5) }), [], { pageTest: { ok: true, at: Date.now(), text: 'Responde' } })
    expect(e.tono).toBe('ok')
  })

  it('a partial sync is a warning that keeps its reason', () => {
    const e = instanceHealth(instancia({ last_sync: { at: ago(2), imported: 40, missing: 1, error: 'timeout en la página 3', partial: true } }), [])
    expect(e).toMatchObject({ tono: 'aviso', etiqueta: 'Sincronizada con errores', detalle: { valor: 'timeout en la página 3' } })
  })

  it('a partial read with nothing imported is still a warning, and a failure that got halfway is still red', () => {
    expect(instanceHealth(instancia({ last_sync: { at: ago(2), imported: 0, missing: 0, error: 'serie 3', partial: true } }), []).tono)
      .toBe('aviso')
    expect(instanceHealth(instancia({ last_sync: { at: ago(2), imported: 12, missing: 0, error: 'se cortó' } }), []).tono)
      .toBe('error')
  })

  it('a folder\'s failed scan is said as its last scan', () => {
    const e = instanceHealth(instancia({ type: 'carpeta', last_sync: failedSync(5) }), [])
    expect(e.detalle?.titulo).toBe('Último escaneo')
  })

  it('evidence on the other clock within two minutes is a tie that the failure wins (the clocks may differ)', () => {
    // A failed sync a minute older than a pass seen from the page still wins: the two clocks can't order them.
    const e = instanceHealth(instancia({ last_sync: failedSync(1) }), [], { pageTest: { ok: true, at: Date.now(), text: 'Responde' } })
    expect(e).toMatchObject({ tono: 'error', source: 'sync' })
    // A partial sync ties with a newer pass seen from the page, and the warning wins.
    const partial = instanceHealth(instancia({ last_sync: { at: ago(1.5), imported: 3, missing: 0, error: 'página 2', partial: true } }), [],
      { pageTest: { ok: true, at: Date.now(), text: 'Responde' } })
    expect(partial.tono).toBe('aviso')
    // The watch's failure, seen by the browser a minute before a pass the server recorded, wins too.
    const watch = instanceHealth(instancia({ last_test_status: 'ok', last_test_at: ago(0) }),
      [{ id: 1, nombre: 'Radarr', tipo: 'radarr', ultima_sincronizacion: null }], { watchAt: Date.now() - 60_000 })
    expect(watch.source).toBe('watch')
    // Past two minutes the newest wins again.
    expect(instanceHealth(instancia({ last_sync: failedSync(3) }), [], { pageTest: { ok: true, at: Date.now(), text: 'Responde' } }).tono)
      .toBe('ok')
  })

  it('evidence on the same clock is ordered exactly: a test the server recorded a minute after a failed sync wins', () => {
    const e = instanceHealth(instancia({ last_test_status: 'ok', last_test_at: ago(0), last_sync: failedSync(1) }), [])
    expect(e).toMatchObject({ tono: 'ok', source: 'test' })
    // The watch's own look is on the server's clock too.
    const down = [{ id: 1, nombre: 'Radarr', tipo: 'radarr', ultima_sincronizacion: null, checked_at: ago(1) }]
    expect(instanceHealth(instancia({ last_test_status: 'ok', last_test_at: ago(0) }), down).tono).toBe('ok')
    // A pass seen from the page later on doesn't bring back a server failure that a newer server test replaced.
    expect(instanceHealth(instancia({ last_test_status: 'ok', last_test_at: ago(1), last_sync: failedSync(1.5) }), [],
      { pageTest: { ok: true, at: Date.now(), text: 'Responde' } }).tono).toBe('ok')
  })

  it('the watch is timed by its own look: a test that passed later wins however recently the page re-read it', () => {
    const down = [{ id: 1, nombre: 'Radarr', tipo: 'radarr', ultima_sincronizacion: null, checked_at: ago(10) }]
    const passed = instanceHealth(instancia({ last_test_status: 'ok', last_test_at: ago(3) }), down, { watchAt: Date.now() })
    expect(passed.tono).toBe('ok')
    // A look newer than the test still wins.
    const later = instanceHealth(instancia({ last_test_status: 'ok', last_test_at: ago(10) }),
      [{ ...down[0], checked_at: ago(3) }], { watchAt: Date.now() })
    expect(later.etiqueta).toBe('No responde')
  })

  it('a clean sync newer than a failed test is green', () => {
    const e = instanceHealth(instancia({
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
    expect(syncCountsLabel(1, 3)).toBe('1 importado, 3 no disponibles')
    expect(syncCountsLabel(148, 1)).toBe('148 importados, 1 no disponible')
    expect(syncCountsLabel(148, 14)).toBe('148 importados, 14 no disponibles')
    // Nothing missing: only what came in.
    expect(syncCountsLabel(1, 0)).toBe('1 importado')
    expect(syncCountsLabel(12, 0)).toBe('12 importados')
  })
})
