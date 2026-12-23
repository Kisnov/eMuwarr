// @vitest-environment jsdom
/**
 * Biblioteca's Ideas tab, with the server mocked: what isn't a request (unique content, upgrades, missing episodes) in one box per
 * kind, the kind filter and the title search, «Subir» / «Pedir» on each row, and «Seleccionar» → «Subir seleccionadas»
 * with the real batch modal (missing ones are asked for, never ticked).
 */
import { act, useState } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('../../api/dashboard', () => ({ getDashboardRecommendations: vi.fn() }))
vi.mock('../../api/uploads', () => ({
  queueLote: vi.fn(), runUploadChecks: vi.fn(), getUploadChecksProgress: vi.fn(),
  fetchTrackersParaSubir: vi.fn(async () => []), fetchReglasTracker: vi.fn(),
}))
vi.mock('../../api/nomenclature', () => ({ getNomenclatureFields: vi.fn(), previewNomenclatureFields: vi.fn() }))
vi.mock('../../api/library', () => ({
  getLibraryItem: vi.fn(), getLibrary: vi.fn(), getEmuComparisons: vi.fn(), suggestProvider: vi.fn(),
}))
vi.mock('../../api/eventos', () => ({
  suscribirse: vi.fn(() => () => {}), canalVivo: vi.fn(() => true), observarCanal: vi.fn(() => () => {}),
  seguirProgreso: vi.fn(() => () => {}),
}))
// The wizard is another screen: here only what it opens with matters.
vi.mock('../../utils/asistenteSesion', () => ({
  useAlEncolarSubida: () => {},
  abrirAsistente: (a: { item: { id: number }; preselect?: unknown; requestId?: number; origen: string }) => {
    const nodo = document.createElement('div')
    nodo.dataset.testid = 'asistente'
    nodo.textContent = JSON.stringify({ id: a.item.id, preselect: a.preselect ?? null, requestId: a.requestId ?? null, origen: a.origen })
    document.body.appendChild(nodo)
  },
}))
vi.mock('../RequestFormModal', () => ({
  RequestFormModal: (p: { item: { id: number } }) => <div data-testid="formulario">{p.item.id}</div>,
}))

import type { DashboardRecommendationItem } from '../../api/dashboard'
import { getDashboardRecommendations } from '../../api/dashboard'
import { suscribirse } from '../../api/eventos'
import { getEmuComparisons, getLibraryItem } from '../../api/library'
import { getNomenclatureFields } from '../../api/nomenclature'
import { queueLote, runUploadChecks } from '../../api/uploads'
import { SeccionVisible } from '../../context/SeccionVisible'
import { SyncContext } from '../../context/SyncContext'
import type { LibraryItemResponse } from '../../types/api'
import { boton, desmontar, esperar, montar, pulsar, texto } from './dom'
import { IdeasView } from '../IdeasView'

const rec = (extra: Partial<DashboardRecommendationItem>): DashboardRecommendationItem => ({
  id: 1, rec_group: 2, item_type: 'movie', title: 'T', content_name: 'T', year: null, poster_url: null,
  local_status: null, season_number: null, episode_number: null, size_bytes: null, resolution: null, source: null,
  instance_type: null, instance_id: null, tmdb_id: null, title_slug: null, missing_count: null,
  rec_request_id: null, rec_points: null, ...extra,
})
const ficha = (id: number) => ({
  id, item_type: 'movie', title: `Ficha ${id}`, year: 2016, local_status: 'Disponible', has_spanish_ok: 1,
  resolution: '1080p', source: 'WEB-DL', video_codec: 'x264',
}) as unknown as LibraryItemResponse

