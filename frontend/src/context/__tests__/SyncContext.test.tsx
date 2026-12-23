// @vitest-environment jsdom
/**
 * Mientras corre una sincronización, cada lectura de su progreso (cada 800 ms) repinta solo la barra que la enseña:
 * las secciones, también las ocultas, leen del contexto si hay algo sincronizándose y la marca de invalidación, que
 * no cambian en cada lectura.
 */
import { act } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('../../api/library', () => ({
  startLibrarySync: vi.fn(), getLibrarySyncProgress: vi.fn(),
  emuSync: vi.fn(), getEmuSyncProgress: vi.fn(), getEmuSyncStatus: vi.fn(),
}))
vi.mock('../../api/requests', () => ({
  syncRequests: vi.fn(), getSyncStatus: vi.fn(), getRequestsSyncProgress: vi.fn(),
}))
vi.mock('../../api/eventos', () => ({ suscribirse: vi.fn(() => () => {}), canalVivo: vi.fn(() => true) }))

import { emuSync, getEmuSyncProgress, getEmuSyncStatus, getLibrarySyncProgress } from '../../api/library'
import { getRequestsSyncProgress, getSyncStatus } from '../../api/requests'
import { suscribirse } from '../../api/eventos'
import { ApiClientError } from '../../api/client'
import { SyncProvider, useSync, useSyncProgress } from '../SyncContext'
import { SeccionVisible } from '../SeccionVisible'
import { desmontar, montar } from '../../components/__tests__/dom'

const pintados = { visible: 0, oculta: 0, barra: 0 }

function Seccion({ cual }: { cual: 'visible' | 'oculta' }) {
  const { libSyncing, lastInvalidatedAt } = useSync()
  pintados[cual]++
  return <p data-seccion={cual}>{libSyncing ? 'sincronizando' : 'quieta'} {lastInvalidatedAt}</p>
}
function Barra() {
  const { libProgress } = useSyncProgress()
  pintados.barra++
  return <p data-barra>{libProgress ? libProgress.imported : '—'}</p>
}

let leidas = 0
beforeEach(() => {
  vi.useFakeTimers()
  leidas = 0
  pintados.visible = pintados.oculta = pintados.barra = 0
  vi.mocked(getLibrarySyncProgress).mockImplementation(async () => {
    leidas++
    return { active: true, done: false, phase: 'Importando', imported: leidas * 10, missing: 0, total: 5000, instance: 'Radarr', instance_type: 'radarr', error: null }
  })
  vi.mocked(getEmuSyncProgress).mockResolvedValue({ active: false, done: true, error: null, phase: '', torrents: 0, items: 0, page: 0, total_pages: null, eta_seconds: null })
  vi.mocked(getEmuSyncStatus).mockResolvedValue(null as never)
  vi.mocked(getRequestsSyncProgress).mockResolvedValue({ active: false, done: true, error: null, phase: '', page: 0, total_pages: null, imported: 0, message: '' })
  vi.mocked(getSyncStatus).mockResolvedValue(null as never)
})
afterEach(async () => {
  await desmontar()
  vi.useRealTimers()
})

describe('el progreso de una sincronización', () => {
  it('cada lectura repinta la barra y no las secciones', async () => {
    await montar(
      <SyncProvider>
        <Barra />
        <SeccionVisible visible><Seccion cual="visible" /></SeccionVisible>
        <SeccionVisible visible={false}><Seccion cual="oculta" /></SeccionVisible>
      </SyncProvider>,
    )
    // Al montar encuentra la sincronización en marcha y la sigue.
    await act(async () => { await vi.advanceTimersByTimeAsync(0) })
    expect(document.querySelector('[data-seccion="visible"]')!.textContent).toContain('sincronizando')
    const antes = { ...pintados }
    const leidasAntes = leidas

    for (let i = 0; i < 5; i++) await act(async () => { await vi.advanceTimersByTimeAsync(800) })

    expect(leidas - leidasAntes).toBeGreaterThanOrEqual(4)
    expect(document.querySelector('[data-barra]')!.textContent).toBe(String(leidas * 10))
    expect(pintados.barra - antes.barra).toBeGreaterThanOrEqual(4)
    expect(pintados.visible).toBe(antes.visible)
    expect(pintados.oculta).toBe(antes.oculta)
  })
})

