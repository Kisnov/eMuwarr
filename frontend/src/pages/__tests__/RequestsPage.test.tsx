// @vitest-environment jsdom
// Peticiones con servidor simulado: grupos por estado, orden por recompensa y columna Autor. Y «Subir seleccionadas»:
// marcar las peticiones que se pueden subir y subirlas juntas con el modal de «Subir por lotes» (el de verdad), cada
// una con su petición, como en «Listo para subir» del Panel.
// The app's tsconfig has no Node types; the tests run in Node under Vitest (as in themeTokens.test.ts).
// @ts-expect-error -- see above
import { readFileSync } from 'node:fs'
import { act, useState } from 'react'
import { afterEach, beforeEach, describe, expect, it, onTestFinished, vi } from 'vitest'

vi.mock('../../api/requests', () => ({ getRequests: vi.fn(), getRequestDetail: vi.fn() }))
vi.mock('../../api/requestReadiness', () => ({ getCandidates: vi.fn(), getReadiness: vi.fn() }))
vi.mock('../../api/library', () => ({
  getLibraryItem: vi.fn(), getLibrary: vi.fn(), getEmuComparisons: vi.fn(), suggestProvider: vi.fn(),
}))
vi.mock('../../api/instances', () => ({ getInstances: vi.fn() }))
vi.mock('../../api/uploads', () => ({
  queueLote: vi.fn(), runUploadChecks: vi.fn(), getUploadChecksProgress: vi.fn(), fetchTrackersParaSubir: vi.fn(async () => []), fetchReglasTracker: vi.fn(),
  getUploads: vi.fn(),
}))
vi.mock('../../api/nomenclature', () => ({ getNomenclatureFields: vi.fn(), previewNomenclatureFields: vi.fn() }))
vi.mock('../../api/settings', () => ({ fetchSettings: vi.fn() }))
vi.mock('../../api/eventos', () => ({ seguirProgreso: vi.fn(() => () => {}) }))

import { getRequestDetail, getRequests } from '../../api/requests'
import { getCandidates, getReadiness } from '../../api/requestReadiness'
import { getInstances } from '../../api/instances'
import { getEmuComparisons, getLibraryItem } from '../../api/library'
import { getNomenclatureFields } from '../../api/nomenclature'
import { fetchSettings } from '../../api/settings'
import { getUploads, queueLote, runUploadChecks } from '../../api/uploads'
import { ApiClientError } from '../../api/client'
import { SeccionVisible } from '../../context/SeccionVisible'
import { SyncContext } from '../../context/SyncContext'
import { avisarSubidaEncolada, confirmarPendiente, descartarPendiente, hasPendingOpening, irAlAsistente, reiniciarAsistente } from '../../utils/asistenteSesion'
import { recordShownSection } from '../../utils/previousSection'
import type { LibraryItemResponse, RequestDetailResponse, RequestItemResponse } from '../../types/api'
import { boton, desmontar, elegir, escribir, esperar, montar, pulsar, texto } from '../../components/__tests__/dom'
import { MAX_ELEMENTOS_LOTE } from '../../utils/lote'
import { RequestsPage } from '../RequestsPage'

const peticion = (id: number, extra: Partial<RequestItemResponse>): RequestItemResponse => ({
  id, emu_id: String(id), title: `Petición ${id}`, category: 'Películas', requested_source: null, requested_resolution: null,
  emu_status: 'unfilled', points: null, comments: null, votes: null, author: 'pedidor', is_mine: false, req_scope: null,
  req_season: null, req_episode: null, created_at: '2026-10-01T00:00:00Z', tmdb_id: null, imdb_id: null, tvdb_id: null,
  mal_id: null, url: null, compatibility_status: null, compatibility_confidence: null, library_item_id: null,
  library_title: null, library_year: null, instance_type: null, instance_name: null, instance_id: null, title_slug: null,
  library_tmdb_id: null, display_title: null, local_status: null, poster_url: null, backdrop_url: null, reviewed_at: null,
  updated_at: null, readiness_status: null, readiness_action: null, readiness_best_library_item_id: null, ...extra,
}) as RequestItemResponse

const DATOS = [
  peticion(1, { readiness_status: 'no_local_match', compatibility_status: 'Sin coincidencia', points: 500 }),
  peticion(2, { readiness_status: 'ready_to_upload', compatibility_status: 'Compatible', points: 40 }),
  peticion(3, { readiness_status: 'no_castellano', compatibility_status: 'Compatible', points: 90 }),
  peticion(4, { readiness_status: 'ready_to_upload', compatibility_status: 'Compatible', points: 300 }),
  peticion(5, { readiness_status: 'filled', compatibility_status: 'Llena', points: 999 }),
  peticion(6, { readiness_status: 'no_local_match', compatibility_status: 'Sin coincidencia', points: 20 }),
]

async function pagina() {
  await montar(
    <SyncContext.Provider value={{
      requestsSyncing: false, requestsStatus: null, startRequestsSync: vi.fn(), lastInvalidatedAt: 0, isAnySyncing: false,
    } as never}>
      <SeccionVisible visible><RequestsPage /></SeccionVisible>
    </SyncContext.Provider>,
  )
  await esperar(() => document.querySelector('table.data-table tbody tr'))
}

const cabeceras = () => [...document.querySelectorAll('thead th')].map(th => th.textContent?.trim())
const grupos = () => [...document.querySelectorAll('tbody.pet-bloque')].map(b => ({
  titulo: b.querySelector('.pet-grupo-titulo')!.textContent,
  n: b.querySelector('.pet-grupo-n')!.textContent,
  filas: [...b.querySelectorAll('tr.clickable')].map(tr => tr.querySelector('.lib-title-link')!.textContent),
}))
const ultimaLlamada = () => { const l = vi.mocked(getRequests).mock.calls; return l[l.length - 1][0] }

beforeEach(() => {
  localStorage.clear()
  vi.mocked(getRequests).mockResolvedValue({ items: DATOS, total: DATOS.length } as never)
  vi.mocked(getInstances).mockResolvedValue([])
})
afterEach(desmontar)

describe('Peticiones', () => {
  it('sin orden elegido agrupa por lo que se puede hacer y ordena cada grupo por recompensa', async () => {
    await pagina()
    expect(grupos()).toEqual([
      { titulo: 'Lista para subir', n: '2', filas: ['Petición 4', 'Petición 2'] },
      { titulo: 'Parcial', n: '1', filas: ['Petición 3'] },
      { titulo: 'No la tienes', n: '2', filas: ['Petición 1', 'Petición 6'] },
      { titulo: 'Cerradas', n: '1', filas: ['Petición 5'] },
    ])
    // Al servidor se le pide por recompensa: es el orden de dentro de cada grupo.
    expect(vi.mocked(getRequests).mock.calls[0][0]).toMatchObject({ sort: 'points_desc' })
  })

  it('elegir otro orden quita los grupos y deja la lista plana', async () => {
    await pagina()
    await elegir(document.querySelector('select.form-select') as HTMLSelectElement, 'created_desc')
    await esperar(() => document.querySelectorAll('tbody.pet-bloque').length === 0)
    expect(document.querySelectorAll('tr.clickable')).toHaveLength(DATOS.length)
    expect(document.querySelector('.pet-grupo-cab')).toBeNull()
    expect(ultimaLlamada()).toMatchObject({ sort: 'created_desc' })
  })

  it('ordenar desde la cabecera de Puntos también quita los grupos', async () => {
    await pagina()
    await pulsar(document.querySelector('button[aria-label="Puntos / recompensa"]')!)
    await esperar(() => document.querySelectorAll('tbody.pet-bloque').length === 0)
    expect(ultimaLlamada()).toMatchObject({ sort: 'points_desc' })
  })

  it('la columna Autor siempre está, con su filtro, sin casilla para ocultarla', async () => {
    await pagina()
    expect(cabeceras().some(c => c?.startsWith('Autor'))).toBe(true)
    expect(document.body.textContent).toContain('pedidor')
    expect(document.body.textContent).not.toContain('Mostrar autor')
    expect(localStorage.getItem('emuwarez_peticiones_mostrar_autor')).toBeNull()
  })

  it('las cabeceras de votos y comentarios, que son solo un icono, llevan su nombre para el lector', async () => {
    vi.mocked(getRequests).mockResolvedValue({ items: DATOS.map(d => ({ ...d, votes: 3, comments: 1 })), total: DATOS.length } as never)
    await pagina()
    // They are the second line of the reward's column now, under «Recompensa», in its header and in every row.
    const apoyos = [...document.querySelectorAll('thead .pet-head-stats .pet-head-name')].map(e => e.textContent)
    expect(apoyos).toEqual(['Votos', 'Comentarios'])
    expect(document.querySelector('tr.clickable .pet-stats')!.textContent).toBe('Votos3Comentarios1')
  })

  it('los iconos de votos y comentarios son de trazo, como los demás, no rellenos', async () => {
    vi.mocked(getRequests).mockResolvedValue({ items: DATOS.map(d => ({ ...d, votes: 3, comments: 1 })), total: DATOS.length } as never)
    await pagina()
    for (const clase of ['pet-icono-votos', 'pet-icono-comentarios']) {
      const icono = document.querySelector(`thead svg.${clase}`)!
      expect(icono.getAttribute('fill')).toBe('none')
      expect(icono.getAttribute('stroke')).toBe('currentColor')
    }
  })

  it('las cabeceras quedan una por columna de la fila, y las de grupo ocupan todo el ancho', async () => {
    await pagina()
    const th = document.querySelector('th.pet-grupo-th')!
    const nCabeceras = document.querySelectorAll('thead th').length
    expect(th.getAttribute('colspan')).toBe(String(nCabeceras))
    expect(document.querySelectorAll('tr.clickable')[0].querySelectorAll('td')).toHaveLength(nCabeceras)
  })
})

// jsdom has no layout for the filter's tooltip.
Range.prototype.getClientRects = () => [] as unknown as DOMRectList

