// @vitest-environment jsdom
// «Para pedir»: what has been missing too long, with its filled request form, and the settings that decide it.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('../../api/autoRequests', () => ({
  getAutoRequestsConfig: vi.fn(), saveAutoRequestsConfig: vi.fn(),
  getAutoRequestTrackers: vi.fn(), getAutoRequestCandidates: vi.fn(),
}))

import {
  getAutoRequestCandidates, getAutoRequestTrackers, getAutoRequestsConfig, saveAutoRequestsConfig,
  type AutoRequestCandidates, type AutoRequestsConfig,
} from '../../api/autoRequests'
import { AutoRequestsModal } from '../AutoRequestsModal'
import { act, useState } from 'react'
import { boton, campo, desmontar, diferida, elegir, escribir, esperar, montar, pulsar, texto } from './dom'

const config: AutoRequestsConfig = { tracker: 'emu', days: 7, movies: true, seasons: true, type: '', resolution: '', bounty: 1000 }
const candidate = {
  library_item_id: 1, item_type: 'movie' as const, name: 'Film (2024)', poster_url: null, season_number: null,
  wanted_since: '2026-12-01T00:00:00+00:00', days_waiting: 17, due_at: '2026-12-08T00:00:00+00:00',
  create_url: 'https://emu-warez.com/requests/create?category_id=1&title=Film',
}
const found: AutoRequestCandidates = {
  tracker: 'emu', tracker_name: 'eMuwarez', blocked: null, candidates: [candidate],
  waiting: [{ ...candidate, library_item_id: 2, name: 'Show (2020) - Temporada 1', item_type: 'season', days_waiting: 2,
              due_at: new Date(Date.now() + 5 * 86_400_000).toISOString() }],
}

beforeEach(() => {
  vi.mocked(getAutoRequestsConfig).mockResolvedValue(config)
  vi.mocked(getAutoRequestTrackers).mockResolvedValue([
    { id: 'emu', name: 'eMuwarez', types: ['WEB-DL', 'Remux'], resolutions: ['1080p', '2160p'], series: true },
  ])
  vi.mocked(getAutoRequestCandidates).mockResolvedValue(found)
  vi.mocked(saveAutoRequestsConfig).mockReset()
})
afterEach(desmontar)