describe('the notice at the end of a catalog sync', () => {
  const fin = { active: false, done: true, error: null, phase: '', torrents: 12, items: 0, page: 0, total_pages: null, eta_seconds: null }
  function Aviso() {
    const { startCatalogSync } = useSync()
    const { message, messageIsError } = useSyncProgress()
    return <button data-aviso data-error={messageIsError} onClick={() => startCatalogSync()}>{message}</button>
  }
  const aviso = () => document.querySelector<HTMLElement>('[data-aviso]')!

  it.each([
    ['one tracker, compared with the library', { trackers_read: 1, tracker_nombre: 'eMuwarez', items: 40 },
      'Catálogo eMuwarez: 12 torrents, 40 elementos comparados', 'false'],
    ['one tracker that is not eMuwarez', { trackers_read: 1, tracker_nombre: 'N.O.B.S' }, 'Catálogo N.O.B.S: 12 torrents', 'false'],
    ['several, one of them failed', { trackers_read: 2, error_otros: 'eMuwarez: no responde' },
      'Catálogo de 2 trackers: 12 torrents. eMuwarez: no responde', 'true'],
    ['none could be read', { trackers_read: 0, error: 'no responde' }, 'Error al sincronizar el catálogo: no responde', 'true'],
  ])('%s', async (_caso, datos, texto, error) => {
    vi.mocked(getLibrarySyncProgress).mockResolvedValue(
      { active: false, done: true, phase: '', imported: 0, missing: 0, total: 0, instance: '', instance_type: 'radarr', error: null })
    vi.mocked(emuSync).mockResolvedValue({ status: 'started' })
    vi.mocked(getEmuSyncProgress).mockResolvedValue({ ...fin, ...datos })
    await montar(<SyncProvider><Aviso /></SyncProvider>)
    await act(async () => { await vi.advanceTimersByTimeAsync(0) })
    await act(async () => { aviso().click(); await vi.advanceTimersByTimeAsync(0) })
    expect(aviso().textContent).toBe(texto)
    expect(aviso().dataset.error).toBe(error)
  })
})

describe('invalidating everything', () => {
  it('a second request inside the window reloads once more at its end, not never', async () => {
    vi.mocked(getLibrarySyncProgress).mockResolvedValue(
      { active: false, done: true, phase: '', imported: 0, missing: 0, total: 0, instance: '', instance_type: 'radarr', error: null })
    await montar(<SyncProvider><Seccion cual="visible" /></SyncProvider>)
    await act(async () => { await vi.advanceTimersByTimeAsync(0) })
    const marca = () => document.querySelector('[data-seccion="visible"]')!.textContent
    const volver = () => document.dispatchEvent(new Event('visibilitychange'))

    await act(async () => { await vi.advanceTimersByTimeAsync(5000); volver() })
    const primera = marca()
    await act(async () => { await vi.advanceTimersByTimeAsync(500); volver(); volver() })
    expect(marca()).toBe(primera)
    await act(async () => { await vi.advanceTimersByTimeAsync(1500) })
    const segunda = marca()
    expect(segunda).not.toBe(primera)
    // Only one, however many fell inside the window.
    await act(async () => { await vi.advanceTimersByTimeAsync(5000) })
    expect(marca()).toBe(segunda)
  })
})

function BarraCatalogo() {
  const { catalogSyncing } = useSync()
  const { catalogProgress } = useSyncProgress()
  return <p data-catalogo>{catalogSyncing ? `sincronizando ${catalogProgress?.page ?? ''}` : 'quieto'}</p>
}

