// @vitest-environment jsdom
/** The backend words the requests sync phase in the interface language: the page counter shows in both. */
import { afterEach, describe, expect, it, vi } from 'vitest'

const progreso = vi.hoisted(() => ({ phase: '' }))

vi.mock('../../context/SyncContext', () => ({
  useSync: () => ({ requestsSyncing: true }),
  useSyncProgress: () => ({
    libProgress: null,
    catalogProgress: null,
    requestsProgress: { active: true, done: false, phase: progreso.phase, page: 2, total_pages: 5, imported: 0, message: '', error: null },
    message: '',
    messageIsError: false,
    messageFadingOut: false,
  }),
}))

import { SyncProgressBanner } from '../SyncProgressBanner'
import { desmontar, montar } from './dom'

const detalle = () => document.querySelector('.sync-chip-detail')?.textContent

describe('SyncProgressBanner', () => {
  afterEach(desmontar)

  it.each(['Descargando peticiones…', 'Downloading requests…'])('shows the page while "%s"', async fase => {
    progreso.phase = fase
    await montar(<SyncProgressBanner />)
    expect(detalle()).toMatch(/2\/5/)
  })

  it('shows the phase once it stops downloading', async () => {
    progreso.phase = 'Matching against your library…'
    await montar(<SyncProgressBanner />)
    expect(detalle()).toBe('Matching against your library…')
  })
})
