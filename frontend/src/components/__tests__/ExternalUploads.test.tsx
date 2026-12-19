// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('../../api/uploads', () => ({ getExternalUploads: vi.fn(), alsoUploadExternal: vi.fn() }))

import {
  alsoUploadExternal, getExternalUploads, type ExternalAlsoUploadResponse, type ExternalUpload, type ExternalUploadsReport,
} from '../../api/uploads'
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

const box = (name: string) => document.querySelector<HTMLInputElement>(`input[aria-label="Subir también «${name}»"]`)
const target = (name: string) => [...document.querySelectorAll('label')]
  .find(l => l.textContent?.trim() === name)?.querySelector<HTMLInputElement>('input') ?? undefined
const queued = (extra: Partial<ExternalAlsoUploadResponse> = {}): ExternalAlsoUploadResponse => ({
  lote_id: null, encolados: 1, saltados: 0,
  resultados: [{ source: 'emu', torrent_id: 1, tracker: 'nobs', status: 'queued', job_id: 9, nuevo_job_id: 10, motivo: null }],
  ...extra,
})

beforeEach(() => vi.resetAllMocks())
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
    // Nothing marked: nothing to send, and a row that goes nowhere has no box.
    expect(boton('Subir')?.getAttribute('aria-disabled')).toBe('true')
    expect(box('Otra')).toBeNull()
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

  it('sends the marked ones to the marked trackers, says what went and reads the report again', async () => {
    vi.mocked(getExternalUploads).mockResolvedValue(report())
    vi.mocked(alsoUploadExternal).mockResolvedValue(queued({ saltados: 1, resultados: [
      ...queued().resultados,
      { source: 'emu', torrent_id: 1, tracker: 'emu', status: 'blocked', job_id: 9, nuevo_job_id: null, motivo: 'Ya lo tiene.' },
    ] }))
    const onQueued = vi.fn()
    await montar(<ExternalUploadsModal onClose={() => {}} onQueued={onQueued} />)
    await esperar(() => box('Peli 2020 1080p'))
    // The trackers something could go to come marked.
    expect([target('eMuwarez')?.checked, target('N.O.B.S')?.checked]).toEqual([false, true])
    await pulsar(box('Peli 2020 1080p')!)
    await pulsar(boton('Subir 1 subida'))
    await esperar(() => texto().includes('1 en cola'))
    expect(alsoUploadExternal).toHaveBeenCalledWith([{ source: 'emu', torrent_id: 1 }], ['nobs'], undefined)
    expect(texto()).toContain('Ya lo tiene. (Peli)')
    expect(onQueued).toHaveBeenCalledWith(null)
    await esperar(() => vi.mocked(getExternalUploads).mock.calls.length === 2)
  })

  it('«mark all» leaves out the ones to review, which are marked one by one', async () => {
    vi.mocked(getExternalUploads).mockResolvedValue(report({ rows: [
      row({}), row({ torrent_id: 2, name: 'Dudosa', destinations: [{ tracker: 'nobs', state: 'review', text: 'Sin catálogo' }] }),
    ] }))
    await montar(<ExternalUploadsModal onClose={() => {}} />)
    await esperar(() => box('Dudosa'))
    expect(texto()).toContain('1 por revisar, que se marcan una a una')
    await pulsar(document.querySelector<HTMLInputElement>('input[aria-label="Marcar todas las que se ven"]')!)
    expect([box('Peli 2020 1080p')!.checked, box('Dudosa')!.checked]).toEqual([true, false])
    await pulsar(box('Dudosa')!)
    expect(boton('Subir 2 subidas')).toBeTruthy()
    // Without a tracker it can go to, a row has no box and is not sent.
    await pulsar(target('N.O.B.S'))
    expect(box('Peli 2020 1080p')).toBeNull()
    expect(boton('Subir')?.getAttribute('aria-disabled')).toBe('true')
  })

  it('a bulk mark does not survive a row turning to review through a tracker it went nowhere with', async () => {
    vi.mocked(getExternalUploads).mockResolvedValue(report({
      targets: [{ id: 'emu', nombre: 'eMuwarez' }, { id: 'nobs', nombre: 'N.O.B.S' }, { id: 'mnv', nombre: 'Milnueve' }],
      ready_by_target: { nobs: 1, mnv: 1 },
      rows: [row({ destinations: [{ tracker: 'nobs', state: 'possible', text: null }, { tracker: 'mnv', state: 'review', text: 'Sin catálogo' }] })],
    }))
    await montar(<ExternalUploadsModal onClose={() => {}} />)
    await esperar(() => box('Peli 2020 1080p'))
    await pulsar(target('Milnueve'))  // only N.O.B.S: it goes, and «mark all» marks it
    await pulsar(document.querySelector<HTMLInputElement>('input[aria-label="Marcar todas las que se ven"]')!)
    expect(box('Peli 2020 1080p')!.checked).toBe(true)
    await pulsar(target('N.O.B.S'))  // nowhere now
    await pulsar(target('Milnueve'))  // to review: confirmed again by hand
    expect(box('Peli 2020 1080p')!.checked).toBe(false)
    expect(boton('Subir')?.getAttribute('aria-disabled')).toBe('true')
  })

  it('a long selection goes in several requests, all in one batch reserved before the first', async () => {
    const many = Array.from({ length: 51 }, (_, i) => row({ torrent_id: i + 1, name: `Peli ${i + 1}` }))
    vi.mocked(getExternalUploads).mockResolvedValue(report({ rows: many }))
    vi.mocked(alsoUploadExternal).mockResolvedValueOnce(queued({ lote_id: null, encolados: 1 }))
      .mockResolvedValueOnce(queued())
    await montar(<ExternalUploadsModal onClose={() => {}} />)
    await esperar(() => box('Peli 1'))
    await pulsar(document.querySelector<HTMLInputElement>('input[aria-label="Marcar todas las que se ven"]')!)
    await pulsar(boton('Subir 51 subidas'))
    await esperar(() => texto().includes('2 en cola'))
    const calls = vi.mocked(alsoUploadExternal).mock.calls
    expect(calls.map(c => c[0].length)).toEqual([50, 1])
    expect(calls[0][2]).toMatch(/^[0-9a-f]{12}$/)
    expect(calls[1][2]).toBe(calls[0][2])
  })

  it('after a send, a row skipped everywhere stays marked and one that went does not', async () => {
    vi.mocked(getExternalUploads).mockResolvedValue(report({ rows: [row({}), row({ torrent_id: 2, name: 'Otra' })] }))
    vi.mocked(alsoUploadExternal).mockResolvedValue(queued({ saltados: 1, resultados: [
      ...queued().resultados,
      { source: 'emu', torrent_id: 2, tracker: 'nobs', status: 'blocked', job_id: null, nuevo_job_id: null, motivo: 'No tiene idioma.' },
    ] }))
    await montar(<ExternalUploadsModal onClose={() => {}} />)
    await esperar(() => box('Otra'))
    await pulsar(box('Peli 2020 1080p')!)
    await pulsar(box('Otra')!)
    await pulsar(boton('Subir 2 subidas'))
    await esperar(() => texto().includes('1 en cola'))
    await esperar(() => vi.mocked(getExternalUploads).mock.calls.length === 2)
    expect([box('Peli 2020 1080p')!.checked, box('Otra')!.checked]).toEqual([false, true])
  })

  it('a skipped row that the new reading turns to review loses its bulk mark; one still possible keeps it', async () => {
    const two = [row({}), row({ torrent_id: 2, name: 'Otra' }), row({ torrent_id: 3, name: 'Tercera' })]
    vi.mocked(getExternalUploads).mockResolvedValueOnce(report({ rows: two })).mockResolvedValue(report({ rows: [
      two[0], { ...two[1], destinations: [{ tracker: 'nobs', state: 'review', text: 'En N.O.B.S: mira la calidad.' }] }, two[2],
    ] }))
    vi.mocked(alsoUploadExternal).mockResolvedValue(queued({ saltados: 2, resultados: [
      ...queued().resultados,
      { source: 'emu', torrent_id: 2, tracker: 'nobs', status: 'blocked', job_id: null, nuevo_job_id: null, motivo: 'Ocupado.' },
      { source: 'emu', torrent_id: 3, tracker: 'nobs', status: 'blocked', job_id: null, nuevo_job_id: null, motivo: 'Ocupado.' },
    ] }))
    await montar(<ExternalUploadsModal onClose={() => {}} />)
    await esperar(() => box('Tercera'))
    await pulsar(document.querySelector<HTMLInputElement>('input[aria-label="Marcar todas las que se ven"]')!)
    await pulsar(boton('Subir 3 subidas'))
    await esperar(() => texto().includes('En N.O.B.S: mira la calidad.'))
    expect([box('Peli 2020 1080p')!.checked, box('Otra')!.checked, box('Tercera')!.checked]).toEqual([false, false, true])
  })

  it('a tracker the new reading no longer offers is dropped from the chosen ones', async () => {
    const three = report({ targets: [...report().targets, { id: 'mnv', nombre: 'Milnueve' }], ready_by_target: { nobs: 1, mnv: 1 },
      rows: [row({ destinations: [{ tracker: 'nobs', state: 'possible', text: null }, { tracker: 'mnv', state: 'possible', text: null }] }),
        row({ torrent_id: 2, name: 'Otra' })] })
    vi.mocked(getExternalUploads).mockResolvedValueOnce(three).mockResolvedValue(report({ rows: [row({}), row({ torrent_id: 2, name: 'Otra' })] }))
    vi.mocked(alsoUploadExternal).mockResolvedValue(queued())
    await montar(<ExternalUploadsModal onClose={() => {}} />)
    await esperar(() => target('Milnueve'))
    await pulsar(box('Peli 2020 1080p')!)
    await pulsar(boton('Subir 1 subida'))
    await esperar(() => vi.mocked(getExternalUploads).mock.calls.length === 2)
    await esperar(() => !target('Milnueve'))
    await pulsar(box('Otra')!)
    await pulsar(boton('Subir 1 subida'))
    await esperar(() => vi.mocked(alsoUploadExternal).mock.calls.length === 2)
    expect(vi.mocked(alsoUploadExternal).mock.calls[1][1]).toEqual(['nobs'])
  })

  it('a failed reading after a send keeps the report and the marks, says so and can be retried', async () => {
    vi.mocked(getExternalUploads).mockResolvedValueOnce(report({ rows: [row({}), row({ torrent_id: 2, name: 'Otra' })] }))
      .mockRejectedValueOnce(new Error('503'))
      .mockResolvedValue(report({ rows: [row({ torrent_id: 2, name: 'Otra' })] }))
    vi.mocked(alsoUploadExternal).mockResolvedValue(queued())
    await montar(<ExternalUploadsModal onClose={() => {}} />)
    await esperar(() => box('Otra'))
    await pulsar(box('Peli 2020 1080p')!)
    await pulsar(boton('Subir 1 subida'))
    await esperar(() => texto().includes('No se pudo volver a leer el informe'))
    expect(texto()).toContain('503')
    expect(box('Otra')).not.toBeNull()
    await pulsar(boton('Reintentar'))
    await esperar(() => !texto().includes('No se pudo volver a leer el informe') && !box('Peli 2020 1080p'))
    expect(vi.mocked(getExternalUploads).mock.calls.length).toBe(3)
  })

  it('a re-read with qBittorrent not answering keeps the report and the marks, like a failed one', async () => {
    vi.mocked(getExternalUploads).mockResolvedValueOnce(report({ rows: [row({}), row({ torrent_id: 2, name: 'Otra' })] }))
      .mockResolvedValueOnce(report({ qbit_available: false, message: 'qBittorrent no responde', rows: [], sources: [] }))
      .mockResolvedValue(report({ rows: [row({ torrent_id: 2, name: 'Otra' })] }))
    vi.mocked(alsoUploadExternal).mockResolvedValue(queued())
    await montar(<ExternalUploadsModal onClose={() => {}} />)
    await esperar(() => box('Otra'))
    await pulsar(box('Otra')!)
    await pulsar(box('Peli 2020 1080p')!)
    await pulsar(boton('Subir 2 subidas'))
    await esperar(() => texto().includes('No se pudo volver a leer el informe'))
    expect(texto()).toContain('qBittorrent no responde')
    expect(box('Otra')).not.toBeNull()
    await pulsar(boton('Reintentar'))
    await esperar(() => !texto().includes('No se pudo volver a leer el informe') && !box('Peli 2020 1080p'))
  })

  it('a failed send says why and keeps the marks', async () => {
    vi.mocked(getExternalUploads).mockResolvedValue(report())
    vi.mocked(alsoUploadExternal).mockRejectedValue(new Error('Falta la clave de API de N.O.B.S'))
    await montar(<ExternalUploadsModal onClose={() => {}} />)
    await esperar(() => box('Peli 2020 1080p'))
    await pulsar(box('Peli 2020 1080p')!)
    await pulsar(boton('Subir 1 subida'))
    await esperar(() => texto().includes('✗ Falta la clave de API de N.O.B.S'))
    expect(box('Peli 2020 1080p')!.checked).toBe(true)
  })
})
