// @vitest-environment jsdom
/**
 * Biblioteca y «Subir por lotes»: el botón «Seleccionar» pone casillas en películas y series, lo marcado sobrevive a
 * filtrar, a aplicar una vista guardada y a cambiar de vista, la barra dice cuántas esconde el filtro, «Subir por
 * lotes» abre el modal con lo marcado, y salir de la sección lo limpia todo.
 */
// The app's tsconfig has no Node types; the tests run in Node under Vitest (as in themeTokens.test.ts).
// @ts-expect-error -- see above
import { readFileSync } from 'node:fs'
import { useState } from 'react'
import { act, StrictMode } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('../../api/library', () => ({
  getLibrary: vi.fn(), getLibraryFilterOptions: vi.fn(async () => ({})), getLibraryItem: vi.fn(async () => ({})),
  TOP_LEVEL_PARENT_FILTER: 0, identificarSugeridas: vi.fn(), getTmdbCandidatos: vi.fn(), identificarTmdb: vi.fn(),
  getEmuComparison: vi.fn(() => new Promise(() => {})),
}))
vi.mock('../../api/instances', () => ({ getInstances: vi.fn(async () => []) }))
// The Ideas tab has its own tests (IdeasView.test.tsx): here only how Biblioteca shows it and follows its address.
vi.mock('../../components/IdeasView', async () => {
  const { useState: useLocalState } = await vi.importActual<typeof import('react')>('react')
  return {
    // A tick count stands for its own state (kind, search, ticks): it must outlive a detail opened from it.
    IdeasView: function IdeasViewMock(p: { onOpenDetail: (id: number) => void }) {
      const [ticks, setTicks] = useLocalState(0)
      return (
        <div data-testid="ideas">
          <button type="button" onClick={() => p.onOpenDetail(2)}>Abrir Alien</button>
          <button type="button" onClick={() => setTicks(n => n + 1)}>{`Marcadas ${ticks}`}</button>
        </div>
      )
    },
  }
})
vi.mock('../../api/settings', () => ({ fetchSettings: vi.fn(async () => ({ upload_max_concurrent: 1 })) }))
vi.mock('../../api/uploads', async original => ({
  ...await original<typeof import('../../api/uploads')>(),
  fetchTrackersParaSubir: vi.fn(async () => [{ id: 'emu', nombre: 'eMuwarez' }]),
}))

import { getLibrary, getLibraryFilterOptions, getLibraryItem, getTmdbCandidatos, identificarSugeridas, identificarTmdb } from '../../api/library'
import { fetchTrackersParaSubir } from '../../api/uploads'
import { SeccionVisible } from '../../context/SeccionVisible'
import { SyncContext } from '../../context/SyncContext'
import type { LibraryItemResponse } from '../../types/api'
import { boton, desmontar, escribir, esperar, montar, pulsar, texto } from '../../components/__tests__/dom'
import { LibraryPage } from '../LibraryPage'

const item = (id: number, title: string, extra: Partial<LibraryItemResponse> = {}) => ({
  id, item_type: 'movie', title, year: 2021, local_status: 'Disponible', has_spanish_ok: 1, parent_id: null,
  ...extra,
}) as LibraryItemResponse

const DUNE = item(1, 'Dune')
const ALIEN = item(2, 'Alien')
const SERIE = item(3, 'Serie', { item_type: 'series' })

const SYNC = {
  lastInvalidatedAt: 0, libSyncing: false, startLibrarySync: vi.fn(), isAnySyncing: false,
  catalogSyncing: false, catalogStatus: null, startCatalogSync: vi.fn(),
}

let fijarVisible: (v: boolean) => void = () => {}
function Envoltorio() {
  const [visible, setVisible] = useState(true)
  fijarVisible = setVisible
  return (
    <SyncContext.Provider value={SYNC as never}>
      <SeccionVisible visible={visible}><LibraryPage onNavigate={vi.fn()} /></SeccionVisible>
    </SyncContext.Provider>
  )
}

const casilla = (titulo: string) => document.querySelector<HTMLInputElement>(`input[aria-label="Seleccionar «${titulo}»"]`)
const barra = () => document.querySelector('.lote-barra')

async function pagina(vista: 'list' | 'grid' = 'list') {
  localStorage.setItem('emuwarez_uploadrr_library_view', vista)
  await montar(<Envoltorio />)
  await esperar(() => texto().includes('Alien'))
}

beforeEach(() => {
  // Con búsqueda, solo lo que la cumple; sin ella, todo.
  vi.mocked(getLibrary).mockImplementation(async q => {
    const todos = [DUNE, ALIEN, SERIE]
    const items = q?.search ? todos.filter(i => i.title.toLowerCase().includes(String(q.search).toLowerCase())) : todos
    return { items, total: items.length, archivos: 2 } as never
  })
})
afterEach(async () => {
  await desmontar()
  vi.clearAllMocks()
  localStorage.clear()
})

describe('Seleccionar en Biblioteca', () => {
  it('lo que no tiene castellano no se marca; con otro tracker con clave sí: los idiomas los mira el lote', async () => {
    vi.mocked(getLibrary).mockResolvedValue({ items: [DUNE, ALIEN, item(4, 'Catalana', { has_spanish_ok: 0 })], total: 3 } as never)
    await pagina()
    await pulsar(boton('Seleccionar'))
    expect(casilla('Catalana')!.disabled).toBe(true)
    await desmontar()

    vi.mocked(fetchTrackersParaSubir).mockResolvedValueOnce([{ id: 'emu', nombre: 'eMuwarez' }, { id: 'mnv', nombre: 'Milnueve' }])
    await pagina()
    await pulsar(boton('Seleccionar'))
    await esperar(() => casilla('Catalana') && !casilla('Catalana')!.disabled)
    expect(casilla('Dune')!.disabled).toBe(false)
  })

  it('una clave añadida en Ajustes se nota al volver, sin recargar', async () => {
    vi.mocked(getLibrary).mockResolvedValue({ items: [DUNE, ALIEN, item(4, 'Catalana', { has_spanish_ok: 0 })], total: 3 } as never)
    await pagina()
    await pulsar(boton('Seleccionar'))
    expect(casilla('Catalana')!.disabled).toBe(true)

    vi.mocked(fetchTrackersParaSubir).mockResolvedValueOnce([{ id: 'emu', nombre: 'eMuwarez' }, { id: 'mnv', nombre: 'Milnueve' }])
    await act(async () => fijarVisible(false))
    await act(async () => fijarVisible(true))
    if (!casilla('Catalana')) await pulsar(boton('Seleccionar'))
    await esperar(() => casilla('Catalana') && !casilla('Catalana')!.disabled)
  })

  it('sin el modo selección no hay casillas ni barra; con él, en películas y series', async () => {
    await pagina()
    expect(casilla('Dune')).toBeNull()
    expect(barra()).toBeNull()
    await pulsar(boton('Seleccionar'))
    expect(casilla('Dune')).not.toBeNull()
    expect(casilla('Alien')).not.toBeNull()
    expect(casilla('Serie')).not.toBeNull()
    expect(barra()!.textContent).toContain('Marca las películas, series o temporadas que quieras subir juntas')
  })

  it('lo marcado sobrevive a filtrar, a una vista guardada y a cambiar de vista', async () => {
    localStorage.setItem('emuwarez_uploadrr_library_views', JSON.stringify([
      { id: 'v1', nombre: 'Solo Alien', filtros: { search: 'ali' } },
    ]))
    await pagina()
    await pulsar(boton('Seleccionar'))
    await pulsar(casilla('Dune')!)
    expect(barra()!.textContent).toContain('1 seleccionada')

    // La vista guardada filtra: Dune ya no se ve, pero sigue marcada.
    await pulsar(boton('Solo Alien'))
    await esperar(() => !texto().includes('Dune'))
    expect(barra()!.textContent).toContain('1 seleccionada (1 oculta por el filtro)')

    // En pósters también se marca, y la cuenta sigue.
    await pulsar(document.querySelector('button[aria-label="Vista de pósters"]')!)
    await pulsar(await esperar(() => casilla('Alien')))
    expect(casilla('Alien')!.checked).toBe(true)
    expect(barra()!.textContent).toContain('2 seleccionadas (1 oculta por el filtro)')

    // «Subir por lotes» abre el modal con las dos, en el orden en que se marcaron.
    await pulsar(boton('Subir por lotes'))
    const dialogo = document.querySelector('[role="dialog"]')!
    expect(dialogo.textContent).toContain('Subir por lotes')
    expect([...dialogo.querySelectorAll('.lote-fila-titulo')].map(e => e.textContent)).toEqual(['Dune (2021)', 'Alien (2021)'])
  })

  it('una serie marcada entra en el modal como sus temporadas', async () => {
    vi.mocked(getLibrary).mockImplementation(async q => {
      if (q?.parent_id === 3) {
        const temporadas = [1, 2].map(n => item(30 + n, `Serie - Temporada ${n}`, {
          item_type: 'season', parent_id: 3, season_number: n, resolution: '1080p', video_codec: 'x264',
        }))
        return { items: temporadas, total: 2 } as never
      }
      return { items: [DUNE, ALIEN, SERIE], total: 3, archivos: 2 } as never
    })
    await pagina()
    await pulsar(boton('Seleccionar'))
    await pulsar(casilla('Serie')!)
    await pulsar(casilla('Dune')!)
    await pulsar(boton('Subir por lotes'))
    const dialogo = document.querySelector('[role="dialog"]')!
    await esperar(() => dialogo.querySelectorAll('.lote-fila-titulo').length === 3)
    expect([...dialogo.querySelectorAll('.lote-fila-titulo')].map(e => e.textContent))
      .toEqual(['Serie (2021) - Temporada 1', 'Serie (2021) - Temporada 2', 'Dune (2021)'])
    expect(getLibrary).toHaveBeenCalledWith({ parent_id: 3, type: 'season', limit: 500 })
  })

  it('una temporada se marca desde su serie desplegada, y no cuenta como oculta por el filtro', async () => {
    vi.mocked(getLibrary).mockImplementation(async q => (q?.parent_id === 3
      ? { items: [item(31, 'Serie - Temporada 1', { item_type: 'season', parent_id: 3, season_number: 1 })], total: 1 }
      : { items: [DUNE, ALIEN, SERIE], total: 3, archivos: 2 }) as never)
    await pagina()
    await pulsar(boton('Seleccionar'))
    const filaSerie = [...document.querySelectorAll('tr.bib-fila')].find(tr => tr.textContent?.includes('Serie'))!
    await pulsar(filaSerie)
    await pulsar(await esperar(() => casilla('Serie - Temporada 1')))
    expect(casilla('Serie - Temporada 1')!.checked).toBe(true)
    expect(barra()!.textContent).toContain('1 seleccionada')
    expect(barra()!.textContent).not.toContain('oculta')
  })

  it('«Limpiar» desmarca todo y apagar «Seleccionar» también', async () => {
    await pagina()
    await pulsar(boton('Seleccionar'))
    await pulsar(casilla('Dune')!)
    await pulsar(boton('Limpiar'))
    expect(casilla('Dune')!.checked).toBe(false)
    await pulsar(casilla('Alien')!)
    await pulsar(boton('Seleccionar'))
    expect(barra()).toBeNull()
    await pulsar(boton('Seleccionar'))
    expect(casilla('Alien')!.checked).toBe(false)
  })

  it('salir de Biblioteca limpia la selección y quita el modo', async () => {
    await pagina()
    await pulsar(boton('Seleccionar'))
    await pulsar(casilla('Dune')!)
    await act(async () => { fijarVisible(false) })
    await act(async () => { fijarVisible(true) })
    expect(barra()).toBeNull()
    await pulsar(boton('Seleccionar'))
    expect(casilla('Dune')!.checked).toBe(false)
    expect(barra()!.textContent).not.toContain('seleccionada')
  })
})