describe('Peticiones: the title cell', () => {
  it.each([
    ['Anime', 'series', 'Serie', '@kind:series'],
    ['Anime', 'movie', 'Película', '@kind:movie'],
    ['Documentales', 'series', 'Documental', '@kind:doc'],
    ['Anime', null, 'Anime', '@kind:raw:Anime'],
  ] as const)('shows and filters the effective type for %s (%s)', async (category, kind, label, filter) => {
    vi.mocked(getRequests).mockResolvedValue({ items: [
      peticion(80, { category, content_kind: kind }),
    ], total: 1 } as never)
    await pagina()
    expect(document.querySelector('tr.clickable .pet-tipo')?.textContent).toBe(label)
    await pulsar(document.querySelector('button[aria-label="Filtrar Tipo"]')!)
    const option = [...document.querySelectorAll('.hf-option')].find(o => o.textContent === label)
    await pulsar(option!.querySelector('input')!)
    await esperar(() => ultimaLlamada()?.category?.includes(filter))
  })

  it('groups the same type across categories and separates types within a category', async () => {
    vi.mocked(getRequests).mockResolvedValue({ items: [
      peticion(80, { category: 'Anime', content_kind: 'series', tracker: 'ihd' }),
      peticion(81, { category: 'Anime', content_kind: null, tracker: 'lt' }),
      peticion(82, { category: 'TV' }),
    ], total: 3 } as never)
    await pagina()
    await pulsar(document.querySelector('button[aria-label="Filtrar Tipo"]')!)
    const options = [...document.querySelectorAll('.hf-option.hf-check')].map(o => o.textContent)
    expect(options).toEqual(['Anime', 'Serie'])
    const option = [...document.querySelectorAll('.hf-option.hf-check')].find(o => o.textContent === 'Anime')
    await pulsar(option!.querySelector('input')!)
    await esperar(() => ultimaLlamada()?.category?.includes('@kind:raw:Anime'))
  })

  it('the name goes on top; the season or episode asked for and the tracker go on a second line', async () => {
    vi.mocked(getRequests).mockResolvedValue({ items: [
      peticion(81, { title: 'Lost', category: 'TV', library_year: 2004, req_scope: 'season', req_season: 2, points: 30 }),
      peticion(82, { title: 'Lost', category: 'TV', req_scope: 'episode', req_season: 1, req_episode: 12, points: 20, tracker: 'nobs', tracker_nombre: 'N.O.B.S' }),
      peticion(83, { title: 'Única', points: 10 }),
    ], total: 3 } as never)
    await pagina()
    const filas = [...document.querySelectorAll('tr.clickable')]
    const celda = (i: number) => ({
      nombre: filas[i].querySelector('.lib-title-link')!.textContent,
      extra: filas[i].querySelector('.pet-titulo-extra')?.textContent ?? null,
    })
    expect(celda(0)).toEqual({ nombre: 'Lost (2004)', extra: 'Temporada 2' })
    expect(celda(1)).toEqual({ nombre: 'Lost', extra: 'S01E12N.O.B.S' })
    // Nothing to add: one line, as before.
    expect(celda(2)).toEqual({ nombre: 'Única', extra: null })
  })

  it('a season or episode the requester already wrote at the end of the title moves to the second line', async () => {
    vi.mocked(getRequests).mockResolvedValue({ items: [
      peticion(84, { title: 'Lost - Temporada 3', category: 'TV', library_year: 2004, req_scope: 'season', req_season: 3, points: 30 }),
      peticion(85, { title: 'Lost S02E05', category: 'TV', req_scope: 'episode', req_season: 2, req_episode: 5, points: 20 }),
      // A title that is only the season keeps it as the name.
      peticion(86, { title: 'Temporada 1', category: 'TV', req_scope: 'season', req_season: 1, points: 10 }),
    ], total: 3 } as never)
    await pagina()
    const filas = [...document.querySelectorAll('tr.clickable')]
    const celda = (i: number) => ({
      nombre: filas[i].querySelector('.lib-title-link')!.textContent,
      extra: filas[i].querySelector('.pet-titulo-extra')?.textContent ?? null,
    })
    expect(celda(0)).toEqual({ nombre: 'Lost (2004)', extra: 'Temporada 3' })
    expect(celda(1)).toEqual({ nombre: 'Lost', extra: 'S02E05' })
    expect(celda(2)).toEqual({ nombre: 'Temporada 1', extra: null })
  })

  it('the second line wraps instead of pushing a long tracker name out of the cell', () => {
    // Vitest empties CSS imports, so the rule is read from disk (the path is relative to frontend/, where it runs).
    const css = readFileSync('src/styles/peticiones.css', 'utf8')
    const regla = (selector: string) => {
      const inicio = css.indexOf(`\n${selector} {`)
      return inicio < 0 ? '' : css.slice(inicio, css.indexOf('}', inicio))
    }
    expect(regla('.pet-titulo-extra')).toMatch(/flex-wrap:\s*wrap/)
    expect(regla('.pet-titulo-extra > .sub-tracker-chip')).toMatch(/max-width:\s*100%/)
    // As tall as the line it sits on, so a row with a tracker is as tall as the rest.
    expect(regla('.pet-titulo-extra > .sub-tracker-chip')).toMatch(/height:\s*16px/)
  })
})

describe('Peticiones: widths, names and cues of the list', () => {
  const css = () => readFileSync('src/styles/peticiones.css', 'utf8') as string
  // The body of the first `@container (…)` block with that condition.
  const bloque = (condicion: string) => {
    const texto = css()
    const inicio = texto.indexOf(`@container (${condicion}) {`)
    if (inicio < 0) return ''
    let nivel = 0
    for (let i = texto.indexOf('{', inicio); i < texto.length; i++) {
      if (texto[i] === '{') nivel++
      else if (texto[i] === '}' && --nivel === 0) return texto.slice(inicio, i)
    }
    return ''
  }
  const ancho = (cuerpo: string, selector: string) =>
    cuerpo.match(new RegExp(`${selector.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')} \\{\\s*width:\\s*([^;]+);`))?.[1] ?? null

  it('a narrow list keeps the state column readable: a smaller title share, and badges that wrap inside it', () => {
    const regla = css().slice(css().indexOf('\n.pet-col-compat .badge {'))
    expect(regla.slice(0, regla.indexOf('}'))).toMatch(/white-space:\s*normal/)
    // At 900 px of container and below, the title gives up share (32 % above) so the state keeps about 160 px.
    expect(ancho(bloque('max-width: 1100px'), 'th.pet-col-titulo')).toBe('32%')
    expect(parseFloat(ancho(bloque('max-width: 900px'), 'th.pet-col-titulo')!)).toBeLessThan(32)
    expect(parseFloat(ancho(bloque('max-width: 820px'), 'th.pet-col-titulo')!))
      .toBeLessThan(parseFloat(ancho(bloque('max-width: 900px'), 'th.pet-col-titulo')!))
  })

  it('a wide list caps the state column and gives the room to the title and to what is asked', () => {
    for (const condicion of ['min-width: 1400px', 'min-width: 1600px']) {
      expect(ancho(bloque(condicion), 'th.pet-col-compat')).toMatch(/^\d+px$/)
      expect(parseInt(ancho(bloque(condicion), 'th.pet-col-asked')!)).toBeGreaterThan(112)
    }
    expect(ancho(bloque('min-width: 1400px'), 'th.pet-col-titulo')).toBe('auto')
    // After the base widths: a container query adds no weight, so an earlier one would lose to them.
    expect(css().indexOf('@container (min-width: 1400px)')).toBeGreaterThan(css().indexOf('\n.data-table.pet-tabla th.pet-col-asked {'))
  })

  it('a header that holds two columns\' controls is named after both', async () => {
    await pagina()
    expect(document.querySelector('thead th.pet-col-compat')!.getAttribute('aria-label')).toBe('Compatibilidad y origen')
    expect(document.querySelector('thead th.pet-col-autor')!.getAttribute('aria-label')).toBe('Autor y fecha')
  })

  it('a ready row whose group says it all shows the app\'s check icon, quiet, next to «Lista»', async () => {
    await pagina()
    const cue = document.querySelector('.pet-ready-cue')!
    expect(cue.textContent).toBe('Lista')
    const icono = cue.querySelector('svg.detcard-check')!
    expect(icono.getAttribute('aria-hidden')).toBe('true')
    expect(icono.getAttribute('role')).toBeNull()
  })

  it('on the phone every card of a group with an action keeps the same slot for it, so the rewards line up', async () => {
    vi.mocked(getRequests).mockResolvedValue({ items: [
      peticion(91, { readiness_status: 'ready_to_upload', compatibility_status: 'Compatible', library_item_id: 20, points: 50 }),
      peticion(92, { readiness_status: 'needs_nomenclature', compatibility_status: 'Compatible', library_item_id: 20, points: 40 }),
      peticion(93, { readiness_status: 'uploading', compatibility_status: 'Compatible', library_item_id: 20, points: 30 }),
      peticion(94, { readiness_status: 'uploaded', compatibility_status: 'Compatible', library_item_id: 20, points: 20 }),
      peticion(95, { readiness_status: 'no_local_match', compatibility_status: 'Sin coincidencia', points: 10 }),
    ], total: 5 } as never)
    await pagina()
    const slot = (id: number) => [...document.querySelector(`tr[data-request-id="${id}"]`)!.classList].find(c => c.startsWith('pet-slot-')) ?? null
    // «Lista»: «Subir» on one, none on the other, the same slot on both. «Cerradas»: «Ver la subida» sets it.
    expect([slot(91), slot(92)]).toEqual(['pet-slot-upload', 'pet-slot-upload'])
    expect([slot(93), slot(94)]).toEqual(['pet-slot-view', 'pet-slot-view'])
    // A group without any action keeps no slot: its titles keep the room.
    expect(slot(95)).toBeNull()
  })
})

describe('Peticiones: grupos plegables y por qué aún no está lista', () => {
  it('el resumen cuenta cada grupo, y plegar uno oculta sus filas y se recuerda en el navegador', async () => {
    await pagina()
    const chips = [...document.querySelectorAll('.pet-resumen-chip')].map(c => c.textContent)
    expect(chips).toEqual(['Lista para subir2', 'Parcial1', 'No la tienes2', 'Cerradas1'])
    const cab = document.querySelector('tbody.pet-bloque-lista .pet-grupo-boton')!
    expect(cab.getAttribute('aria-expanded')).toBe('true')
    await pulsar(cab)
    expect(cab.getAttribute('aria-expanded')).toBe('false')
    expect(document.querySelectorAll('tbody.pet-bloque-lista tr.clickable')).toHaveLength(0)
    // El número del grupo sigue a la vista aunque esté plegado.
    expect(document.querySelector('tbody.pet-bloque-lista .pet-grupo-n')?.textContent).toBe('2')
    expect(JSON.parse(localStorage.getItem('emuwarez_pet_grupos_plegados') ?? '[]')).toEqual(['lista'])
    // Pulsar su chip del resumen lo despliega.
    await pulsar(document.querySelector('.pet-resumen-lista')!)
    expect(document.querySelectorAll('tbody.pet-bloque-lista tr.clickable')).toHaveLength(2)
  })

  it('un grupo plegado en otra visita sale plegado', async () => {
    localStorage.setItem('emuwarez_pet_grupos_plegados', JSON.stringify(['cerrada']))
    await pagina()
    expect(document.querySelectorAll('tbody.pet-bloque-cerrada tr.clickable')).toHaveLength(0)
    expect(document.querySelectorAll('tbody.pet-bloque-lista tr.clickable')).toHaveLength(2)
  })

  it('bajo la compatibilidad, la fila dice por qué no está lista (solo cuando aporta algo)', async () => {
    await pagina()
    const motivo = (titulo: string) =>
      [...document.querySelectorAll('tr.clickable')].find(tr => tr.querySelector('.lib-title-link')?.textContent === titulo)
        ?.querySelector('.pet-motivo')?.textContent ?? null
    expect(motivo('Petición 3')).toBe('Sin castellano')
    expect(motivo('Petición 4')).toBeNull()
    expect(motivo('Petición 1')).toBeNull()
  })
})

