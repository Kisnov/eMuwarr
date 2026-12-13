// @vitest-environment jsdom
// La fila de Biblioteca: cada dato filtrable en su columna y, bajo el título, solo tipo, códec e idiomas.
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { InstanceSafeResponse, LibraryItemResponse } from '../../types/api'
import { LibraryTreeRow } from '../LibraryTreeRow'
import { LibraryActionButtons } from '../LibraryActionButtons'
import { especificaciones } from '../LineaDeCalidad'
import { desmontar, montar } from './dom'

vi.mock('../../api/library', () => ({ getLibrary: vi.fn() }))

afterEach(desmontar)

function elemento(parcial: Partial<LibraryItemResponse>): LibraryItemResponse {
  return {
    id: 1, item_type: 'movie', title: 'Dune (2021)', display_title: null, year: 2021, original_title: null,
    instance_type: 'radarr', instance_name: 'Radarr 4K', instance_id: 7, external_id: null, tmdb_id: '438631', imdb_id: null,
    tvdb_id: null, mal_id: null, title_slug: null, season_number: null, episode_number: null, parent_id: null,
    path: null, quality: null, resolution: '1080p', source: 'WEB-DL', provider: 'NF', provider_label: 'NF',
    video_codec: 'HEVC', audio_codec: null, audio_languages: 'es,en', has_spanish_audio: 1, has_spanish_subs: 1,
    has_spanish_ok: 1, subtitle_languages: null, size_bytes: 3 * 1024 ** 3, local_status: 'Disponible',
    request_status: '', nomenclature_status: '', updated_at: null, release_group: 'FLUX',
    ...parcial,
  } as LibraryItemResponse
}

const INSTANCIAS = [{ id: 7, type: 'radarr', name: 'Radarr 4K', url: 'http://radarr:7878' }] as InstanceSafeResponse[]

async function montarFila(item: LibraryItemResponse, instances: InstanceSafeResponse[] = INSTANCIAS) {
  await montar(
    <table><tbody>
      <LibraryTreeRow item={item} depth={0} instances={instances} onSelect={() => {}} onAction={() => {}} />
    </tbody></table>,
  )
}

const celdas = () => [...document.querySelectorAll<HTMLTableCellElement>('tr.bib-fila > td')]

describe('el título', () => {
  it('es un enlace a la ficha: el clic normal la abre dentro de la aplicación y el de otra pestaña lo deja al navegador', async () => {
    const abrir = vi.fn()
    await montar(
      <table><tbody>
        <LibraryTreeRow item={elemento({ id: 42 })} depth={0} instances={INSTANCIAS} onSelect={abrir} onAction={() => {}} />
      </tbody></table>,
    )
    const enlace = document.querySelector<HTMLAnchorElement>('a.bib-titulo-enlace')!
    expect(enlace.getAttribute('href')).toBe('/library/42')
    const normal = new MouseEvent('click', { bubbles: true, cancelable: true, button: 0 })
    enlace.dispatchEvent(normal)
    expect(normal.defaultPrevented).toBe(true)
    expect(abrir).toHaveBeenCalledTimes(1)
    const conControl = new MouseEvent('click', { bubbles: true, cancelable: true, button: 0, ctrlKey: true })
    enlace.dispatchEvent(conControl)
    expect(conControl.defaultPrevented).toBe(false)
    expect(abrir).toHaveBeenCalledTimes(1)
  })
})

describe('especificaciones', () => {
  it('une tipo, códec e idiomas del audio, en ese orden', () => {
    expect(especificaciones(elemento({}))).toEqual(['Película', 'HEVC', 'es,en'])
  })

  it('se salta lo que no se sabe', () => {
    expect(especificaciones(elemento({ audio_languages: null }))).toEqual(['Película', 'HEVC'])
  })
})

// A cell line's text without the size that only narrow windows show there (.bib-tamano-en-calidad).
function sinTamano(l: Element) {
  const copia = l.cloneNode(true) as Element
  copia.querySelectorAll('.bib-tamano-en-calidad').forEach(e => e.remove())
  return copia.textContent!.trim()
}