describe('Columnas de la lista', () => {
  const cabeceras = () => [...document.querySelectorAll('thead th')]
  // Each header cell stacks the filters of its cells' top line over those of the bottom line.
  const lineas = (th: Element) => [...th.querySelectorAll('.bib-cab-linea')]
    .map(l => [...l.querySelectorAll('.hf-trigger, .bib-cab-nombre')].map(e => e.textContent?.replace(/[▾▼▲]/g, '').trim()))

  it('agrupa los datos en pocas columnas de dos líneas, y la cabecera de cada una nombra sus dos líneas con sus filtros', async () => {
    await pagina()
    expect(cabeceras()).toHaveLength(6)
    expect(lineas(cabeceras()[0])).toEqual([['Título'], ['Tipo']])
    // Tamaño's sort also sits on Calidad's second line, for the narrow windows that fold the size in there (CSS).
    expect(lineas(cabeceras()[1])).toEqual([['Resolución', 'Source'], ['Grupo', 'Proveedor', 'Tamaño']])
    expect(lineas(cabeceras()[2])).toEqual([['Estado'], ['Origen']])
    expect(lineas(cabeceras()[3])).toEqual([['Español', 'eMuwarez'], ['Petición']])
    expect(cabeceras()[4].textContent).toContain('Tamaño')
    expect(cabeceras()[5].textContent).toBe('Acciones')
    // Every filter that had its own column keeps its own trigger (plus Tamaño's sort, twice).
    expect(document.querySelectorAll('thead .hf-trigger')).toHaveLength(12)
    expect(document.querySelectorAll('tr.bib-fila')[0].querySelectorAll(':scope > td')).toHaveLength(cabeceras().length)
  })

  it('cada cabecera agrupada se nombra por su columna, no por la lista de sus filtros; el orden de Calidad dice qué ordena', async () => {
    await pagina()
    expect(cabeceras().map(th => th.getAttribute('aria-label'))).toEqual(['Título', 'Calidad', 'Estado', 'eMuwarez', null, null])
    expect(cabeceras()[1].querySelector('.bib-orden-en-calidad')!.getAttribute('aria-label')).toBe('Ordenar por tamaño')
  })

  it('las reglas de ancho siguen al ancho de la lista, no al de la ventana, y la constante de LibraryPage es la de la CSS', () => {
    const css = readFileSync('src/styles/biblioteca.css', 'utf8')
    expect(css).toMatch(/\.activity-section:is\(\.bib-bloque-lista, \.hijos-caja\) \{ container: bib-lista \/ inline-size; \}/)
    // The fold (Tamaño into Calidad, no thumbnail) and the card layout, each a container rule.
    const plegada = css.match(/@container bib-lista \(max-width: (\d+)px\) \{\s*\.data-table\.bib-tabla td \{ padding-left: 5px/)
    expect(plegada).not.toBeNull()
    const pagina = readFileSync('src/pages/LibraryPage.tsx', 'utf8')
    expect(pagina.match(/const FOLDED_LIST_PX = (\d+)/)?.[1]).toBe(plegada![1])
    expect(css).toMatch(/@container bib-lista \(max-width: \d+px\) \{\s*\.data-table\.bib-tabla,/)
    // No viewport rule decides the table's columns any more.
    expect(css).not.toMatch(/@media \(max-width: \d+px\) \{[^}]*bib-tabla[^}]*nth-child/)
  })

  it('el menú de Grupo se abre desde su propio filtro, en la segunda línea de Calidad', async () => {
    await pagina()
    const grupo = [...cabeceras()[1].querySelectorAll('.hf-trigger')].find(b => b.textContent?.includes('Grupo'))!
    await pulsar(grupo)
    expect(document.body.textContent).toContain('Desmarcar todo')
  })
})

describe('Línea de filtros', () => {
  // jsdom doesn't measure text: a filter's tooltip (shown when its menu hands the focus back) sizes itself with this.
  beforeEach(() => {
    if (!Range.prototype.getClientRects) Range.prototype.getClientRects = () => [] as unknown as DOMRectList
  })
  const chips = () => [...document.querySelectorAll('.bib-chip')].map(c => c.querySelector('.bib-chip-texto')!.textContent)

  it('cada filtro de columna puesto sale con su valor y su ✕, en las dos vistas, y «Quitar filtros» con varios', async () => {
    vi.mocked(getLibraryFilterOptions).mockResolvedValue({ emu_states: ['candidate', 'present'], statuses: ['Disponible', 'Faltante'] } as never)
    await pagina()
    expect(document.querySelector('.bib-filtros-activos')).toBeNull()
    const elegir = async (columna: string, opcion: string) => {
      await pulsar(document.querySelector(`button.hf-trigger[aria-label="Filtrar ${columna}"]`)!)
      const op = [...document.querySelectorAll('[role="dialog"] label.hf-check')].find(l => l.textContent?.trim() === opcion)
      await pulsar(op?.querySelector('input') ?? undefined)
    }
    await elegir('eMuwarez', 'No')
    await esperar(() => chips().length === 1)
    expect(chips()).toEqual(['eMuwarez: No'])
    expect(boton('Quitar filtros')).toBeUndefined()
    await elegir('Estado', 'Faltante')
    await esperar(() => chips().length === 2)
    expect(boton('Quitar filtros')).toBeDefined()
    // The posters have no header: the line is where a filter set in the list stays visible.
    await pulsar(document.querySelector('button[aria-label="Vista de pósters"]')!)
    expect(chips()).toEqual(['Estado: Faltante', 'eMuwarez: No'])
    await pulsar(document.querySelector('button[aria-label="Quitar el filtro Estado"]')!)
    await esperar(() => chips().length === 1)
    expect(chips()).toEqual(['eMuwarez: No'])
    await pulsar(document.querySelector('button[aria-label="Quitar el filtro eMuwarez"]')!)
    await esperar(() => !document.querySelector('.bib-filtros-activos'))
  })

  it('al quitar un filtro el foco pasa al ✕ del siguiente, si no al del anterior, y sin ninguno al buscador', async () => {
    vi.mocked(getLibraryFilterOptions).mockResolvedValue({ emu_states: ['candidate', 'present'], statuses: ['Disponible', 'Faltante'] } as never)
    await pagina()
    // Its menu stays open after a pick (jsdom has no click outside): it is opened only once.
    const opcion = (texto: string) => [...document.querySelectorAll('[role="dialog"] label.hf-check')].find(l => l.textContent?.trim() === texto)
    const elegir = async (columna: string, texto: string) => {
      if (!opcion(texto)) await pulsar(document.querySelector(`button.hf-trigger[aria-label="Filtrar ${columna}"]`)!)
      await pulsar(opcion(texto)?.querySelector('input') ?? undefined)
    }
    // The server answers each filter with fewer rows, so the live region's count has to follow.
    vi.mocked(getLibrary).mockImplementation(async q => {
      const items = q?.emu?.length ? [ALIEN] : q?.status?.length ? [DUNE, ALIEN] : [DUNE, ALIEN, SERIE]
      return { items, total: items.length, archivos: 2 } as never
    })
    const enVoz = () => document.querySelector('.solo-lector[role="status"]')!.textContent
    await elegir('Estado', 'Faltante')
    await esperar(() => enVoz() === '2 resultados')
    await elegir('eMuwarez', 'No')
    await esperar(() => chips().length === 2)
    // The count is a live region that stays mounted: a screen reader hears it change.
    await esperar(() => enVoz() === '1 resultado')
    const quitar = (nombre: string) => document.querySelector<HTMLButtonElement>(`button[aria-label="Quitar el filtro ${nombre}"]`)!
    // The first: the next chip's ✕ takes its place.
    await pulsar(quitar('Estado'))
    await esperar(() => chips().length === 1)
    expect(document.activeElement).toBe(quitar('eMuwarez'))
    // The last one left: no chip, so the search box.
    await pulsar(quitar('eMuwarez'))
    await esperar(() => chips().length === 0)
    expect(document.activeElement).toBe(document.querySelector('input.bib-buscar'))
    // The last of several: the one before it.
    await elegir('Estado', 'Faltante')
    await elegir('eMuwarez', 'No')
    await esperar(() => chips().length === 2)
    await pulsar(quitar('eMuwarez'))
    await esperar(() => chips().length === 1)
    expect(document.activeElement).toBe(quitar('Estado'))
    // «Quitar filtros» goes with them: the search box.
    await elegir('eMuwarez', 'No')
    await esperar(() => chips().length === 2)
    await pulsar(boton('Quitar filtros')!)
    await esperar(() => chips().length === 0)
    expect(document.activeElement).toBe(document.querySelector('input.bib-buscar'))
  })

  it('una vista guardada pliega sus filtros en un chip que los abre, y un grupo largo sale recortado', async () => {
    vi.mocked(getLibraryFilterOptions).mockResolvedValue({ emu_states: ['candidate', 'present'], statuses: ['Disponible', 'Faltante'] } as never)
    const groups = ['AAA', 'BBB', 'CCC', 'DDD', 'EEE', 'FFF']
    localStorage.setItem('emuwarez_uploadrr_library_views', JSON.stringify([{
      id: 'v1', nombre: 'grup2', filtros: { status: ['Disponible'], emu: ['candidate'], group: groups.map(g => '!' + g) },
    }, { id: 'v2', nombre: 'base', filtros: { status: ['Disponible'], emu: ['candidate'] } }]))
    await pagina()
    await pulsar(boton('grup2'))
    const foldedChip = () => document.querySelector<HTMLButtonElement>('button.bib-chip-plegado')
    await esperar(() => foldedChip() !== null)
    // Folded: one chip, no filter chips and no ✕ of theirs.
    expect(foldedChip()!.textContent).toBe('3 filtros de «grup2»')
    expect(foldedChip()!.getAttribute('aria-expanded')).toBe('false')
    expect(document.querySelector('.bib-chip-quitar')).toBeNull()
    // Opened: each filter with its ✕, the long group list cut to three names with the rest in its tooltip.
    await pulsar(foldedChip()!)
    expect(foldedChip()!.getAttribute('aria-expanded')).toBe('true')
    const groupChip = [...document.querySelectorAll('ul.bib-chips .bib-chip-texto')].find(c => c.textContent?.startsWith('Grupo'))!
    expect(groupChip.textContent).toBe('Grupo: sin AAA, sin BBB, sin CCC y 3 más')
    expect(groupChip.getAttribute('title')).toBe('Grupo: ' + groups.map(g => 'sin ' + g).join(', '))
    // Edited while open, they stay open even when they come to match another view, and focus moves to the next ✕.
    await pulsar(document.querySelector('button[aria-label="Quitar el filtro Grupo"]')!)
    await esperar(() => document.querySelectorAll('ul.bib-chips .bib-chip').length === 2)
    expect(foldedChip()!.textContent).toBe('2 filtros de «base»')
    expect(foldedChip()!.getAttribute('aria-expanded')).toBe('true')
    expect(document.activeElement?.classList.contains('bib-chip-quitar')).toBe(true)
    // Matching no view: no fold chip at all.
    await pulsar(document.querySelector('button[aria-label="Quitar el filtro Estado"]')!)
    await esperar(() => foldedChip() === null)
    expect(document.querySelectorAll('ul.bib-chips .bib-chip').length).toBe(1)
    // Applied again after being opened: folded again.
    await pulsar(boton('grup2'))
    await esperar(() => foldedChip()?.getAttribute('aria-expanded') === 'false')
    await pulsar(foldedChip()!)
    await pulsar(boton('grup2'))
    await esperar(() => foldedChip()?.getAttribute('aria-expanded') === 'false')
  })

  it('«Aportes» puesto desde una notificación también sale, y las vistas guardadas van a su lado', async () => {
    localStorage.setItem('emuwarez_uploadrr_library_views', JSON.stringify([{ id: 'v1', nombre: 'Solo Alien', filtros: { search: 'ali' } }]))
    await pagina('grid')
    expect(document.querySelector('.bib-filtros-activos .bib-vista')?.textContent).toContain('Solo Alien')
    await act(async () => { window.dispatchEvent(new CustomEvent('emuwarez:library-filter-aporte', { detail: 'yes' })) })
    await esperar(() => chips().length === 1)
    expect(chips()).toEqual(['Aportes: Aportas'])
  })
})

describe('Clic en la fila', () => {
  beforeEach(() => {
    window.history.replaceState(null, '', '/library')
    vi.mocked(getLibraryItem).mockImplementation(async id => [DUNE, ALIEN, SERIE].find(i => i.id === id)!)
  })
  afterEach(() => { window.history.replaceState(null, '', '/') })
  const fila = (titulo: string) => [...document.querySelectorAll('tr.bib-fila')].find(tr => tr.textContent?.includes(titulo))!

  it('toda la fila abre la ficha, no solo el título', async () => {
    await pagina()
    await pulsar(fila('Alien').querySelector('td.bib-celda-calidad')!)
    expect(window.location.pathname).toBe('/library/2')
  })

  it('abrir una ficha pone el foco en su título; cerrarla devuelve la lista a donde estaba con el foco en la fila', async () => {
    await pagina()
    document.querySelector<HTMLElement>('.bib-scroll')!.scrollTop = 120
    await pulsar(fila('Alien').querySelector('td.bib-celda-calidad')!)
    const titulo = await esperar(() => document.querySelector<HTMLElement>('h1.bibdet-h1'))
    expect(document.activeElement).toBe(titulo)

    await pulsar(boton('Volver a la biblioteca'))
    await esperar(() => document.activeElement?.classList.contains('lib-title-link'))
    expect(document.querySelector<HTMLElement>('.bib-scroll')!.scrollTop).toBe(120)
    expect(document.activeElement).toBe(fila('Alien').querySelector('.lib-title-link'))
  })

  it.each([false, true])('la ficha abierta por su dirección al arrancar no se lleva el foco; otra abierta luego sí (StrictMode: %s)', async estricto => {
    window.history.replaceState(null, '', '/library/2')
    await montar(estricto ? <StrictMode><Envoltorio /></StrictMode> : <Envoltorio />)
    const titulo = await esperar(() => document.querySelector<HTMLElement>('h1.bibdet-h1'))
    expect(titulo.textContent).toContain('Alien')
    expect(document.activeElement).not.toBe(titulo)
    await act(async () => {
      window.history.pushState({}, '', '/library/1')
      window.dispatchEvent(new PopStateEvent('popstate'))
    })
    await esperar(() => document.querySelector('h1.bibdet-h1')?.textContent?.includes('Dune'))
    expect(document.activeElement).toBe(document.querySelector('h1.bibdet-h1'))
  })

  it('pasar de una ficha a otra por su dirección no cuenta como cerrar: Atrás a la lista vuelve a la fila de partida', async () => {
    await pagina()
    document.querySelector<HTMLElement>('.bib-scroll')!.scrollTop = 120
    await pulsar(fila('Alien').querySelector('td.bib-celda-calidad')!)
    await esperar(() => document.querySelector('h1.bibdet-h1')?.textContent?.includes('Alien'))
    const navegar = (ruta: string) => act(async () => {
      window.history.pushState({}, '', ruta)
      window.dispatchEvent(new PopStateEvent('popstate'))
    })
    // Forward to another item's address: it loads in place of Alien's page.
    await navegar('/library/3')
    await esperar(() => document.querySelector('h1.bibdet-h1')?.textContent?.includes('Serie'))
    await navegar('/library')
    await esperar(() => document.activeElement?.classList.contains('lib-title-link'))
    expect(document.activeElement).toBe(fila('Alien').querySelector('.lib-title-link'))
    expect(document.querySelector<HTMLElement>('.bib-scroll')!.scrollTop).toBe(120)
  })

  // The list's first read waits behind a gate: the item opened by its address closes before the list is there.
  async function fichaPorDireccionConLaListaEsperando() {
    let soltar: () => void = () => {}
    const puerta = new Promise<void>(r => { soltar = r })
    const real = vi.mocked(getLibrary).getMockImplementation()!
    vi.mocked(getLibrary).mockImplementation(async q => { await puerta; return real(q) })
    localStorage.setItem('emuwarez_uploadrr_library_view', 'list')
    window.history.replaceState(null, '', '/library/2')
    await montar(<Envoltorio />)
    await esperar(() => document.querySelector('h1.bibdet-h1')?.textContent?.includes('Alien'))
    await pulsar(boton('Volver a la biblioteca'))
    expect(document.querySelector('tr.bib-fila')).toBeNull()
    return () => act(async () => { soltar() })
  }

  it('una ficha abierta por su dirección y cerrada antes de que llegue la lista lleva el foco a su fila cuando llega', async () => {
    const soltar = await fichaPorDireccionConLaListaEsperando()
    expect(document.activeElement).toBe(document.body)
    await soltar()
    await esperar(() => document.activeElement?.classList.contains('lib-title-link'))
    expect(document.activeElement).toBe(fila('Alien').querySelector('.lib-title-link'))
  })

  it('si la ficha cerrada no está en la lista que llega, el foco va al título de la página', async () => {
    vi.mocked(getLibrary).mockImplementation(async () => ({ items: [DUNE], total: 1, archivos: 1 }) as never)
    const soltar = await fichaPorDireccionConLaListaEsperando()
    await soltar()
    await esperar(() => texto().includes('Dune'))
    await esperar(() => document.activeElement?.matches('h1.page-title'))
    expect(document.activeElement).toBe(document.querySelector('h1.page-title'))
  })

  it('un campo enfocado mientras la lista llega se queda con el foco', async () => {
    const soltar = await fichaPorDireccionConLaListaEsperando()
    const buscar = [...document.querySelectorAll<HTMLInputElement>('input')].find(i => !i.closest('[hidden]'))!
    buscar.focus()
    await soltar()
    await esperar(() => texto().includes('Alien') && !!fila('Alien'))
    await act(async () => { for (let i = 0; i < 8; i++) await new Promise(r => requestAnimationFrame(() => r(null))) })
    expect(document.activeElement).toBe(buscar)
  })

  it('Atrás desde la ficha también devuelve el foco a la tarjeta que la abrió, en la vista de pósters', async () => {
    await pagina('grid')
    const tarjeta = () => document.querySelector('[data-library-id="2"]')!
    await pulsar(tarjeta().querySelector('.bib-tarjeta-abrir')!)
    await esperar(() => document.querySelector('h1.bibdet-h1'))
    await act(async () => {
      window.history.pushState({}, '', '/library')
      window.dispatchEvent(new PopStateEvent('popstate'))
    })
    await esperar(() => document.activeElement?.classList.contains('bib-tarjeta-abrir'))
    expect(document.activeElement).toBe(tarjeta().querySelector('.bib-tarjeta-abrir'))
  })

  it('los botones de la fila hacen lo suyo y no abren la ficha, ni siquiera el hueco entre ellos', async () => {
    await pagina()
    await pulsar(fila('Alien').querySelector('td.col-actions')!)
    expect(window.location.pathname).toBe('/library')
  })

  it('una serie se despliega con su triángulo, y la fila sigue abriendo su ficha', async () => {
    vi.mocked(getLibrary).mockImplementation(async q => (q?.parent_id === 3
      ? { items: [item(31, 'Serie - Temporada 1', { item_type: 'season', parent_id: 3, season_number: 1 })], total: 1 }
      : { items: [DUNE, ALIEN, SERIE], total: 3, archivos: 2 }) as never)
    await pagina()
    await pulsar(fila('Serie').querySelector('button.tree-expander')!)
    await esperar(() => texto().includes('Temporada 1'))
    expect(window.location.pathname).toBe('/library')
    await pulsar(fila('Serie').querySelector('td.bib-celda-tamano')!)
    expect(window.location.pathname).toBe('/library/3')
  })

  it('soltar tras seleccionar texto en la fila no abre la ficha', async () => {
    await pagina()
    const titulo = fila('Alien').querySelector('.bib-spec-texto')!
    const rango = document.createRange()
    rango.selectNodeContents(titulo)
    getSelection()!.removeAllRanges()
    getSelection()!.addRange(rango)
    await pulsar(titulo)
    expect(window.location.pathname).toBe('/library')
    getSelection()!.removeAllRanges()
  })

  it('con «Seleccionar» puesto, la fila de una película la marca en vez de abrir la ficha', async () => {
    await pagina()
    await pulsar(boton('Seleccionar'))
    await pulsar(fila('Alien').querySelector('td.bib-celda-tamano')!)
    expect(casilla('Alien')!.checked).toBe(true)
    expect(window.location.pathname).toBe('/library')
  })

  it('con «Seleccionar» puesto, un clic de ratón en el título también marca; Enter en él abre la ficha', async () => {
    await pagina()
    await pulsar(boton('Seleccionar'))
    const titulo = () => fila('Alien').querySelector<HTMLAnchorElement>('a.bib-titulo-enlace')!
    await act(async () => { titulo().dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true, detail: 1 })) })
    expect(casilla('Alien')!.checked).toBe(true)
    expect(window.location.pathname).toBe('/library')
    // Enter on a link is a click with `detail` 0: the keyboard path to the detail stays.
    await pulsar(titulo())
    expect(window.location.pathname).toBe('/library/2')
  })

  it('con «Seleccionar» puesto, la fila de una serie se despliega como antes', async () => {
    vi.mocked(getLibrary).mockImplementation(async q => (q?.parent_id === 3
      ? { items: [item(31, 'Serie - Temporada 1', { item_type: 'season', parent_id: 3, season_number: 1 })], total: 1 }
      : { items: [DUNE, ALIEN, SERIE], total: 3, archivos: 2 }) as never)
    await pagina()
    await pulsar(boton('Seleccionar'))
    await pulsar(fila('Serie').querySelector('td.bib-celda-tamano')!)
    await esperar(() => texto().includes('Temporada 1'))
    expect(window.location.pathname).toBe('/library')
    expect(fila('Serie').querySelector('button.tree-expander')!.getAttribute('aria-expanded')).toBe('true')
  })

  it('la celda de acciones nombra su propia cabecera', async () => {
    await pagina()
    expect(fila('Alien').querySelector('td.col-actions')!.getAttribute('headers')).toBe('bib-cab-acciones')
    expect(document.getElementById('bib-cab-acciones')!.textContent).toBe('Acciones')
  })
})

