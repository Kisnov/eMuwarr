import { describe, expect, it } from 'vitest'
import type { ExternalUpload } from '../../api/uploads'
import { canGo, countByState, filterRows } from '../externalUploads'

const row = (extra: Partial<ExternalUpload>): ExternalUpload => ({
  source: 'emu', torrent_id: 1, name: 'Peli 2020 1080p', size: 1, url: 'https://x/torrents/1', state: 'ready',
  reason: null, hash: null, path: null, item_id: 1, item_title: 'Peli', item_type: 'movie', destinations: [], ...extra,
})

describe('external uploads', () => {
  it('counts each state, zero included', () => {
    const counts = countByState([row({}), row({ state: 'no_item' }), row({ state: 'no_item' })])
    expect(counts.ready).toBe(1)
    expect(counts.no_item).toBe(2)
    expect(counts.ambiguous).toBe(0)
  })

  it('a destination can take it when possible or to review', () => {
    expect(canGo('possible')).toBe(true)
    expect(canGo('review')).toBe(true)
    expect(canGo('has_it')).toBe(false)
  })

  it('filters by words of the name or title, state and target', () => {
    const a = row({ name: 'Uno 2020', item_title: 'Película uno', destinations: [{ tracker: 'nobs', state: 'possible', text: null }] })
    const b = row({ name: 'Dos 2021', state: 'nowhere', destinations: [{ tracker: 'nobs', state: 'has_it', text: 'x' }] })
    const c = row({ name: 'Tres', destinations: [{ tracker: 'mnv', state: 'review', text: 'y' }] })
    expect(filterRows([a, b, c], 'película', '', '')).toEqual([a])
    expect(filterRows([a, b, c], '2021 dos', '', '')).toEqual([b])
    expect(filterRows([a, b, c], '', 'nowhere', '')).toEqual([b])
    expect(filterRows([a, b, c], '', '', 'nobs')).toEqual([a])
    expect(filterRows([a, b, c], '', '', 'mnv')).toEqual([c])
  })
})
