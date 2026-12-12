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
}))
vi.mock('../../api/nomenclature', () => ({ getNomenclatureFields: vi.fn(), previewNomenclatureFields: vi.fn() }))
vi.mock('../../api/settings', () => ({ fetchSettings: vi.fn() }))
vi.mock('../../api/eventos', () => ({ seguirProgreso: vi.fn(() => () => {}) }))

import { getRequestDetail, getRequests } from '../../api/requests'
import { getReadiness } from '../../api/requestReadiness'
import { getInstances } from '../../api/instances'
import { getEmuComparisons, getLibraryItem } from '../../api/library'
import { getNomenclatureFields } from '../../api/nomenclature'
import { fetchSettings } from '../../api/settings'
import { queueLote, runUploadChecks } from '../../api/uploads'
import { SeccionVisible } from '../../context/SeccionVisible'
import { SyncContext } from '../../context/SyncContext'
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
    expect(cabeceras()).toContain('Votos')
    expect(cabeceras()).toContain('Comentarios')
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

describe('Peticiones: the title cell', () => {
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
      ...POR_ID[id], id, library_item_id: null, compatibility_status: null,
      match: { library_item_id: POR_ID[id]?.library_item_id ?? 5, library_target_id: DESTINO[id] ?? null },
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