const IDEAS = [
  rec({ id: 1, rec_group: 1, rec_request_id: 9, rec_points: 100, content_name: 'Petición (2000)' }),
  rec({ id: 20, content_name: 'Única (2001)' }),
  rec({ id: 21, content_name: 'Háblame (2023)', release_group: 'GRUPO' }),
  rec({ id: 40, rec_group: 4, content_name: 'Mejorable (2003)', release_groups: ['GRUPO', 'OTRO'], rec_aportes: [{ dim: 'resolucion', detail: '2160p' }, { dim: 'idioma', detail: 'ESP' }] }),
  rec({ id: 30, rec_group: 3, item_type: 'season', season_number: 2, missing_count: 3, content_name: 'Faltante (2002) - Temporada 2' }),
]

const navegar = vi.fn()
const abrirFicha = vi.fn()
let fijarVisible: (v: boolean) => void = () => {}
function Envoltorio() {
  const [visible, setVisible] = useState(true)
  fijarVisible = setVisible
  return (
    <SyncContext.Provider value={{ lastInvalidatedAt: 0, startAllSync: vi.fn(), isAnySyncing: false, todoPendiente: false } as never}>
      <SeccionVisible visible={visible}><IdeasView onNavigate={navegar} onOpenDetail={abrirFicha} /></SeccionVisible>
    </SyncContext.Provider>
  )
}
async function pagina() {
  await montar(<Envoltorio />)
  await esperar(() => document.querySelector('.ideas-grupo, .empty-state, .error-state'))
}
const grupo = (titulo: string) =>
  [...document.querySelectorAll('section.ideas-grupo')].find(s => s.querySelector('h2')!.textContent!.startsWith(titulo))
const titulos = () => [...document.querySelectorAll('section.ideas-grupo')].map(s => s.querySelector('h2')!.textContent)
const fila = (nombre: string) => [...document.querySelectorAll('.ideas-lista .panel-item')].find(f => f.textContent!.includes(nombre))!
const botonDe = (donde: Element, nombre: string) => [...donde.querySelectorAll('button')].find(b => b.textContent?.trim() === nombre)
const filtro = (nombre: string) => [...document.querySelectorAll<HTMLButtonElement>('.ideas-barra .segmented-option')].find(b => b.textContent!.startsWith(nombre))!
const casillas = () => [...document.querySelectorAll<HTMLInputElement>('.panel-item input[type="checkbox"]')]
const casilla = (titulo: string) => document.querySelector<HTMLInputElement>(`input[aria-label="Seleccionar «${titulo}»"]`)!

beforeEach(() => {
  vi.mocked(getDashboardRecommendations).mockResolvedValue({ items: IDEAS })
  vi.mocked(getLibraryItem).mockImplementation(async id => ficha(id))
  navegar.mockReset()
  abrirFicha.mockReset()
  sessionStorage.clear()
})
afterEach(async () => {
  await desmontar()
  document.querySelectorAll('[data-testid="asistente"]').forEach(n => n.remove())
})