describe('Peticiones: the compatibility badge only where it says something', () => {
  const badgeOf = (titulo: string) =>
    [...document.querySelectorAll('tr.clickable')].find(tr => tr.querySelector('.lib-title-link')?.textContent === titulo)
      ?.querySelector('.pet-col-compat .badge')?.textContent ?? null

  it('grouped, a badge that repeats its group goes; the reason stays', async () => {
    await pagina()
    expect(badgeOf('Petición 4')).toBeNull()  // «Compatible» under «Lista para subir»
    expect(badgeOf('Petición 3')).toBeNull()  // «Sin castellano» says more than «Compatible»
    expect(badgeOf('Petición 1')).toBeNull()  // «No importada» under «No la tienes»
    expect(badgeOf('Petición 5')).not.toBeNull()  // why a closed one is closed
  })

  it('flat (another order), every row has its badge', async () => {
    await pagina()
    await elegir(document.querySelector('select.form-select') as HTMLSelectElement, 'created_desc')
    await esperar(() => document.querySelectorAll('tbody.pet-bloque').length === 0)
    expect(badgeOf('Petición 4')).not.toBeNull()
    expect(badgeOf('Petición 1')).not.toBeNull()
  })

  it('a closed request says why in grey: your upload of it running, or the tracker already having it', async () => {
    vi.mocked(getRequests).mockResolvedValue({ items: [
      peticion(91, { readiness_status: 'uploading', compatibility_status: 'Compatible', library_item_id: 3 }),
      peticion(92, { readiness_status: 'already_exists', compatibility_status: 'Compatible', library_item_id: 3 }),
    ], total: 2 } as never)
    await pagina()
    expect([...document.querySelectorAll('.pet-motivo.pet-reason-closed')].map(m => m.textContent).sort())
      .toEqual(['Subida en marcha o en cola', 'Ya está en eMuwarez'])
    expect(document.querySelector('.pet-upload')).toBeNull()
  })
})

describe('Peticiones: lista virtualizada pasadas las 50', () => {
  const muchas = (n: number) => Array.from({ length: n }, (_, i) => peticion(500 + i, i < n - 3
    ? { readiness_status: 'no_local_match', compatibility_status: 'Sin coincidencia', points: 1000 - i }
    : { readiness_status: 'filled', compatibility_status: 'Llena', points: 5 }))
  const pintadas = () => document.querySelectorAll('tbody tr.clickable').length

  it('con 50 o menos se pinta entera, en un bloque por grupo, como siempre', async () => {
    vi.mocked(getRequests).mockResolvedValue({ items: muchas(50), total: 50 } as never)
    await pagina()
    expect(pintadas()).toBe(50)
    expect(document.querySelector('tr.fila-hueco')).toBeNull()
    expect(document.querySelectorAll('tbody.pet-bloque')).toHaveLength(2)
  })

  it('con más de 50 solo pinta lo que se ve, con un hueco del alto del resto', async () => {
    vi.mocked(getRequests).mockResolvedValue({ items: muchas(120), total: 120 } as never)
    await pagina()
    expect(pintadas()).toBeGreaterThan(0)
    expect(pintadas()).toBeLessThan(40)
    expect(document.querySelector('tr.fila-hueco')).not.toBeNull()
    // Las cabeceras de grupo están siempre, aunque la de «Cerradas» quede muy abajo.
    expect([...document.querySelectorAll('.pet-grupo-titulo')].map(t => t.textContent)).toEqual(['No la tienes', 'Cerradas'])
  })

  it('el chip de un grupo salta a su cabecera aunque esté fuera de lo pintado', async () => {
    vi.mocked(getRequests).mockResolvedValue({ items: muchas(120), total: 120 } as never)
    const salto = vi.fn()
    Element.prototype.scrollIntoView = salto
    onTestFinished(() => { delete (Element.prototype as { scrollIntoView?: unknown }).scrollIntoView })
    await pagina()
    expect(document.querySelectorAll('tr.clickable .lib-title-link')).not.toHaveLength(0)
    await pulsar(document.querySelector('.pet-resumen-cerrada')!)
    await esperar(() => salto.mock.instances.length > 0)
    expect(salto.mock.instances[0]).toBe(document.getElementById('pet-grupo-cerrada'))
    expect(salto).toHaveBeenCalledWith({ block: 'start' })
  })

  it('the chip lands the group right under the sticky column header, by its measured height', async () => {
    vi.mocked(getRequests).mockResolvedValue({ items: muchas(120), total: 120 } as never)
    await pagina()
    // jsdom lays nothing out: the list is made a scroller 500 px tall, at 100 px from the top, with a 61 px header.
    const lista = document.querySelector<HTMLElement>('.pet-scroll')!
    const box = (top: number, height: number) => () => ({ top, height, bottom: top + height, left: 0, right: 800, width: 800, x: 0, y: top, toJSON: () => ({}) }) as DOMRect
    lista.style.overflowY = 'auto'
    Object.defineProperty(lista, 'scrollHeight', { configurable: true, value: 8000 })
    Object.defineProperty(lista, 'clientHeight', { configurable: true, value: 500 })
    lista.getBoundingClientRect = box(100, 500)
    document.querySelector<HTMLElement>('.pet-tabla thead')!.getBoundingClientRect = box(100, 61)
    document.getElementById('pet-grupo-cerrada')!.getBoundingClientRect = box(3100, 40)
    const scrollToSpy = vi.fn()
    lista.scrollTo = scrollToSpy as never
    await pulsar(document.querySelector('.pet-resumen-cerrada')!)
    await esperar(() => scrollToSpy.mock.calls.length > 0)
    // 3000 px down the list, less the header it sticks under: the group's first row shows whole below its header.
    expect(scrollToSpy.mock.calls[0][0]).toMatchObject({ top: 3000 - 61 })
  })

  it('a jump still pending when the page goes away moves nothing in the next one', async () => {
    vi.mocked(getRequests).mockResolvedValue({ items: muchas(120), total: 120 } as never)
    await pagina()
    await pulsar(document.querySelector('.pet-resumen-cerrada')!)
    await desmontar()
    await pagina()
    const lista = document.querySelector<HTMLElement>('.pet-scroll')!
    lista.style.overflowY = 'auto'
    Object.defineProperty(lista, 'scrollHeight', { configurable: true, value: 8000 })
    Object.defineProperty(lista, 'clientHeight', { configurable: true, value: 500 })
    const scrollToSpy = vi.fn()
    lista.scrollTo = scrollToSpy as never
    await act(async () => { await new Promise(r => setTimeout(r, 120)) })
    expect(scrollToSpy).not.toHaveBeenCalled()
  })

  it('plegar un grupo de la lista virtualizada quita sus filas', async () => {
    vi.mocked(getRequests).mockResolvedValue({ items: muchas(120), total: 120 } as never)
    await pagina()
    await pulsar(document.querySelector('#pet-grupo-sin_copia .pet-grupo-boton')!)
    expect(pintadas()).toBe(3)
    expect(document.querySelector('#pet-grupo-sin_copia .pet-grupo-boton')!.getAttribute('aria-expanded')).toBe('false')
  })
})