describe('Vista de pósters', () => {
  it('cada tarjeta dice qué es, su calidad, el castellano y eMuwarez, y la petición sobre el póster', async () => {
    vi.mocked(getLibrary).mockImplementation(async () => ({ items: [{
      ...DUNE, poster_url: '/dune.jpg', year: 2021, size_bytes: 11.5 * 1024 ** 3, resolution: '2160p', source: 'WEB-DL',
      release_group: 'GRUPO', has_spanish_audio: 1, has_spanish_subs: 1, emu_in_catalog: 0, request_status: 'Compatible',
    }, ALIEN], total: 2, archivos: 2 } as never))
    await pagina('grid')
    const dune = [...document.querySelectorAll('.bib-tarjeta')].find(t => t.textContent?.includes('Dune'))!
    expect(dune.querySelector('.bib-tarjeta-titulo')?.textContent).toBe('Dune')
    // Words set apart by spacing (CSS), not « · »; a movie carries no type pill (only series, seasons and episodes).
    const palabras = (sel: string) => [...dune.querySelector(sel)!.children].map(p => p.textContent)
    expect(palabras('.bib-tarjeta-meta')[0]).toBe('2021')
    expect(palabras('.bib-tarjeta-meta')[1]).toMatch(/^11[,.]5\s*GB$/)
    expect(palabras('.bib-tarjeta-tecnica')).toEqual(['2160p', 'WEB-DL', 'GRUPO'])
    // A real space between them too: a screen reader and a copy get «2021 11,5 GB», «2160p WEB-DL GRUPO».
    expect(dune.querySelector('.bib-tarjeta-meta')!.textContent).toMatch(/^2021 11[,.]5\s*GB$/)
    expect(dune.querySelector('.bib-tarjeta-tecnica')!.textContent).toBe('2160p WEB-DL GRUPO')
    expect(dune.querySelector('.bib-tarjeta-insignias')!.textContent).toBe('ES Ambos EMU No')
    expect(dune.querySelector('.bib-tarjeta-resolucion')?.textContent).toBe('2160p')
    expect(dune.querySelector('.bib-tarjeta-tipo')).toBeNull()
    const insignias = [...dune.querySelectorAll('.bib-tarjeta-insignias .badge')].map(b => b.textContent)
    expect(insignias).toEqual(['ES Ambos', 'EMU No'])
    // On the art the request shows its icon and the state; «Petición:» stays for a screen reader and the tooltip.
    const peticion = dune.querySelector('.bib-tarjeta-peticion')!
    expect(peticion.textContent).toBe('Petición: Compatible')
    expect(peticion.querySelector('.solo-lector')?.textContent).toBe('Petición: ')
    expect(peticion.getAttribute('title')).toBe('Petición: Compatible')
    expect(dune.querySelector('button.bib-tarjeta-abrir')?.getAttribute('aria-label')).toBe('Abrir la ficha de Dune (2021)')
  })

  it('una tarjeta sin póster enseña el nombre una sola vez, en el panel', async () => {
    vi.mocked(getLibrary).mockImplementation(async () => (
      { items: [{ ...DUNE, poster_url: '/dune.jpg' }, ALIEN], total: 2, archivos: 2 } as never))
    await pagina('grid')
    const alien = [...document.querySelectorAll('.bib-tarjeta')].find(t => t.textContent?.includes('Alien'))!
    expect(alien.classList.contains('bib-tarjeta-sin-poster')).toBe(true)
    expect(alien.textContent!.split('Alien')).toHaveLength(2)
    expect(alien.querySelector('.bib-tarjeta-sin-img svg')).not.toBeNull()
  })

  it('un póster que no carga deja el mismo hueco que una ficha sin póster', async () => {
    vi.mocked(getLibrary).mockImplementation(async () => (
      { items: [{ ...DUNE, poster_url: '/dune.jpg' }, ALIEN], total: 2, archivos: 2 } as never))
    await pagina('grid')
    const dune = [...document.querySelectorAll('.bib-tarjeta')].find(t => t.textContent?.includes('Dune'))!
    await act(async () => { dune.querySelector('img')!.dispatchEvent(new Event('error')) })
    expect(dune.querySelector('img')).toBeNull()
    expect(dune.querySelector('.bib-tarjeta-sin-img svg')).not.toBeNull()
    expect(dune.classList.contains('bib-tarjeta-sin-poster')).toBe(true)
  })

  it('una temporada sin petición propia dice que la cubre la de su serie, y Aportas guarda el estado en eMuwarez', async () => {
    vi.mocked(getLibrary).mockImplementation(async () => ({ items: [{
      ...DUNE, request_status: 'Sin petición', peticion_heredada: 'serie', emu_in_catalog: 2,
      emu_aportes: [{ detail: 'Mejor audio' }],
    }, ALIEN], total: 2, archivos: 2 } as never))
    await pagina('grid')
    const card = [...document.querySelectorAll('.bib-tarjeta')].find(t => t.textContent?.includes('Dune'))!
    const request = card.querySelector('.bib-tarjeta-peticion')!
    expect(request.textContent).toBe('Petición: de la serie')
    expect(request.getAttribute('title')).toBe('Sin petición propia: la cubre la petición de la serie')
    const aportas = card.querySelector('.bib-tarjeta-aportas')!
    expect(aportas.textContent).toBe('EMU Aportas')
    expect(aportas.getAttribute('title')).toBe('En eMuwarez solo en parte. Mejor audio')
  })

  it('una serie lleva su tipo sobre el póster; una película no', async () => {
    await pagina('grid')
    const tarjeta = (titulo: string) => [...document.querySelectorAll('.bib-tarjeta')].find(t => t.textContent?.includes(titulo))!
    expect(tarjeta('Serie').querySelector('.bib-tarjeta-tipo')?.textContent).toBe('Serie')
    expect(tarjeta('Dune').querySelector('.bib-tarjeta-tipo')).toBeNull()
  })

  it('«Subir» sobre el póster abre el asistente sin abrir la ficha; no sale en lo que no se sube ni con «Seleccionar»', async () => {
    window.history.replaceState(null, '', '/library')
    vi.mocked(getLibrary).mockImplementation(async () => (
      { items: [DUNE, { ...ALIEN, local_status: 'Faltante' }, SERIE], total: 3, archivos: 2 } as never))
    await pagina('grid')
    const tarjeta = (titulo: string) => [...document.querySelectorAll('.bib-tarjeta')].find(t => t.textContent?.includes(titulo))!
    expect(tarjeta('Alien').querySelector('.bib-tarjeta-subir')).toBeNull()
    const subir = tarjeta('Dune').querySelector('button.bib-tarjeta-subir')!
    expect(subir.getAttribute('aria-label')).toBe('Subir Dune (2021)')
    await pulsar(subir)
    expect(window.location.pathname).toBe('/subir/1')
    await desmontar()
    window.history.replaceState(null, '', '/library')
    await pagina('grid')
    await pulsar(boton('Seleccionar'))
    expect(document.querySelector('.bib-tarjeta-subir')).toBeNull()
    window.history.replaceState(null, '', '/')
  })

  it('con «Seleccionar» puesto, un clic de ratón en la tarjeta la marca; Enter en ella abre la ficha', async () => {
    window.history.replaceState(null, '', '/library')
    vi.mocked(getLibraryItem).mockImplementation(async id => [DUNE, ALIEN, SERIE].find(i => i.id === id)!)
    await pagina('grid')
    await pulsar(boton('Seleccionar'))
    const tarjeta = () => [...document.querySelectorAll('.bib-tarjeta')].find(t => t.textContent?.includes('Alien'))!
    await act(async () => { tarjeta().querySelector('.bib-tarjeta-info')!.dispatchEvent(new MouseEvent('click', { bubbles: true, detail: 1 })) })
    expect(casilla('Alien')!.checked).toBe(true)
    expect(window.location.pathname).toBe('/library')
    await pulsar(tarjeta().querySelector('.bib-tarjeta-abrir')!)
    expect(window.location.pathname).toBe('/library/2')
    window.history.replaceState(null, '', '/')
  })

  it('Ctrl o Cmd + clic en una tarjeta abre la ficha en otra pestaña, como en la lista', async () => {
    window.history.replaceState(null, '', '/library')
    const abrir = vi.fn()
    const antes = window.open
    window.open = abrir as unknown as typeof window.open
    try {
      await pagina('grid')
      const tarjeta = [...document.querySelectorAll('.bib-tarjeta')].find(t => t.textContent?.includes('Alien'))!
      for (const mod of [{ ctrlKey: true }, { metaKey: true }]) {
        await act(async () => { tarjeta.querySelector('.bib-tarjeta-info')!.dispatchEvent(new MouseEvent('click', { bubbles: true, detail: 1, ...mod })) })
      }
      expect(abrir).toHaveBeenCalledTimes(2)
      expect(abrir).toHaveBeenCalledWith('/library/2', '_blank', 'noopener')
      expect(window.location.pathname).toBe('/library')
      // With «Seleccionar» on as well: a modified click opens the tab and ticks nothing, on a card and on a row.
      await pulsar(boton('Seleccionar'))
      const enLote = [...document.querySelectorAll('.bib-tarjeta')].find(t => t.textContent?.includes('Alien'))!
      await act(async () => { enLote.querySelector('.bib-tarjeta-info')!.dispatchEvent(new MouseEvent('click', { bubbles: true, detail: 1, ctrlKey: true })) })
      expect(abrir).toHaveBeenCalledTimes(3)
      expect(casilla('Alien')!.checked).toBe(false)
      await desmontar()
      await pagina('list')
      await pulsar(boton('Seleccionar'))
      const fila = [...document.querySelectorAll('tr.bib-fila')].find(tr => tr.textContent?.includes('Alien'))!
      await act(async () => { fila.querySelector('td:nth-child(2)')!.dispatchEvent(new MouseEvent('click', { bubbles: true, button: 0, ctrlKey: true })) })
      expect(abrir).toHaveBeenCalledTimes(4)
      expect(casilla('Alien')!.checked).toBe(false)
    } finally {
      window.open = antes
      window.history.replaceState(null, '', '/')
    }
  })

  it('las insignias de la tarjeta nunca se cortan: pasan a una segunda línea que el panel guarda', () => {
    const css = readFileSync('src/styles/biblioteca.css', 'utf8')
    const regla = css.match(/\.bib-tarjeta-insignias \{([^}]*)\}/)![1]
    expect(regla).toMatch(/flex-wrap: wrap/)
    expect(regla).toMatch(/max-height: calc\(2 \* 20px \+ 4px\)/)
    expect(regla).not.toMatch(/overflow: hidden/)
    expect(css.match(/\.bib-tarjeta-insignias > \.badge \{([^}]*)\}/)![1]).not.toMatch(/text-overflow/)
    // The panel's fixed height (RejillaVirtual) counts both lines of badges, for the card and its skeleton alike.
    expect(css).toMatch(/\.bib-tarjeta-info,\s*\.bib-esq-tarjeta-info \{\s*height: calc\([^)]*2 \* 20px \+ 4px/)
  })

  it('sin resultados, el aviso sale dentro del panel, como en la lista', async () => {
    vi.mocked(getLibrary).mockImplementation(async q => (
      q?.search ? { items: [], total: 0, archivos: 2 } : { items: [DUNE, ALIEN], total: 2, archivos: 2 }) as never)
    await pagina('grid')
    const buscar = document.querySelector<HTMLInputElement>('input.bib-buscar')!
    await act(async () => {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(buscar, 'zzz')
      buscar.dispatchEvent(new Event('input', { bubbles: true }))
      buscar.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }))
    })
    await esperar(() => texto().includes('Sin resultados'))
    expect(document.querySelector('.bib-bloque-rejilla .empty-state')).not.toBeNull()
  })

  it('quien tenía puestos los pósters grandes ve los pósters, y solo hay dos vistas', async () => {
    localStorage.setItem('emuwarez_uploadrr_library_view', 'grid-lg')
    await montar(<Envoltorio />)
    await esperar(() => texto().includes('Alien'))
    expect(document.querySelectorAll('.bib-tarjeta').length).toBeGreaterThan(0)
    const vistas = [...document.querySelectorAll('.bib-vistas button')].map(b => b.getAttribute('aria-label'))
    expect(vistas).toEqual(['Vista de pósters', 'Vista de lista'])
  })

  it('the view switch is the shared segmented control (the one Estadísticas uses), the view in use pressed', async () => {
    localStorage.setItem('emuwarez_uploadrr_library_view', 'list')
    await montar(<Envoltorio />)
    await esperar(() => texto().includes('Alien'))
    const grupo = document.querySelector('[aria-label="Cómo ver la biblioteca"]')!
    expect(grupo.classList.contains('segmented')).toBe(true)
    const opciones = [...grupo.querySelectorAll('button')]
    expect(opciones.map(b => b.classList.contains('segmented-option'))).toEqual([true, true])
    expect(opciones.map(b => b.getAttribute('aria-pressed'))).toEqual(['false', 'true'])
    await pulsar(opciones[0])
    expect(opciones.map(b => b.getAttribute('aria-pressed'))).toEqual(['true', 'false'])
  })
})