describe('AutoRequestsModal', () => {
  it('lists what is due with a link to its filled form and what is still waiting', async () => {
    const changed = vi.fn()
    await montar(<AutoRequestsModal onClose={() => {}} onChanged={changed} />)
    const link = await esperar(() => [...document.querySelectorAll('a')].find(a => a.textContent === 'Pedir en eMuwarez'))
    expect(link.getAttribute('href')).toBe(candidate.create_url)
    expect(texto()).toContain('Sin encontrarse hace 17 días')
    expect(texto()).toContain('En el formulario pon: recompensa 1000.')
    expect(changed).toHaveBeenCalledWith(1)
    expect(texto()).not.toContain('Show (2020)')
    await pulsar(boton('▸ Aún dentro del plazo (1)'))
    expect(texto()).toContain('Se podrá pedir en 5 días')
  })

  it('switching tracker keeps a resolution it has, else falls back to 1080p', async () => {
    vi.mocked(getAutoRequestsConfig).mockResolvedValue({ ...config, resolution: '4320p' })
    vi.mocked(getAutoRequestTrackers).mockResolvedValue([
      { id: 'emu', name: 'eMuwarez', types: [], resolutions: ['4320p', '1080p'], series: true },
      { id: 'nobs', name: 'N.O.B.S', types: [], resolutions: ['2160p', '1080p'], series: true },
    ])
    vi.mocked(saveAutoRequestsConfig).mockResolvedValue({ ...config, tracker: 'nobs', resolution: '1080p' })
    await montar(<AutoRequestsModal onClose={() => {}} />)
    await esperar(() => campo('Tracker'))
    await elegir(campo('Tracker'), 'nobs')
    expect(saveAutoRequestsConfig).toHaveBeenCalledWith({ tracker: 'nobs', type: '', resolution: '1080p' })
  })

  it('saves a setting and reads the list again', async () => {
    vi.mocked(saveAutoRequestsConfig).mockResolvedValue({ ...config, resolution: '2160p' })
    await montar(<AutoRequestsModal onClose={() => {}} />)
    await esperar(() => campo('Resolución'))
    await elegir(campo('Resolución'), '2160p')
    await esperar(() => texto().includes('resolución 2160p'))
    expect(saveAutoRequestsConfig).toHaveBeenCalledWith({ resolution: '2160p' })
    expect(getAutoRequestCandidates).toHaveBeenCalledTimes(2)
  })

  it('sends a second quick change only after the first one is stored, and hides the old list meanwhile', async () => {
    const first = diferida<AutoRequestsConfig>()
    vi.mocked(saveAutoRequestsConfig)
      .mockReturnValueOnce(first.promesa)
      .mockResolvedValueOnce({ ...config, resolution: '2160p', type: 'Remux' })
    await montar(<AutoRequestsModal onClose={() => {}} />)
    await esperar(() => [...document.querySelectorAll('a')].find(a => a.textContent === 'Pedir en eMuwarez'))
    await elegir(campo('Resolución'), '2160p')
    expect(document.querySelector('a')).toBeNull()
    await elegir(campo('Tipo'), 'Remux')
    expect(saveAutoRequestsConfig).toHaveBeenCalledTimes(1)
    await act(async () => { first.resolver({ ...config, resolution: '2160p' }) })
    await esperar(() => texto().includes('tipo Remux'))
    // Only one list read after both saves, and none shown in between.
    await esperar(() => document.querySelector('a'))
    expect(getAutoRequestCandidates).toHaveBeenCalledTimes(2)
    expect(vi.mocked(saveAutoRequestsConfig).mock.calls).toEqual([[{ resolution: '2160p' }], [{ type: 'Remux' }]])
  })

  it('reads the list again when the page says the data changed', async () => {
    function Page() {
      const [key, setKey] = useState('a')
      return <><button type="button" onClick={() => setKey('b')}>sync</button>
        <AutoRequestsModal onClose={() => {}} refreshKey={key} /></>
    }
    await montar(<Page />)
    await esperar(() => texto().includes('Film (2024)'))
    expect(getAutoRequestCandidates).toHaveBeenCalledTimes(1)
    await pulsar(boton('sync'))
    await esperar(() => vi.mocked(getAutoRequestCandidates).mock.calls.length === 2)
  })

  it('saves going back to the stored value while another value is still on its way', async () => {
    const first = diferida<AutoRequestsConfig>()
    vi.mocked(saveAutoRequestsConfig).mockReturnValueOnce(first.promesa).mockResolvedValueOnce(config)
    await montar(<AutoRequestsModal onClose={() => {}} />)
    const days = await esperar(() => campo<HTMLInputElement>('Sin encontrarse desde hace (días)'))
    await escribir(days, '8')
    await act(async () => { days!.dispatchEvent(new FocusEvent('focusout', { bubbles: true })) })
    await escribir(days, '7')
    await act(async () => { days!.dispatchEvent(new FocusEvent('focusout', { bubbles: true })) })
    await act(async () => { first.resolver({ ...config, days: 8 }) })
    await esperar(() => vi.mocked(saveAutoRequestsConfig).mock.calls.length === 2)
    expect(vi.mocked(saveAutoRequestsConfig).mock.calls).toEqual([[{ days: 8 }], [{ days: 7 }]])
  })

  it('a closed window does not report its late read to the page', async () => {
    const late = diferida<AutoRequestCandidates>()
    vi.mocked(getAutoRequestCandidates).mockReturnValueOnce(late.promesa)
    const changed = vi.fn()
    await montar(<AutoRequestsModal onClose={() => {}} onChanged={changed} />)
    await desmontar()
    await act(async () => { late.resolver(found) })
    expect(changed).not.toHaveBeenCalled()
  })

  it('says when the tracker catalog was never read', async () => {
    vi.mocked(getAutoRequestCandidates).mockResolvedValue({ ...found, blocked: 'catalog_not_read', candidates: [], waiting: [] })
    await montar(<AutoRequestsModal onClose={() => {}} />)
    await esperar(() => texto().includes('Aún no se ha leído el catálogo de eMuwarez'))
  })

  it('says when the tracker requests were never read completely', async () => {
    vi.mocked(getAutoRequestCandidates).mockResolvedValue({ ...found, blocked: 'requests_not_read', candidates: [], waiting: [] })
    await montar(<AutoRequestsModal onClose={() => {}} />)
    await esperar(() => texto().includes('Aún no se han leído enteras las peticiones de eMuwarez'))
  })
  it('says when the chosen tracker is paused', async () => {
    vi.mocked(getAutoRequestCandidates).mockResolvedValue({ ...found, blocked: 'paused', candidates: [], waiting: [] })
    await montar(<AutoRequestsModal onClose={() => {}} />)
    await esperar(() => texto().includes('eMuwarez está en pausa: reanúdalo en Configuración o elige otro.'))
  })
})