describe('Ideas en Biblioteca', () => {
  it('asks for every row and shows one box per kind with its count, never the requests', async () => {
    await pagina()
    expect(vi.mocked(getDashboardRecommendations).mock.lastCall![0]).toBe(0)
    expect(titulos()).toEqual(['Contenido único 2', 'Mejoras posibles 1', 'Faltantes 1'])
    expect(texto()).not.toContain('Petición (2000)')
    expect([...fila('Mejorable (2003)').querySelectorAll('.panel-aporte')].map(a => a.textContent)).toEqual(['Resolución 2160p', 'Castellano'])
    expect(fila('Faltante (2002)').textContent).toContain('faltan 3')
    // A row with no group or languages draws no second line; with a group, it does.
    expect(fila('Única (2001)').querySelector('.panel-item-meta')).toBeNull()
    expect(fila('Háblame (2023)').querySelector('.panel-rg-texto')!.textContent).toBe('GRUPO')
    // A season whose episodes come from several groups says how many, and names them in the tip.
    expect(fila('Mejorable (2003)').querySelector('.panel-rg-texto')!.textContent).toBe('Varios (2)')
    expect(fila('Mejorable (2003)').querySelector('.panel-rg')!.getAttribute('title')).toBe('GRUPO, OTRO')
  })

  it('the filter shows one kind, and the search finds a title without minding accents or case', async () => {
    await pagina()
    expect(filtro('Todas').getAttribute('aria-pressed')).toBe('true')
    await pulsar(filtro('Faltantes'))
    expect(titulos()).toEqual(['Faltantes 1'])
    await pulsar(filtro('Todas'))
    const buscar = document.querySelector<HTMLInputElement>('input[type="search"]')!
    await act(async () => {
      const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!
      set.call(buscar, 'HABLA')
      buscar.dispatchEvent(new Event('input', { bubbles: true }))
    })
    expect(titulos()).toEqual(['Contenido único 1'])
    expect(document.querySelectorAll('.ideas-lista .panel-item')).toHaveLength(1)
    await act(async () => {
      const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!
      set.call(buscar, 'zzz')
      buscar.dispatchEvent(new Event('input', { bubbles: true }))
    })
    expect(texto()).toContain('Nada coincide')
  })

  it('«Subir» opens the wizard on that item with no request; «Pedir» opens the request form; the title opens its detail', async () => {
    await pagina()
    await pulsar(botonDe(fila('Mejorable (2003)'), 'Subir')!)
    await esperar(() => document.querySelector('[data-testid="asistente"]'))
    expect(JSON.parse(document.querySelector('[data-testid="asistente"]')!.textContent!))
      .toEqual({ id: 40, preselect: null, requestId: null, origen: 'library' })

    await pulsar(botonDe(fila('Faltante (2002)'), 'Pedir')!)
    await esperar(() => document.querySelector('[data-testid="formulario"]'))
    expect(document.querySelector('[data-testid="formulario"]')!.textContent).toBe('30')

    await pulsar(fila('Única (2001)').querySelector<HTMLElement>('.panel-item-titulo')!)
    expect(abrirFicha).toHaveBeenCalledWith(20)
  })

  it('a long kind shows 40 rows and «Ver N más» adds the next ones', async () => {
    vi.mocked(getDashboardRecommendations).mockResolvedValue({
      items: Array.from({ length: 45 }, (_, i) => rec({ id: 100 + i, content_name: `Única ${i} (2001)` })),
    })
    await pagina()
    expect(grupo('Contenido único')!.querySelectorAll('.panel-item')).toHaveLength(40)
    await pulsar(boton('Ver 5 más')!)
    expect(grupo('Contenido único')!.querySelectorAll('.panel-item')).toHaveLength(45)
    expect(boton('Ver 5 más')).toBeFalsy()
  })

  it('nothing to suggest says so; a failed first load says it and retries', async () => {
    vi.mocked(getDashboardRecommendations).mockResolvedValue({ items: [IDEAS[0]] })
    await pagina()
    expect(texto()).toContain('Ninguna idea por ahora')
    expect(boton('Seleccionar')).toBeFalsy()
    await desmontar()

    vi.mocked(getDashboardRecommendations).mockResolvedValue({ items: IDEAS })
    vi.mocked(getDashboardRecommendations).mockRejectedValueOnce(new Error('503'))
    await pagina()
    expect(texto()).toContain('No se pudo cargar')
    await pulsar(boton('Reintentar')!)
    await esperar(() => document.querySelector('.ideas-grupo'))
  })
})