describe('Carpeta manual', () => {
  const SUGERIDA = item(4, 'dune part two', {
    instance_type: 'carpeta', instance_name: 'Manual', instance_id: 5, por_identificar: true,
    sugerencia_tmdb: { tmdb_id: '693134', tipo: 'movie', titulo: 'Dune: Parte dos', anio: 2024, poster_url: null },
  })
  const filtroPorIdentificar = () => [...document.querySelectorAll('button[aria-pressed]')]
    .find(b => b.textContent?.startsWith('Por identificar'))

  beforeEach(() => {
    // jsdom no mide el texto, y el tooltip del menú de Origen ajusta su ancho con esto.
    Range.prototype.getClientRects = () => [] as unknown as DOMRectList
    vi.mocked(getLibraryFilterOptions).mockResolvedValue({ instances: [{ id: 5, type: 'carpeta', name: 'Manual' }] } as never)
    vi.mocked(getLibrary).mockImplementation(async q => (q?.por_identificar
      ? { items: [SUGERIDA], total: 3, archivos: 2 }
      : { items: [DUNE, ALIEN, SUGERIDA], total: 3, archivos: 2 }) as never)
  })

  it('«Por identificar» dice cuántas faltan, deja solo esas y confirma las sugeridas', async () => {
    vi.mocked(identificarSugeridas).mockResolvedValue({ ok: true, confirmadas: 1, message: '1 ficha confirmada' })
    await pagina()
    const filtro = await esperar(filtroPorIdentificar)
    expect(getLibrary).toHaveBeenCalledWith({ por_identificar: true, parent_id: 0, limit: 1 })
    expect(filtro.textContent).toBe('Por identificar 3')
    expect(boton('Confirmar las sugeridas')).toBeUndefined()

    await pulsar(filtro)
    await esperar(() => !texto().includes('Alien'))
    expect(getLibrary).toHaveBeenCalledWith(expect.objectContaining({ por_identificar: true, parent_id: 0, limit: 20000 }))
    expect(filtro.getAttribute('aria-pressed')).toBe('true')

    await pulsar(boton('Confirmar las sugeridas'))
    expect(identificarSugeridas).toHaveBeenCalledWith(undefined)
    await esperar(() => texto().includes('1 ficha confirmada'))
  })

  it('el filtro Origen nombra la carpeta como carpeta, no como Sonarr', async () => {
    await pagina()
    await esperar(filtroPorIdentificar)
    const origen = [...document.querySelectorAll('thead .hf-trigger')].find(b => b.textContent?.includes('Origen'))!
    await pulsar(origen)
    expect(texto()).toContain('Carpeta: Manual')
    expect(texto()).not.toContain('Sonarr: Manual')
  })

  it('la chapa de la fila abre el diálogo de TMDb, y al confirmar se cierra y la lista se recarga', async () => {
    vi.mocked(getTmdbCandidatos).mockResolvedValue({ tipo: 'movie', consulta: 'dune part two', anio: 2024, candidatos: [] })
    vi.mocked(identificarTmdb).mockResolvedValue({ ok: true, message: 'Ficha confirmada', item_id: 4 })
    await pagina()
    const chapa = await esperar(() => document.querySelector<HTMLButtonElement>('tr.bib-fila button.bib-chip-identificar'))
    await pulsar(chapa)
    const dialogo = await esperar(() => document.querySelector('[role="dialog"]'))
    expect(dialogo.textContent).toContain('Identificar en TMDb')
    expect(getTmdbCandidatos).toHaveBeenCalledWith(4, undefined)
    const cargas = vi.mocked(getLibrary).mock.calls.length
    await pulsar(boton('Sí, es esta'))
    await esperar(() => !document.querySelector('[role="dialog"]'))
    expect(identificarTmdb).toHaveBeenCalledWith(4, '693134', 'movie')
    expect(vi.mocked(getLibrary).mock.calls.length).toBeGreaterThan(cargas)
    expect(texto()).toContain('Ficha confirmada')
  })
})

