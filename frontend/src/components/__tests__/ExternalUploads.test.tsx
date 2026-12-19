// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('../../api/uploads', () => ({ getExternalUploads: vi.fn() }))

import { getExternalUploads, type ExternalUpload, type ExternalUploadsReport } from '../../api/uploads'
import { ExternalUploadsModal } from '../ExternalUploads'
import { boton, desmontar, elegir, esperar, montar, pulsar, texto } from './dom'

const row = (extra: Partial<ExternalUpload>): ExternalUpload => ({
  source: 'emu', torrent_id: 1, name: 'Peli 2020 1080p', size: 1024, url: 'https://emu/torrents/1', state: 'ready',
  reason: null, hash: 'a'.repeat(40), path: '/data/seed/Peli.mkv', item_id: 3, item_title: 'Peli', item_type: 'movie',
  destinations: [{ tracker: 'nobs', state: 'possible', text: null }], ...extra,
})

const report = (extra: Partial<ExternalUploadsReport> = {}): ExternalUploadsReport => ({
  qbit_available: true, message: null,
  sources: [{ tracker: 'emu', name: 'eMuwarez', read_at: null, uploads: 3, made_with_app: 1, in_qbit: 2, matched: 1, ready: 1 }],
  targets: [{ id: 'emu', nombre: 'eMuwarez' }, { id: 'nobs', nombre: 'N.O.B.S' }],
  ready_by_target: { nobs: 1 }, notices: ['Sin catálogo local de N.O.B.S: no se ha mirado si ya lo tiene.'],
  rows: [row({}), row({ torrent_id: 2, name: 'Otra', state: 'no_torrent', reason: 'qBittorrent no tiene ningún torrent.', item_title: null, path: null, destinations: [] })],
  ...extra,
})

beforeEach(() => vi.clearAllMocks())
afterEach(desmontar)

describe('ExternalUploadsModal', () => {
  it('shows the counts, the notices and each row with where it can go', async () => {
    vi.mocked(getExternalUploads).mockResolvedValue(report())
    await montar(<ExternalUploadsModal onClose={() => {}} />)
    await esperar(() => texto().includes('Peli 2020 1080p'))
    expect(texto()).toContain('3 subidas · 1 hechas con eMuwarr · 2 en qBittorrent · 1 con su elemento · 1 pueden ir a otro tracker')
    expect(texto()).toContain('Podrían ir a: N.O.B.S 1')
    expect(texto()).toContain('Sin catálogo local de N.O.B.S')
    expect(texto()).toContain('✓ Puede ir a N.O.B.S')
    expect(texto()).toContain('qBittorrent no tiene ningún torrent.')
    // Only looks: nothing to queue.
    expect([...document.querySelectorAll('button')].map(b => b.textContent)).not.toContain('Subir')
  })

  it('filters by state', async () => {
    vi.mocked(getExternalUploads).mockResolvedValue(report())
    await montar(<ExternalUploadsModal onClose={() => {}} />)
    await esperar(() => texto().includes('Otra'))
    const select = document.querySelector<HTMLSelectElement>('select[aria-label="Estado"]') ?? undefined
    await elegir(select, 'no_torrent')
    await esperar(() => !texto().includes('Peli 2020 1080p'))
    expect(texto()).toContain('1 de 2 a la vista')
  })

  it('says why without qBittorrent', async () => {
    vi.mocked(getExternalUploads).mockResolvedValue(report({ qbit_available: false, message: 'qBittorrent no está configurado', rows: [], sources: [] }))
    await montar(<ExternalUploadsModal onClose={() => {}} />)
    await esperar(() => texto().includes('Sin datos de qBittorrent: qBittorrent no está configurado'))
  })

  it('a failed read says why and can be retried', async () => {
    vi.mocked(getExternalUploads).mockRejectedValueOnce(new Error('503')).mockResolvedValue(report())
    await montar(<ExternalUploadsModal onClose={() => {}} />)
    await esperar(() => texto().includes('503'))
    await pulsar(boton('Reintentar'))
    await esperar(() => texto().includes('Peli 2020 1080p'))
    expect(texto()).not.toContain('503')
  })
})
