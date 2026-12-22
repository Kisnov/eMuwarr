import { describe, expect, it } from 'vitest'
import type { ExternalUpload } from '../../api/uploads'
import { addUp, blockedGroup, canGo, copyKey, isClear, keepTicks, planRequests, rowCopies, rowKey, searchRows, skippedByReason } from '../externalUploads'

const row = (extra: Partial<ExternalUpload>): ExternalUpload => ({
  source: 'emu', torrent_id: 1, name: 'Peli 2020 1080p', size: 1, url: 'https://x/torrents/1', state: 'ready',
  reason: null, hash: null, path: null, item_id: 1, item_title: 'Peli', item_type: 'movie', match: 'm1', destinations: [], ...extra,
})

describe('external uploads', () => {
  it('a destination can take it when possible or to review', () => {
    expect(canGo('possible')).toBe(true)
    expect(canGo('review')).toBe(true)
    expect(canGo('has_it')).toBe(false)
  })

  const both = row({ destinations: [{ tracker: 'nobs', state: 'possible', text: null }, { tracker: 'mnv', state: 'review', text: 'y', doubts: ['mixto'] },
    { tracker: 'emu', state: 'has_it', text: 'z' }] })

  it('finds by words of the name or title', () => {
    const a = row({ name: 'Uno 2020', item_title: 'Película uno' })
    const b = row({ name: 'Dos 2021', item_title: null })
    expect(searchRows([a, b], 'PELÍCULA')).toEqual([a])
    expect(searchRows([a, b], '2021 dos')).toEqual([b])
    expect(searchRows([a, b], ' ')).toEqual([a, b])
  })

  it('a row ticks its trackers without doubts, and the ones to review only when there is nothing else', () => {
    expect(rowCopies(both)).toEqual(['emu:1>nobs'])
    expect(rowCopies(both, 'mnv')).toEqual(['emu:1>mnv'])
    expect([isClear(both), isClear(both, 'mnv')]).toEqual([true, false])
    expect(rowCopies({ ...both, state: 'nowhere' })).toEqual([])
  })

  it('a tick is dropped when its tracker is no longer offered or now needs a look', () => {
    const doubt = { ...both, destinations: both.destinations.map(d => ({ ...d, state: 'review' as const, doubts: ['mixto'] })) }
    const ticks = new Set(['emu:1>nobs', 'emu:1>mnv'])
    expect([...keepTicks(ticks, [both], [doubt])]).toEqual(['emu:1>mnv'])
    expect([...keepTicks(ticks, [both], [{ ...both, destinations: both.destinations.slice(0, 1) }])]).toEqual(['emu:1>nobs'])
    // Another doubt than the one that was accepted.
    expect([...keepTicks(ticks, [both], [{ ...both, destinations: both.destinations.map(d => ({ ...d, doubts: d.doubts && [...d.doubts, 'guessed'] })) }])]).toEqual(['emu:1>nobs'])
    // One doubt less.
    const more = { ...both, destinations: both.destinations.map(d => ({ ...d, doubts: d.doubts && [...d.doubts, 'guessed'], text: 'y z' })) }
    expect([...keepTicks(ticks, [more], [both])]).toEqual(['emu:1>nobs', 'emu:1>mnv'])
    // Matched to something else than what was looked at.
    expect([...keepTicks(ticks, [both], [both])]).toEqual(['emu:1>nobs', 'emu:1>mnv'])
    expect([...keepTicks(ticks, [both], [{ ...both, match: 'm2' }])]).toEqual([])
  })

  it('sends each upload with the trackers ticked on it and what was on screen, in requests of at most the given size', () => {
    const rows = [1, 2, 3, 4].map(n => ({ ...both, torrent_id: n }))
    const ticks = new Set([...rows.slice(0, 3).map(r => copyKey(r, 'nobs')), copyKey(rows[3], 'mnv'), copyKey(rows[3], 'nobs')])
    const pick = (n: number, trackers: Record<string, string[]> = { nobs: [] }) => ({ source: 'emu', torrent_id: n, trackers, match: 'm1' })
    expect(planRequests([...rows, { ...both, torrent_id: 5 }], ticks, 3)).toEqual([
      [pick(1), pick(2), pick(3)], [pick(4, { nobs: [], mnv: ['mixto'] })]])
  })

  it('says what stands in the way of the ones that go nowhere', () => {
    const at = (state: 'has_it' | 'refused') => row({ state: 'nowhere', destinations: [{ tracker: 'nobs', state, text: 'x' }] })
    const targets = [{ id: 'emu' }, { id: 'nobs' }]
    const group = (r: ExternalUpload) => blockedGroup(r, targets)
    expect(group(row({}))).toBeNull()
    expect(group(row({ state: 'no_item' }))).toBe('no_item')
    expect([group(at('has_it')), group(at('refused')), group(row({ state: 'nowhere' }))]).toEqual(['taken', 'rules', 'movie_folder'])
    // Only its own tracker has a key: nothing to do with folders.
    expect(blockedGroup(row({ state: 'nowhere' }), [{ id: 'emu' }])).toBe('no_target')
  })

  it('adds up several requests and groups the skipped ones by reason', () => {
    const result = (torrent: number, status: 'queued' | 'blocked', motivo: string | null) => (
      { source: 'emu', torrent_id: torrent, tracker: 'nobs', status, job_id: null, nuevo_job_id: null, motivo })
    const sum = addUp(addUp(null, { lote_id: 'a', encolados: 1, saltados: 1, resultados: [result(1, 'queued', null), result(2, 'blocked', 'X')] }),
      { lote_id: null, encolados: 0, saltados: 2, resultados: [result(3, 'blocked', 'X'), result(3, 'blocked', 'X')] })
    expect([sum.lote_id, sum.encolados, sum.saltados]).toEqual(['a', 1, 3])
    expect(skippedByReason(sum)).toEqual([['X', [['emu:2', 'nobs'], ['emu:3', 'nobs'], ['emu:3', 'nobs']]]])
    expect(rowKey({ source: 'nobs', torrent_id: 7 })).toBe('nobs:7')
  })
})