describe('Biblioteca: lo que se recarga sola tras una sincronización', () => {
  let invalidar: () => void = () => {}
  function ConMarca() {
    const [marca, setMarca] = useState(0)
    invalidar = () => setMarca(m => m + 1)
    return (
      <SyncContext.Provider value={{ ...SYNC, lastInvalidatedAt: marca } as never}>
        <SeccionVisible visible><LibraryPage onNavigate={vi.fn()} /></SeccionVisible>
      </SyncContext.Provider>
    )
  }
  afterEach(() => { history.replaceState(null, '', '/') })

  it('una recarga en segundo plano que falla deja la lista que ya se veía', async () => {
    localStorage.setItem('emuwarez_uploadrr_library_view', 'list')
    await montar(<ConMarca />)
    await esperar(() => texto().includes('Alien'))
    vi.mocked(getLibrary).mockRejectedValue(new Error('503'))
    const antes = vi.mocked(getLibrary).mock.calls.length
    await act(async () => { invalidar() })
    await esperar(() => vi.mocked(getLibrary).mock.calls.length > antes)
    await act(async () => { await new Promise(r => setTimeout(r, 20)) })
    expect(texto()).toContain('Alien')
    expect(texto()).not.toContain('Error al cargar la biblioteca')
  })

  it('la ficha abierta se vuelve a pedir y enseña lo de después de la sincronización', async () => {
    vi.mocked(getLibraryItem).mockResolvedValue(DUNE)
    localStorage.setItem('emuwarez_uploadrr_library_view', 'list')
    await montar(<ConMarca />)
    await esperar(() => texto().includes('Alien'))
    const enlace = [...document.querySelectorAll('a.lib-title-link')].find(a => a.textContent?.includes('Dune'))!
    await act(async () => { enlace.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true, button: 0 })) })
    await esperar(() => vi.mocked(getLibraryItem).mock.calls.length === 1)
    vi.mocked(getLibraryItem).mockResolvedValue({ ...DUNE, display_title: 'Dune al día' } as LibraryItemResponse)
    await act(async () => { invalidar() })
    await esperar(() => texto().includes('Dune al día'))
    expect(vi.mocked(getLibraryItem).mock.calls.map(c => c[0])).toEqual([1, 1])
  })

  const abrirFicha = async (titulo: string) => {
    const enlace = [...document.querySelectorAll('a.lib-title-link')].find(a => a.textContent?.includes(titulo))!
    await act(async () => { enlace.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true, button: 0 })) })
  }

  it('dos recargas de la ficha que responden al revés: se queda la más nueva', async () => {
    vi.mocked(getLibraryItem).mockResolvedValue(DUNE)
    localStorage.setItem('emuwarez_uploadrr_library_view', 'list')
    await montar(<ConMarca />)
    await esperar(() => texto().includes('Alien'))
    await abrirFicha('Dune')
    await esperar(() => vi.mocked(getLibraryItem).mock.calls.length === 1)
    let soltarVieja: () => void = () => {}
    vi.mocked(getLibraryItem)
      .mockImplementationOnce(() => new Promise(r => { soltarVieja = () => r({ ...DUNE, display_title: 'Dune vieja' } as LibraryItemResponse) }))
      .mockResolvedValueOnce({ ...DUNE, display_title: 'Dune nueva' } as LibraryItemResponse)
    await act(async () => { invalidar() })
    await act(async () => { invalidar() })
    await esperar(() => texto().includes('Dune nueva'))
    await act(async () => { soltarVieja() })
    await act(async () => { await new Promise(r => setTimeout(r, 20)) })
    expect(texto()).toContain('Dune nueva')
    expect(texto()).not.toContain('Dune vieja')
  })

  it('la tabla de temporadas de la ficha abierta se pone al día tras una sincronización, sin «Cargando…»', async () => {
    const temporada = (id: number, n: number) => item(id, `Serie - Temporada ${n}`, { item_type: 'season', parent_id: 3, season_number: n })
    let temporadas = [temporada(31, 1)]
    vi.mocked(getLibrary).mockImplementation(async q => (q?.parent_id === 3
      ? { items: temporadas, total: temporadas.length }
      : { items: [DUNE, ALIEN, SERIE], total: 3, archivos: 2 }) as never)
    vi.mocked(getLibraryItem).mockResolvedValue(SERIE)
    localStorage.setItem('emuwarez_uploadrr_library_view', 'list')
    await montar(<ConMarca />)
    await esperar(() => texto().includes('Alien'))
    await abrirFicha('Serie')
    await esperar(() => texto().includes('Temporada 1'))
    temporadas = [temporada(31, 1), temporada(32, 2)]
    await act(async () => { invalidar() })
    expect(document.querySelector('.hijos-aviso')).toBeNull()
    await esperar(() => texto().includes('Temporada 2'))
  })

  it('dos recargas de la tabla de temporadas que responden al revés: se queda la más nueva', async () => {
    const temporada = (id: number, n: number) => item(id, `Serie - Temporada ${n}`, { item_type: 'season', parent_id: 3, season_number: n })
    const respuestas: (() => Promise<unknown>)[] = []
    vi.mocked(getLibrary).mockImplementation(async q => (q?.parent_id === 3
      ? (respuestas.shift() ?? (async () => ({ items: [temporada(31, 1)], total: 1 })))()
      : { items: [DUNE, ALIEN, SERIE], total: 3, archivos: 2 }) as never)
    vi.mocked(getLibraryItem).mockResolvedValue(SERIE)
    localStorage.setItem('emuwarez_uploadrr_library_view', 'list')
    await montar(<ConMarca />)
    await esperar(() => texto().includes('Alien'))
    await abrirFicha('Serie')
    await esperar(() => texto().includes('Temporada 1'))
    let soltarVieja: () => void = () => {}
    respuestas.push(
      () => new Promise(r => { soltarVieja = () => r({ items: [temporada(31, 1)], total: 1 }) }),
      async () => ({ items: [temporada(31, 1), temporada(32, 2)], total: 2 }),
    )
    await act(async () => { invalidar() })
    await act(async () => { invalidar() })
    await esperar(() => texto().includes('Temporada 2'))
    await act(async () => { soltarVieja() })
    await act(async () => { await new Promise(r => setTimeout(r, 20)) })
    expect(texto()).toContain('Temporada 2')
  })
})