describe('LibraryTreeRow', () => {
  it('bajo el título solo lleva lo que no se filtra: tipo, códec e idiomas', async () => {
    await montarFila(elemento({}))
    const linea = document.querySelector('.bib-titulo-caja .bib-spec-texto')!
    // Each datum its own word, set apart by a real space (plus CSS spacing) rather than « · », so a screen reader and a
    // copy read the words apart; the tooltip has the whole line.
    expect([...linea.children].map(p => p.textContent)).toEqual(['Película', 'HEVC', 'es,en'])
    expect(linea.textContent).toBe('Película HEVC es,en')
    expect(linea.getAttribute('title')).toBe('Película HEVC es,en')
    const bajo = linea.textContent!
    for (const dato of ['1080p', 'WEB-DL', 'NF', 'FLUX', 'Radarr']) expect(bajo).not.toContain(dato)
  })

  it('tiene seis celdas: título, calidad, estado, eMuwarez, tamaño y acciones; el título no lleva grupo ni origen', async () => {
    await montarFila(elemento({}))
    expect(celdas()).toHaveLength(6)
    expect(celdas()[0].querySelector('.bib-rg-ninguno, .value-chip, a:not(.bib-titulo-enlace)')).toBeNull()
  })

  it('cada columna agrupa sus datos en dos líneas, en el orden de los filtros de su cabecera', async () => {
    await montarFila(elemento({ emu_in_catalog: 0 }))
    const lineas = (i: number) => [...celdas()[i].querySelectorAll('.bib-l1, .bib-l2')].map(sinTamano)
    // Words of a line read apart (a real space between them), not glued: «1080p WEB-DL», «ES Ambos EMU No».
    expect(lineas(1)).toEqual(['1080p WEB-DL', 'FLUX NF'])        // Resolución Source / Grupo Proveedor
    // The size also rides on Calidad's second line, for the narrow windows that drop the Tamaño column (CSS).
    expect(celdas()[1].querySelector('.bib-l2 .bib-tamano-en-calidad')!.textContent).toMatch(/^3[,.]0\s*GB$/)
    expect(lineas(2)).toEqual(['Disponible', 'Radarr 4K'])        // Estado / Origen
    expect(lineas(3)).toEqual(['ES Ambos EMU No', ''])              // Español eMuwarez / Petición
    expect(celdas()[4].textContent).toMatch(/^3[,.]0\s*GB$/)       // Tamaño
  })

  it('el origen enlaza a su instancia cuando se sabe dónde está', async () => {
    await montarFila(elemento({}))
    const enlace = celdas()[2].querySelector<HTMLAnchorElement>('.bib-celda-origen a')!
    expect(enlace.getAttribute('href')).toBe('http://radarr:7878/movie/438631')
    expect(enlace.textContent).toBe('Radarr 4K')
  })

  it('sin enlace posible deja el origen como texto', async () => {
    await montarFila(elemento({}), [])
    expect(celdas()[2].querySelector('a')).toBeNull()
    expect(celdas()[2].querySelector('.bib-celda-origen')!.textContent).toBe('Radarr 4K')
  })

  it('sin origen, resolución ni source pone un guion en su línea', async () => {
    await montarFila(elemento({ instance_type: null, instance_name: null, resolution: null, provider: null, provider_label: null, source: null }))
    expect(celdas()[1].querySelector('.bib-l1')!.textContent).toBe('—')
    expect(celdas()[2].querySelector('.bib-celda-origen')!.textContent).toBe('—')
  })

  it('con grupo de release lo pone como texto, sin ficha, bajo la resolución', async () => {
    await montarFila(elemento({}))
    expect(celdas()[1].querySelector('.bib-l2 .detcard-plano')!.textContent).toBe('FLUX')
    expect(celdas()[1].querySelector('.value-chip')).toBeNull()
  })

  it('sin petición no pone nada bajo las insignias, y una real sale con las mismas palabras que en los pósters', async () => {
    await montarFila(elemento({ request_status: 'Sin petición' }))
    expect(celdas()[3].querySelector('.bib-l2')!.textContent).toBe('')
    await desmontar()
    await montarFila(elemento({ request_status: 'Compatible' }))
    expect(celdas()[3].querySelector('.bib-l2 .badge')!.textContent).toBe('Petición: Compatible')
  })

  it('una temporada o capítulo sin petición propia dice de quién la hereda, atenuada', async () => {
    await montarFila(elemento({ item_type: 'season', request_status: 'Sin petición', peticion_heredada: 'serie' }))
    const heredada = celdas()[3].querySelector('.bib-l2 .badge')!
    expect(heredada.textContent).toBe('Petición: de la serie')
    expect(heredada.classList.contains('bib-peticion-heredada')).toBe(true)
    await desmontar()
    await montarFila(elemento({ item_type: 'episode', request_status: 'Sin petición', peticion_heredada: 'temporada' }))
    expect(celdas()[3].querySelector('.bib-l2')!.textContent).toBe('Petición: de la temporada')
  })

  it('un capítulo sin póster no reserva el hueco de la carátula', async () => {
    await montarFila(elemento({ item_type: 'episode', title: 'Serie S01E02 - X', season_number: 1, episode_number: 2, poster_url: null }))
    expect(document.querySelector('.bib-miniatura')).toBeNull()
    await desmontar()
    await montarFila(elemento({ poster_url: null }))
    expect(document.querySelector('.bib-miniatura')).not.toBeNull()
  })

  it('sin grupo de release dice «sin grupo» en vez de dejar un hueco', async () => {
    await montarFila(elemento({ release_group: null, provider: null }))
    expect(sinTamano(celdas()[1].querySelector('.bib-l2')!)).toBe('sin grupo')
    expect(celdas()[1].querySelector('.value-chip')).toBeNull()
  })

  it('una serie con varios grupos los junta en «Varios»', async () => {
    await montarFila(elemento({ item_type: 'series', release_group: null, release_groups: ['FLUX', 'NTb'], provider: null }))
    expect(sinTamano(celdas()[1].querySelector('.bib-l2')!)).toBe('Varios (2)')
  })

  it('el póster pide w154, como el del Panel', async () => {
    await montarFila(elemento({ poster_url: 'https://image.tmdb.org/t/p/w500/abc.jpg' }))
    expect(document.querySelector('.poster-thumb.bib-miniatura')).not.toBeNull()
    expect(document.querySelector<HTMLImageElement>('.bib-miniatura img')!.getAttribute('src')).toContain('w154')
  })
})