describe('«Subir seleccionadas» en Ideas', () => {
  beforeEach(() => {
    vi.mocked(runUploadChecks).mockImplementation(async (id, scope) => (scope === 'environment'
      ? { ready: true, checks: [{ id: 'emuwarez', label: 'eMuwarez responde', status: 'ok' as const, message: '' }] }
      : { ready: true, nombre: `Pack ${id}`, checks: [{ id: 'accesible', label: 'Fichero accesible', status: 'ok' as const, message: '' }] }))
    vi.mocked(getNomenclatureFields).mockImplementation(async id => ({
      fields: { source: 'BluRay', provider: null }, torrent_name: `Nombre ${id}`, internal_mkv_title: '', blocked: false,
    }) as never)
    vi.mocked(getEmuComparisons).mockResolvedValue({ comparaciones: [{ available: true, message: null, matches: [] }], conclusion: null })
    vi.mocked(queueLote).mockImplementation(async elementos => ({
      lote_id: '0123456789ab', encolados: elementos.length, saltados: 0,
      resultados: elementos.map((e, i) => ({ item_id: e.item_id, tracker: 'emu', status: 'queued' as const, job_id: 100 + i, errors: [] })),
    }))
  })

  it('ticks unique content and upgrades, never missing ones, and queues them as one batch with no request', async () => {
    await pagina()
    expect(casillas()).toHaveLength(0)
    await pulsar(boton('Seleccionar')!)
    expect(casillas().map(c => c.getAttribute('aria-label'))).toEqual([
      'Seleccionar «Única (2001)»', 'Seleccionar «Háblame (2023)»', 'Seleccionar «Mejorable (2003)»',
    ])
    await pulsar(casilla('Única (2001)'))
    await pulsar(casilla('Mejorable (2003)'))
    const cargasAntes = vi.mocked(getDashboardRecommendations).mock.calls.length
    await pulsar(boton('Subir seleccionadas (2)')!)
    await esperar(() => document.querySelector('.lote-lista'))
    expect(vi.mocked(getLibraryItem).mock.calls.map(c => c[0])).toEqual([20, 40])

    await pulsar(boton('Continuar (2)')!)
    await esperar(() => boton('Subir (2)') && !boton('Subir (2)')!.disabled)
    await pulsar(boton('Subir (2)')!)
    await esperar(() => texto().includes('2 de 2 encoladas'))
    expect(vi.mocked(queueLote).mock.calls[0][0].map(e => [e.item_id, e.request_item_id])).toEqual([[20, undefined], [40, undefined]])
    expect(casillas()).toHaveLength(0)
    expect(vi.mocked(getDashboardRecommendations).mock.calls.length).toBeGreaterThan(cargasAntes)
  })

  it('one that is gone is named, and the batch opens with the rest', async () => {
    vi.mocked(getLibraryItem).mockImplementation(async id => {
      if (id === 20) throw new Error('404')
      return ficha(id)
    })
    await pagina()
    await pulsar(boton('Seleccionar')!)
    await pulsar(casilla('Única (2001)'))
    await pulsar(casilla('Mejorable (2003)'))
    await pulsar(boton('Subir seleccionadas (2)')!)
    await esperar(() => document.querySelector('.lote-lista'))
    expect(document.querySelector('[role="alert"]')!.textContent).toContain('No se pudo abrir «Única (2001)»')
  })

  it('leaving the section clears the selection, and a batch still loading doesn\'t open on coming back', async () => {
    let soltar: () => void = () => {}
    await pagina()
    await pulsar(boton('Seleccionar')!)
    await pulsar(casilla('Única (2001)'))
    vi.mocked(getLibraryItem).mockImplementation(id => new Promise(resolve => { soltar = () => resolve(ficha(id)) }))
    await pulsar(boton('Subir seleccionadas (1)')!)
    await act(async () => { fijarVisible(false) })
    await act(async () => { soltar() })
    await act(async () => { fijarVisible(true) })
    expect(document.querySelector('.lote-lista')).toBeNull()
    expect(casillas()).toHaveLength(0)
  })
})

describe('Ideas oculta', () => {
  it('no vuelve a pedir todas las ideas por «tarea-terminada» mientras está oculta; al volver, una vez', async () => {
    await pagina()
    await act(async () => { fijarVisible(false) })
    const antes = vi.mocked(getDashboardRecommendations).mock.calls.length
    await act(async () => {
      for (const [tipo, cb] of vi.mocked(suscribirse).mock.calls) if (tipo === 'tarea-terminada') (cb as () => void)()
    })
    expect(vi.mocked(getDashboardRecommendations).mock.calls.length).toBe(antes)

    await act(async () => { fijarVisible(true) })
    await esperar(() => vi.mocked(getDashboardRecommendations).mock.calls.length === antes + 1)
  })
})