describe('La navegación de fichas de Biblioteca', () => {
  const clave = 'emuwarez_open_library_item'
  const navegar = (ruta: string) => {
    window.history.pushState({}, '', ruta)
    window.dispatchEvent(new PopStateEvent('popstate'))
  }
  const avisar = (id: number) => {
    // NotificationBell delivers the event before it pushes the destination.
    sessionStorage.setItem(clave, String(id))
    window.dispatchEvent(new CustomEvent('emuwarez:open-library-item', { detail: id }))
    navegar('/library')
  }
  const ficha = () => boton('Volver a la biblioteca')

  beforeEach(() => {
    window.history.replaceState({}, '', '/library')
    vi.mocked(getLibraryItem).mockReset()
  })
  afterEach(() => {
    window.history.replaceState({}, '', '/')
    sessionStorage.removeItem(clave)
  })

  it('keeps the most recent Back/Forward target when responses arrive out of order', async () => {
    await pagina()
    let responder!: (item: LibraryItemResponse) => void
    vi.mocked(getLibraryItem)
      .mockImplementationOnce(() => new Promise(resolve => { responder = resolve }))
      .mockResolvedValueOnce({ ...ALIEN, display_title: 'Ficha Alien' })
    await act(async () => { navegar('/library/1'); navegar('/library/2') })
    await esperar(() => texto().includes('Ficha Alien'))
    await act(async () => { responder({ ...DUNE, display_title: 'Ficha Dune' }) })
    expect(texto()).toContain('Ficha Alien')
    expect(texto()).not.toContain('Ficha Dune')
    expect(window.location.pathname).toBe('/library/2')
  })

  it('does not expose the previous item or its controls while a new route loads or fails', async () => {
    await pagina()
    let rechazar!: (error: Error) => void
    vi.mocked(getLibraryItem)
      .mockResolvedValueOnce({ ...DUNE, display_title: 'Ficha Dune' })
      .mockImplementationOnce(() => new Promise((_resolve, reject) => { rechazar = reject }))
    await act(async () => { navegar('/library/1') })
    await esperar(() => texto().includes('Ficha Dune') && ficha())
    await act(async () => { navegar('/library/2') })
    expect(texto()).not.toContain('Ficha Dune')
    expect(ficha()).toBeFalsy()
    await act(async () => { rechazar(new Error('404')) })
    expect(texto()).not.toContain('Ficha Dune')
    expect(ficha()).toBeFalsy()
    expect(window.location.pathname).toBe('/library/2')
  })

  it.each([true, false])('opens the notification with one read (initially visible: %s)', async visible => {
    await pagina()
    if (!visible) {
      window.history.replaceState({}, '', '/uploads')
      await act(async () => { fijarVisible(false) })
    }
    vi.mocked(getLibraryItem).mockResolvedValue({ ...ALIEN, display_title: 'Ficha Alien' })
    await act(async () => { avisar(2); fijarVisible(true) })
    await esperar(ficha)
    expect(texto()).toContain('Ficha Alien')
    expect(vi.mocked(getLibraryItem).mock.calls.map(([id]) => id)).toEqual([2])
    expect(sessionStorage.getItem(clave)).toBeNull()
    expect(window.location.pathname).toBe('/library/2')
  })

  it('keeps the newest notification when two arrive while the section is mounted', async () => {
    await pagina()
    let responder!: (item: LibraryItemResponse) => void
    vi.mocked(getLibraryItem)
      .mockImplementationOnce(() => new Promise(resolve => { responder = resolve }))
      .mockResolvedValue({ ...ALIEN, display_title: 'Ficha Alien' })
    await act(async () => { avisar(1); avisar(2) })
    await esperar(() => texto().includes('Ficha Alien'))
    await act(async () => { responder(DUNE) })
    expect(texto()).toContain('Ficha Alien')
    expect(window.location.pathname).toBe('/library/2')
    expect(vi.mocked(getLibraryItem).mock.calls.map(([id]) => id)).toEqual([1, 2])
  })

  it('does not reopen the notification after navigating away while it loads', async () => {
    await pagina()
    let responder!: (item: LibraryItemResponse) => void
    vi.mocked(getLibraryItem)
      .mockImplementationOnce(() => new Promise(resolve => { responder = resolve }))
      .mockResolvedValue(ALIEN)
    await act(async () => { avisar(2) })
    expect(vi.mocked(getLibraryItem).mock.calls.map(([id]) => id)).toEqual([2])
    await act(async () => { navegar('/uploads'); fijarVisible(false) })
    await act(async () => { responder(ALIEN) })
    expect(ficha()).toBeFalsy()
    expect(window.location.pathname).toBe('/uploads')
  })

  it.each([false, true])('consumes the stored hand-off with one read on mount (StrictMode: %s)', async estricto => {
    vi.mocked(getLibraryItem).mockResolvedValue({ ...ALIEN, display_title: 'Ficha Alien' })
    sessionStorage.setItem(clave, '2')
    await montar(estricto ? <StrictMode><Envoltorio /></StrictMode> : <Envoltorio />)
    await esperar(ficha)
    expect(texto()).toContain('Ficha Alien')
    expect(sessionStorage.getItem(clave)).toBeNull()
    expect(vi.mocked(getLibraryItem).mock.calls.map(([id]) => id)).toEqual([2])
  })
  it('preserves Ideas in history when a stored hand-off is restored there', async () => {
    window.history.replaceState({}, '', '/library/ideas')
    vi.mocked(getLibraryItem).mockResolvedValue({ ...ALIEN, display_title: 'Ficha Alien' })
    sessionStorage.setItem(clave, '2')
    await montar(<Envoltorio />)
    await esperar(ficha)
    expect(window.history.state).toEqual({ libraryTab: 'ideas' })
    expect(vi.mocked(getLibraryItem).mock.calls.map(([id]) => id)).toEqual([2])
    await pulsar(ficha())
    expect(window.location.pathname).toBe('/library/ideas')
  })
})