describe('resuming and following syncs started elsewhere', () => {
  const quieta = { active: false, done: true, phase: '', imported: 0, missing: 0, total: 0, instance: '', instance_type: 'radarr', error: null }
  const catalogoEnMarcha = { active: true, done: false, error: null, phase: 'Páginas', torrents: 0, items: 0, page: 3, total_pages: 10, eta_seconds: null }

  it('a catalog sync announced by the server (scheduler, MCP, another tab) is followed, not ignored', async () => {
    vi.mocked(getLibrarySyncProgress).mockResolvedValue(quieta)
    await montar(<SyncProvider><BarraCatalogo /></SyncProvider>)
    await act(async () => { await vi.advanceTimersByTimeAsync(0) })
    expect(document.querySelector('[data-catalogo]')!.textContent).toBe('quieto')

    vi.mocked(getEmuSyncProgress).mockResolvedValue(catalogoEnMarcha)
    const llamada = vi.mocked(suscribirse).mock.calls.filter(c => c[0] === 'sync-empezada').slice(-1)[0]
    await act(async () => { (llamada[1] as (d: unknown) => void)({ que: 'catalogo' }); await vi.advanceTimersByTimeAsync(0) })
    expect(document.querySelector('[data-catalogo]')!.textContent).toBe('sincronizando 3')
  })

  it('the safety tick adds no catalog progress read: the notice and the check on mount cover it', async () => {
    vi.mocked(getLibrarySyncProgress).mockResolvedValue(quieta)
    await montar(<SyncProvider><BarraCatalogo /></SyncProvider>)
    await act(async () => { await vi.advanceTimersByTimeAsync(0) })
    const antes = vi.mocked(getEmuSyncProgress).mock.calls.length
    await act(async () => { await vi.advanceTimersByTimeAsync(60_000) })
    expect(vi.mocked(getEmuSyncProgress).mock.calls.length).toBe(antes)
  })

  it('a start notice reads only the progress of the sync it names', async () => {
    vi.mocked(getLibrarySyncProgress).mockResolvedValue(quieta)
    await montar(<SyncProvider><BarraCatalogo /></SyncProvider>)
    await act(async () => { await vi.advanceTimersByTimeAsync(0) })
    const lecturas = () => [getLibrarySyncProgress, getRequestsSyncProgress, getEmuSyncProgress].map(f => vi.mocked(f).mock.calls.length)
    const [lib, pet, cat] = lecturas()
    const llamada = vi.mocked(suscribirse).mock.calls.filter(c => c[0] === 'sync-empezada').slice(-1)[0]
    await act(async () => { (llamada[1] as (d: unknown) => void)({ tipo: 'sync-empezada', que: 'catalogo' }); await vi.advanceTimersByTimeAsync(0) })
    expect(lecturas()).toEqual([lib, pet, cat + 1])
    await act(async () => { (llamada[1] as (d: unknown) => void)({ tipo: 'sync-empezada', que: 'peticiones' }); await vi.advanceTimersByTimeAsync(0) })
    expect(lecturas()).toEqual([lib, pet + 1, cat + 1])
  })

  it('a 401 while following ends the loop at once instead of being retried', async () => {
    vi.mocked(getLibrarySyncProgress).mockResolvedValue(quieta)
    vi.mocked(getEmuSyncProgress).mockResolvedValue(catalogoEnMarcha)
    await montar(<SyncProvider><BarraCatalogo /></SyncProvider>)
    await act(async () => { await vi.advanceTimersByTimeAsync(0) })
    expect(document.querySelector('[data-catalogo]')!.textContent).toBe('sincronizando 3')

    vi.mocked(getEmuSyncProgress).mockRejectedValueOnce(new ApiClientError('No autorizado', 401, null))
    await act(async () => { await vi.advanceTimersByTimeAsync(800) })
    expect(document.querySelector('[data-catalogo]')!.textContent).toBe('quieto')
  })

  it('a failed progress read or two does not end the follow loop', async () => {
    vi.mocked(getLibrarySyncProgress).mockResolvedValue(quieta)
    vi.mocked(getEmuSyncProgress).mockResolvedValue(catalogoEnMarcha)
    await montar(<SyncProvider><BarraCatalogo /></SyncProvider>)
    await act(async () => { await vi.advanceTimersByTimeAsync(0) })
    expect(document.querySelector('[data-catalogo]')!.textContent).toBe('sincronizando 3')

    vi.mocked(getEmuSyncProgress)
      .mockRejectedValueOnce(new Error('red'))
      .mockRejectedValueOnce(new Error('red'))
      .mockResolvedValue({ ...catalogoEnMarcha, page: 4 })
    await act(async () => { await vi.advanceTimersByTimeAsync(800) })
    await act(async () => { await vi.advanceTimersByTimeAsync(800) })
    expect(document.querySelector('[data-catalogo]')!.textContent).toBe('sincronizando 3')
    await act(async () => { await vi.advanceTimersByTimeAsync(800) })
    expect(document.querySelector('[data-catalogo]')!.textContent).toBe('sincronizando 4')
  })
})
