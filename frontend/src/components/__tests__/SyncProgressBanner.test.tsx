// @vitest-environment jsdom
/** The page counter shows in either interface language, and the catalog chip names the tracker being read. */
import { afterEach, describe, expect, it, vi } from 'vitest'

const progreso = vi.hoisted(() => ({ phase: '', requests: true, catalog: null as null | Record<string, unknown> }))

vi.mock('../../context/SyncContext', () => ({
  useSync: () => ({ requestsSyncing: progreso.requests }),
  useSyncProgress: () => ({
    libProgress: null,
    catalogProgress: progreso.catalog,
    requestsProgress: progreso.requests ? { active: true, done: false, phase: progreso.phase, page: 2, total_pages: 5, imported: 0, message: '', error: null } : null,
    message: '',
    messageIsError: false,
    messageFadingOut: false,
  }),
}))

import { SyncProgressBanner } from '../SyncProgressBanner'
import { desmontar, montar } from './dom'

const detalle = () => document.querySelector('.sync-chip-detail')?.textContent

describe('SyncProgressBanner', () => {
  afterEach(async () => {
    await desmontar()
    progreso.requests = true
    progreso.catalog = null
  })

  it.each(['Descargando peticiones de eMuwarez…', 'Downloading requests from eMuwarez…',
    "S'estan baixant les peticions de eMuwarez…"])('shows the page while "%s"', async fase => {
    progreso.phase = fase
    await montar(<SyncProgressBanner />)
    expect(detalle()).toMatch(/2\/5/)
  })

  it('shows the phase once it stops downloading', async () => {
    progreso.phase = 'Matching against your library…'
    await montar(<SyncProgressBanner />)
    expect(detalle()).toBe('Matching against your library…')
  })
  const catalog = { active: true, done: false, phase: '', torrents: 0, items: 0, page: 3, total_pages: 10,
    eta_seconds: null, error: null }
  const label = () => document.querySelector('.sync-chip-label')?.textContent

  it('names the tracker the catalog run is reading, and where it is in the run', async () => {
    progreso.requests = false
    progreso.catalog = { ...catalog, tracker: 'nobs', tracker_nombre: 'N.O.B.S', tracker_n: 2, trackers_total: 7 }
    await montar(<SyncProgressBanner />)
    expect(label()).toBe('N.O.B.S')
    expect(detalle()).toBe('2/7; pág. 3/10')
  })

  it('keeps eMuwarez for an older server, and names the tracker of a run that failed', async () => {
    progreso.requests = false
    progreso.catalog = catalog
    await montar(<SyncProgressBanner />)
    expect(label()).toBe('eMuwarez')
    expect(detalle()).toBe('pág. 3/10')
    await desmontar()
    progreso.catalog = { ...catalog, error: 'boom', tracker: 'nobs', tracker_nombre: 'N.O.B.S', trackers_total: 3 }
    await montar(<SyncProgressBanner />)
    expect(label()).toBe('N.O.B.S')
  })
})