describe('La pestaña Ideas de Biblioteca', () => {
  const pestana = (nombre: string) => [...document.querySelectorAll<HTMLButtonElement>('.bib-pestanas button')].find(b => b.textContent === nombre)!
  const ideas = () => document.querySelector('[data-testid="ideas"]')
  afterEach(() => { window.history.replaceState({}, '', '/') })

  it('Contenido first; Ideas takes its place, says so in the address, and Back to /library brings the content back', async () => {
    window.history.replaceState({}, '', '/library')
    await pagina()
    expect(pestana('Contenido').getAttribute('aria-pressed')).toBe('true')
    expect(ideas()).toBeNull()
    await pulsar(pestana('Ideas'))
    expect(window.location.pathname).toBe('/library/ideas')
    expect(ideas()).not.toBeNull()
    expect(document.querySelector('.filters-bar')).toBeNull()
    await act(async () => {
      window.history.replaceState({}, '', '/library')
      window.dispatchEvent(new PopStateEvent('popstate'))
    })
    expect(ideas()).toBeNull()
    expect(pestana('Contenido').getAttribute('aria-pressed')).toBe('true')
  })

  it('/library/ideas opens on Ideas; a detail opened there goes back to Ideas', async () => {
    window.history.replaceState({}, '', '/library/ideas')
    vi.mocked(getLibraryItem).mockResolvedValue(ALIEN)
    await montar(<Envoltorio />)
    await esperar(() => ideas())
    await pulsar(boton('Abrir Alien')!)
    await esperar(() => boton('Volver a la biblioteca'))
    expect(window.location.pathname).toBe('/library/2')
    expect(vi.mocked(getLibraryItem).mock.calls.map(([id]) => id)).toEqual([2])
    await pulsar(boton('Volver a la biblioteca')!)
    expect(window.location.pathname).toBe('/library/ideas')
    expect(ideas()).not.toBeNull()
  })

  it('a detail opened from Ideas keeps its kind, search and ticks, and its history entry remembers the tab', async () => {
    window.history.replaceState({}, '', '/library/ideas')
    vi.mocked(getLibraryItem).mockResolvedValue(ALIEN)
    await montar(<Envoltorio />)
    await esperar(() => ideas())
    await pulsar(boton('Marcadas 0')!)
    await pulsar(boton('Abrir Alien')!)
    await esperar(() => boton('Volver a la biblioteca'))
    expect(window.history.state).toEqual({ libraryTab: 'ideas' })
    // Forward back onto the detail (or a reload of it): still Ideas underneath, so Volver lands there.
    await act(async () => {
      window.history.replaceState({}, '', '/library/ideas')
      window.dispatchEvent(new PopStateEvent('popstate'))
    })
    await act(async () => {
      window.history.replaceState({ libraryTab: 'ideas' }, '', '/library/2')
      window.dispatchEvent(new PopStateEvent('popstate'))
    })
    await esperar(() => boton('Volver a la biblioteca'))
    await pulsar(boton('Volver a la biblioteca')!)
    expect(window.location.pathname).toBe('/library/ideas')
    expect(boton('Marcadas 1')).toBeTruthy()
  })

  it('a detail still loading when you switch to Contenido does not open', async () => {
    window.history.replaceState({}, '', '/library/ideas')
    let resolve!: (v: typeof ALIEN) => void
    vi.mocked(getLibraryItem).mockImplementationOnce(() => new Promise(r => { resolve = r }))
    await montar(<Envoltorio />)
    await esperar(() => ideas())
    await pulsar(boton('Abrir Alien')!)
    await pulsar(pestana('Contenido'))
    await act(async () => { resolve(ALIEN) })
    expect(boton('Volver a la biblioteca')).toBeFalsy()
    expect(window.location.pathname).toBe('/library')
  })

  it('leaving Biblioteca goes back to Contenido', async () => {
    window.history.replaceState({}, '', '/library/ideas')
    await montar(<Envoltorio />)
    await esperar(() => ideas())
    window.history.replaceState({}, '', '/uploads')
    await act(async () => { fijarVisible(false) })
    window.history.replaceState({}, '', '/library')
    await act(async () => { fijarVisible(true) })
    expect(ideas()).toBeNull()
    expect(pestana('Contenido').getAttribute('aria-pressed')).toBe('true')
  })
})


