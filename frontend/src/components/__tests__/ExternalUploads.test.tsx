// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('../../api/uploads', () => ({ getExternalUploads: vi.fn(), alsoUploadExternal: vi.fn() }))

import {
  alsoUploadExternal, getExternalUploads, type ExternalAlsoUploadResponse, type ExternalUpload, type ExternalUploadsReport,
} from '../../api/uploads'
import { useEffect } from 'react'
import { ExternalUploadsView, useExternalSend, useExternalUploads } from '../ExternalUploads'
import { boton, desmontar, elegir, esperar, montar, pulsar, texto } from './dom'

const row = (extra: Partial<ExternalUpload>): ExternalUpload => ({
  source: 'emu', torrent_id: 1, name: 'Peli 2020 1080p', size: 1024, url: 'https://emu/torrents/1', state: 'ready',
  reason: null, hash: 'a'.repeat(40), path: '/data/seed/Peli.mkv', item_id: 3, item_title: 'Peli', item_type: 'movie', match: 'm1',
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

const NOBS = { tracker: 'nobs', state: 'possible' as const, text: null }
const DOUBT = { tracker: 'mnv', state: 'review' as const, text: 'No se sabe si Milnueve ya la tiene.', doubts: ['no_catalog'], search_url: 'https://mnv/torrents?name=Peli' }
const TARGETS = [{ id: 'emu', nombre: 'eMuwarez' }, { id: 'nobs', nombre: 'N.O.B.S' }, { id: 'mnv', nombre: 'Milnueve' }]
const THREE = { targets: TARGETS, ready_by_target: { nobs: 1, mnv: 1 } }

// The box of a whole row, and the one of a tracker in the nth row with trackers.
const box = (name: string) => document.querySelector<HTMLInputElement>(`input[aria-label="Subir también «${name}»"]`)
const chip = (tracker: string, title = 'Peli', nth = 0) => {
  const group = [...document.querySelectorAll(`[aria-label="Llevar «${title}» a"]`)][nth]
  return [...(group?.querySelectorAll('label') ?? [])].find(l => l.textContent?.includes(tracker))?.querySelector<HTMLInputElement>('input') ?? undefined
}
const tab = (name: string) => [...document.querySelectorAll<HTMLButtonElement>('.segmented-option')].find(b => b.textContent?.startsWith(name))
const sender = () => document.querySelector<HTMLButtonElement>('.ext-pie .btn-primary')
const queued = (extra: Partial<ExternalAlsoUploadResponse> = {}): ExternalAlsoUploadResponse => ({
  lote_id: null, encolados: 1, saltados: 0,
  resultados: [{ source: 'emu', torrent_id: 1, tracker: 'nobs', status: 'queued', job_id: 9, nuevo_job_id: 10, motivo: null }],
  ...extra,
})

// What Subidas does around the view: it keeps the report and the sending, and reads the list when it opens.
function View({ onQueued = () => {}, onVerLote }: { onQueued?: () => void; onVerLote?: (id: string) => void }) {
  const data = useExternalUploads()
  const { refresh } = data
  const send = useExternalSend(refresh, onQueued)
  useEffect(() => { refresh() }, [refresh])
  return <ExternalUploadsView data={data} send={send} onClose={() => {}} onVerLote={onVerLote} />
}

beforeEach(() => vi.resetAllMocks())
afterEach(desmontar)

describe('ExternalUploadsView', () => {
  it('says at once which trackers are not read now, without opening the explanation', async () => {
    vi.mocked(getExternalUploads).mockResolvedValue(report({ not_read_now: ['eMuwarez'] }))
    await montar(<View />)
    await esperar(() => texto().includes('No se lee ahora: eMuwarez. Sus subidas son las de la última lectura.'))
  })

  it('opens on what can go now, with a tab for the ones to review and another for the ones that cannot', async () => {
    vi.mocked(getExternalUploads).mockResolvedValue(report({ ...THREE, rows: [
      row({}), row({ torrent_id: 3, name: 'Dudosa', item_title: 'Dudosa', path: '/seed/D', library_path: '/lib/D', destinations: [DOUBT] }),
      row({ torrent_id: 2, name: 'Otra', state: 'no_torrent', reason: 'Sin torrent.', item_title: null, path: null, destinations: [] }),
    ] }))
    await montar(<View />)
    await esperar(() => box('Peli 2020 1080p'))
    expect(document.activeElement?.textContent).toBe('Subidas hechas fuera')
    expect(['Para subir', 'Por revisar', 'De momento no'].map(x => tab(x)?.textContent)).toEqual(['Para subir 1', 'Por revisar 1', 'De momento no 1'])
    expect(box('Dudosa')).toBeNull()
    expect(sender()?.getAttribute('aria-disabled')).toBe('true')

    await pulsar(tab('Por revisar'))
    expect(texto()).toContain('No se sabe si Milnueve ya la tiene.')
    expect(document.querySelector<HTMLAnchorElement>('.ext-enlace')?.href).toBe('https://mnv/torrents?name=Peli')
    expect([...document.querySelectorAll('.ext-rutas dd')].map(x => x.textContent)).toEqual(['/seed/D', '/lib/D'])

    await pulsar(tab('De momento no'))
    expect(texto()).toContain('Sin torrent en qBittorrent')
    expect(texto()).toContain('Se puede arreglar')
    expect(box('Otra')).toBeNull()
    expect(sender()).toBeNull()

    await pulsar(boton('Cómo se comprueba'))
    expect(texto()).toContain('3 subidas, 1 hechas con eMuwarr')
    expect(texto()).toContain('Sin catálogo local de N.O.B.S')
  })

  it('opens on the ones to review when there is nothing else', async () => {
    vi.mocked(getExternalUploads).mockResolvedValue(report({ ...THREE, rows: [row({ destinations: [DOUBT] })] }))
    await montar(<View />)
    await esperar(() => box('Peli 2020 1080p'))
    expect(tab('Por revisar')?.getAttribute('aria-pressed')).toBe('true')
  })

  it('sends each upload only to the trackers ticked on it, in one batch', async () => {
    vi.mocked(getExternalUploads).mockResolvedValue(report({ ...THREE, rows: [
      row({ destinations: [NOBS, { ...NOBS, tracker: 'mnv' }] }),
      row({ torrent_id: 2, name: 'Otra', item_title: 'Otra', destinations: [NOBS, { ...NOBS, tracker: 'mnv' }] }),
    ] }))
    vi.mocked(alsoUploadExternal).mockResolvedValue(queued())
    const onQueued = vi.fn()
    await montar(<View onQueued={onQueued} />)
    await esperar(() => box('Otra'))
    await pulsar(box('Peli 2020 1080p')!)
    await pulsar(chip('Milnueve', 'Otra'))
    expect(texto()).toContain('Irán a: N.O.B.S (1), Milnueve (2)')
    await pulsar(boton('Hacer 3 subidas'))
    await esperar(() => texto().includes('1 subida en cola'))
    const calls = vi.mocked(alsoUploadExternal).mock.calls
    expect(calls).toEqual([[[
      { source: 'emu', torrent_id: 1, trackers: { nobs: [], mnv: [] }, match: 'm1' },
      { source: 'emu', torrent_id: 2, trackers: { mnv: [] }, match: 'm1' }], undefined]])
    expect(onQueued).toHaveBeenCalledTimes(1)
  })

  it('says of each one not queued which it is, why, where to fix it and where to try again', async () => {
    const rows = [row({ destinations: [NOBS, { ...NOBS, tracker: 'mnv' }] }), row({ torrent_id: 2, name: 'Otra', item_title: 'Otra', item_id: 4 })]
    vi.mocked(getExternalUploads).mockResolvedValueOnce(report({ ...THREE, rows })).mockResolvedValue(report({ ...THREE, rows: rows.slice(1) }))
    const blocked = { source: 'emu', status: 'blocked' as const, job_id: null, nuevo_job_id: null, motivo: 'La pista 2 no tiene idioma.' }
    vi.mocked(alsoUploadExternal).mockResolvedValueOnce(queued({ lote_id: 'abc', saltados: 2, resultados: [
      ...queued().resultados, { ...blocked, torrent_id: 1, tracker: 'mnv' }, { ...blocked, torrent_id: 2, tracker: 'nobs' }] }))
    const onVerLote = vi.fn()
    await montar(<View onVerLote={onVerLote} />)
    await esperar(() => box('Otra'))
    await pulsar(box('Peli 2020 1080p')!)
    await pulsar(box('Otra')!)
    sender()!.focus()
    await pulsar(sender()!)
    await esperar(() => !box('Peli 2020 1080p'))
    expect(texto()).toContain('1 subida en cola')
    expect(texto()).toContain('2 no se han podido encolar')
    const lines = [...document.querySelectorAll('.ext-mal li')]
    expect(lines[0].textContent).toContain('Peli → Milnueve: La pista 2 no tiene idioma.')
    expect(lines[0].textContent).toContain('inténtalo desde «Subir también a otros trackers»')
    expect(lines[0].querySelector('a')?.getAttribute('href')).toBe('/library/3')
    expect(lines[1].textContent).toContain('Otra → N.O.B.S')
    expect(lines[1].textContent).toContain('Sigue marcada aquí')
    // What the line says: the one skipped everywhere is still ticked.
    expect(box('Otra')!.checked).toBe(true)
    // The button that had the focus is not where the result is.
    expect(document.activeElement?.getAttribute('data-testid')).toBe('external-result')
    await pulsar(boton('Ver el lote'))
    expect(onVerLote).toHaveBeenCalledWith('abc')
    await pulsar(boton('Cerrar'))
    expect(texto()).not.toContain('en cola')
  })

  it('the bulk button and a row leave out the trackers to review, which are ticked one by one and counted apart', async () => {
    vi.mocked(getExternalUploads).mockResolvedValue(report({ ...THREE, rows: [
      row({ destinations: [NOBS, DOUBT] }), row({ torrent_id: 2, name: 'Dudosa', item_title: 'Dudosa', destinations: [DOUBT] }),
      row({ torrent_id: 3, name: 'Otra', item_title: 'Otra' }),
    ] }))
    await montar(<View />)
    await esperar(() => box('Peli 2020 1080p'))
    await pulsar(boton('Marcar las 2 (2 subidas)'))
    expect([chip('N.O.B.S')?.checked, chip('Milnueve')?.checked]).toEqual([true, false])
    // Its doubt is folded until its tracker is ticked.
    expect(texto()).not.toContain('No se sabe si Milnueve')
    await pulsar(chip('Milnueve'))
    expect(texto()).toContain('No se sabe si Milnueve')
    expect(texto()).toContain('1 con dudas')
    expect(boton('Hacer 3 subidas')).toBeTruthy()
    await pulsar(boton('Desmarcar todas'))
    expect(document.activeElement).toBe(sender())
    expect(boton('Subir')?.getAttribute('aria-disabled')).toBe('true')
  })

  it('what is ticked and out of sight is said, still goes, and can be seen', async () => {
    vi.mocked(getExternalUploads).mockResolvedValue(report({ rows: [row({}), row({ torrent_id: 2, name: 'Otra', state: 'no_item', destinations: [] })] }))
    await montar(<View />)
    await esperar(() => box('Peli 2020 1080p'))
    await pulsar(box('Peli 2020 1080p')!)
    await pulsar(tab('De momento no'))
    expect(sender()?.textContent).toBe('Hacer 1 subida')
    await pulsar(boton('Ver la marcada'))
    expect(box('Peli 2020 1080p')?.checked).toBe(true)
    expect(boton('Ver la marcada')).toBeUndefined()
    expect(document.activeElement?.textContent).toBe('Subidas hechas fuera')
  })

  it('chosen a tracker, the list and the bulk button are about it alone', async () => {
    vi.mocked(getExternalUploads).mockResolvedValue(report({ ...THREE, rows: [
      row({ destinations: [NOBS, { ...NOBS, tracker: 'mnv' }] }), row({ torrent_id: 2, name: 'Otra', item_title: 'Otra' }),
      row({ torrent_id: 3, name: 'Tercera', item_title: 'Tercera', destinations: [{ ...NOBS, tracker: 'mnv' }] }),
    ] }))
    await montar(<View />)
    await esperar(() => box('Otra'))
    await elegir(document.querySelector<HTMLSelectElement>('select[aria-label="Las que pueden ir a"]') ?? undefined, 'mnv')
    await esperar(() => !box('Otra'))
    await pulsar(boton('Marcar las 2 (2 subidas)'))
    expect([chip('N.O.B.S')?.checked, chip('Milnueve')?.checked]).toEqual([false, true])
  })

  it('a long selection goes in several requests, all in one batch reserved before the first', async () => {
    const many = Array.from({ length: 51 }, (_, i) => row({ torrent_id: i + 1, name: `Peli ${i + 1}` }))
    vi.mocked(getExternalUploads).mockResolvedValue(report({ rows: many }))
    vi.mocked(alsoUploadExternal).mockResolvedValue(queued())
    await montar(<View />)
    await esperar(() => boton('Marcar las 51 (51 subidas)'))
    await pulsar(boton('Marcar las 51 (51 subidas)'))
    await pulsar(boton('Hacer 51 subidas'))
    await esperar(() => texto().includes('2 subidas en cola'))
    const calls = vi.mocked(alsoUploadExternal).mock.calls
    expect(calls.map(c => c[0].length)).toEqual([50, 1])
    expect(calls[0][1]).toMatch(/^[0-9a-f]{12}$/)
    expect(calls[1][1]).toBe(calls[0][1])
  })

  it('a skipped one that the new reading turns to review loses its tick; one still possible keeps it', async () => {
    const rows = [row({ torrent_id: 2, name: 'Otra', item_title: 'Otra' }), row({ torrent_id: 3, name: 'Tercera', item_title: 'Tercera' })]
    vi.mocked(getExternalUploads).mockResolvedValueOnce(report({ rows })).mockResolvedValue(report({ rows: [
      { ...rows[0], destinations: [{ ...DOUBT, tracker: 'nobs' }] }, rows[1]] }))
    vi.mocked(alsoUploadExternal).mockResolvedValue(queued({ encolados: 0, saltados: 2, resultados: rows.map(r => (
      { source: 'emu', torrent_id: r.torrent_id, tracker: 'nobs', status: 'blocked' as const, job_id: null, nuevo_job_id: null, motivo: 'Ocupado.' })) }))
    await montar(<View />)
    await esperar(() => box('Tercera'))
    await pulsar(boton('Marcar las 2 (2 subidas)'))
    await pulsar(boton('Hacer 2 subidas'))
    await esperar(() => !box('Otra'))
    expect(box('Tercera')!.checked).toBe(true)
    expect(boton('Hacer 1 subida')).toBeTruthy()
    // And its line says so.
    expect([...document.querySelectorAll('.ext-mal li')].map(li => li.querySelector('.ext-ayuda')?.textContent)).toEqual([
      'Cuando esté arreglado, vuelve a marcarla aquí.', 'Sigue marcada aquí, para volver a intentarlo cuando esté arreglado.'])
  })

  it('a failed first reading says why and can be retried', async () => {
    vi.mocked(getExternalUploads).mockRejectedValueOnce(new Error('503'))
      .mockResolvedValueOnce(report({ qbit_available: false, message: 'qBittorrent no está configurado', rows: [], sources: [] }))
      .mockResolvedValue(report())
    await montar(<View />)
    await esperar(() => document.querySelector('[role="alert"]')?.textContent === '503')
    await pulsar(boton('Reintentar'))
    await esperar(() => texto().includes('Sin datos de qBittorrent: qBittorrent no está configurado'))
    await pulsar(boton('Reintentar'))
    await esperar(() => box('Peli 2020 1080p'))
    expect(document.querySelector('[role="alert"]')).toBeNull()
    expect(document.activeElement?.textContent).toBe('Subidas hechas fuera')
  })

  it('a failed reading after a send, or without qBittorrent, keeps the list and the ticks and sends nothing until it is read', async () => {
    const rows = [row({}), row({ torrent_id: 2, name: 'Otra', item_title: 'Otra' })]
    vi.mocked(getExternalUploads).mockResolvedValueOnce(report({ rows }))
      .mockResolvedValueOnce(report({ qbit_available: false, message: 'qBittorrent no responde', rows: [], sources: [] }))
      .mockResolvedValue(report({ rows: rows.slice(1) }))
    vi.mocked(alsoUploadExternal).mockResolvedValue(queued({ saltados: 1, resultados: [...queued().resultados,
      { source: 'emu', torrent_id: 2, tracker: 'nobs', status: 'blocked', job_id: null, nuevo_job_id: null, motivo: 'Ocupado.' }] }))
    await montar(<View />)
    await esperar(() => box('Otra'))
    await pulsar(box('Peli 2020 1080p')!)
    await pulsar(box('Otra')!)
    await pulsar(boton('Hacer 2 subidas'))
    await esperar(() => texto().includes('Puede no estar al día'))
    expect(texto()).toContain('qBittorrent no responde')
    expect(box('Otra')!.checked).toBe(true)
    expect(sender()?.getAttribute('aria-disabled')).toBe('true')
    await pulsar(boton('Reintentar'))
    await esperar(() => !box('Peli 2020 1080p'))
    expect(texto()).not.toContain('Puede no estar al día')
    expect(sender()?.getAttribute('aria-disabled')).toBe('false')
  })

  it('a failed send says why, reads the list again and keeps the ticks', async () => {
    vi.mocked(getExternalUploads).mockResolvedValue(report())
    vi.mocked(alsoUploadExternal).mockRejectedValue(new Error('Falta la clave de API de N.O.B.S'))
    await montar(<View />)
    await esperar(() => box('Peli 2020 1080p'))
    await pulsar(box('Peli 2020 1080p')!)
    await pulsar(boton('Hacer 1 subida'))
    await esperar(() => texto().includes('✗ Falta la clave de API de N.O.B.S'))
    expect(box('Peli 2020 1080p')!.checked).toBe(true)
    expect(vi.mocked(getExternalUploads)).toHaveBeenCalledTimes(2)
  })

  it('without uploads made elsewhere, says so and why there may be none', async () => {
    vi.mocked(getExternalUploads).mockResolvedValue(report({ rows: [] }))
    await montar(<View />)
    await esperar(() => texto().includes('No hay subidas hechas fuera de eMuwarr'))
    expect(texto()).toContain('Sin catálogo local de N.O.B.S')
  })
})