describe('Peticiones: la ficha y el subtítulo', () => {
  async function abrirFicha(navegar = vi.fn(), detalle: Partial<RequestDetailResponse> = {
    match: { status: 'Compatible', library_item_id: 40, library_target_id: 41 },
  } as never) {
    vi.mocked(getReadiness).mockResolvedValue(null as never)
    vi.mocked(getRequestDetail).mockResolvedValue({ ...DATOS[1], ...detalle } as unknown as RequestDetailResponse)
    await montar(
      <SyncContext.Provider value={{
        requestsSyncing: false, requestsStatus: null, startRequestsSync: vi.fn(), lastInvalidatedAt: 0, isAnySyncing: false,
      } as never}>
        <SeccionVisible visible><RequestsPage onNavigate={navegar} /></SeccionVisible>
      </SyncContext.Provider>,
    )
    await esperar(() => document.querySelector('table.data-table tbody tr'))
    await pulsar([...document.querySelectorAll('tr.clickable .lib-title-link')].find(t => t.textContent === 'Petición 2'))
    await esperar(() => document.querySelector('.pet-veredicto'))
  }
  it('«Ver candidatos» that fail to load say so with a retry, not «Sin candidatos»', async () => {
    await abrirFicha()
    vi.mocked(getCandidates).mockRejectedValueOnce(new Error('sin red')).mockResolvedValue([])
    vi.mocked(getReadiness).mockResolvedValue({
      status: 'ready_to_upload', recommended_action: null, compatibility_score: 90, upload_readiness_score: 80, blockers: [],
    } as never)
    // The readiness arrives with the next read of the detail: reopen it.
    await pulsar(boton('Volver a Peticiones'))
    await pulsar([...document.querySelectorAll('tr.clickable .lib-title-link')].find(t => t.textContent === 'Petición 2'))
    await esperar(() => boton('Ver candidatos'))
    await pulsar(boton('Ver candidatos'))
    await esperar(() => texto().includes('sin red'))
    expect(texto()).not.toContain('Sin candidatos en la biblioteca.')
    await pulsar(boton('Reintentar'))
    await esperar(() => texto().includes('Sin candidatos en la biblioteca.'))
    // The button left with the error: the focus stays in the dialog, on its body.
    expect(document.activeElement).toBe(document.querySelector('.pet-cand-cuerpo'))
  })

  it('opens the TV page for Anime when the tracker or scope identifies a series', async () => {
    await abrirFicha(vi.fn(), { tracker: 'lt', category: 'Anime', req_scope: 'season', content_kind: 'series', tmdb_id: '42' })
    expect(document.querySelector('a[href="https://www.themoviedb.org/tv/42"]')).not.toBeNull()
  })

  it('keeps the documentary label and the TV link for a documentary series', async () => {
    await abrirFicha(vi.fn(), { category: 'Documentales', content_kind: 'series', tmdb_id: '42' })
    expect(document.querySelector('.pet-ficha-grid')?.textContent).toContain('Documental')
    expect(document.querySelector('a[href="https://www.themoviedb.org/tv/42"]')).not.toBeNull()
  })

  // Abrir la ficha pone /requests/:id en la URL, y la siguiente prueba la abriría al montar.
  afterEach(() => { sessionStorage.clear(); history.replaceState(null, '', '/') })

  it('el título de la ficha se abre con el teclado: es un enlace a la biblioteca', async () => {
    const navegar = vi.fn()
    await abrirFicha(navegar)
    // Un <a href> de verdad: Tab lo alcanza e Intro lo activa (el navegador dispara el clic).
    const titulo = document.querySelector<HTMLAnchorElement>('.pet-mb-20 a.lib-title-link')!
    expect(titulo.getAttribute('href')).toBe('/library/41')
    await act(async () => { titulo.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true, button: 0 })) })
    expect(navegar).toHaveBeenCalledWith('library')
    expect(sessionStorage.getItem('emuwarez_open_library_item')).toBe('41')
  })

  it('la única acción principal de la ficha es «Subir a eMuwarez»', async () => {
    await abrirFicha()
    const primarios = [...document.querySelectorAll('.pet-barra .btn-primary')].map(b => b.textContent?.trim())
    expect(primarios).toEqual(['Subir a eMuwarez'])
    const consultar = [...document.querySelectorAll('.pet-barra a.btn')].find(a => a.textContent?.includes('Consultar en eMuwarez'))!
    expect(consultar.classList.contains('btn-secondary')).toBe(true)
  })

  it('sin el contenido en la biblioteca, «Subir a eMuwarez» dice por qué a su lado y no hace nada', async () => {
    vi.mocked(getLibraryItem).mockClear()
    await abrirFicha(vi.fn(), { match: null, library_item_id: null } as never)
    const subir = boton('Subir a eMuwarez')!
    // aria-disabled y no disabled: sigue enfocable, y el motivo está escrito, no en un tooltip que no sale.
    expect(subir.getAttribute('aria-disabled')).toBe('true')
    expect(subir.disabled).toBe(false)
    const motivo = document.querySelector('.pet-barra .pet-motivo-apagado')!
    expect(motivo.textContent).toBe('No tienes este contenido en tu biblioteca')
    expect(subir.getAttribute('aria-describedby')).toBe(motivo.id)
    await pulsar(subir)
    expect(getLibraryItem).not.toHaveBeenCalled()
  })

  it('with an upload of the request running, «Subir a eMuwarez» is no longer the main action and says why', async () => {
    vi.mocked(getUploads).mockResolvedValue([])
    await abrirFicha(vi.fn(), {
      readiness_status: 'uploading', match: { status: 'Compatible', library_item_id: 40, library_target_id: 41 },
    } as never)
    const subir = boton('Subir a eMuwarez')!
    expect(subir.classList.contains('btn-primary')).toBe(false)
    // Why is said once, in the verdict card, and the button points at it: no second note in the bar repeating it.
    expect(document.querySelector('.pet-barra .pet-motivo-apagado')).toBeNull()
    const motivo = document.getElementById(subir.getAttribute('aria-describedby')!)!
    expect(motivo.closest('.pet-veredicto')).not.toBeNull()
    expect(motivo.textContent).toBe('Subida en marcha o en cola')
    // The way to it, bordered next to «Subir a eMuwarez».
    const ver = boton('Ver la subida')!
    expect(ver.closest('.pet-barra')).not.toBeNull()
    expect(ver.classList.contains('btn-secondary')).toBe(true)
  })

  it('«Ver la subida» in that detail opens the job of the season asked for, to its tracker, once however many presses', async () => {
    const navegar = vi.fn()
    let responder: (jobs: unknown) => void = () => {}
    vi.mocked(getUploads).mockReset()
    vi.mocked(getUploads).mockImplementation(() => new Promise(r => { responder = r }) as never)
    await abrirFicha(navegar, {
      readiness_status: 'uploading', tracker: 'emu',
      match: { status: 'Compatible', library_item_id: 40, library_target_id: 41 },
    } as never)
    const ver = boton('Ver la subida')!
    await pulsar(ver)
    await pulsar(ver)
    await pulsar(ver)
    expect(getUploads).toHaveBeenCalledTimes(1)
    expect(ver.getAttribute('aria-busy')).toBe('true')
    await act(async () => {
      responder([
        // Another tracker's upload of the same season, and an upload linked to another request: neither is this one's.
        { id: 601, status: 'running', request_item_id: null, library_item_id: 41, tracker: 'nobs' },
        { id: 602, status: 'running', request_item_id: 9, library_item_id: 41, tracker: 'emu' },
        { id: 603, status: 'queued', request_item_id: null, library_item_id: 41, tracker: 'emu' },
      ])
    })
    await esperar(() => navegar.mock.calls.length > 0)
    expect(sessionStorage.getItem('emuwarez_open_upload')).toBe('603')
    expect(navegar).toHaveBeenCalledTimes(1)
    expect(navegar).toHaveBeenLastCalledWith('uploads')
  })

  it('con un filtro puesto el subtítulo dice cuántas de cuántas, también con cero', async () => {
    vi.mocked(getRequests).mockImplementation(async q => {
      const quedan = q?.search ? DATOS.filter(i => i.title.includes(q.search!)) : DATOS
      return { items: quedan, total: quedan.length } as never
    })
    await pagina()
    expect(document.querySelector('.page-subtitle')!.textContent).toBe('6 peticiones')
    await escribir(document.querySelector<HTMLInputElement>('input.pet-buscar')!, 'nada de esto')
    await esperar(() => document.querySelector('.page-subtitle')!.textContent === '0 de 6 peticiones', 2000)
  })
})

// ── «Subir seleccionadas» ───────────────────────────────────────────────────────────────────────────────────────