// La regla del brillo en lo vivo (DESIGN.md): una sola acción principal por vista.
describe('las acciones', () => {
  it('en la tabla se repiten en cada fila y ninguna lleva el brillo del botón principal', async () => {
    await montarFila(elemento({}))
    const botones = [...document.querySelectorAll<HTMLButtonElement>('td.col-actions button')]
    // Each names its item, so a screen reader's list of buttons doesn't hear one «Subir» per row.
    const titulo = document.querySelector('.bib-titulo-enlace')!.textContent
    expect(botones.map(b => b.getAttribute('aria-label'))).toEqual([`Subir ${titulo}`, `Petición ${titulo}`])
    expect(botones.every(b => b.classList.contains('btn-secondary') && !b.classList.contains('btn-primary'))).toBe(true)
  })

  it('en la ficha solo «Subir» es la principal', async () => {
    await montar(<LibraryActionButtons item={elemento({})} onAction={() => {}} />)
    const clase = (nombre: string) => document.querySelector(`button[aria-label="${nombre}"]`)!.className
    expect(clase('Subir')).toContain('btn-primary')
    expect(clase('Petición')).toContain('btn-secondary')
  })
})

// Carpeta manual: sin ficha de TMDb confirmada no se sube.
describe('por identificar', () => {
  const porIdentificar = elemento({ instance_type: 'carpeta', instance_name: 'Manual', tmdb_id: null, por_identificar: true })

  it('en la tabla, Estado lleva la chapa «Por identificar», que pide identificarla sin abrir la ficha, y «Subir» se apaga', async () => {
    const onAction = vi.fn()
    const onSelect = vi.fn()
    await montar(
      <table><tbody>
        <LibraryTreeRow item={porIdentificar} depth={0} instances={INSTANCIAS} onSelect={onSelect} onAction={onAction} />
      </tbody></table>,
    )
    const chapa = celdas()[2].querySelector<HTMLButtonElement>('button.bib-chip-identificar')!
    expect(chapa.textContent).toBe('Por identificar')
    expect(chapa.className).toContain('status-pending')
    chapa.dispatchEvent(new MouseEvent('click', { bubbles: true }))
    expect(onAction).toHaveBeenCalledWith('identificar', porIdentificar)
    expect(onSelect).not.toHaveBeenCalled()
    expect(document.querySelector<HTMLButtonElement>('button[aria-label^="Subir "]')!.disabled).toBe(true)
  })

  it('en la ficha la principal pasa a «Identificar» y «Subir» queda apagado', async () => {
    const onAction = vi.fn()
    await montar(<LibraryActionButtons item={porIdentificar} onAction={onAction} />)
    const identificar = [...document.querySelectorAll('button')].find(b => b.textContent === 'Identificar')!
    expect(identificar.className).toContain('btn-primary')
    const subir = document.querySelector<HTMLButtonElement>('button[aria-label="Subir"]')!
    expect(subir.disabled).toBe(true)
    expect(subir.className).not.toContain('btn-primary')
    identificar.dispatchEvent(new MouseEvent('click', { bubbles: true }))
    expect(onAction).toHaveBeenCalledWith('identificar', porIdentificar)
  })
})

describe('en la tabla de la ficha', () => {
  it('una temporada se distingue por su número, sin el nombre de la serie delante', async () => {
    await montar(
      <table><tbody>
        <LibraryTreeRow item={elemento({ item_type: 'season', title: 'La casa de papel - Temporada 2', season_number: 2, year: 2015 })}
          depth={0} instances={INSTANCIAS} onSelect={() => {}} onAction={() => {}} tituloCorto />
      </tbody></table>,
    )
    expect(document.querySelector('a.bib-titulo-enlace')!.textContent).toBe('Temporada 2')
  })
})