it('filtra por audio etiquetado en catalán y permite guardar la vista y recuperarla', async () => {
  vi.mocked(getLibrary).mockImplementation(async q => {
    const items = q?.catalan_audio ? [DUNE] : [DUNE, ALIEN, SERIE]
    return { items, total: items.length, archivos: 2 } as never
  })
  await pagina()
  const label = 'Audio etiquetado en catalán'
  expect(boton(label)?.getAttribute('aria-pressed')).toBe('false')
  await pulsar(boton(label))
  await esperar(() => !texto().includes('Alien'))
  expect(vi.mocked(getLibrary).mock.lastCall?.[0]).toMatchObject({ catalan_audio: true, parent_id: undefined, offset: 0 })
  expect(boton(label)?.getAttribute('aria-pressed')).toBe('true')
  expect(document.querySelector('.bib-chip')?.textContent).toContain(label)

  await pulsar(boton('+ Guardar vista'))
  await escribir(document.querySelector<HTMLInputElement>('[name="nombre-vista"]')!, 'En català')
  await pulsar(boton('Guardar'))
  await desmontar()

  await pagina('grid')
  await pulsar(boton('En català'))
  await esperar(() => !texto().includes('Alien'))
  expect(boton(label)?.getAttribute('aria-pressed')).toBe('true')
  await pulsar(document.querySelector(`[aria-label="Quitar el filtro ${label}"]`) ?? undefined)
  await esperar(() => texto().includes('Alien'))
  expect(boton(label)?.getAttribute('aria-pressed')).toBe('false')
  expect(vi.mocked(getLibrary).mock.lastCall?.[0]).toMatchObject({ catalan_audio: undefined, parent_id: 0 })
})