describe('«Subir seleccionadas» en Peticiones', () => {
  const ficha = (id: number, extra: Partial<LibraryItemResponse>) => ({
    id, item_type: 'movie', title: `Ficha ${id}`, year: 2016, local_status: 'Disponible', has_spanish_ok: 1,
    resolution: '1080p', source: 'WEB-DL', video_codec: 'x264', ...extra,
  }) as LibraryItemResponse
  // La serie 5 (Lost) con su temporada 55 y su capítulo 66; la película 20.
  const FICHAS: Record<number, LibraryItemResponse> = {
    5: ficha(5, { item_type: 'series', title: 'Lost' }),
    55: ficha(55, { item_type: 'season', title: 'Lost - Temporada 2', parent_id: 5, season_number: 2 }),
    66: ficha(66, { item_type: 'episode', title: 'Lost S01E12', season_number: 1, episode_number: 12 }),
    20: ficha(20, { title: 'Única', source: 'BluRay' }),
  }
  // Lo que da la ficha de la petición: la fila a la que se refiere (la temporada o el capítulo, no la serie).
  const DESTINO: Record<number, number> = { 71: 55, 72: 66 }
  const ENTORNO = { ready: true, checks: [{ id: 'emuwarez', label: 'eMuwarez responde', status: 'ok' as const, message: '' }] }

  const lista = (extra: Partial<RequestItemResponse>): Partial<RequestItemResponse> =>
    ({ compatibility_status: 'Compatible', readiness_status: 'ready_to_upload', ...extra })
  const PELICULA = peticion(70, lista({ title: 'Única', library_item_id: 20, points: 900 }))
  const TEMPORADA = peticion(71, lista({
    title: 'Lost', category: 'TV', library_item_id: 5, req_scope: 'season', req_season: 2, points: 800,
  }))
  const CAPITULO = peticion(72, lista({
    title: 'Lost', category: 'TV', library_item_id: 5, req_scope: 'episode', req_season: 1, req_episode: 12, points: 700,
  }))
  const SIN_CASTELLANO = peticion(73, lista({ title: 'Muda', library_item_id: 20, readiness_status: 'no_castellano' }))
  const SIN_FILA = peticion(74, lista({ title: 'Sin fila', library_item_id: null }))
  const PARCIAL = peticion(75, { title: 'A medias', compatibility_status: 'Parcial', library_item_id: 20 })
  // What a fresh read of each request gives (its detail): the same request, unless a test changes it.
  const POR_ID: Record<number, RequestItemResponse> = Object.fromEntries(
    [PELICULA, TEMPORADA, CAPITULO, SIN_CASTELLANO, SIN_FILA, PARCIAL].map(p => [p.id, p]))
  // Shaped like the real endpoint: the request's own columns (readiness included) with the list's match columns
  // (`library_item_id`, `compatibility_status`) null, and the match under `match`.
  const detalle = (id: number) =>
    ({
      // As the server sends it: the top-level state is the request's own, the match's is in `match.status`.
      ...POR_ID[id], id, library_item_id: null, compatibility_status: 'Sin coincidencia',
      match: {
        library_item_id: POR_ID[id]?.library_item_id ?? 5, library_target_id: DESTINO[id] ?? null,
        status: POR_ID[id]?.compatibility_status ?? 'Compatible',
      },
    }) as unknown as RequestDetailResponse

  let fijarVisible: (v: boolean) => void = () => {}
  const navegar = vi.fn()
  function Envoltorio() {
    const [visible, setVisible] = useState(true)
    fijarVisible = setVisible
    return (
      <SyncContext.Provider value={{
        requestsSyncing: false, requestsStatus: null, startRequestsSync: vi.fn(), lastInvalidatedAt: 0, isAnySyncing: false,
      } as never}>
        <SeccionVisible visible={visible}><RequestsPage onNavigate={navegar} /></SeccionVisible>
      </SyncContext.Provider>
    )
  }
  async function paginaConSeleccion(items: RequestItemResponse[]) {
    // Con búsqueda, solo las que la contienen en el título (para ver lo marcado que el filtro esconde).
    vi.mocked(getRequests).mockImplementation(async q => {
      const quedan = q?.search ? items.filter(i => i.title.includes(q.search!)) : items
      return { items: quedan, total: quedan.length } as never
    })
    await montar(<Envoltorio />)
    await esperar(() => document.querySelector('table.data-table tbody tr'))
  }

  const casillas = () => [...document.querySelectorAll<HTMLInputElement>('tbody input[type="checkbox"]')]
  const casilla = (titulo: string) => document.querySelector<HTMLInputElement>(`input[aria-label="Seleccionar «${titulo}»"]`)!
  const seleccionar = () => pulsar(boton('Seleccionar'))
  const titulosLote = () => [...document.querySelectorAll('.lote-fila-titulo')].map(e => e.textContent)
  const peticionesLote = () => [...document.querySelectorAll('.lote-fila-peticion')].map(e => e.textContent)

  beforeEach(() => {
    vi.mocked(getLibraryItem).mockImplementation(async id => FICHAS[id])
    vi.mocked(getRequestDetail).mockImplementation(async id => detalle(id))
    vi.mocked(fetchSettings).mockResolvedValue({ upload_max_concurrent: 1 } as never)
    vi.mocked(runUploadChecks).mockImplementation(async (id, scope) => (scope === 'environment'
      ? ENTORNO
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

  it('sin nada que se pueda subir no hay «Seleccionar»', async () => {
    await paginaConSeleccion([SIN_CASTELLANO, SIN_FILA, PARCIAL])
    expect(boton('Seleccionar')).toBeUndefined()
  })

  it('«Seleccionar» pone casillas solo en las que el Panel tiene en «Listo para subir»', async () => {
    await paginaConSeleccion([PELICULA, TEMPORADA, SIN_CASTELLANO, SIN_FILA, PARCIAL])
    expect(casillas()).toHaveLength(0)
    expect(document.querySelector('.lote-barra')).toBeNull()
    await seleccionar()
    expect(boton('Seleccionar')!.getAttribute('aria-pressed')).toBe('true')
    expect(casillas().map(c => c.getAttribute('aria-label'))).toEqual([
      'Seleccionar «Única»', 'Seleccionar «Lost - Temporada 2»',
    ])
    // La casilla va en la celda Título: la tabla no gana columnas.
    expect(document.querySelector('th.pet-grupo-th')!.getAttribute('colspan'))
      .toBe(String(document.querySelectorAll('thead th').length))
    expect(texto()).toContain('Marca las peticiones listas que quieras subir juntas')
    expect(boton('Subir seleccionadas (0)')!.disabled).toBe(true)
    await pulsar(casilla('Única'))
    // Marcar no abre la ficha de la petición.
    expect(getRequestDetail).not.toHaveBeenCalled()
    expect(document.querySelector('.pet-detalle')).toBeNull()
    await pulsar(casilla('Lost - Temporada 2'))
    expect(texto()).toContain('2 seleccionadas')
    expect(boton('Subir seleccionadas (2)')!.disabled).toBe(false)
    // Apagarlo quita las casillas y lo marcado.
    await seleccionar()
    expect(casillas()).toHaveLength(0)
    await seleccionar()
    expect(casillas().filter(c => c.checked)).toHaveLength(0)
  })

  it('sube lo marcado como un lote: cada una con su petición, la de temporada o capítulo sobre esa fila', async () => {
    await paginaConSeleccion([PELICULA, TEMPORADA, CAPITULO])
    await seleccionar()
    await pulsar(casilla('Única'))
    await pulsar(casilla('Lost - Temporada 2'))
    await pulsar(casilla('Lost - S01E12'))
    const cargasAntes = vi.mocked(getRequests).mock.calls.length
    await pulsar(boton('Subir seleccionadas (3)'))
    await esperar(() => document.querySelector('.lote-lista'))
    // Each one is read again; the film goes to its row, the season and the episode to the one its detail gives.
    expect(vi.mocked(getRequestDetail).mock.calls.map(c => c[0])).toEqual([70, 71, 72])
    expect(vi.mocked(getLibraryItem).mock.calls.map(c => c[0])).toEqual([20, 55, 66])
    expect(titulosLote()).toEqual(['Única (2016)', 'Lost (2016) - Temporada 2', 'Lost (2016) - S01E12'])
    expect(peticionesLote()).toEqual(['Petición #70', 'Petición #71', 'Petición #72'])

    await pulsar(boton('Continuar (3)'))
    await esperar(() => boton('Subir (3)') && !boton('Subir (3)')!.disabled)
    await pulsar(boton('Subir (3)'))
    await esperar(() => texto().includes('3 de 3 encoladas'))
    expect(vi.mocked(queueLote).mock.calls[0][0].map(e => [e.item_id, e.request_item_id])).toEqual([
      [20, 70], [55, 71], [66, 72],
    ])
    // Encolado: la selección se limpia, el modo se apaga y la lista se recarga.
    expect(document.querySelector('.lote-barra')).toBeNull()
    expect(casillas()).toHaveLength(0)
    expect(vi.mocked(getRequests).mock.calls.length).toBeGreaterThan(cargasAntes)
    await seleccionar()
    expect(casillas().filter(c => c.checked)).toHaveLength(0)
  })

  it('si alguna ya no está, lo dice y abre el lote con el resto', async () => {
    vi.mocked(getRequestDetail).mockImplementation(async id => {
      if (id === 71) throw new Error('404')
      return detalle(id)
    })
    await paginaConSeleccion([PELICULA, TEMPORADA])
    await seleccionar()
    await pulsar(casilla('Única'))
    await pulsar(casilla('Lost - Temporada 2'))
    await pulsar(boton('Subir seleccionadas (2)'))
    await esperar(() => document.querySelector('.lote-lista'))
    expect(document.querySelector('[role="alert"]')!.textContent).toContain('No se pudo abrir «Lost - Temporada 2»')
    expect(titulosLote()).toEqual(['Única (2016)'])
  })

  it('one hidden by the filter whose upload started meanwhile is unmarked and named, and the rest goes on', async () => {
    await paginaConSeleccion([PELICULA, TEMPORADA])
    await seleccionar()
    await pulsar(casilla('Única'))
    await pulsar(casilla('Lost - Temporada 2'))
    await escribir(document.querySelector<HTMLInputElement>('input.pet-buscar')!, 'Lost')
    await esperar(() => document.querySelectorAll('tbody tr.clickable').length === 1)
    vi.mocked(getRequestDetail).mockImplementation(async id =>
      (id === 70 ? { ...detalle(id), readiness_status: 'uploading' } : detalle(id)) as RequestDetailResponse)
    await pulsar(boton('Subir seleccionadas (2)'))
    await esperar(() => document.querySelector('.lote-lista'))
    expect(document.querySelector('[role="alert"]')!.textContent).toContain('«Única» ya no está lista para subir')
    expect(titulosLote()).toEqual(['Lost (2016) - Temporada 2'])
    expect(texto()).toContain('1 seleccionada')
  })

  it('lo marcado sobrevive al filtro y la barra cuenta lo que esconde', async () => {
    await paginaConSeleccion([PELICULA, TEMPORADA])
    await seleccionar()
    await pulsar(casilla('Única'))
    await pulsar(casilla('Lost - Temporada 2'))
    await escribir(document.querySelector<HTMLInputElement>('input.pet-buscar')!, 'Lost')
    await esperar(() => document.querySelectorAll('tbody tr.clickable').length === 1)
    expect(texto()).toContain('2 seleccionadas (1 oculta por el filtro)')
    expect(casilla('Lost - Temporada 2').checked).toBe(true)
  })

  it(`no deja marcar más de ${MAX_ELEMENTOS_LOTE}`, async () => {
    const muchas = Array.from({ length: MAX_ELEMENTOS_LOTE + 1 }, (_, i) =>
      peticion(200 + i, lista({ title: `Película ${200 + i}`, library_item_id: 20 })))
    // Pasan del umbral y la lista se virtualiza: con una ventana alta caben todas en lo que se pinta.
    const alto = vi.spyOn(HTMLElement.prototype, 'clientHeight', 'get').mockReturnValue(10_000)
    onTestFinished(() => alto.mockRestore())
    await paginaConSeleccion(muchas)
    await seleccionar()
    for (const c of casillas().slice(0, MAX_ELEMENTOS_LOTE)) await pulsar(c)
    expect(texto()).toContain(`${MAX_ELEMENTOS_LOTE} seleccionadas`)
    expect(texto()).toContain(`tope de ${MAX_ELEMENTOS_LOTE} por lote`)
    const ultima = casillas()[MAX_ELEMENTOS_LOTE]
    expect(ultima.checked).toBe(false)
    expect(ultima.disabled).toBe(true)
    // Cincuenta clics, cada uno repintando la tabla entera: con otros ficheros a la vez pasa de los 5 s por defecto.
  }, 30_000)

  it('salir de Peticiones limpia la selección y quita el modo', async () => {
    await paginaConSeleccion([PELICULA])
    await seleccionar()
    await pulsar(casilla('Única'))
    expect(texto()).toContain('1 seleccionada')
    await act(async () => { fijarVisible(false) })
    await act(async () => { fijarVisible(true) })
    await esperar(() => document.querySelector('table.data-table tbody tr'))
    expect(casillas()).toHaveLength(0)
    expect(document.querySelector('.lote-barra')).toBeNull()
    await seleccionar()
    expect(casilla('Única').checked).toBe(false)
  })

  it('salir mientras se piden las fichas no abre el lote al volver', async () => {
    let soltar: () => void = () => {}
    vi.mocked(getLibraryItem).mockImplementation(id => new Promise(resolve => { soltar = () => resolve(FICHAS[id]) }))
    await paginaConSeleccion([PELICULA])
    await seleccionar()
    await pulsar(casilla('Única'))
    await pulsar(boton('Subir seleccionadas (1)'))
    await act(async () => { fijarVisible(false) })
    await act(async () => { soltar() })
    await act(async () => { fijarVisible(true) })
    expect(document.querySelector('.lote-lista')).toBeNull()
  })

  it('cambiar lo marcado mientras se piden las fichas abre el lote con lo marcado al final', async () => {
    const pendientes: (() => void)[] = []
    vi.mocked(getRequestDetail).mockImplementation(id => new Promise(resolve => {
      pendientes.push(() => resolve(detalle(id)))
    }))
    await paginaConSeleccion([PELICULA, TEMPORADA])
    await seleccionar()
    await pulsar(casilla('Única'))
    await pulsar(casilla('Lost - Temporada 2'))
    await pulsar(boton('Subir seleccionadas (2)'))
    await pulsar(casilla('Única'))
    // Un segundo clic mientras prepara no se pierde ni abre dos: la preparación en marcha sigue lo marcado.
    await pulsar(boton('Subir seleccionadas (1)'))
    while (!document.querySelector('.lote-lista')) {
      await act(async () => { pendientes.shift()?.() })
      if (!pendientes.length) await esperar(() => pendientes.length > 0 || document.querySelector('.lote-lista'))
    }
    expect(titulosLote()).toEqual(['Lost (2016) - Temporada 2'])
  })

  // «Subir» on the row (Gabriel: the list had no upload button). Same wizard and scope as the detail's
  // «Subir a eMuwarez», only on what can be uploaded, and never a second upload of one already started.
  describe('«Subir» on a row', () => {
    const PARCIAL_SERIE = peticion(76, {
      title: 'Lost', category: 'TV', compatibility_status: 'Compatible', readiness_status: 'partially_available',
      library_item_id: 5, req_scope: 'season', req_season: 2, points: 600,
    })
    // By the request's id: the season and the partial row are both «Lost» on the title line.
    const uploadButtonOf = (id: number) => document.querySelector(`a.lib-title-link[href="/requests/${id}"]`)!
      .closest('tr')!.querySelector<HTMLButtonElement>('.pet-upload')
    const abierta = () => JSON.parse(sessionStorage.getItem('emuwarr_asistente') ?? 'null')
    beforeEach(() => {
      POR_ID[76] = PARCIAL_SERIE
      DESTINO[76] = 55
      reiniciarAsistente()
      history.replaceState(null, '', '/requests')
    })
    afterEach(() => { sessionStorage.clear(); history.replaceState(null, '', '/'); reiniciarAsistente(); recordShownSection('') })

    it('only ready rows and the partial ones you have part of offer it, named after the request', async () => {
      await paginaConSeleccion([PELICULA, TEMPORADA, SIN_CASTELLANO, SIN_FILA, PARCIAL, PARCIAL_SERIE])
      expect(uploadButtonOf(70)!.getAttribute('aria-label')).toBe('Subir «Única» a eMuwarez')
      expect(uploadButtonOf(70)!.classList.contains('pet-upload-ready')).toBe(true)
      expect(uploadButtonOf(76)!.classList.contains('pet-upload-partial')).toBe(true)
      expect(uploadButtonOf(76)!.getAttribute('aria-label')).toBe('Subir lo que tienes de «Lost - Temporada 2» a eMuwarez')
      for (const id of [73, 74, 75]) expect(uploadButtonOf(id)).toBeNull()
      // A column of its own, counted by the group headers.
      expect(document.querySelector('th.pet-grupo-th')!.getAttribute('colspan'))
        .toBe(String(document.querySelectorAll('thead th').length))
    })

    it('with «Seleccionar» on, the checkbox is the row\'s action: no «Subir» that would drop what is marked', async () => {
      await paginaConSeleccion([PELICULA, PARCIAL_SERIE])
      expect(document.querySelectorAll('.pet-upload')).toHaveLength(2)
      await seleccionar()
      expect(document.querySelectorAll('.pet-upload')).toHaveLength(0)
      await seleccionar()
      expect(document.querySelectorAll('.pet-upload')).toHaveLength(2)
    })

    it('opens the wizard on the row the request refers to, with its scope, without opening the detail', async () => {
      await paginaConSeleccion([PELICULA, TEMPORADA, PARCIAL_SERIE])
      const fila = uploadButtonOf(71)!.closest('tr')!
      await pulsar(uploadButtonOf(71)!)
      await esperar(() => abierta())
      expect(vi.mocked(getRequestDetail).mock.calls.map(c => c[0])).toEqual([71])
      expect(vi.mocked(getLibraryItem).mock.calls.map(c => c[0])).toEqual([55])
      expect(abierta()).toEqual({ id: 55, requestId: 71, origen: 'requests', preselect: { season: 2, episode: null } })
      expect(fila.classList.contains('row-selected')).toBe(false)
      expect(document.querySelector('.pet-detalle')).toBeNull()
    })

    // The «Subir» link of a request notice on Discord/Telegram.
    it('/requests/<id>?subir=1 opens the wizard for that request, and the address keeps only the request', async () => {
      history.replaceState(null, '', '/requests/71?subir=1')
      vi.mocked(getRequests).mockResolvedValue({ items: [PELICULA, TEMPORADA], total: 2 } as never)
      await montar(<Envoltorio />)
      await esperar(() => abierta())
      expect(abierta()).toEqual({ id: 55, requestId: 71, origen: 'requests', preselect: { season: 2, episode: null } })
      expect(location.search).toBe('')
      expect(document.querySelector('.pet-detalle')).toBeNull()
    })

    it('a link to a request that can no longer be uploaded opens its detail instead', async () => {
      vi.mocked(getReadiness).mockResolvedValue(null as never)
      vi.mocked(getRequestDetail).mockImplementation(async id => ({ ...detalle(id), readiness_status: 'uploading' }) as RequestDetailResponse)
      history.replaceState(null, '', '/requests/70?subir=1')
      vi.mocked(getRequests).mockResolvedValue({ items: [PELICULA], total: 1 } as never)
      await montar(<Envoltorio />)
      await esperar(() => document.querySelector('.pet-detalle'))
      expect(location.pathname + location.search).toBe('/requests/70')
      expect(abierta()).toBeNull()
    })

    it('a partial row opens the same wizard on its season', async () => {
      await paginaConSeleccion([PARCIAL_SERIE])
      await pulsar(uploadButtonOf(76)!)
      await esperar(() => abierta())
      expect(abierta()).toMatchObject({ id: 55, requestId: 76, preselect: { season: 2, episode: null } })
    })

    it('a request whose upload is running offers «Ver la subida», which opens that upload in Subidas', async () => {
      const UPLOADING = peticion(77, lista({ title: 'Ya va', library_item_id: 20, readiness_status: 'uploading' }))
      vi.mocked(getUploads).mockResolvedValue([
        { id: 500, status: 'ready', stage: 'review', request_item_id: 77, library_item_id: 20 },
        { id: 501, status: 'running', request_item_id: 99, library_item_id: 20 },
        { id: 502, status: 'ready', stage: 'queued', request_item_id: 77, library_item_id: 20 },
      ] as never)
      await paginaConSeleccion([PELICULA, UPLOADING])
      const fila = document.querySelector('a.lib-title-link[href="/requests/77"]')!.closest('tr')!
      expect(fila.querySelector('.pet-upload')).toBeNull()
      const ver = fila.querySelector<HTMLButtonElement>('.pet-view-upload')!
      expect(ver.textContent).toBe('Ver la subida')
      expect(ver.getAttribute('aria-label')).toBe('Ver la subida de «Ya va»')
      await pulsar(ver)
      await esperar(() => navegar.mock.calls.length > 0)
      // Only the active uploads are read (and one waiting for its slot), and the one linked to this request opens.
      expect(vi.mocked(getUploads).mock.calls[0][0]?.status?.split(',').sort())
        .toEqual(['preparing', 'queued', 'ready', 'running', 'staging'])
      expect(sessionStorage.getItem('emuwarez_open_upload')).toBe('502')
      expect(navegar).toHaveBeenLastCalledWith('uploads')
      // The click is the button's: the row's detail doesn't open.
      expect(document.querySelector('.pet-detalle')).toBeNull()
    })

    it('«Ver la subida» falls back to the upload of the request\'s library row, and else to Subidas\' list', async () => {
      const UPLOADING = peticion(77, lista({ title: 'Ya va', library_item_id: 20, readiness_status: 'uploading' }))
      vi.mocked(getUploads).mockResolvedValue([{ id: 503, status: 'running', request_item_id: null, library_item_id: 20 }] as never)
      await paginaConSeleccion([UPLOADING])
      const ver = () => document.querySelector<HTMLButtonElement>('.pet-view-upload')!
      await pulsar(ver())
      await esperar(() => navegar.mock.calls.length > 0)
      expect(sessionStorage.getItem('emuwarez_open_upload')).toBe('503')
      sessionStorage.clear()
      navegar.mockClear()
      vi.mocked(getUploads).mockResolvedValue([])
      await pulsar(ver())
      await esperar(() => navegar.mock.calls.length > 0)
      expect(sessionStorage.getItem('emuwarez_open_upload')).toBeNull()
      expect(navegar).toHaveBeenLastCalledWith('uploads')
    })

    it('the notice of a refused «Subir» opens that request with «Abrir ficha»', async () => {
      vi.mocked(getReadiness).mockResolvedValue(null as never)
      await paginaConSeleccion([PELICULA])
      vi.mocked(getRequestDetail).mockImplementation(async id => ({ ...detalle(id), readiness_status: 'uploading' }) as RequestDetailResponse)
      await pulsar(uploadButtonOf(70)!)
      await esperar(() => document.querySelector('.pet-row-notice'))
      await pulsar(boton('Abrir ficha'))
      await esperar(() => document.querySelector('.pet-veredicto'))
      expect(vi.mocked(getRequestDetail).mock.calls.map(c => c[0])).toEqual([70, 70])
      expect(location.pathname).toBe('/requests/70')
      expect(document.querySelector('.pet-row-notice')).toBeNull()
    })

    it('closing the wizard without uploading brings the focus back to the «Subir» that opened it', async () => {
      await paginaConSeleccion([PELICULA, TEMPORADA])
      await pulsar(uploadButtonOf(71)!)
      await esperar(() => abierta())
      // The wizard takes the screen (Peticiones hides), and closing it comes back here.
      await act(async () => { fijarVisible(false) })
      recordShownSection('subir')
      history.replaceState(null, '', '/requests')
      reiniciarAsistente()
      await act(async () => { fijarVisible(true) })
      await esperar(() => document.activeElement === uploadButtonOf(71))
    })

    it('«Volver a la que estaba» on another request\'s «Subir» keeps no place for it: closing the wizard leaves its row alone', async () => {
      await paginaConSeleccion([PELICULA, TEMPORADA])
      await pulsar(uploadButtonOf(71)!)
      await esperar(() => abierta()?.requestId === 71)
      // Back to the list with that upload still in preparation, and «Subir» on another request asks first.
      await act(async () => { fijarVisible(false) })
      recordShownSection('subir')
      history.replaceState(null, '', '/requests')
      await act(async () => { fijarVisible(true) })
      await esperar(() => document.activeElement === uploadButtonOf(71))
      await pulsar(uploadButtonOf(70)!)
      await esperar(() => hasPendingOpening())
      await act(async () => { descartarPendiente(); irAlAsistente() })
      expect(location.pathname.startsWith('/subir')).toBe(true)
      await act(async () => { fijarVisible(false) })
      ;(document.activeElement as HTMLElement | null)?.blur()
      // The wizard it went back to (request 71's) closes without uploading.
      recordShownSection('subir')
      history.replaceState(null, '', '/requests')
      reiniciarAsistente()
      await act(async () => { fijarVisible(true) })
      await act(async () => { await new Promise(r => setTimeout(r, 50)) })
      expect(document.activeElement).not.toBe(uploadButtonOf(70))
    })

    it('«Dejarla y empezar esta» on a detail opened from another detail comes back to the row the list was left on', async () => {
      // jsdom doesn't measure text: a detail's tooltip sizes itself with Range.getClientRects.
      const rects = Range.prototype.getClientRects
      Range.prototype.getClientRects = () => [] as unknown as DOMRectList
      onTestFinished(() => { Range.prototype.getClientRects = rects })
      vi.mocked(getReadiness).mockResolvedValue(null as never)
      await paginaConSeleccion([PELICULA, TEMPORADA])
      await pulsar(uploadButtonOf(71)!)
      await esperar(() => abierta()?.requestId === 71)
      await act(async () => { fijarVisible(false) })
      recordShownSection('subir')
      history.replaceState(null, '', '/requests')
      await act(async () => { fijarVisible(true) })
      await esperar(() => document.activeElement === uploadButtonOf(71))
      // Request 70's detail from the list, then request 72's from it (a notification), and its «Subir a eMuwarez».
      await pulsar(document.querySelector<HTMLElement>('a.lib-title-link[href="/requests/70"]')!)
      await esperar(() => location.pathname === '/requests/70' && document.querySelector('.pet-veredicto'))
      await act(async () => { history.pushState(null, '', '/requests/72'); window.dispatchEvent(new PopStateEvent('popstate')) })
      await esperar(() => vi.mocked(getRequestDetail).mock.calls.some(c => c[0] === 72) && boton('Subir a eMuwarez'))
      await pulsar(boton('Subir a eMuwarez')!)
      await esperar(() => hasPendingOpening())
      await act(async () => { confirmarPendiente() })
      await esperar(() => abierta()?.requestId === 72)
      await act(async () => { fijarVisible(false) })
      ;(document.activeElement as HTMLElement | null)?.blur()
      // That wizard closes without uploading: back to the list, at request 70's title.
      recordShownSection('subir')
      history.replaceState(null, '', '/requests')
      reiniciarAsistente()
      await act(async () => { fijarVisible(true) })
      await esperar(() => document.activeElement === document.querySelector('a.lib-title-link[href="/requests/70"]'))
    })

    it('closing the wizard comes back to the same list: its search, order and place, and the focus on that «Subir»', async () => {
      await paginaConSeleccion([PELICULA, TEMPORADA, PARCIAL_SERIE])
      await escribir(document.querySelector<HTMLInputElement>('input.pet-buscar')!, 'Lost')
      await elegir(document.querySelector<HTMLSelectElement>('select.pet-orden')!, 'points_asc')
      await esperar(() => ultimaLlamada()?.search === 'Lost' && ultimaLlamada()?.sort === 'points_asc'
        && !document.querySelector('a[href="/requests/70"]') && uploadButtonOf(71))
      const lista = document.querySelector<HTMLElement>('.pet-scroll')!
      let alto = 0
      Object.defineProperty(lista, 'scrollTop', { configurable: true, get: () => alto, set: (v: number) => { alto = v } })
      alto = 320
      await pulsar(uploadButtonOf(71)!)
      await esperar(() => abierta())
      await act(async () => { fijarVisible(false) })
      alto = 0
      // The wizard closes without uploading and goes back to Peticiones.
      recordShownSection('subir')
      history.replaceState(null, '', '/requests')
      reiniciarAsistente()
      await act(async () => { fijarVisible(true) })
      await esperar(() => document.activeElement === uploadButtonOf(71))
      expect(document.querySelector<HTMLInputElement>('input.pet-buscar')!.value).toBe('Lost')
      expect(document.querySelector<HTMLSelectElement>('select.pet-orden')!.value).toBe('points_asc')
      expect(ultimaLlamada()).toMatchObject({ search: 'Lost', sort: 'points_asc' })
      expect(alto).toBe(320)
    })

    it('from the wizard on to another section, the list starts afresh as after any other exit', async () => {
      await paginaConSeleccion([PELICULA, TEMPORADA])
      await escribir(document.querySelector<HTMLInputElement>('input.pet-buscar')!, 'Lost')
      await elegir(document.querySelector<HTMLSelectElement>('select.pet-orden')!, 'points_asc')
      await esperar(() => ultimaLlamada()?.search === 'Lost' && uploadButtonOf(71))
      await pulsar(uploadButtonOf(71)!)
      await esperar(() => abierta())
      await act(async () => { fijarVisible(false) })
      // The wizard keeps the list as it was while it is open…
      await act(async () => { history.pushState(null, '', '/subir/55'); window.dispatchEvent(new PopStateEvent('popstate')) })
      expect(document.querySelector<HTMLInputElement>('input.pet-buscar')!.value).toBe('Lost')
      // …but going on to Biblioteca drops it.
      await act(async () => { history.pushState(null, '', '/library'); window.dispatchEvent(new PopStateEvent('popstate')) })
      await esperar(() => document.querySelector<HTMLInputElement>('input.pet-buscar')!.value === '')
      expect(document.querySelector<HTMLSelectElement>('select.pet-orden')!.value).toBe('grupos')
      history.replaceState(null, '', '/requests')
      await act(async () => { fijarVisible(true) })
      await esperar(() => !ultimaLlamada()?.search && ultimaLlamada()?.sort === 'points_desc')
      expect(document.activeElement?.closest('tr')).toBeNull()
    })

    it('from the wizard on to another section by the sidebar (no popstate), the list starts afresh on coming back', async () => {
      await paginaConSeleccion([PELICULA, TEMPORADA])
      await escribir(document.querySelector<HTMLInputElement>('input.pet-buscar')!, 'Lost')
      await esperar(() => ultimaLlamada()?.search === 'Lost' && uploadButtonOf(71))
      await pulsar(uploadButtonOf(71)!)
      await esperar(() => abierta())
      await act(async () => { fijarVisible(false) })
      // AppShell's sidebar: pushState to Biblioteca, then back to Peticiones later; no popstate on the way.
      recordShownSection('library')
      history.replaceState(null, '', '/requests')
      await act(async () => { fijarVisible(true) })
      await esperar(() => document.querySelector<HTMLInputElement>('input.pet-buscar')!.value === '')
      expect(document.activeElement?.closest('tr')).toBeNull()
    })

    it('a refused «Subir»: the notice floats over the list, takes the focus on «Abrir ficha», and closing it goes back', async () => {
      await paginaConSeleccion([PELICULA, TEMPORADA])
      vi.mocked(getRequestDetail).mockImplementation(async id => ({ ...detalle(id), readiness_status: 'uploading' }) as RequestDetailResponse)
      await pulsar(uploadButtonOf(70)!)
      const notice = await esperar(() => document.querySelector('.pet-row-notice'))
      // Inside the list's section, not above it: the rows don't move when it appears (peticiones.css floats it).
      expect(notice.parentElement!.classList.contains('pet-seccion')).toBe(true)
      const css = readFileSync('src/styles/peticiones.css', 'utf8') as string
      const regla = css.slice(css.indexOf('\n.pet-row-notice {'))
      expect(regla.slice(0, regla.indexOf('}'))).toMatch(/position:\s*absolute/)
      expect(css).toMatch(/\.pet-row-notice-actions \.btn \{\s*min-height:\s*32px;/)
      // It says what happened; the button carries the way forward.
      expect(notice.textContent).toContain('«Única» ya no se puede subir desde la lista (su subida ya empezó o cambió su estado).')
      expect(notice.textContent).not.toContain('abre su ficha')
      await esperar(() => document.activeElement === boton('Abrir ficha'))
      await pulsar(boton('Cerrar aviso'))
      expect(document.querySelector('.pet-row-notice')).toBeNull()
      expect(document.activeElement?.closest('tr')?.getAttribute('data-request-id')).toBe('70')
    })

    it('after an upload was queued from the wizard, coming back leaves the focus alone', async () => {
      await paginaConSeleccion([PELICULA, TEMPORADA])
      await pulsar(uploadButtonOf(71)!)
      await esperar(() => abierta())
      await act(async () => { fijarVisible(false) })
      await act(async () => { avisarSubidaEncolada() })
      history.replaceState(null, '', '/requests')
      await act(async () => { fijarVisible(true) })
      await act(async () => { await new Promise(r => setTimeout(r, 50)) })
      expect(document.activeElement?.closest('tr')).toBeNull()
    })

    it('a «Subir» whose library row is gone says so instead of doing nothing', async () => {
      await paginaConSeleccion([PELICULA])
      vi.mocked(getLibraryItem).mockRejectedValueOnce(new ApiClientError('No existe.', 404, null))
      await pulsar(uploadButtonOf(70)!)
      const notice = await esperar(() => document.querySelector('.pet-row-notice'))
      expect(notice.textContent).toContain('No se pudo abrir «Única»: puede que ya no esté en la biblioteca')
      expect(abierta()).toBeNull()
      expect(location.pathname.startsWith('/requests')).toBe(true)
    })

    it('a read that fails for another reason (the library row or the request) only asks to try again', async () => {
      await paginaConSeleccion([PELICULA])
      vi.mocked(getLibraryItem).mockRejectedValueOnce(new ApiClientError('Ocupado.', 503, null))
      await pulsar(uploadButtonOf(70)!)
      await esperar(() => document.querySelector('.pet-row-notice')?.textContent?.includes('No se pudo abrir «Única». Prueba de nuevo.'))
      await pulsar(boton('Cerrar aviso'))
      vi.mocked(getRequestDetail).mockRejectedValueOnce(new ApiClientError('Ocupado.', 503, null))
      await pulsar(uploadButtonOf(70)!)
      await esperar(() => document.querySelector('.pet-row-notice')?.textContent?.includes('No se pudo abrir «Única». Prueba de nuevo.'))
      expect(abierta()).toBeNull()
    })

    it('a request opened while its row\'s «Subir» was reading stays open: the wizard doesn\'t take over', async () => {
      await paginaConSeleccion([PELICULA, TEMPORADA])
      // Held on the request's read…
      let deliver: (d: RequestDetailResponse) => void = () => {}
      vi.mocked(getRequestDetail).mockReturnValueOnce(new Promise(r => { deliver = r }))
      await pulsar(uploadButtonOf(70)!)
      await pulsar(document.querySelector<HTMLElement>('a.lib-title-link[href="/requests/71"]')!)
      await esperar(() => document.querySelector('.pet-veredicto'))
      await act(async () => { deliver(detalle(70)) })
      await act(async () => { await new Promise(r => setTimeout(r, 20)) })
      expect(getLibraryItem).not.toHaveBeenCalled()
      expect(abierta()).toBeNull()
      expect(document.querySelector('.pet-veredicto')).not.toBeNull()
      expect(location.pathname).toBe('/requests/71')
    })

    it('…and so does one opened while the library row was read, after the request\'s read passed', async () => {
      await paginaConSeleccion([PELICULA, TEMPORADA])
      let deliver: (d: LibraryItemResponse) => void = () => {}
      vi.mocked(getLibraryItem).mockReturnValueOnce(new Promise(r => { deliver = r }))
      await pulsar(uploadButtonOf(70)!)
      await esperar(() => vi.mocked(getLibraryItem).mock.calls.length > 0)
      await pulsar(document.querySelector<HTMLElement>('a.lib-title-link[href="/requests/71"]')!)
      await esperar(() => document.querySelector('.pet-veredicto'))
      await act(async () => { deliver({ id: 55, title: 'Única' } as LibraryItemResponse) })
      await act(async () => { await new Promise(r => setTimeout(r, 20)) })
      expect(abierta()).toBeNull()
      expect(document.querySelector('.pet-veredicto')).not.toBeNull()
      expect(document.querySelector('.pet-row-notice')).toBeNull()
    })

    it('«Ver la subida» ignores another tracker\'s upload linked to the request, clears a stale pick, and stays if you left', async () => {
      const UPLOADING = peticion(77, lista({ title: 'Ya va', library_item_id: 20, readiness_status: 'uploading' }))
      vi.mocked(getUploads).mockResolvedValue([{ id: 504, status: 'running', request_item_id: 77, library_item_id: 20, tracker: 'nobs' }] as never)
      await paginaConSeleccion([UPLOADING])
      sessionStorage.setItem('emuwarez_open_upload', '999')
      const ver = () => document.querySelector<HTMLButtonElement>('.pet-view-upload')!
      await pulsar(ver())
      await esperar(() => navegar.mock.calls.length > 0)
      expect(sessionStorage.getItem('emuwarez_open_upload')).toBeNull()

      navegar.mockClear()
      let deliver: (j: never) => void = () => {}
      vi.mocked(getUploads).mockReturnValueOnce(new Promise(r => { deliver = r }))
      await pulsar(ver())
      history.pushState(null, '', '/library')
      await act(async () => { deliver([] as never) })
      await act(async () => { await new Promise(r => setTimeout(r, 20)) })
      expect(navegar).not.toHaveBeenCalled()
    })

    it('one whose upload started since the list loaded opens nothing: it says so and the list reloads', async () => {
      await paginaConSeleccion([PELICULA])
      vi.mocked(getRequestDetail).mockImplementation(async id => ({ ...detalle(id), readiness_status: 'uploading' }) as RequestDetailResponse)
      const requestCalls = vi.mocked(getRequests).mock.calls.length
      await pulsar(uploadButtonOf(70)!)
      await esperar(() => document.querySelector('.pet-row-notice'))
      expect(document.querySelector('.pet-row-notice')!.textContent)
        .toContain('«Única» ya no se puede subir desde la lista')
      expect(getLibraryItem).not.toHaveBeenCalled()
      expect(abierta()).toBeNull()
      await esperar(() => vi.mocked(getRequests).mock.calls.length > requestCalls)
    })
  })
})

describe('Peticiones: focus and place across the detail', () => {
  // jsdom keeps no scroll position: a stored one, so the list's place can be checked. And it measures no text: the
  // tooltip a focused title opens asks for its lines.
  const original = Object.getOwnPropertyDescriptor(Element.prototype, 'scrollTop')!
  const noClientRects = !Range.prototype.getClientRects
  beforeEach(() => {
    if (noClientRects) Range.prototype.getClientRects = () => [] as unknown as DOMRectList
    Object.defineProperty(Element.prototype, 'scrollTop', {
      configurable: true,
      get(this: { _st?: number }) { return this._st ?? 0 },
      set(this: { _st?: number }, v: number) { this._st = v },
    })
    vi.mocked(getRequestDetail).mockImplementation(async id => ({ ...DATOS.find(d => d.id === id)!, match: null }) as RequestDetailResponse)
    vi.mocked(getReadiness).mockResolvedValue(null as never)
    history.replaceState(null, '', '/requests')
  })
  afterEach(() => {
    if (noClientRects) delete (Range.prototype as { getClientRects?: unknown }).getClientRects
    Object.defineProperty(Element.prototype, 'scrollTop', original)
    history.replaceState(null, '', '/')
  })
  const titulo = (id: number) => document.querySelector<HTMLAnchorElement>(`a.lib-title-link[href="/requests/${id}"]`)

  it('opening a request focuses its title; «Volver a Peticiones» puts the list back where it was, focus on the row', async () => {
    await pagina()
    document.querySelector<HTMLElement>('.pet-scroll')!.scrollTop = 240
    // A click anywhere on the row, not only on its title.
    await pulsar(titulo(3)!.closest('tr')!.querySelector('.pet-col-asked')!)
    await esperar(() => document.querySelector('.pet-detalle'))
    expect(document.activeElement).toBe(document.querySelector('h1.pet-detail-title'))
    expect(document.activeElement?.textContent).toBe('Petición 3')
    await pulsar(boton('Volver a Peticiones'))
    await esperar(() => document.activeElement === titulo(3))
    expect(document.querySelector<HTMLElement>('.pet-scroll')!.scrollTop).toBe(240)
  })

  it('a request opened by its address goes back to its row: the focus on its title', async () => {
    history.replaceState(null, '', '/requests/5')
    await montar(
      <SyncContext.Provider value={{
        requestsSyncing: false, requestsStatus: null, startRequestsSync: vi.fn(), lastInvalidatedAt: 0, isAnySyncing: false,
      } as never}>
        <SeccionVisible visible><RequestsPage /></SeccionVisible>
      </SyncContext.Provider>,
    )
    await esperar(() => document.querySelector('.pet-detalle'))
    expect(document.querySelector('.pet-scroll')).toBeNull()
    await pulsar(boton('Volver a Peticiones'))
    await esperar(() => document.activeElement === titulo(5))
  })

  it('one in a folded group goes back to that group\'s header, which shows it', async () => {
    localStorage.setItem('emuwarez_pet_grupos_plegados', JSON.stringify(['cerrada']))
    onTestFinished(() => localStorage.removeItem('emuwarez_pet_grupos_plegados'))
    history.replaceState(null, '', '/requests/5')
    await montar(
      <SyncContext.Provider value={{
        requestsSyncing: false, requestsStatus: null, startRequestsSync: vi.fn(), lastInvalidatedAt: 0, isAnySyncing: false,
      } as never}>
        <SeccionVisible visible><RequestsPage /></SeccionVisible>
      </SyncContext.Provider>,
    )
    await esperar(() => document.querySelector('.pet-detalle'))
    await pulsar(boton('Volver a Peticiones'))
    await esperar(() => document.activeElement === document.querySelector('#pet-grupo-cerrada .pet-grupo-boton'))
  })

  it('Back does the same', async () => {
    await pagina()
    document.querySelector<HTMLElement>('.pet-scroll')!.scrollTop = 180
    await pulsar(titulo(4)!)
    await esperar(() => document.querySelector('.pet-detalle'))
    expect(location.pathname).toBe('/requests/4')
    await act(async () => {
      history.replaceState(null, '', '/requests')
      window.dispatchEvent(new PopStateEvent('popstate'))
    })
    await esperar(() => document.activeElement === titulo(4))
    expect(document.querySelector<HTMLElement>('.pet-scroll')!.scrollTop).toBe(180)
  })

  it('the bell opens a request with Peticiones already mounted: by its address', async () => {
    await pagina()
    await act(async () => {
      history.pushState(null, '', '/requests/4')
      window.dispatchEvent(new PopStateEvent('popstate'))
    })
    await esperar(() => document.querySelector('.pet-detalle'))
    expect(location.pathname).toBe('/requests/4')
  })
})

describe('Peticiones: lo que se recarga sola tras una sincronización', () => {
  let invalidar: () => void = () => {}
  function ConMarca() {
    const [marca, setMarca] = useState(0)
    invalidar = () => setMarca(m => m + 1)
    return (
      <SyncContext.Provider value={{
        requestsSyncing: false, requestsStatus: null, startRequestsSync: vi.fn(), lastInvalidatedAt: marca, isAnySyncing: false,
      } as never}>
        <SeccionVisible visible><RequestsPage /></SeccionVisible>
      </SyncContext.Provider>
    )
  }
  afterEach(() => { sessionStorage.clear(); history.replaceState(null, '', '/') })

  it('una recarga en segundo plano que falla deja la tabla que ya se veía', async () => {
    await montar(<ConMarca />)
    await esperar(() => document.querySelector('table.data-table tbody tr'))
    vi.mocked(getRequests).mockRejectedValue(new Error('503'))
    const antes = vi.mocked(getRequests).mock.calls.length
    await act(async () => { invalidar() })
    await esperar(() => vi.mocked(getRequests).mock.calls.length > antes)
    await esperar(() => !document.querySelector('.pet-cargando'))
    expect(document.querySelector('table.data-table tbody tr')).not.toBeNull()
    expect(texto()).not.toContain('503')
  })

  it('la ficha abierta se vuelve a pedir y enseña lo de después de la sincronización', async () => {
    vi.mocked(getReadiness).mockResolvedValue(null as never)
    vi.mocked(getRequestDetail).mockResolvedValue({
      ...DATOS[1], match: { status: 'Compatible', library_item_id: 40, library_target_id: 41 },
    } as unknown as RequestDetailResponse)
    await montar(<ConMarca />)
    await esperar(() => document.querySelector('table.data-table tbody tr'))
    await pulsar([...document.querySelectorAll('tr.clickable .lib-title-link')].find(t => t.textContent === 'Petición 2'))
    await esperar(() => document.querySelector('.pet-veredicto'))
    vi.mocked(getRequestDetail).mockResolvedValue({
      ...DATOS[1], title: 'Petición 2 al día', match: { status: 'Compatible', library_item_id: 40, library_target_id: 41 },
    } as unknown as RequestDetailResponse)
    await act(async () => { invalidar() })
    await esperar(() => texto().includes('Petición 2 al día'))
    expect(vi.mocked(getRequestDetail).mock.calls.map(c => c[0])).toEqual([2, 2])
    expect(getReadiness).toHaveBeenCalledTimes(2)
  })

  it('si la recarga silenciosa tira la de un filtro nuevo y falla, el error se ve', async () => {
    await montar(<ConMarca />)
    await esperar(() => document.querySelector('table.data-table tbody tr'))
    vi.mocked(getRequests)
      .mockImplementationOnce(() => new Promise(() => {}))
      .mockRejectedValueOnce(new Error('503'))
    await elegir(document.querySelector('select.form-select') as HTMLSelectElement, 'created_desc')
    await act(async () => { invalidar() })
    await esperar(() => texto().includes('503'))
  })

  it('dos recargas de la ficha que responden al revés: se queda la más nueva', async () => {
    const detalle = (title: string) => ({
      ...DATOS[1], title, match: { status: 'Compatible', library_item_id: 40, library_target_id: 41 },
    }) as unknown as RequestDetailResponse
    vi.mocked(getReadiness).mockResolvedValue(null as never)
    vi.mocked(getRequestDetail).mockResolvedValue(detalle('Petición 2'))
    await montar(<ConMarca />)
    await esperar(() => document.querySelector('table.data-table tbody tr'))
    await pulsar([...document.querySelectorAll('tr.clickable .lib-title-link')].find(t => t.textContent === 'Petición 2'))
    await esperar(() => document.querySelector('.pet-veredicto'))
    let soltarVieja: () => void = () => {}
    vi.mocked(getRequestDetail)
      .mockImplementationOnce(() => new Promise(r => { soltarVieja = () => r(detalle('Petición 2 vieja')) }))
      .mockResolvedValueOnce(detalle('Petición 2 nueva'))
    await act(async () => { invalidar() })
    await act(async () => { invalidar() })
    await esperar(() => texto().includes('Petición 2 nueva'))
    await act(async () => { soltarVieja() })
    await act(async () => { await new Promise(r => setTimeout(r, 20)) })
    expect(texto()).toContain('Petición 2 nueva')
    expect(texto()).not.toContain('Petición 2 vieja')
  })

  it('una recarga que falla mientras se abre la ficha no la deja sin abrir', async () => {
    vi.mocked(getReadiness).mockResolvedValue(null as never)
    let abrirla: () => void = () => {}
    vi.mocked(getRequestDetail)
      .mockImplementationOnce(() => new Promise(r => {
        abrirla = () => r({ ...DATOS[1], match: { status: 'Compatible', library_item_id: 40, library_target_id: 41 } } as never)
      }))
      .mockRejectedValueOnce(new Error('503'))
    await montar(<ConMarca />)
    await esperar(() => document.querySelector('table.data-table tbody tr'))
    await pulsar([...document.querySelectorAll('tr.clickable .lib-title-link')].find(t => t.textContent === 'Petición 2'))
    await act(async () => { invalidar() })
    await act(async () => { await new Promise(r => setTimeout(r, 20)) })
    await act(async () => { abrirla() })
    await esperar(() => document.querySelector('.pet-veredicto'))
  })
})
