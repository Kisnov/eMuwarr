// @vitest-environment jsdom
/**
 * El asistente de subida de punta a punta, con el servidor simulado: lo que pide, lo que enseña y lo que encola
 * en cada camino (película, pack de temporada, varias temporadas, varios capítulos), y cómo se cierra.
 */
import { act, useEffect } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('../../api/nomenclature', () => ({
  getEmuSources: vi.fn(), getEmuProviders: vi.fn(), getNomenclatureFields: vi.fn(),
  previewNomenclatureFields: vi.fn(), saveNomenclatureFields: vi.fn(),
  previewTrackRemux: vi.fn(), applyTrackRemux: vi.fn(),
}))
vi.mock('../../api/uploads', () => ({
  queueUpload: vi.fn(), queueTanda: vi.fn(), getExistingJobForItem: vi.fn(), runUploadChecks: vi.fn(), getUploadChecksProgress: vi.fn(),
  fetchTrackersParaSubir: vi.fn(), fetchReglasTracker: vi.fn(), fetchElegibilidad: vi.fn(),
}))
vi.mock('../../api/library', () => ({
  getLibrary: vi.fn(), getMediaInfoReport: vi.fn(), suggestProvider: vi.fn(),
  getEmuComparisons: vi.fn(), getEmuSyncStatus: vi.fn(), getLibraryItem: vi.fn(),
}))
vi.mock('../../api/requests', () => ({ getRequestDetail: vi.fn() }))
vi.mock('../../api/seasonPack', () => ({
  previewSeasonPack: vi.fn(), getSeasonPlanProgress: vi.fn(), getSeasonEpisodeNames: vi.fn(),
  cancelSeasonPackPreview: vi.fn(), getSeasonEpisodeMediaInfo: vi.fn(), getSeasonEpisodeRemuxPreview: vi.fn(),
  previewSeasonPackFields: vi.fn(), getSeasonPackAudio: vi.fn(),
}))
vi.mock('../../api/eventos', () => ({ seguirProgreso: vi.fn(() => () => {}) }))
vi.mock('../../api/settings', () => ({ fetchSettings: vi.fn() }))
vi.mock('../../api/instances', () => ({ getInstances: vi.fn(async () => [{ id: 3, type: 'radarr', name: 'Radarr', url: 'http://radarr.lan' }]) }))
vi.mock('../../api/notifications', () => ({ avisarSubidaPreparada: vi.fn(async () => ({ ok: true, id: 1 })) }))
// La sección del asistente puede estar oculta (se mira otra): de eso depende que avise por la campana.
const seccion = vi.hoisted(() => ({ visible: true }))
vi.mock('../../context/SeccionVisible', async original => ({
  ...(await original<typeof import('../../context/SeccionVisible')>()),
  useSeccionVisible: () => seccion.visible,
  // eslint-disable-next-line react-hooks/exhaustive-deps -- as the real one: only when it is shown
  useAlEntrar: (run: () => void) => useEffect(() => { if (seccion.visible) run() }, [seccion.visible]),
}))

import { ApiClientError } from '../../api/client'
import * as nom from '../../api/nomenclature'
import * as subidas from '../../api/uploads'
import * as biblioteca from '../../api/library'
import * as temporada from '../../api/seasonPack'
import { getRequestDetail } from '../../api/requests'
import { fetchSettings } from '../../api/settings'
import { avisarSubidaPreparada } from '../../api/notifications'
import { seguirProgreso } from '../../api/eventos'
import type { TrackRemuxPreview } from '../../api/nomenclature'
import type { LibraryItemResponse, SeasonPackPlanResponse, UploadJob } from '../../types/api'
import { PantallaAsistente } from '../asistente/PantallaAsistente'
import { boton, campo, tarjeta, desmontar, diferida, elegir, escribir, esperar, montar, pulsar, repintar, texto } from './dom'

const m = vi.mocked

// La respuesta de /library/emu-comparisons para un elemento, con la conclusión que diría el servidor.
const una = (c: biblioteca.EmuComparison, conclusion: biblioteca.ConclusionDuplicados | null = null) => ({ comparaciones: [c], conclusion })
const DUPLICADO: biblioteca.ConclusionDuplicados = {
  nivel: 'duplicado', clase: 'igual', texto: 'Ya hay 1 torrent con tu misma calidad: la subida sería un duplicado.', ya_lo_tiene: true,
}

/** El modal abierto encima de los demás (los de MediaInfo, pistas y nombres se abren sobre el asistente). */
// La fila de una tanda (temporada o capítulo) en la lista que hace de selector.
const filaDeLaTanda = (titulo: string) =>
  [...document.querySelectorAll<HTMLButtonElement>('.asist-lista-boton')].find(b => b.textContent?.includes(titulo))
const dialogoDeArriba = () => [...document.querySelectorAll<HTMLElement>('[role="dialog"]')].pop()!

/** Las pestañas del paso «Nombre y pistas» (Nomenclatura, Pistas, MediaInfo). */
const pestana = (nombre: string) =>
  [...document.querySelectorAll<HTMLElement>('[role="tab"]')].find(t => t.textContent?.startsWith(nombre))
const abrirPestana = async (nombre: string) => { await pulsar(await esperar(() => pestana(nombre))) }

function elemento(parcial: Partial<LibraryItemResponse>): LibraryItemResponse {
  return {
    id: 1, item_type: 'movie', title: 'Dune', display_title: null, year: 2021, original_title: null,
    instance_type: null, instance_name: null, instance_id: null, external_id: null, tmdb_id: null, imdb_id: null,
    tvdb_id: null, mal_id: null, title_slug: null, season_number: null, episode_number: null, parent_id: null,
    path: null, quality: null, resolution: '1080p', source: null, provider: null, provider_label: null,
    video_codec: 'x264', audio_codec: null, audio_languages: null, has_spanish_audio: 1, has_spanish_subs: 1,
    has_spanish_ok: 1, subtitle_languages: null, size_bytes: null, local_status: 'Disponible',
    request_status: '', nomenclature_status: '', updated_at: null,
    ...parcial,
  } as LibraryItemResponse
}

const PELICULA = elemento({ id: 10 })
const TEMPORADA = elemento({ id: 20, item_type: 'season', title: 'Serie - Temporada 1', season_number: 1 })
const SERIE = elemento({ id: 30, item_type: 'series', title: 'Serie' })
const T1 = elemento({ id: 31, item_type: 'season', title: 'Serie - Temporada 1', season_number: 1, parent_id: 30 })
const T2 = elemento({ id: 32, item_type: 'season', title: 'Serie - Temporada 2', season_number: 2, parent_id: 30 })
const E1 = elemento({ id: 21, item_type: 'episode', title: 'Serie S01E01 - Piloto', season_number: 1, episode_number: 1, parent_id: 20 })
const E2 = elemento({ id: 22, item_type: 'episode', title: 'Serie S01E02 - Segundo', season_number: 1, episode_number: 2, parent_id: 20 })

const CAMPOS = {
  title: 'Dune', year: '2021', resolution: '1080p', source: 'WEB-DL', provider: 'AMZN', video_codec: 'x264',
  audio_summary: 'Castellano DD 5.1', subs: 'SUBS', tag: 'GRP',
}

function respuestaCampos(extra: Partial<typeof CAMPOS> = {}) {
  return {
    fields: { ...CAMPOS, ...extra }, torrent_name: '', internal_mkv_title: '', blocked: false,
    title_options: [
      { value: 'Dune', kind: 'spanish', label: 'Español' },
      { value: 'Dune: Part One', kind: 'english', label: 'Original' },
    ],
  }
}

const PISTAS: TrackRemuxPreview = {
  status: 'preview', errors: [], warnings: [], track_mode: 'reorder_rename',
  ordered_tracks: [
    { id: 0, type: 'video', language: 'und', current_name: '', new_name: 'Vídeo', default_after: true },
    { id: 1, type: 'audio', language: 'spa', current_name: 'Spanish', new_name: 'Castellano DD 5.1', default_after: true },
    { id: 2, type: 'audio', language: 'und', current_name: '', new_name: 'DD 2.0', default_after: false, sin_idioma: true },
  ],
  tracks: [
    { id: 0, type: 'video', language: 'und' }, { id: 1, type: 'audio', language: 'spa' },
    { id: 2, type: 'audio', language: 'und' },
  ],
  idiomas_elegibles: [{ code: 'spa', label: 'Castellano' }, { code: 'eng', label: 'Inglés' }],
} as unknown as TrackRemuxPreview

const LISTO = { ready: true, checks: [{ id: 'renameable', label: 'Se puede renombrar', status: 'pass', message: '' }] }
const ENTORNO = { ready: true, checks: [{ id: 'emuwarez', label: 'eMuwarez responde', status: 'pass', message: '' }] }
const SIN_TIPO = { ready: false, checks: [{ id: 'tipo', label: 'No se sabe el tipo de la copia', status: 'fail',
  message: 'No se sabe el tipo de esta copia (sin Source): elígelo en el resumen' }] }
const selectorDeTipo = () => document.querySelector<HTMLSelectElement>('select[aria-label="Tipo de la copia"]')

function plan(extra: Partial<SeasonPackPlanResponse> = {}): SeasonPackPlanResponse {
  return {
    status: 'valid', errors: [], warnings: [], season_pack_title: 'Serie (2020) S01 1080p WEB-DL DD 5.1 x264-GRP',
    episodes: [{}, {}] as SeasonPackPlanResponse['episodes'],
    series_title: 'Serie', year: 2020, season_number: 1, resolution: '1080p', source: 'WEB-DL', provider: 'AMZN',
    video_codec: 'x264', audio_summary: 'DD 5.1', subtitle_summary: 'SUBS', release_tag: 'GRP',
    pistas_sin_idioma: [{ posicion: 1, pista: 'DD 5.1', capitulos: [1, 2] }],
    idiomas_elegibles: [{ code: 'spa', label: 'Castellano' }, { code: 'eng', label: 'Inglés' }],
    idiomas_audio: {},
    ...extra,
  }
}

// Lo que responde el servidor a «Subir todas»: una subida por elemento y tracker, salvo las que `motivo` bloquea.
function tandaEncolada(motivo: (id: number, tracker: string) => string | undefined = () => undefined) {
  return async (elementos: subidas.ElementoTanda[], trackers: string[]) => {
    const resultados = elementos.flatMap(e => trackers.map(tracker => {
      const m = motivo(e.item_id, tracker)
      return { item_id: e.item_id, tracker, status: m ? 'blocked' as const : 'queued' as const, job_id: m ? null : 99, errors: m ? [m] : [] }
    }))
    const encolados = resultados.filter(r => r.status === 'queued').length
    return { lote_id: encolados ? '0123456789ab' : null, encolados, saltados: resultados.length - encolados, resultados }
  }
}
// La tanda entera va en una sola petición, sin encolar nada una a una.
function tandaEnviada() {
  expect(subidas.queueTanda).toHaveBeenCalledTimes(1)
  expect(subidas.queueUpload).not.toHaveBeenCalled()
  const [elementos, trackers] = m(subidas.queueTanda).mock.calls[0]
  return { elementos, trackers, ids: elementos.map(e => e.item_id) }
}

const onClose = vi.fn()
const onDone = vi.fn()
const onNavigate = vi.fn()

function abrir(item: LibraryItemResponse, extra: Partial<Parameters<typeof PantallaAsistente>[0]> = {}) {
  return montar(<PantallaAsistente item={item} onClose={onClose} onDone={onDone} onNavigate={onNavigate} {...extra} />)
}

beforeEach(() => {
  vi.clearAllMocks()
  // What one test typed in a Resumen is kept per item (utils/borradorSubida.ts): not for the next test.
  sessionStorage.clear()
  m(fetchSettings).mockResolvedValue({ upload_tags: ['GRP', 'OTRO'] } as Awaited<ReturnType<typeof fetchSettings>>)
  m(nom.getEmuSources).mockResolvedValue({ sources: [{ code: 'WEB-DL', label: 'WEB-DL' }, { code: 'BluRay', label: 'BluRay' }] } as never)
  m(nom.getEmuProviders).mockResolvedValue({ providers: [{ code: 'AMZN', name: 'Amazon' }, { code: 'NF', name: 'Netflix' }] } as never)
  m(nom.getNomenclatureFields).mockResolvedValue(respuestaCampos() as never)
  m(nom.previewNomenclatureFields).mockImplementation(async (_id, f) => ({
    torrent_name: `${f.title} ${f.source}${f.provider ? ` ${f.provider}` : ''} [${f.tag}]`,
    internal_mkv_title: `${f.title}.mkv`,
  }) as never)
  m(nom.saveNomenclatureFields).mockResolvedValue({} as never)
  m(nom.previewTrackRemux).mockResolvedValue(PISTAS)
  // El Resumen: catálogo sin nada, sin petición en la ficha.
  m(biblioteca.getEmuComparisons).mockResolvedValue(una({ available: true, message: null, matches: [], in_catalog: 0 }))
  m(biblioteca.getLibraryItem).mockResolvedValue(elemento({ peticion: null }))
  m(subidas.getExistingJobForItem).mockResolvedValue(null)
  m(subidas.runUploadChecks).mockImplementation(async (_id, alcance) => (alcance === 'environment' ? ENTORNO : LISTO) as never)
  m(subidas.getUploadChecksProgress).mockResolvedValue({ checks: [] } as never)
  m(subidas.queueUpload).mockResolvedValue({ status: 'queued', job: { id: 99 } } as never)
  m(subidas.queueTanda).mockImplementation(tandaEncolada())
  // Solo eMuwarez: sin otro tracker con clave, el Resumen no enseña la elección.
  m(subidas.fetchTrackersParaSubir).mockResolvedValue([{ id: 'emu', nombre: 'eMuwarez' }])
  m(subidas.fetchReglasTracker).mockImplementation(async (_id, tracker) =>
    ({ tracker, permitido: true, motivo: 'Audio en castellano.', variante: null }))
  // Sin respuesta de /upload/elegibilidad, todo sigue con la regla de eMuwarez.
  m(subidas.fetchElegibilidad).mockRejectedValue(new Error('sin elegibilidad'))
  m(temporada.previewSeasonPack).mockResolvedValue(plan())
  m(temporada.getSeasonPlanProgress).mockResolvedValue({ done: 0, total: 0, current_title: null })
  m(temporada.previewSeasonPackFields).mockImplementation(async (_id, f) => ({
    torrent_name: `${f.title} S01 ${f.source} ${f.audio_summary} [${f.tag}]`,
  }) as never)
  m(temporada.cancelSeasonPackPreview).mockResolvedValue(undefined as never)
})

afterEach(desmontar)

// Los capítulos de una tanda, en la lista de «Nombre y pistas»: los de las pruebas son el 21 y el 22, en ese orden.
const elegirCapitulo = (id: 21 | 22) =>
  pulsar(document.querySelectorAll<HTMLButtonElement>('[aria-label="Capítulos de la tanda"] button')[id - 21])

const trackerReport = (name: string) => [...document.querySelectorAll('.asist-dato-nota')]
  .find(el => el.querySelector('strong')?.textContent === name)?.textContent

const escribirDescripcion = (area: HTMLTextAreaElement, value: string) => act(async () => {
  Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')!.set!.call(area, value)
  area.dispatchEvent(new Event('input', { bubbles: true }))
})

describe('película', () => {
  it('si el archivo no es accesible, el error se anuncia y dice qué comprobar', async () => {
    m(nom.getNomenclatureFields).mockRejectedValueOnce(new Error('Archivo no accesible desde la app: /data/peli.mkv'))
    await abrir(PELICULA)
    const alerta = await esperar(() => document.querySelector('.asist-pantalla [role="alert"]'))
    expect(alerta!.textContent).toContain('/data/peli.mkv')
    expect(alerta!.textContent).toContain('misma ruta que en Radarr/Sonarr')
    await pulsar(boton('↻ Reintentar'))
    await esperar(() => texto().includes('Dune WEB-DL AMZN [GRP]'))
  })

  it('lo que sale del archivo se lee en filas, no en campos apagados, y los editables van arriba', async () => {
    await abrir(PELICULA)
    await esperar(() => texto().includes('Dune WEB-DL AMZN [GRP]'))
    expect(document.querySelectorAll('.asist-rejilla-campos input:disabled')).toHaveLength(0)
    expect([...document.querySelectorAll('.asist-derivados dt')].map(d => d.textContent))
      .toEqual(['Año?', 'Resolución?', 'Códec de vídeo?', 'Audio?', 'Subtítulos?'])
    expect(campo('Tag')).toBeDefined()
  })

  it('carga la nomenclatura, comprueba y encola con lo elegido', async () => {
    await abrir(PELICULA)
    await esperar(() => texto().includes('Dune WEB-DL AMZN [GRP]'))
    expect(nom.getNomenclatureFields).toHaveBeenCalledWith(10)
    expect(nom.previewTrackRemux).toHaveBeenCalledWith(10)
    expect(texto()).toContain('Dune.mkv')

    await elegir(campo('Tag'), 'OTRO')
    await esperar(() => texto().includes('Dune WEB-DL AMZN [OTRO]'))

    await pulsar(boton('Continuar'))
    await esperar(() => texto().includes('✓ Todo listo para subir'))
    expect(nom.saveNomenclatureFields).toHaveBeenCalledWith(10, expect.objectContaining({ tag: 'OTRO' }))
    expect(subidas.runUploadChecks).toHaveBeenCalledWith(10, undefined, undefined, undefined, 'emu')
    expect(texto()).toContain('¿Seguro que quieres subir «Dune» a eMuwarez?')

    await pulsar(boton('Subir a eMuwarez'))
    await esperar(() => onClose.mock.calls.length > 0)
    expect(subidas.queueUpload).toHaveBeenCalledWith(
      10, {}, LISTO, { ordered_tracks: PISTAS.ordered_tracks }, undefined, undefined, undefined,
      { anonimo: null, personalRelease: null }, 'emu', '', false, undefined, undefined, false)
    expect(onDone).toHaveBeenCalled()
    expect(onNavigate).toHaveBeenCalledWith('uploads')
  })

  it('las casillas Anónimo y Personal release salen con lo del grupo y lo cambiado viaja al encolar', async () => {
    m(fetchSettings).mockResolvedValue({
      upload_tags: ['GRP', 'OTRO'], upload_tags_personal_release: ['grp'], upload_tags_anonimos: [],
    } as unknown as Awaited<ReturnType<typeof fetchSettings>>)
    await abrir(PELICULA)
    await esperar(() => texto().includes('Dune WEB-DL AMZN [GRP]'))
    await pulsar(boton('Continuar'))
    await esperar(() => texto().includes('✓ Todo listo para subir'))
    const casilla = (nombre: string) => [...document.querySelectorAll<HTMLLabelElement>('.asist-marcas label')]
      .find(l => l.textContent?.includes(nombre))!.querySelector('input')!
    expect(casilla('Personal release').checked).toBe(true)
    expect(casilla('Anónimo').checked).toBe(false)
    await pulsar(casilla('Anónimo'))
    expect(casilla('Anónimo').checked).toBe(true)
    await pulsar(boton('Subir a eMuwarez'))
    await esperar(() => onClose.mock.calls.length > 0)
    expect(subidas.queueUpload).toHaveBeenCalledWith(
      10, {}, LISTO, { ordered_tracks: PISTAS.ordered_tracks }, undefined, undefined, undefined,
      { anonimo: true, personalRelease: null }, 'emu', '', false, undefined, undefined, false)
  })

  it('las casillas siguen las marcas de cada tracker elegido; si no coinciden, cada subida lleva las del suyo', async () => {
    m(subidas.fetchTrackersParaSubir).mockResolvedValue([{ id: 'emu', nombre: 'eMuwarez' }, { id: 'nobs', nombre: 'N.O.B.S' }])
    m(fetchSettings).mockResolvedValue({
      upload_tags: ['GRP'], upload_tags_personal_release: [], upload_tags_anonimos: [],
      marcas_por_tracker: { nobs: { personal_release: [], anonimos: ['GRP'] } },
    } as unknown as Awaited<ReturnType<typeof fetchSettings>>)
    await abrir(PELICULA)
    await esperar(() => texto().includes('Dune WEB-DL AMZN [GRP]'))
    await pulsar(boton('Continuar'))
    await esperar(() => texto().includes('✓ Todo listo para subir'))
    const casilla = (nombre: string) => [...document.querySelectorAll<HTMLLabelElement>('.asist-marcas label')]
      .find(l => l.textContent?.includes(nombre))!.querySelector('input')!
    expect(casilla('Anónimo').checked).toBe(false)
    expect(texto()).toContain('aquí cambia solo esta subida')

    await pulsar(casilla('eMuwarez'))
    await pulsar(casilla('N.O.B.S'))
    expect(casilla('Anónimo').checked).toBe(true)  // solo N.O.B.S: sus marcas

    await pulsar(casilla('eMuwarez'))
    expect(casilla('Anónimo').indeterminate).toBe(true)
    expect(casilla('Personal release').indeterminate).toBe(false)
    expect(texto()).toContain('cada subida lleva lo que tenga marcado su grupo en Configuración para su tracker')
    await pulsar(boton('Subir a eMuwarez y N.O.B.S'))
    await esperar(() => onClose.mock.calls.length > 0)
    expect(m(subidas.queueUpload).mock.calls.map(c => c[7])).toEqual(
      [{ anonimo: null, personalRelease: null }, { anonimo: null, personalRelease: null }])
  })

  it('con otro tracker con clave, se elige en el Resumen y sale una subida por tracker, eMuwarez primero', async () => {
    m(subidas.fetchTrackersParaSubir).mockResolvedValue([{ id: 'emu', nombre: 'eMuwarez' }, { id: 'nobs', nombre: 'N.O.B.S' }])
    await abrir(PELICULA)
    await esperar(() => texto().includes('Dune WEB-DL AMZN [GRP]'))
    await pulsar(boton('Continuar'))
    await esperar(() => texto().includes('✓ Todo listo para subir'))
    const casilla = (nombre: string) => [...document.querySelectorAll<HTMLLabelElement>('.asist-marcas label')]
      .find(l => l.textContent?.includes(nombre))!.querySelector('input')!
    expect(casilla('eMuwarez').checked).toBe(true)
    expect(casilla('N.O.B.S').checked).toBe(false)

    await pulsar(casilla('N.O.B.S'))
    expect(texto()).toContain('a eMuwarez y N.O.B.S?')
    await pulsar(boton('Subir a eMuwarez y N.O.B.S'))
    await esperar(() => onClose.mock.calls.length > 0)
    const llamadas = m(subidas.queueUpload).mock.calls
    expect(llamadas.map(c => c[8])).toEqual(['emu', 'nobs'])
    expect(llamadas.every(c => c[0] === 10)).toBe(true)
  })

  it('without the eMuwarez key, the only tracker with one is the chosen one and the upload goes there', async () => {
    m(subidas.fetchTrackersParaSubir).mockResolvedValue([{ id: 'nobs', nombre: 'N.O.B.S' }])
    await abrir(PELICULA)
    await esperar(() => texto().includes('Dune WEB-DL AMZN [GRP]'))
    await pulsar(boton('Continuar'))
    await esperar(() => texto().includes('✓ Todo listo para subir'))
    const casillas = [...document.querySelectorAll<HTMLInputElement>('.asist-marcas input')]
    const nobs = casillas.find(c => c.closest('label')?.textContent?.includes('N.O.B.S'))!
    expect(nobs.checked).toBe(true)
    await pulsar(boton('Subir a N.O.B.S'))
    await esperar(() => onClose.mock.calls.length > 0)
    expect(m(subidas.queueUpload).mock.calls.map(c => c[8])).toEqual(['nobs'])
    // Its own rules are asked for, though it is the only one.
    expect(subidas.fetchElegibilidad).toHaveBeenCalled()
  })

  it('el Resumen dice lo que ya hay en cada tracker elegido, con su catálogo', async () => {
    m(subidas.fetchTrackersParaSubir).mockResolvedValue([{ id: 'emu', nombre: 'eMuwarez' }, { id: 'nobs', nombre: 'N.O.B.S' }])
    m(biblioteca.getEmuComparisons).mockImplementation(async (_ids, _tuya, tracker) => (tracker === 'nobs'
      ? una({
        available: true, message: null,
        matches: [{ name: 'Dune 2021 2160p', resolution: '2160p', source: 'WEB-DL', codec: null, has_spanish: 1, size: 1, veredicto: 'peor' }],
      }, { nivel: 'peor', clase: 'peor', texto: 'Tu copia es peor que todo lo que ya hay: N.O.B.S probablemente la rechace.', ya_lo_tiene: true })
      : una({ available: true, message: null, matches: [] })))
    await abrir(PELICULA)
    await esperar(() => texto().includes('Dune WEB-DL AMZN [GRP]'))
    await pulsar(boton('Continuar'))
    await esperar(() => texto().includes('Nada de esto está en eMuwarez todavía.'))
    const titulos = () => [...document.querySelectorAll('.asist-resumen-yahay .asist-panel-titulo')].map(h => h.textContent)
    expect(titulos()).toEqual(['En eMuwarez ya hay'])

    const casilla = (nombre: string) => [...document.querySelectorAll<HTMLLabelElement>('.asist-marcas label')]
      .find(l => l.textContent?.includes(nombre))!.querySelector('input')!
    await pulsar(casilla('N.O.B.S'))
    await esperar(() => texto().includes('N.O.B.S probablemente la rechace'))
    expect(titulos()).toEqual(['En eMuwarez ya hay', 'En N.O.B.S ya hay'])
    expect(biblioteca.getEmuComparisons).toHaveBeenCalledWith([10], { resolution: '1080p', source: 'WEB-DL' }, 'nobs')
  })

  it('el Resumen dice las normas de idioma de cada tracker y no sube a uno que no lo admite', async () => {
    m(subidas.fetchTrackersParaSubir).mockResolvedValue([{ id: 'emu', nombre: 'eMuwarez' }, { id: 'nobs', nombre: 'N.O.B.S' }])
    m(subidas.fetchReglasTracker).mockImplementation(async (_id, tracker) => (tracker === 'nobs'
      ? { tracker, permitido: false, motivo: 'N.O.B.S no lo admite: el audio (cat) no está en castellano ni latino.', variante: null }
      : { tracker, permitido: true, motivo: 'El audio está en castellano.', variante: null }))
    await abrir(PELICULA)
    await esperar(() => texto().includes('Dune WEB-DL AMZN [GRP]'))
    await pulsar(boton('Continuar'))
    await esperar(() => texto().includes('✓ Todo listo para subir'))
    await esperar(() => texto().includes('N.O.B.S: ✗ N.O.B.S no lo admite'))
    expect(subidas.fetchReglasTracker).toHaveBeenCalledWith(10, 'nobs', undefined, undefined, undefined)
    const casilla = (nombre: string) => [...document.querySelectorAll<HTMLLabelElement>('.asist-marcas label')]
      .find(l => l.textContent?.includes(nombre))!.querySelector('input')!
    const pie = () => document.querySelector('.asist-pie-estado')!
    await pulsar(casilla('N.O.B.S'))
    // The footer says why the button is off, not that everything is ready.
    await esperar(() => pie().textContent === '✗ N.O.B.S no lo admite: el audio (cat) no está en castellano ni latino.')
    expect(pie().className).toContain('asist-error')
    expect(boton('Subir a eMuwarez y N.O.B.S')!.disabled).toBe(true)
    expect(texto()).not.toContain('Se iniciará la subida real.')
    await pulsar(casilla('N.O.B.S'))
    await esperar(() => pie().textContent === '✓ Todo listo para subir')
    expect(boton('Subir a eMuwarez')!.disabled).toBe(false)
    await pulsar(casilla('eMuwarez'))
    await esperar(() => pie().textContent === '✗ Elige al menos un tracker.')
  })

  it('de entrada sale marcado el principal, el primero de la lista, aunque no se sepa qué admite cada uno', async () => {
    m(subidas.fetchTrackersParaSubir).mockResolvedValue([{ id: 'nobs', nombre: 'N.O.B.S' }, { id: 'emu', nombre: 'eMuwarez' }])
    m(subidas.fetchElegibilidad).mockRejectedValue(new Error('503'))
    await abrir(PELICULA)
    await esperar(() => texto().includes('Dune WEB-DL AMZN [GRP]'))
    await pulsar(boton('Continuar'))
    await esperar(() => texto().includes('✓ Todo listo para subir'))
    await pulsar(boton('Subir a N.O.B.S'))
    await esperar(() => onClose.mock.calls.length > 0)
    expect(m(subidas.queueUpload).mock.calls.map(c => c[8])).toEqual(['nobs'])
  })

  it('without the list of trackers nothing goes up, not even to eMuwarez, until it is read', async () => {
    const list = [{ id: 'nobs', nombre: 'N.O.B.S' }, { id: 'emu', nombre: 'eMuwarez' }]
    m(subidas.fetchTrackersParaSubir).mockRejectedValue(new Error('503'))
    await abrir(PELICULA)
    await esperar(() => texto().includes('Dune WEB-DL AMZN [GRP]'))
    await pulsar(boton('Continuar'))
    await esperar(() => texto().includes('No se pudo leer a qué trackers puedes subir.'))
    expect(boton('Subir')!.disabled).toBe(true)
    expect(m(subidas.runUploadChecks)).not.toHaveBeenCalled()
    m(subidas.fetchTrackersParaSubir).mockResolvedValue(list)
    boton('Reintentar')!.focus()
    await pulsar(boton('Reintentar'))
    await esperar(() => texto().includes('✓ Todo listo para subir'))
    expect(texto()).not.toContain('No se pudo leer a qué trackers puedes subir.')
    expect(boton('Subir a N.O.B.S')!.disabled).toBe(false)
    // Its button is gone: the focus is on the step.
    expect(document.activeElement?.getAttribute('aria-current')).toBe('step')
  })

  it("a request's tracker is the starting one without the eligibility, and a late answer keeps what was ticked by hand", async () => {
    m(subidas.fetchTrackersParaSubir).mockResolvedValue([{ id: 'nobs', nombre: 'N.O.B.S' }, { id: 'emu', nombre: 'eMuwarez' }])
    const answer = diferida<Awaited<ReturnType<typeof subidas.fetchElegibilidad>>>()
    m(subidas.fetchElegibilidad).mockReturnValue(answer.promesa)
    await abrir(PELICULA, { preselect: { tracker: 'emu' } })
    await esperar(() => texto().includes('Dune WEB-DL AMZN [GRP]'))
    await pulsar(boton('Continuar'))
    await esperar(() => boton('Subir a eMuwarez')?.disabled === false)
    const box = (name: string) => [...document.querySelectorAll<HTMLLabelElement>('.asist-marcas label')]
      .find(l => l.textContent?.includes(name))!.querySelector('input')!
    await pulsar(box('N.O.B.S'))
    await pulsar(box('eMuwarez'))
    await act(async () => answer.resolver({ capitulos: [], trackers: ['nobs', 'emu'].map(tracker => (
      { tracker, nombre: tracker, permitido: true, motivo: '', variante: null })) }))
    await esperar(() => boton('Subir a N.O.B.S')?.disabled === false)
    expect(box('eMuwarez').checked).toBe(false)
  })

  describe('with the main tracker changed in Configuración while the wizard is open', () => {
    const rule = (tracker: string, permitido: boolean) => ({ tracker, nombre: tracker, permitido, motivo: '', variante: null })
    const answer = (...trackers: ReturnType<typeof rule>[]) =>
      m(subidas.fetchElegibilidad).mockResolvedValue({ trackers, capitulos: [] })
    const lista = (...ids: string[]) => m(subidas.fetchTrackersParaSubir).mockResolvedValue(ids.map(id => (
      { id, nombre: { emu: 'eMuwarez', nobs: 'N.O.B.S', mnv: 'Milnueve' }[id]! })))
    // The section is left and shown again.
    const show = (item: LibraryItemResponse, visible: boolean) => {
      seccion.visible = visible
      return repintar(<PantallaAsistente item={item} onClose={onClose} onDone={onDone} onNavigate={onNavigate} />)
    }
    afterEach(() => { seccion.visible = true })

    it('a season in the first step starts with the new one alone', async () => {
      m(biblioteca.getLibrary).mockResolvedValue({ items: [E1, E2], total: 2 } as never)
      lista('emu', 'nobs', 'mnv'); answer(rule('emu', false), rule('nobs', true), rule('mnv', true))
      await abrir(TEMPORADA)
      await esperar(() => tarjeta('Temporada entera'))
      await show(TEMPORADA, false)
      lista('nobs', 'emu', 'mnv'); answer(rule('nobs', true), rule('emu', false), rule('mnv', true))
      await show(TEMPORADA, true)
      await pulsar(await esperar(() => tarjeta('Temporada entera')))
      await esperar(() => !boton('Continuar')!.disabled)
      await pulsar(boton('Continuar'))
      await esperar(() => texto().includes('Serie S01') && !boton('Continuar')!.disabled)
      await pulsar(boton('Continuar'))
      await esperar(() => boton('Subir a N.O.B.S')?.disabled === false)
      expect(m(subidas.fetchElegibilidad)).toHaveBeenCalledTimes(2)
    })

    it('a film nobody chose trackers for follows it', async () => {
      lista('emu', 'nobs'); answer(rule('emu', true), rule('nobs', true))
      await abrir(PELICULA)
      await esperar(() => texto().includes('Dune WEB-DL AMZN [GRP]'))
      await pulsar(boton('Continuar'))
      await esperar(() => boton('Subir a eMuwarez')?.disabled === false)
      await show(PELICULA, false)
      lista('nobs', 'emu')
      const rules = diferida<Awaited<ReturnType<typeof subidas.fetchElegibilidad>>>()
      m(subidas.fetchElegibilidad).mockReturnValue(rules.promesa)
      const asked = m(subidas.fetchElegibilidad).mock.calls.length
      await show(PELICULA, true)
      await esperar(() => m(subidas.fetchElegibilidad).mock.calls.length > asked)
      // Until the answer nothing goes up, the earlier main tracker included.
      expect(boton('Subir a eMuwarez')!.disabled).toBe(true)
      expect(texto()).toContain('Mirando a qué trackers puedes subir…')
      await act(async () => rules.resolver({ trackers: [rule('nobs', true), rule('emu', true)], capitulos: [] }))
      await esperar(() => boton('Subir a N.O.B.S')?.disabled === false)
      expect(m(subidas.runUploadChecks).mock.lastCall![4]).toBe('nobs')
    })

    it('that film follows it too when what each tracker accepts can no longer be read', async () => {
      lista('emu', 'nobs'); answer(rule('emu', true), rule('nobs', true))
      await abrir(PELICULA)
      await esperar(() => texto().includes('Dune WEB-DL AMZN [GRP]'))
      await pulsar(boton('Continuar'))
      await esperar(() => boton('Subir a eMuwarez')?.disabled === false)
      await show(PELICULA, false)
      lista('nobs', 'emu'); m(subidas.fetchElegibilidad).mockRejectedValue(new Error('503'))
      await show(PELICULA, true)
      await esperar(() => boton('Subir a N.O.B.S')?.disabled === false)
      expect(boton('Subir a eMuwarez')).toBeFalsy()
    })

    const box = (name: string) => [...document.querySelectorAll<HTMLLabelElement>('.asist-marcas label')]
      .find(l => l.textContent?.includes(name))!.querySelector('input')!
    // The server answers in the list's order.
    const BOTH = [rule('emu', true), rule('nobs', true)]
    const NEW_FIRST = [...BOTH].reverse()

    it.each([['nobody chose trackers for follows it', false, 'Subir a N.O.B.S'], ['with trackers ticked by hand keeps them', true, 'Subir a eMuwarez']])(
      'a season already at its Resumen that %s', async (_, byHand, button) => {
        m(biblioteca.getLibrary).mockResolvedValue({ items: [E1, E2], total: 2 } as never)
        lista('emu', 'nobs'); answer(...BOTH)
        await abrir(TEMPORADA)
        await pulsar(await esperar(() => tarjeta('Temporada entera')))
        await esperar(() => !boton('Continuar')!.disabled)
        await pulsar(boton('Continuar'))
        await esperar(() => texto().includes('Serie S01') && !boton('Continuar')!.disabled)
        await pulsar(boton('Continuar'))
        await esperar(() => boton('Subir a eMuwarez')?.disabled === false)
        if (byHand) {
          await pulsar(box('N.O.B.S'))
          await pulsar(box('N.O.B.S'))
        }
        await show(TEMPORADA, false)
        lista('nobs', 'emu')
        const rules = diferida<Awaited<ReturnType<typeof subidas.fetchElegibilidad>>>()
        m(subidas.fetchElegibilidad).mockReturnValue(rules.promesa)
        const asked = m(subidas.fetchElegibilidad).mock.calls.length
        await show(TEMPORADA, true)
        await esperar(() => m(subidas.fetchElegibilidad).mock.calls.length > asked)
        // Until the answer nothing goes up, the earlier main tracker included.
        expect(boton('Subir a eMuwarez')!.disabled).toBe(true)
        expect(texto()).toContain('Mirando a qué trackers puedes subir…')
        await act(async () => rules.resolver({ trackers: NEW_FIRST, capitulos: [] }))
        await esperar(() => boton(button)?.disabled === false)
      })

    it('what a partial queue left to upload stays when the list changes, refused or not', async () => {
      m(biblioteca.getLibrary).mockResolvedValue({ items: [E1, E2], total: 2 } as never)
      sessionStorage.setItem(`emuwarr.borradorSubida.${TEMPORADA.id}`, JSON.stringify({
        descripcion: '', descripcionPorTracker: {}, trailer: '', trackers: ['nobs'], pendientes: true }))
      lista('emu', 'nobs', 'mnv'); answer(rule('emu', true), rule('nobs', true), rule('mnv', true))
      await abrir(TEMPORADA)
      await pulsar(await esperar(() => tarjeta('Temporada entera')))
      await esperar(() => !boton('Continuar')!.disabled)
      await pulsar(boton('Continuar'))
      await esperar(() => texto().includes('Serie S01') && !boton('Continuar')!.disabled)
      await pulsar(boton('Continuar'))
      await esperar(() => boton('Subir a N.O.B.S')?.disabled === false)
      await show(TEMPORADA, false)
      lista('mnv', 'emu', 'nobs'); answer(rule('mnv', true), rule('emu', true), rule('nobs', false))
      const asked = m(subidas.fetchElegibilidad).mock.calls.length
      await show(TEMPORADA, true)
      await esperar(() => m(subidas.fetchElegibilidad).mock.calls.length > asked && !texto().includes('Mirando a qué trackers puedes subir…'))
      expect([box('N.O.B.S').checked, box('eMuwarez').checked, box('Milnueve').checked]).toEqual([true, false, false])
      expect(JSON.parse(sessionStorage.getItem(`emuwarr.borradorSubida.${TEMPORADA.id}`)!).trackers).toEqual(['nobs'])
    })

    it.each([['a season', TEMPORADA], ['a film', PELICULA]])(
      'the question about an upload of %s that was cut off goes: its answer would send it to the new one', async (_, item) => {
        m(biblioteca.getLibrary).mockResolvedValue({ items: [E1, E2], total: 2 } as never)
        m(subidas.queueUpload).mockResolvedValue({ status: 'incierta', job: null, errors: ['Se cortó.'], incierta_job_id: 41 } as never)
        lista('emu', 'nobs'); answer(...BOTH)
        await abrir(item)
        if (item === TEMPORADA) {
          await pulsar(await esperar(() => tarjeta('Temporada entera')))
          await esperar(() => !boton('Continuar')!.disabled)
          await pulsar(boton('Continuar'))
        }
        await esperar(() => texto().includes(item === TEMPORADA ? 'Serie S01' : 'Dune WEB-DL AMZN [GRP]') && !boton('Continuar')!.disabled)
        await pulsar(boton('Continuar'))
        await esperar(() => boton('Subir a eMuwarez')?.disabled === false)
        await pulsar(boton('Subir a eMuwarez'))
        await esperar(() => boton('Ya lo he comprobado: subir'))
        await show(item, false)
        lista('nobs', 'emu'); answer(...NEW_FIRST)
        await show(item, true)
        await esperar(() => boton('Subir a N.O.B.S')?.disabled === false)
        expect(boton('Ya lo he comprobado: subir')).toBeFalsy()
        // Nor does it come back with the earlier tracker, where another season may be chosen by then.
        await pulsar(box('N.O.B.S'))
        await pulsar(box('eMuwarez'))
        await esperar(() => boton('Subir a eMuwarez')?.disabled === false)
        expect(boton('Ya lo he comprobado: subir')).toBeFalsy()
        expect(m(subidas.queueUpload).mock.calls.map(c => c[8])).toEqual(['emu'])
      })

    it('a film whose trackers end up the same keeps its question and its checks', async () => {
      m(subidas.queueUpload).mockResolvedValue({ status: 'incierta', job: null, errors: ['Se cortó.'], incierta_job_id: 41 } as never)
      lista('nobs', 'emu'); answer(rule('nobs', false), rule('emu', true))
      await abrir(PELICULA)
      await esperar(() => texto().includes('Dune WEB-DL AMZN [GRP]'))
      await pulsar(boton('Continuar'))
      await esperar(() => boton('Subir a eMuwarez')?.disabled === false)
      await pulsar(boton('Subir a eMuwarez'))
      await esperar(() => boton('Ya lo he comprobado: subir'))
      const checks = m(subidas.runUploadChecks).mock.calls.length
      await show(PELICULA, false)
      lista('nobs', 'emu', 'mnv'); answer(rule('nobs', false), rule('emu', true), rule('mnv', true))
      const asked = m(subidas.fetchElegibilidad).mock.calls.length
      await show(PELICULA, true)
      await esperar(() => m(subidas.fetchElegibilidad).mock.calls.length > asked && boton('Ya lo he comprobado: subir')?.disabled === false)
      expect(m(subidas.runUploadChecks).mock.calls.length).toBe(checks)
      expect(boton('Subir a eMuwarez')?.disabled).toBe(false)
    })

    it('a pack whose leftover tracker refuses it now is not stuck: it starts with the usual ones', async () => {
      m(biblioteca.getLibrary).mockResolvedValue({ items: [E1, E2], total: 2 } as never)
      m(temporada.previewSeasonPack).mockImplementation(async (...args) => (args[3] === 'nobs'
        ? plan({ status: 'blocked', errors: ['No admite sus idiomas.'], pistas_sin_idioma: [] }) : plan()) as never)
      sessionStorage.setItem(`emuwarr.borradorSubida.${TEMPORADA.id}`, JSON.stringify({
        descripcion: '', descripcionPorTracker: {}, trailer: '', trackers: ['nobs'], pendientes: true }))
      lista('emu', 'nobs'); answer(rule('emu', true), rule('nobs', false))
      await abrir(TEMPORADA)
      await pulsar(await esperar(() => tarjeta('Temporada entera')))
      await esperar(() => !boton('Continuar')!.disabled)
      await pulsar(boton('Continuar'))
      await esperar(() => texto().includes('Serie S01') && !boton('Continuar')!.disabled)
    })

    it('a pack plan refused by the earlier tracker is asked again with the new one', async () => {
      m(biblioteca.getLibrary).mockResolvedValue({ items: [E1, E2], total: 2 } as never)
      m(temporada.previewSeasonPack).mockImplementation(async (...args) => (args[3] === 'nobs'
        ? plan({ status: 'blocked', errors: ['Capítulos 1-2: grupo no admitido.'], fix: 'tag', pistas_sin_idioma: [] }) : plan()) as never)
      lista('nobs', 'emu'); answer(...NEW_FIRST)
      await abrir(TEMPORADA)
      await pulsar(await esperar(() => tarjeta('Temporada entera')))
      await esperar(() => !boton('Continuar')!.disabled)
      await pulsar(boton('Continuar'))
      await esperar(() => texto().includes('grupo no admitido'))
      expect(boton('Continuar')!.disabled).toBe(true)
      const plans = m(temporada.previewSeasonPack).mock.calls.length
      await show(TEMPORADA, false)
      lista('emu', 'nobs'); answer(...BOTH)
      await show(TEMPORADA, true)
      await esperar(() => boton('Continuar')?.disabled === false)
      expect(texto()).not.toContain('grupo no admitido')
      expect(m(temporada.previewSeasonPack).mock.calls.slice(plans).map(c => c[3])).toEqual(['emu'])
    })

    it('what was ticked by hand for an earlier choice does not hold back the next one', async () => {
      m(biblioteca.getLibrary).mockResolvedValue({ items: [T1, T2], total: 2 } as never)
      lista('emu', 'nobs'); answer(...BOTH)
      await abrir(SERIE)
      await pulsar(await esperar(() => boton('Temporada 1')))
      await esperar(() => !boton('Continuar')!.disabled)
      await pulsar(boton('Continuar'))
      await esperar(() => texto().includes('✓ 2 capítulo(s) listos'))
      await pulsar(boton('Continuar'))
      await esperar(() => boton('Subir a eMuwarez')?.disabled === false)
      await pulsar(box('N.O.B.S'))
      await pulsar(box('N.O.B.S'))
      await pulsar(boton('← Volver'))
      await pulsar(await esperar(() => boton('Volver a la selección')))
      await pulsar(await esperar(() => boton('Temporada 2')))
      await pulsar(boton('Continuar'))
      await esperar(() => texto().includes('✓ 2 capítulo(s) listos') && !boton('Continuar')!.disabled)
      await pulsar(boton('Continuar'))
      await esperar(() => boton('Subir todas a eMuwarez')?.disabled === false)
      await show(SERIE, false)
      lista('nobs', 'emu'); answer(...NEW_FIRST)
      await show(SERIE, true)
      await esperar(() => boton('Subir todas a N.O.B.S')?.disabled === false)
    })

    it('a batch at its Resumen waits for the rules of the new list and then goes to the new one', async () => {
      m(biblioteca.getLibrary).mockResolvedValue({ items: [T1, T2], total: 2 } as never)
      lista('emu', 'nobs'); answer(...BOTH)
      await abrir(SERIE)
      await pulsar(await esperar(() => boton('Temporada 1')))
      await pulsar(boton('Temporada 2'))
      await esperar(() => !boton('Continuar')!.disabled)
      await pulsar(boton('Continuar'))
      await esperar(() => texto().includes('✓ 2 capítulo(s) listos'))
      await pulsar(boton('Continuar'))
      await esperar(() => boton('Subir todas a eMuwarez')?.disabled === false)
      await show(SERIE, false)
      lista('nobs', 'emu')
      const rules = diferida<Awaited<ReturnType<typeof subidas.fetchElegibilidad>>>()
      m(subidas.fetchElegibilidad).mockReturnValue(rules.promesa)
      const asked = m(subidas.fetchElegibilidad).mock.calls.length
      await show(SERIE, true)
      await esperar(() => m(subidas.fetchElegibilidad).mock.calls.length > asked)
      expect(boton('Subir todas a eMuwarez')!.disabled).toBe(true)
      expect(texto()).not.toContain('✓ Todo listo')
      await act(async () => rules.resolver({ trackers: NEW_FIRST, capitulos: [] }))
      await esperar(() => boton('Subir todas a N.O.B.S')?.disabled === false)

      // Ticked by hand (a batch keeps no draft of it), another list leaves them alone.
      await pulsar(box('eMuwarez'))
      await pulsar(box('eMuwarez'))
      await show(SERIE, false)
      lista('emu', 'nobs'); answer(...BOTH)
      const before = m(subidas.fetchElegibilidad).mock.calls.length
      await show(SERIE, true)
      await esperar(() => m(subidas.fetchElegibilidad).mock.calls.length > before)
      await esperar(() => boton('Subir todas a N.O.B.S')?.disabled === false)
    })
  })

  it('the list arriving while «Continuar» saves still gets its checks', async () => {
    const list = diferida<Awaited<ReturnType<typeof subidas.fetchTrackersParaSubir>>>()
    m(subidas.fetchTrackersParaSubir).mockReturnValue(list.promesa)
    const save = diferida<never>()
    m(nom.saveNomenclatureFields).mockReturnValue(save.promesa)
    await abrir(PELICULA)
    await esperar(() => texto().includes('Dune WEB-DL AMZN [GRP]'))
    await pulsar(boton('Continuar'))
    await act(async () => list.resolver([{ id: 'nobs', nombre: 'N.O.B.S' }]))
    await act(async () => save.resolver({} as never))
    await esperar(() => boton('Subir a N.O.B.S')?.disabled === false)
    expect(m(subidas.runUploadChecks)).toHaveBeenCalledTimes(1)
  })

  it('con otro principal, eMuwarez marcado también tiene que admitirlo: las comprobaciones son las del primero', async () => {
    m(subidas.fetchTrackersParaSubir).mockResolvedValue([{ id: 'mnv', nombre: 'Milnueve' }, { id: 'emu', nombre: 'eMuwarez' }])
    m(subidas.fetchReglasTracker).mockImplementation(async (_id, tracker) => (tracker === 'emu'
      ? { tracker, permitido: false, motivo: 'Ni el audio (jpn) ni los subtítulos están en castellano.', variante: null }
      : { tracker, permitido: true, motivo: 'Anime.', variante: null }))
    await abrir(PELICULA)
    await esperar(() => texto().includes('Dune WEB-DL AMZN [GRP]'))
    await pulsar(boton('Continuar'))
    const casilla = (nombre: string) => [...document.querySelectorAll<HTMLLabelElement>('.asist-marcas label')]
      .find(l => l.textContent?.includes(nombre))!.querySelector('input')!
    await esperar(() => texto().includes('Milnueve: ✓ Anime.'))
    if (!casilla('Milnueve').checked) await pulsar(casilla('Milnueve'))
    if (!casilla('eMuwarez').checked) await pulsar(casilla('eMuwarez'))
    const pie = () => document.querySelector('.asist-pie-estado')!.textContent
    await esperar(() => pie() === '✗ eMuwarez: Ni el audio (jpn) ni los subtítulos están en castellano.')
    expect(m(subidas.runUploadChecks).mock.lastCall![4]).toBe('mnv')
    expect(boton('Subir a Milnueve y eMuwarez')!.disabled).toBe(true)
    await pulsar(casilla('eMuwarez'))
    await esperar(() => pie() === '✓ Todo listo para subir')
    expect(boton('Subir a Milnueve')!.disabled).toBe(false)
  })

  it('el pie no da por lista la subida mientras faltan las normas de un tracker elegido', async () => {
    m(subidas.fetchTrackersParaSubir).mockResolvedValue([{ id: 'emu', nombre: 'eMuwarez' }, { id: 'nobs', nombre: 'N.O.B.S' }])
    m(subidas.fetchReglasTracker).mockImplementation((_id, tracker) => (tracker === 'nobs'
      ? new Promise(() => {}) : Promise.resolve({ tracker, permitido: true, motivo: 'Audio en castellano.', variante: null })))
    await abrir(PELICULA)
    await esperar(() => texto().includes('Dune WEB-DL AMZN [GRP]'))
    await pulsar(boton('Continuar'))
    await esperar(() => texto().includes('✓ Todo listo para subir'))
    await pulsar([...document.querySelectorAll<HTMLLabelElement>('.asist-marcas label')]
      .find(l => l.textContent?.includes('N.O.B.S'))!.querySelector('input')!)
    const pie = () => document.querySelector('.asist-pie-estado')!
    await esperar(() => pie().textContent === 'N.O.B.S: comprobando sus normas de idioma…')
    expect(pie().className).not.toContain('asist-error')
  })

  it('si no se pueden leer las normas de un tracker, el pie lo dice y «Volver a comprobar» las pide otra vez', async () => {
    m(subidas.fetchTrackersParaSubir).mockResolvedValue([{ id: 'emu', nombre: 'eMuwarez' }, { id: 'nobs', nombre: 'N.O.B.S' }])
    let fallos = 1
    m(subidas.fetchReglasTracker).mockImplementation(async (_id, tracker) => {
      if (tracker === 'nobs' && fallos-- > 0) throw new Error('503')
      return { tracker, permitido: true, motivo: 'Admitido.', variante: null }
    })
    await abrir(PELICULA)
    await esperar(() => texto().includes('Dune WEB-DL AMZN [GRP]'))
    await pulsar(boton('Continuar'))
    await esperar(() => texto().includes('✓ Todo listo para subir'))
    await pulsar([...document.querySelectorAll<HTMLLabelElement>('.asist-marcas label')]
      .find(l => l.textContent?.includes('N.O.B.S'))!.querySelector('input')!)
    const pie = () => document.querySelector('.asist-pie-estado')!.textContent
    await esperar(() => pie() === '✗ N.O.B.S: No se pudieron leer sus normas: vuelve a comprobar.')
    await pulsar(boton('↻ Volver a comprobar'))
    await esperar(() => pie() === '✓ Todo listo para subir')
    expect(boton('Subir a eMuwarez y N.O.B.S')!.disabled).toBe(false)
  })

  it('el Resumen dice qué tracker le pone su propio nombre al torrent', async () => {
    m(subidas.fetchTrackersParaSubir).mockResolvedValue(
      [{ id: 'emu', nombre: 'eMuwarez' }, { id: 'dark', nombre: 'DARK', nombre_propio: true }])
    m(subidas.fetchReglasTracker).mockResolvedValue({ tracker: 'dark', permitido: true, motivo: 'Audio en inglés.', variante: null })
    await abrir(PELICULA)
    await esperar(() => texto().includes('Dune WEB-DL AMZN [GRP]'))
    await pulsar(boton('Continuar'))
    await esperar(() => texto().includes('✓ Todo listo para subir'))
    expect(texto()).toContain('con el mismo fichero y el mismo nombre.')
    const casilla = [...document.querySelectorAll<HTMLLabelElement>('.asist-marcas label')]
      .find(l => l.textContent?.includes('DARK'))!.querySelector('input')!
    await pulsar(casilla)
    expect(texto()).toContain('En DARK el nombre lo pone Uploadrr con las normas de ese tracker: no es el de arriba.')
  })

  it('sin eMuwarez, las comprobaciones se rehacen con las normas del tracker elegido', async () => {
    m(subidas.fetchTrackersParaSubir).mockResolvedValue([{ id: 'emu', nombre: 'eMuwarez' }, { id: 'mnv', nombre: 'Milnueve' }])
    await abrir(PELICULA)
    await esperar(() => texto().includes('Dune WEB-DL AMZN [GRP]'))
    await pulsar(boton('Continuar'))
    await esperar(() => texto().includes('✓ Todo listo para subir'))
    const casilla = (nombre: string) => [...document.querySelectorAll<HTMLLabelElement>('.asist-marcas label')]
      .find(l => l.textContent?.includes(nombre))!.querySelector('input')!
    await pulsar(casilla('Milnueve'))
    await pulsar(casilla('eMuwarez'))
    await esperar(() => m(subidas.runUploadChecks).mock.calls.some(c => c[4] === 'mnv'))
    await esperar(() => texto().includes('✓ Todo listo para subir'))
    await pulsar(boton('Subir a Milnueve'))
    await esperar(() => onClose.mock.calls.length > 0)
    expect(m(subidas.queueUpload).mock.calls.map(c => c[8])).toEqual(['mnv'])
  })

  it('sin ningún tracker elegido no se puede subir', async () => {
    m(subidas.fetchTrackersParaSubir).mockResolvedValue([{ id: 'emu', nombre: 'eMuwarez' }, { id: 'mnv', nombre: 'Milnueve' }])
    await abrir(PELICULA)
    await esperar(() => texto().includes('Dune WEB-DL AMZN [GRP]'))
    await pulsar(boton('Continuar'))
    await esperar(() => texto().includes('✓ Todo listo para subir'))
    const emu = [...document.querySelectorAll<HTMLLabelElement>('.asist-marcas label')]
      .find(l => l.textContent?.includes('eMuwarez'))!.querySelector('input')!
    await pulsar(emu)
    expect(texto()).toContain('Elige al menos uno.')
    expect(boton('Subir')!.disabled).toBe(true)
  })

  it('si eMuwarez no responde, se puede subir solo a N.O.B.S, cuya conexión se comprueba entonces', async () => {
    m(subidas.fetchTrackersParaSubir).mockResolvedValue([{ id: 'emu', nombre: 'eMuwarez' }, { id: 'nobs', nombre: 'N.O.B.S' }])
    // Each pass probes the trackers ticked: eMuwarez fails; N.O.B.S alone (its rules, its probe) passes.
    m(subidas.runUploadChecks).mockImplementation((async (...args: unknown[]) => args[4] === 'nobs'
      ? { ready: true, checks: [...LISTO.checks, { id: 'tracker_nobs', label: 'N.O.B.S disponible', status: 'ok', message: '' }] }
      : { ready: false, checks: [...LISTO.checks,
        { id: 'emuwarez', label: 'eMuwarez no disponible', status: 'fail', message: 'Sin clave' }] }) as never)
    await abrir(PELICULA)
    await esperar(() => texto().includes('Dune WEB-DL AMZN [GRP]'))
    await pulsar(boton('Continuar'))
    await esperar(() => texto().includes('eMuwarez no disponible'))
    const casilla = (nombre: string) => [...document.querySelectorAll<HTMLLabelElement>('.asist-marcas label')]
      .find(l => l.textContent?.includes(nombre))!.querySelector('input')!
    expect(boton('Subir a eMuwarez')!.disabled).toBe(true)

    await pulsar(casilla('eMuwarez'))
    await pulsar(casilla('N.O.B.S'))
    await esperar(() => texto().includes('N.O.B.S disponible'))
    expect(texto()).not.toContain('eMuwarez no disponible')
    expect(boton('Subir a N.O.B.S')!.disabled).toBe(false)
    await pulsar(boton('Subir a N.O.B.S'))
    await esperar(() => onClose.mock.calls.length > 0)
    expect(m(subidas.queueUpload).mock.calls.map(c => c[8])).toEqual(['nobs'])
  })

  it('with no tracker ticked, no tracker is asked', async () => {
    m(subidas.fetchTrackersParaSubir).mockResolvedValue([{ id: 'emu', nombre: 'eMuwarez' }, { id: 'nobs', nombre: 'N.O.B.S' }])
    await abrir(PELICULA)
    await esperar(() => texto().includes('Dune WEB-DL AMZN [GRP]'))
    await pulsar(boton('Continuar'))
    await esperar(() => texto().includes('✓ Todo listo para subir'))
    const antes = m(subidas.runUploadChecks).mock.calls.length
    const casilla = [...document.querySelectorAll<HTMLLabelElement>('.asist-marcas label')]
      .find(l => l.textContent?.includes('eMuwarez'))!.querySelector('input')!
    await pulsar(casilla)
    expect(m(subidas.runUploadChecks).mock.calls.length).toBe(antes)
  })

  it('si eMuwarez se encola y N.O.B.S no, reintentar sube solo a N.O.B.S', async () => {
    m(subidas.fetchTrackersParaSubir).mockResolvedValue([{ id: 'emu', nombre: 'eMuwarez' }, { id: 'nobs', nombre: 'N.O.B.S' }])
    m(subidas.queueUpload)
      .mockResolvedValueOnce({ status: 'queued', job: { id: 99 } } as never)
      .mockResolvedValueOnce({ status: 'blocked', errors: ['N.O.B.S no responde'] } as never)
      .mockResolvedValueOnce({ status: 'queued', job: { id: 100 } } as never)
    await abrir(PELICULA)
    await esperar(() => texto().includes('Dune WEB-DL AMZN [GRP]'))
    await pulsar(boton('Continuar'))
    await esperar(() => texto().includes('✓ Todo listo para subir'))
    const casilla = (nombre: string) => [...document.querySelectorAll<HTMLLabelElement>('.asist-marcas label')]
      .find(l => l.textContent?.includes(nombre))!.querySelector('input')!
    await pulsar(casilla('N.O.B.S'))
    await pulsar(boton('Subir a eMuwarez y N.O.B.S'))
    await esperar(() => texto().includes('Ya en cola: eMuwarez'))
    expect(onClose).not.toHaveBeenCalled()
    expect(casilla('eMuwarez').checked).toBe(false)

    await pulsar(boton('Subir a N.O.B.S'))
    await esperar(() => onClose.mock.calls.length > 0)
    expect(m(subidas.queueUpload).mock.calls.map(c => c[8])).toEqual(['emu', 'nobs', 'nobs'])
  })

  describe('si la última subida a un tracker quedó incierta', () => {
    const INCIERTA = { status: 'incierta', job: null, errors: ['Se cortó mientras se enviaba a N.O.B.S: puede haberse subido.'],
      incierta_job_id: 41 }
    const casilla = (nombre: string) => [...document.querySelectorAll<HTMLLabelElement>('.asist-marcas label')]
      .find(l => l.textContent?.includes(nombre))!.querySelector('input')!
    const hastaElDialogo = async (antesDeSubir = () => {}) => {
      m(subidas.fetchTrackersParaSubir).mockResolvedValue([{ id: 'emu', nombre: 'eMuwarez' }, { id: 'nobs', nombre: 'N.O.B.S' }])
      m(subidas.queueUpload)
        .mockResolvedValueOnce({ status: 'queued', job: { id: 99 } } as never)
        .mockResolvedValueOnce(INCIERTA as never)
      await abrir(PELICULA)
      await esperar(() => texto().includes('Dune WEB-DL AMZN [GRP]'))
      await pulsar(boton('Continuar'))
      await esperar(() => texto().includes('✓ Todo listo para subir'))
      await pulsar(casilla('N.O.B.S'))
      antesDeSubir()
      await pulsar(boton('Subir a eMuwarez y N.O.B.S'))
      await esperar(() => dialogoDeArriba()?.textContent?.includes('«Dune» se cortó mientras se enviaba a N.O.B.S'))
    }

    it('pregunta antes de volver a subir, y con «No» no encola nada más', async () => {
      await hastaElDialogo()
      await pulsar(boton('No subir'))
      expect(document.querySelector('[role="dialog"]')).toBeNull()
      expect(subidas.queueUpload).toHaveBeenCalledTimes(2)
      expect(onClose).not.toHaveBeenCalled()
      expect(texto()).toContain('Ya en cola: eMuwarez')
    })

    it('con «Ya lo he comprobado» la vuelve a pedir con la confirmación, solo a ese tracker', async () => {
      await hastaElDialogo()
      await pulsar(boton('Ya lo he comprobado: subir'))
      await esperar(() => onClose.mock.calls.length > 0)
      expect(m(subidas.queueUpload).mock.calls.map(c => [c[8], c[10]])).toEqual(
        [['emu', false], ['nobs', false], ['nobs', true]])
      // The confirmation names the attempt the dialog showed, so a newer one is warned about again.
      expect(m(subidas.queueUpload).mock.calls.map(c => [c[12], c[13]])).toEqual(
        [[undefined, false], [undefined, false], [41, false]])
    })

    it('mientras se rehacen las comprobaciones sin eMuwarez, «Ya lo he comprobado» espera', async () => {
      const comprobacion = diferida<void>()
      await hastaElDialogo(() => m(subidas.runUploadChecks).mockImplementation(async (_id, alcance) => {
        await comprobacion.promesa
        return (alcance === 'environment' ? ENTORNO : LISTO) as never
      }))
      expect(boton('Ya lo he comprobado: subir')!.disabled).toBe(true)
      await act(async () => { comprobacion.resolver() })
      await esperar(() => !boton('Ya lo he comprobado: subir')!.disabled)
      await pulsar(boton('Ya lo he comprobado: subir'))
      await esperar(() => onClose.mock.calls.length > 0)
    })
  })

  describe('si la última subida a un tracker ya subió su torrent aunque no terminó', () => {
    const casilla = (nombre: string) => [...document.querySelectorAll<HTMLLabelElement>('.asist-marcas label')]
      .find(l => l.textContent?.includes(nombre))!.querySelector('input')!
    const hastaElDialogo = async (reenviable: boolean) => {
      m(subidas.fetchTrackersParaSubir).mockResolvedValue([{ id: 'emu', nombre: 'eMuwarez' }, { id: 'nobs', nombre: 'N.O.B.S' }])
      m(subidas.queueUpload)
        .mockResolvedValueOnce({ status: 'queued', job: { id: 99 } } as never)
        .mockResolvedValueOnce({ status: 'incierta', job: null, errors: ['La última subida a N.O.B.S ya subió su torrent.'],
          ya_subido: true, puede_reenviar_qbit: reenviable } as never)
      await abrir(PELICULA)
      await esperar(() => texto().includes('Dune WEB-DL AMZN [GRP]'))
      await pulsar(boton('Continuar'))
      await esperar(() => texto().includes('✓ Todo listo para subir'))
      await pulsar(casilla('N.O.B.S'))
      await pulsar(boton('Subir a eMuwarez y N.O.B.S'))
      await esperar(() => dialogoDeArriba()?.textContent?.includes('Ya está en N.O.B.S') ?? false)
      return dialogoDeArriba()!.textContent!
    }

    it('dice que está en el tracker, no que pudo cortarse, y manda a «Reenviar a qBittorrent»', async () => {
      const dialogo = await hastaElDialogo(true)
      expect(dialogo).toContain('El torrent de «Dune» ya se subió a N.O.B.S, aunque la subida no terminó.')
      expect(dialogo).toContain('Usa «Reenviar a qBittorrent» en esa subida para sembrarlo.')
      // What must go before uploading it again, or its preparation fails.
      expect(dialogo).toContain('quita su torrent de qBittorrent (con sus datos, o su archivo de la carpeta de subidas, solo si ningún otro torrent los siembra)')
      expect(dialogo).not.toContain('se cortó mientras se enviaba')
      expect(boton('Ya lo he comprobado: subir')).toBeFalsy()
      await pulsar(boton('Lo han borrado: subir otra vez'))
      await esperar(() => onClose.mock.calls.length > 0)
      expect(m(subidas.queueUpload).mock.calls.map(c => [c[8], c[10]])).toEqual(
        [['emu', false], ['nobs', false], ['nobs', true]])
      // It confirms the warning it showed: «its torrent is there».
      expect(m(subidas.queueUpload).mock.calls[2][13]).toBe(true)
    })

    it('sin reenvío posible, pide comprobarlo en el tracker en vez de reenviar', async () => {
      const dialogo = await hastaElDialogo(false)
      expect(dialogo).toContain('Comprueba en N.O.B.S que sigue ahí.')
      expect(dialogo).not.toContain('Reenviar a qBittorrent')
    })
  })

  it('la descripción del Resumen va a todos los trackers, salvo al que tenga la suya', async () => {
    m(subidas.fetchTrackersParaSubir).mockResolvedValue([
      { id: 'emu', nombre: 'eMuwarez' }, { id: 'nobs', nombre: 'N.O.B.S', validation: { name_fields: ['year'] } },
      { id: 'mnv', nombre: 'Milnueve', validation: { min_screens: 1 }, capturas: 4 }])
    await abrir(PELICULA)
    await esperar(() => texto().includes('Dune WEB-DL AMZN [GRP]'))
    await pulsar(boton('Continuar'))
    await esperar(() => texto().includes('✓ Todo listo para subir'))
    const casilla = (nombre: string) => [...document.querySelectorAll<HTMLLabelElement>('label.asist-casilla')]
      .find(l => l.textContent?.trim() === nombre)!.querySelector('input')!
    const area = (nombre: string) => document.querySelector<HTMLTextAreaElement>(`textarea[aria-label="${nombre}"]`)!
    await pulsar(casilla('N.O.B.S'))
    await pulsar(casilla('Milnueve'))
    await escribirDescripcion(area('Descripción propia (BBCode)'), '[b]Común[/b]')
    await pulsar(casilla('Otra para Milnueve'))
    expect(area('Descripción para Milnueve').value).toBe('[b]Común[/b]')  // empieza con la común
    expect(trackerReport('N.O.B.S')).toBe('N.O.B.S · ⚠ No se reconoce el año.')
    await escribirDescripcion(area('Descripción para Milnueve'), '# USE: as-is')
    expect(trackerReport('Milnueve')).toBe('Milnueve · ⚠ El marcador desactiva las capturas automáticas. Capturas: 0 de 1 como mínimo.')
    await escribirDescripcion(area('Descripción para Milnueve'), '')
    expect(trackerReport('Milnueve')).toBe('Milnueve · ✓ Capturas previstas: 4.')
    await escribirDescripcion(area('Descripción para Milnueve'), '[b]Solo Milnueve[/b]')

    await pulsar(boton('Subir a eMuwarez, N.O.B.S y Milnueve'))
    await esperar(() => onClose.mock.calls.length > 0)
    expect(m(subidas.queueUpload).mock.calls.map(c => [c[8], c[9]])).toEqual([
      ['emu', '[b]Común[/b]'], ['nobs', '[b]Común[/b]'], ['mnv', '[b]Solo Milnueve[/b]']])
  })

  it('reports the screenshot minimum before queuing an upload with a manual description', async () => {
    m(subidas.fetchTrackersParaSubir).mockResolvedValue([
      { id: 'emu', nombre: 'eMuwarez', capturas: 3, validation: { min_screens: 4 } },
    ])
    await abrir(PELICULA)
    await esperar(() => texto().includes('Dune WEB-DL AMZN [GRP]'))
    await pulsar(boton('Continuar'))
    await esperar(() => texto().includes('✓ Todo listo para subir'))
    const description = document.querySelector<HTMLTextAreaElement>('textarea[aria-label="Descripción propia (BBCode)"]')!
    const image = '[img]https://a.test/example.png[/img]'
    await escribirDescripcion(description, `[code]\n${image}\n[/code]`)
    expect(trackerReport('eMuwarez')).toBe('eMuwarez · ⚠ Capturas: 3 de 4 como mínimo.')
    await escribirDescripcion(description, image)
    expect(trackerReport('eMuwarez')).toBe('eMuwarez · Comprueba las capturas al subir (mínimo 4).')
    expect(subidas.queueUpload).not.toHaveBeenCalled()
  })

  it('el tráiler pegado en el Resumen viaja como id, y uno que no es de YouTube no deja subir', async () => {
    m(subidas.fetchTrackersParaSubir).mockResolvedValue([{ id: 'emu', nombre: 'eMuwarez', validation: { movie_trailer: true, min_screens: 4 } }])
    await abrir(PELICULA)
    await esperar(() => texto().includes('Dune WEB-DL AMZN [GRP]'))
    await pulsar(boton('Continuar'))
    await esperar(() => texto().includes('✓ Todo listo para subir'))
    const campo = document.querySelector<HTMLInputElement>('input[aria-label="Enlace de YouTube del tráiler"]')!
    const escribir = async (valor: string) => {
      await act(async () => {
        Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(campo, valor)
        campo.dispatchEvent(new Event('input', { bubbles: true }))
      })
    }
    await escribir('https://vimeo.com/123')
    expect(trackerReport('eMuwarez')).toBe('eMuwarez · Comprueba las capturas al subir (mínimo 4). Tráiler de la película pendiente.')
    expect(document.querySelector('.asist-pie-estado')!.textContent).toBe('✗ No es un enlace de YouTube: corrígelo o bórralo para subir.')
    expect(boton('Subir a eMuwarez')?.disabled).toBe(true)
    await escribir('https://youtu.be/dQw4w9WgXcQ?si=x')
    expect(trackerReport('eMuwarez')).toBe('eMuwarez · Comprueba las capturas al subir (mínimo 4). Enlace indicado. Comprueba que Uploadrr añada el tráiler.')
    expect(texto()).not.toContain('Tráiler de la película pendiente.')

    await pulsar(boton('Subir a eMuwarez'))
    await esperar(() => onClose.mock.calls.length > 0)
    expect(m(subidas.queueUpload).mock.calls.map(c => c[11])).toEqual(['dQw4w9WgXcQ'])
  })

  it('la plantilla de Configuración llena la descripción y se sube con lo que se le añada', async () => {
    m(fetchSettings).mockResolvedValue({
      upload_tags: ['GRP'], descripcion_plantilla: '[i]firma[/i]', template_personal_signature: true,
    } as unknown as Awaited<ReturnType<typeof fetchSettings>>)
    await abrir(PELICULA)
    await esperar(() => texto().includes('Dune WEB-DL AMZN [GRP]'))
    await pulsar(boton('Continuar'))
    await esperar(() => texto().includes('✓ Todo listo para subir'))
    const area = document.querySelector<HTMLTextAreaElement>('textarea[aria-label="Descripción propia (BBCode)"]')!
    expect(area.value).toBe('[i]firma[/i]')
    expect(document.querySelector<HTMLInputElement>('.asist-descripcion + label input')?.checked).toBe(true)
    await act(async () => {
      Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')!.set!.call(area, 'Notas\n[i]firma[/i]')
      area.dispatchEvent(new Event('input', { bubbles: true }))
    })

    await pulsar(boton('Subir a eMuwarez'))
    await esperar(() => onClose.mock.calls.length > 0)
    expect(m(subidas.queueUpload).mock.calls.map(c => c[9])).toEqual(['Notas\n[i]firma[/i]'])
  })

  describe('lo escrito en el Resumen se guarda para la próxima vez', () => {
    const area = () => document.querySelector<HTMLTextAreaElement>('textarea[aria-label="Descripción propia (BBCode)"]')!
    const casilla = (nombre: string) => [...document.querySelectorAll<HTMLLabelElement>('label.asist-casilla')]
      .find(l => l.textContent?.trim() === nombre)!.querySelector('input')!
    const alResumen = async () => {
      await abrir(PELICULA)
      await esperar(() => texto().includes('Dune WEB-DL AMZN [GRP]'))
      await pulsar(boton('Continuar'))
      await esperar(() => texto().includes('✓ Todo listo para subir'))
    }

    it('cerrar y volver a abrir el mismo contenido conserva la descripción y los trackers, hasta encolarlo', async () => {
      m(subidas.fetchTrackersParaSubir).mockResolvedValue([{ id: 'emu', nombre: 'eMuwarez' }, { id: 'nobs', nombre: 'N.O.B.S' }])
      await alResumen()
      await act(async () => {
        Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')!.set!.call(area(), 'Mis notas')
        area().dispatchEvent(new Event('input', { bubbles: true }))
      })
      await pulsar(casilla('N.O.B.S'))
      await pulsar(casilla('eMuwarez'))
      await pulsar(casilla('Incluye mi firma personal'))
      await desmontar()

      await alResumen()
      expect(area().value).toBe('Mis notas')
      expect(casilla('Incluye mi firma personal').checked).toBe(true)
      expect([casilla('eMuwarez').checked, casilla('N.O.B.S').checked]).toEqual([false, true])
      await pulsar(boton('Subir a N.O.B.S'))
      await esperar(() => onClose.mock.calls.length > 0)
      expect(m(subidas.queueUpload).mock.calls.map(c => [c[8], c[9]])).toEqual([['nobs', 'Mis notas']])
      await desmontar()

      await alResumen()
      expect(area().value).toBe('')
      expect([casilla('eMuwarez').checked, casilla('N.O.B.S').checked]).toEqual([true, false])
    })

    it('un tracker guardado que sus normas ya no admiten no vuelve marcado', async () => {
      m(subidas.fetchTrackersParaSubir).mockResolvedValue([{ id: 'emu', nombre: 'eMuwarez' }, { id: 'nobs', nombre: 'N.O.B.S' }])
      await alResumen()
      await pulsar(casilla('N.O.B.S'))
      await desmontar()
      m(subidas.fetchElegibilidad).mockResolvedValue({
        trackers: [{ tracker: 'emu', nombre: 'eMuwarez', permitido: true, motivo: '' },
                   { tracker: 'nobs', nombre: 'N.O.B.S', permitido: false, motivo: 'No' }],
        capitulos: [],
      } as never)

      await alResumen()
      expect([casilla('eMuwarez').checked, casilla('N.O.B.S').checked]).toEqual([true, false])
    })

    it('desmarcados todos a propósito, siguen desmarcados al volver', async () => {
      m(subidas.fetchTrackersParaSubir).mockResolvedValue([{ id: 'emu', nombre: 'eMuwarez' }, { id: 'nobs', nombre: 'N.O.B.S' }])
      await alResumen()
      await pulsar(casilla('eMuwarez'))
      await desmontar()

      await abrir(PELICULA)
      await esperar(() => texto().includes('Dune WEB-DL AMZN [GRP]'))
      await pulsar(boton('Continuar'))
      await esperar(() => texto().includes('Elige al menos uno.'))
      expect([casilla('eMuwarez').checked, casilla('N.O.B.S').checked]).toEqual([false, false])
    })

    it('sin tocar nada, la plantilla de Configuración vuelve a llenarla', async () => {
      m(fetchSettings).mockResolvedValue({ upload_tags: ['GRP'], descripcion_plantilla: 'firma' } as never)
      await alResumen()
      await desmontar()
      await alResumen()
      expect(area().value).toBe('firma')
      expect(sessionStorage.length).toBe(0)
    })

    it('a saved tracker that is no longer offered (its key removed) gives way to eMuwarez', async () => {
      m(subidas.fetchTrackersParaSubir).mockResolvedValue([{ id: 'emu', nombre: 'eMuwarez' }, { id: 'nobs', nombre: 'N.O.B.S' }])
      await alResumen()
      await pulsar(casilla('N.O.B.S'))
      await pulsar(casilla('eMuwarez'))
      await desmontar()

      m(subidas.fetchTrackersParaSubir).mockResolvedValue([{ id: 'emu', nombre: 'eMuwarez' }])
      await alResumen()
      expect(boton('Subir a eMuwarez')?.disabled).toBe(false)
    })

    it("opened from a request, the request's tracker wins over the saved ones", async () => {
      m(subidas.fetchTrackersParaSubir).mockResolvedValue([{ id: 'emu', nombre: 'eMuwarez' }, { id: 'nobs', nombre: 'N.O.B.S' }])
      await alResumen()
      await pulsar(casilla('N.O.B.S'))
      await pulsar(casilla('eMuwarez'))
      await desmontar()

      await abrir(PELICULA, { preselect: { tracker: 'emu' } })
      await esperar(() => texto().includes('Dune WEB-DL AMZN [GRP]'))
      await pulsar(boton('Continuar'))
      await esperar(() => texto().includes('✓ Todo listo para subir'))
      expect([casilla('eMuwarez').checked, casilla('N.O.B.S').checked]).toEqual([true, false])
    })

    it("after a partial queue from a request, reopening keeps the trackers still to upload", async () => {
      m(subidas.fetchTrackersParaSubir).mockResolvedValue([{ id: 'emu', nombre: 'eMuwarez' }, { id: 'nobs', nombre: 'N.O.B.S' }])
      m(subidas.queueUpload)
        .mockResolvedValueOnce({ status: 'queued', job: { id: 99 } } as never)
        .mockResolvedValueOnce({ status: 'blocked', errors: ['N.O.B.S no responde'] } as never)
      const alResumenDeLaPeticion = async () => {
        await abrir(PELICULA, { preselect: { tracker: 'emu' } })
        await esperar(() => texto().includes('Dune WEB-DL AMZN [GRP]'))
        await pulsar(boton('Continuar'))
        await esperar(() => texto().includes('✓ Todo listo para subir'))
      }
      await alResumenDeLaPeticion()
      await pulsar(casilla('N.O.B.S'))
      await pulsar(boton('Subir a eMuwarez y N.O.B.S'))
      await esperar(() => texto().includes('Ya en cola: eMuwarez'))
      await desmontar()

      await alResumenDeLaPeticion()
      expect([casilla('eMuwarez').checked, casilla('N.O.B.S').checked]).toEqual([false, true])
    })

    it('a file read overtaken by another one is dropped when it finishes', async () => {
      await alResumen()
      const archivo = document.querySelector<HTMLInputElement>('.asist-descripcion-archivo input[type="file"]')!
      const cargar = async (f: File) => {
        await act(async () => {
          Object.defineProperty(archivo, 'files', { value: [f], configurable: true })
          archivo.dispatchEvent(new Event('change', { bubbles: true }))
        })
      }
      const lenta = new File(['vieja'], 'vieja.txt')
      const lectura = diferida<string>()
      lenta.text = () => lectura.promesa
      await cargar(lenta)
      await cargar(new File(['nueva'], 'nueva.txt'))
      await esperar(() => area().value === 'nueva')
      await act(async () => { lectura.resolver('vieja') })
      expect(area().value).toBe('nueva')
    })

    // Same item (E1) alone and then as the first of a batch: the batch must not take over its draft.
    const alResumenDeCapitulos = async (...capitulos: string[]) => {
      await pulsar(await esperar(() => tarjeta('Selección de capítulos')))
      for (const c of capitulos) await pulsar(boton(c))
      await pulsar(boton('Continuar'))
      await esperar(() => texto().includes('Serie WEB-DL AMZN [G21]'))
      await pulsar(boton('Continuar'))
      await esperar(() => boton('← Volver'))
    }
    const escribir = async (valor: string) => {
      await act(async () => {
        Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')!.set!.call(area(), valor)
        area().dispatchEvent(new Event('input', { bubbles: true }))
      })
    }
    const volverALaSeleccion = async () => {
      await pulsar(boton('← Volver'))
      await pulsar(await esperar(() => boton('Volver a la selección')))
    }

    it("a batch on the same item doesn't overwrite its draft, which comes back when it is alone again", async () => {
      m(biblioteca.getLibrary).mockResolvedValue({ items: [E1, E2], total: 2 } as never)
      m(nom.getNomenclatureFields).mockImplementation(async id => respuestaCampos({ title: 'Serie', tag: `G${id}` }) as never)
      m(subidas.fetchTrackersParaSubir).mockResolvedValue([{ id: 'emu', nombre: 'eMuwarez' }, { id: 'nobs', nombre: 'N.O.B.S' }])
      await abrir(TEMPORADA)
      await alResumenDeCapitulos('E01')
      await escribir('Solo E1')
      await volverALaSeleccion()

      // A batch has no description of its own; only its trackers can change.
      await alResumenDeCapitulos('E02')
      expect(area()).toBeNull()
      await pulsar(casilla('N.O.B.S'))
      expect(JSON.parse(sessionStorage.getItem('emuwarr.borradorSubida.21')!).descripcion).toBe('Solo E1')
      await volverALaSeleccion()

      await alResumenDeCapitulos('E02')
      expect(area().value).toBe('Solo E1')
      expect([casilla('eMuwarez').checked, casilla('N.O.B.S').checked]).toEqual([true, false])
    })

    it("a file read still pending when another episode is chosen doesn't write into that one's description", async () => {
      m(biblioteca.getLibrary).mockResolvedValue({ items: [E1, E2], total: 2 } as never)
      m(nom.getNomenclatureFields).mockImplementation(async id => respuestaCampos({ title: 'Serie', tag: `G${id}` }) as never)
      await abrir(TEMPORADA)
      await alResumenDeCapitulos('E01')
      const lenta = new File(['vieja'], 'vieja.txt')
      const lectura = diferida<string>()
      lenta.text = () => lectura.promesa
      const archivo = document.querySelector<HTMLInputElement>('.asist-descripcion-archivo input[type="file"]')!
      await act(async () => {
        Object.defineProperty(archivo, 'files', { value: [lenta], configurable: true })
        archivo.dispatchEvent(new Event('change', { bubbles: true }))
      })
      await volverALaSeleccion()

      await pulsar(await esperar(() => tarjeta('Selección de capítulos')))
      await pulsar(boton('E01'))
      await pulsar(boton('E02'))
      await pulsar(boton('Continuar'))
      await esperar(() => texto().includes('Serie WEB-DL AMZN [G22]'))
      await pulsar(boton('Continuar'))
      await esperar(() => area())
      await act(async () => { lectura.resolver('vieja') })
      expect(area().value).toBe('')
      expect(sessionStorage.getItem('emuwarr.borradorSubida.22')).toBeNull()
    })

    it('un .txt cargado o soltado se añade tras la plantilla; otro tipo de archivo, no', async () => {
      m(fetchSettings).mockResolvedValue({ upload_tags: ['GRP'], descripcion_plantilla: 'firma' } as never)
      await alResumen()
      const archivo = document.querySelector<HTMLInputElement>('.asist-descripcion-archivo input[type="file"]')!
      const cargar = async (f: File) => {
        await act(async () => {
          Object.defineProperty(archivo, 'files', { value: [f], configurable: true })
          archivo.dispatchEvent(new Event('change', { bubbles: true }))
        })
      }
      await cargar(new File(['[b]Notas[/b]\r\n'], 'notas.txt', { type: 'text/plain' }))
      await esperar(() => area().value === 'firma\n\n[b]Notas[/b]')

      const enorme = new File(['x'], 'enorme.txt')
      Object.defineProperty(enorme, 'size', { value: 200_000 })
      enorme.text = vi.fn()
      await cargar(enorme)
      expect(texto()).toContain('No cabe: la descripción pasaría de')
      expect(enorme.text).not.toHaveBeenCalled()

      await cargar(new File(['x'], 'foto.png', { type: 'image/png' }))
      expect(texto()).toContain('Solo se cargan archivos .txt o .md.')
      expect(area().value).toBe('firma\n\n[b]Notas[/b]')

      const soltar = new Event('drop', { bubbles: true, cancelable: true })
      Object.defineProperty(soltar, 'dataTransfer', {
        value: { types: ['Files'], files: [new File(['Más'], 'mas.md')] },
      })
      await act(async () => { area().dispatchEvent(soltar) })
      await esperar(() => area().value === 'firma\n\n[b]Notas[/b]\n\nMás')
      expect(soltar.defaultPrevented).toBe(true)
      expect(texto()).not.toContain('Solo se cargan')
    })
  })

  it('con un solo tracker se sube la común, aunque antes tuviera la suya', async () => {
    m(subidas.fetchTrackersParaSubir).mockResolvedValue([{ id: 'emu', nombre: 'eMuwarez' }, { id: 'nobs', nombre: 'N.O.B.S' }])
    await abrir(PELICULA)
    await esperar(() => texto().includes('Dune WEB-DL AMZN [GRP]'))
    await pulsar(boton('Continuar'))
    await esperar(() => texto().includes('✓ Todo listo para subir'))
    const casilla = (nombre: string) => [...document.querySelectorAll<HTMLLabelElement>('label.asist-casilla')]
      .find(l => l.textContent?.trim() === nombre)!.querySelector('input')!
    await pulsar(casilla('N.O.B.S'))
    await pulsar(casilla('Otra para N.O.B.S'))
    const propia = document.querySelector<HTMLTextAreaElement>('textarea[aria-label="Descripción para N.O.B.S"]')!
    await act(async () => {
      Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')!.set!.call(propia, 'Solo N.O.B.S')
      propia.dispatchEvent(new Event('input', { bubbles: true }))
    })
    await pulsar(casilla('eMuwarez'))
    expect(document.querySelector('textarea[aria-label="Descripción para N.O.B.S"]')).toBeNull()

    await pulsar(boton('Subir a N.O.B.S'))
    await esperar(() => onClose.mock.calls.length > 0)
    expect(m(subidas.queueUpload).mock.calls.map(c => [c[8], c[9]])).toEqual([['nobs', '']])
  })

  it('sin tipo conocido, el Resumen deja elegirlo con el Source, lo guarda y vuelve a comprobar', async () => {
    m(subidas.runUploadChecks).mockResolvedValueOnce(SIN_TIPO as never)
    await abrir(PELICULA)
    await esperar(() => texto().includes('Dune WEB-DL AMZN [GRP]'))
    await pulsar(boton('Continuar'))
    const tipo = await esperar(selectorDeTipo)
    expect(boton('Subir a eMuwarez')!.disabled).toBe(true)
    expect([...tipo.options].map(o => o.value)).toEqual(['', 'WEB-DL', 'BluRay'])

    await elegir(tipo, 'BluRay')
    await esperar(() => texto().includes('✓ Todo listo para subir'))
    expect(nom.saveNomenclatureFields).toHaveBeenLastCalledWith(10, expect.objectContaining({ source: 'BluRay', provider: null }))
    expect(m(subidas.runUploadChecks).mock.calls).toEqual([[10, undefined, undefined, undefined, 'emu'], [10, undefined, undefined, undefined, 'emu']])
    expect(selectorDeTipo()).toBeNull()
    await esperar(() => texto().includes('Dune BluRay [GRP]'))  // el Source va también en el nombre

    await pulsar(boton('Subir a eMuwarez'))
    await esperar(() => onClose.mock.calls.length > 0)
    expect(nom.saveNomenclatureFields).toHaveBeenLastCalledWith(10, expect.objectContaining({ source: 'BluRay' }))
  })

  it('with the Source left empty, the checks are told there is none', async () => {
    m(subidas.runUploadChecks).mockResolvedValueOnce(SIN_TIPO as never)
    await abrir(PELICULA)
    await esperar(() => texto().includes('Dune WEB-DL AMZN [GRP]'))
    await elegir(campo('Source'), '')
    await pulsar(boton('Continuar'))
    await esperar(selectorDeTipo)
    expect(m(subidas.runUploadChecks).mock.calls).toEqual([[10, undefined, undefined, { source: '' }, 'emu']])
    expect(boton('Subir a eMuwarez')!.disabled).toBe(true)
  })

  it('si eMuwarez se encola y N.O.B.S no, reintentar le sube la descripción que tenía para él', async () => {
    m(subidas.fetchTrackersParaSubir).mockResolvedValue([{ id: 'emu', nombre: 'eMuwarez' }, { id: 'nobs', nombre: 'N.O.B.S' }])
    m(subidas.queueUpload)
      .mockResolvedValueOnce({ status: 'queued', job: { id: 99 } } as never)
      .mockResolvedValueOnce({ status: 'blocked', errors: ['N.O.B.S no responde'] } as never)
      .mockResolvedValueOnce({ status: 'queued', job: { id: 100 } } as never)
    await abrir(PELICULA)
    await esperar(() => texto().includes('Dune WEB-DL AMZN [GRP]'))
    await pulsar(boton('Continuar'))
    await esperar(() => texto().includes('✓ Todo listo para subir'))
    const casilla = (nombre: string) => [...document.querySelectorAll<HTMLLabelElement>('label.asist-casilla')]
      .find(l => l.textContent?.trim() === nombre)!.querySelector('input')!
    const area = (nombre: string) => document.querySelector<HTMLTextAreaElement>(`textarea[aria-label="${nombre}"]`)!
    const escribirEn = async (el: HTMLTextAreaElement, valor: string) => {
      await act(async () => {
        Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')!.set!.call(el, valor)
        el.dispatchEvent(new Event('input', { bubbles: true }))
      })
    }
    await pulsar(casilla('N.O.B.S'))
    await escribirEn(area('Descripción propia (BBCode)'), 'Común')
    await pulsar(casilla('Otra para N.O.B.S'))
    await escribirEn(area('Descripción para N.O.B.S'), 'Solo N.O.B.S')
    await pulsar(casilla('Incluye mi firma personal en N.O.B.S'))
    await pulsar(boton('Subir a eMuwarez y N.O.B.S'))
    await esperar(() => texto().includes('Ya en cola: eMuwarez'))
    // Con un solo destino el Resumen enseña solo la común: pasa a ser la de N.O.B.S.
    expect(area('Descripción propia (BBCode)').value).toBe('Solo N.O.B.S')
    expect(casilla('Incluye mi firma personal').checked).toBe(true)

    await pulsar(boton('Subir a N.O.B.S'))
    await esperar(() => onClose.mock.calls.length > 0)
    expect(m(subidas.queueUpload).mock.calls.map(c => [c[8], c[9]])).toEqual([
      ['emu', 'Común'], ['nobs', 'Solo N.O.B.S'], ['nobs', 'Solo N.O.B.S']])
    expect(m(subidas.queueUpload).mock.calls.map(c => !!c[7]?.personalSignature)).toEqual([false, true, true])
  })

  it('la vista previa del nombre que responde tarde no pisa la de lo último editado', async () => {
    await abrir(PELICULA)
    await esperar(() => texto().includes('Dune WEB-DL AMZN [GRP]'))
    const lenta = diferida<Awaited<ReturnType<typeof nom.previewNomenclatureFields>>>()
    m(nom.previewNomenclatureFields).mockImplementationOnce(() => lenta.promesa)
    await elegir(campo('Tag'), 'OTRO')
    await esperar(() => m(nom.previewNomenclatureFields).mock.calls.some(c => c[1].tag === 'OTRO'))
    await elegir(campo('Tag'), 'GRP')
    await esperar(() => m(nom.previewNomenclatureFields).mock.calls.filter(c => c[1].tag === 'GRP').length === 2)
    await act(async () => { lenta.resolver({ torrent_name: 'Dune WEB-DL AMZN [OTRO]', internal_mkv_title: 'Dune.mkv' } as never) })
    await act(async () => { await new Promise(r => setTimeout(r, 20)) })
    expect(texto()).toContain('Dune WEB-DL AMZN [GRP]')
    expect(texto()).not.toContain('AMZN [OTRO]')
  })

  it('un source que no es WEB-DL quita el proveedor', async () => {
    await abrir(PELICULA)
    await esperar(() => campo('Proveedor'))
    await elegir(campo('Source'), 'BluRay')
    await esperar(() => texto().includes('Dune BluRay [GRP]'))
    expect(campo('Proveedor')).toBeUndefined()
  })

  it('WEB-DL sin proveedor lo pide a TMDb una vez', async () => {
    m(nom.getNomenclatureFields).mockResolvedValue(respuestaCampos({ provider: undefined }) as never)
    m(biblioteca.suggestProvider).mockResolvedValue({ suggested: 'NF' } as never)
    await abrir(PELICULA)
    await esperar(() => texto().includes('Dune WEB-DL NF [GRP]'))
    expect(biblioteca.suggestProvider).toHaveBeenCalledTimes(1)
    expect(campo('Proveedor')!.value).toBe('NF')
  })

  it('las ediciones de «Ver Pistas» viajan a la cola', async () => {
    await abrir(PELICULA)
    await esperar(() => texto().includes('Dune WEB-DL AMZN [GRP]'))
    await abrirPestana('Pistas')
    await esperar(() => document.querySelector('table input.form-input'))
    const nombres = [...document.querySelectorAll<HTMLInputElement>('table input.form-input')]
    await escribir(nombres[1], 'Castellano')

    await pulsar(boton('Continuar'))
    await esperar(() => texto().includes('✓ Todo listo para subir'))
    await pulsar(boton('Subir a eMuwarez'))
    await esperar(() => m(subidas.queueUpload).mock.calls.length > 0)
    const [, ediciones, , foto] = m(subidas.queueUpload).mock.calls[0]
    expect(ediciones).toEqual({ 1: { new_name: 'Castellano' } })
    expect((foto!.ordered_tracks[1] as { new_name: string }).new_name).toBe('Castellano')
  })

  it('el idioma de una pista sin idioma recalcula el audio y Continuar espera', async () => {
    const recalculo = diferida<unknown>()
    m(nom.getNomenclatureFields).mockImplementation(async (_id, idiomas) =>
      (idiomas ? recalculo.promesa : respuestaCampos()) as never)
    m(nom.applyTrackRemux).mockResolvedValue(PISTAS as never)
    await abrir(PELICULA)
    await esperar(() => texto().includes('Dune WEB-DL AMZN [GRP]'))
    await abrirPestana('Pistas')
    const selector = await esperar(() => document.querySelector<HTMLSelectElement>('table select'))
    await elegir(selector, 'eng')
    expect(nom.getNomenclatureFields).toHaveBeenLastCalledWith(10, { 2: 'eng' })
    expect(nom.applyTrackRemux).toHaveBeenCalledWith(10, { dryRun: true, overrides: { 2: { language: 'eng' } } })
    await abrirPestana('Nomenclatura')
    expect(boton('Continuar')!.disabled).toBe(true)

    recalculo.resolver(respuestaCampos({ audio_summary: 'Castellano DD 5.1 / Inglés DD 2.0' }))
    await esperar(() => texto().includes('Castellano DD 5.1 / Inglés DD 2.0'))
    await esperar(() => !boton('Continuar')!.disabled)
  })

  it('una subida en curso del mismo contenido bloquea Continuar', async () => {
    m(subidas.getExistingJobForItem).mockResolvedValue({ id: 5, status: 'running' } as UploadJob)
    await abrir(PELICULA)
    await esperar(() => texto().includes('Ya hay una subida en curso para este contenido'))
    await esperar(() => texto().includes('Dune WEB-DL AMZN [GRP]'))
    expect(boton('Continuar')!.disabled).toBe(true)
  })

  it('Continuar espera a saber si hay una subida en curso', async () => {
    let responder: (j: UploadJob | null) => void = () => {}
    m(subidas.getExistingJobForItem).mockReturnValue(new Promise(r => { responder = r }))
    await abrir(PELICULA)
    await esperar(() => texto().includes('Dune WEB-DL AMZN [GRP]'))
    expect(boton('Continuar')!.disabled).toBe(true)
    await act(async () => { responder(null) })
    await esperar(() => !boton('Continuar')!.disabled)
  })
})

describe('cerrar', () => {
  it('sin tocar nada cierra a la primera', async () => {
    await abrir(PELICULA)
    await esperar(() => texto().includes('Dune WEB-DL AMZN [GRP]'))
    await pulsar(boton('Cerrar el asistente'))
    expect(onClose).toHaveBeenCalledTimes(1)
  })

  it('con algo cambiado pregunta antes de descartar', async () => {
    await abrir(PELICULA)
    await esperar(() => texto().includes('Dune WEB-DL AMZN [GRP]'))
    await elegir(campo('Tag'), 'OTRO')
    await pulsar(boton('Cerrar el asistente'))
    expect(onClose).not.toHaveBeenCalled()
    expect(texto()).toContain('¿Descartar los cambios?')
    await pulsar(boton('Cerrar y descartar'))
    expect(onClose).toHaveBeenCalledTimes(1)
  })

  it('con solo una descripción escrita cierra a la primera: se guarda como borrador, no se pierde', async () => {
    await abrir(PELICULA)
    await esperar(() => texto().includes('Dune WEB-DL AMZN [GRP]'))
    await pulsar(boton('Continuar'))
    await esperar(() => texto().includes('✓ Todo listo para subir'))
    const area = document.querySelector<HTMLTextAreaElement>('textarea[aria-label="Descripción propia (BBCode)"]')!
    await act(async () => {
      Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')!.set!.call(area, 'Notas')
      area.dispatchEvent(new Event('input', { bubbles: true }))
    })
    await pulsar(boton('Cerrar el asistente'))
    expect(onClose).toHaveBeenCalledTimes(1)
    expect(texto()).not.toContain('¿Descartar los cambios?')
  })

  it('si el navegador no deja guardar el borrador, cerrar vuelve a preguntar', async () => {
    const setItem = vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => { throw new Error('cuota') })
    try {
      await abrir(PELICULA)
      await esperar(() => texto().includes('Dune WEB-DL AMZN [GRP]'))
      await pulsar(boton('Continuar'))
      await esperar(() => texto().includes('✓ Todo listo para subir'))
      const area = document.querySelector<HTMLTextAreaElement>('textarea[aria-label="Descripción propia (BBCode)"]')!
      await act(async () => {
        Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')!.set!.call(area, 'Notas')
        area.dispatchEvent(new Event('input', { bubbles: true }))
      })
      await pulsar(boton('Cerrar el asistente'))
      expect(onClose).not.toHaveBeenCalled()
      expect(texto()).toContain('¿Descartar los cambios?')
    } finally {
      setItem.mockRestore()
    }
  })

  it('«Cerrar y descartar» también borra la descripción guardada', async () => {
    await abrir(PELICULA)
    await esperar(() => texto().includes('Dune WEB-DL AMZN [GRP]'))
    await elegir(campo('Tag'), 'OTRO')
    await pulsar(boton('Continuar'))
    await esperar(() => texto().includes('✓ Todo listo para subir'))
    const area = () => document.querySelector<HTMLTextAreaElement>('textarea[aria-label="Descripción propia (BBCode)"]')!
    await act(async () => {
      Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')!.set!.call(area(), 'Notas')
      area().dispatchEvent(new Event('input', { bubbles: true }))
    })
    await pulsar(boton('Cerrar el asistente'))
    await pulsar(boton('Cerrar y descartar'))
    expect(onClose).toHaveBeenCalledTimes(1)
    await desmontar()

    await abrir(PELICULA)
    await esperar(() => texto().includes('Dune WEB-DL AMZN [GRP]'))
    await pulsar(boton('Continuar'))
    await esperar(() => texto().includes('✓ Todo listo para subir'))
    expect(area().value).toBe('')
  })

  it('cerrar mientras se prepara el pack se lo dice al servidor', async () => {
    m(biblioteca.getLibrary).mockResolvedValue({ items: [E1, E2], total: 2 } as never)
    m(temporada.previewSeasonPack).mockReturnValue(new Promise(() => {}))
    await abrir(TEMPORADA)
    await pulsar(await esperar(() => tarjeta('Temporada entera')))
    await pulsar(boton('Continuar'))
    await esperar(() => texto().includes('Generando Nomenclatura para eMuwarez…'))
    await pulsar(boton('Cerrar el asistente'))
    expect(temporada.cancelSeasonPackPreview).toHaveBeenCalledWith(20)
    expect(onClose).toHaveBeenCalledTimes(1)
  })
})

describe('pack de temporada', () => {
  beforeEach(() => {
    m(biblioteca.getLibrary).mockResolvedValue({ items: [E1, E2], total: 2 } as never)
  })

  it('elige el modo, prepara el pack y encola con el idioma confirmado', async () => {
    m(temporada.getSeasonPackAudio).mockResolvedValue({
      audio_summary: 'Castellano DD 5.1', custom: false, audio_warning: null, pistas_sin_idioma: [],
      idiomas_audio: { 1: 'spa' },
    } as never)
    await abrir(TEMPORADA)
    await esperar(() => tarjeta('Temporada entera'))
    expect(boton('Continuar')!.disabled).toBe(true)
    await pulsar(tarjeta('Temporada entera'))
    await pulsar(boton('Continuar'))
    await esperar(() => texto().includes('Serie S01 WEB-DL DD 5.1 [GRP]'))
    expect(temporada.previewSeasonPack).toHaveBeenCalledWith(20, undefined, undefined, 'emu', undefined)
    expect(texto()).toContain('✓ 2 capítulo(s) listos, coherentes entre sí')

    await elegir(campo('Pista de audio 1'), 'spa')
    expect(temporada.getSeasonPackAudio).toHaveBeenCalledWith(20, { 1: 'spa' })
    await esperar(() => texto().includes('Serie S01 WEB-DL Castellano DD 5.1 [GRP]'))

    await pulsar(boton('Continuar'))
    await esperar(() => texto().includes('✓ Todo listo para subir'))
    expect(nom.saveNomenclatureFields).not.toHaveBeenCalled()
    // Las comprobaciones cuentan el idioma elegido: sin él, la pista sin idioma bloquearía.
    expect(subidas.runUploadChecks).toHaveBeenCalledWith(20, undefined, undefined, { idiomas: { 1: 'spa' } }, 'emu')
    expect(texto()).toContain('2 capítulos en una carpeta')

    await pulsar(boton('Subir a eMuwarez'))
    await esperar(() => onClose.mock.calls.length > 0)
    expect(subidas.queueUpload).toHaveBeenCalledWith(
      20, {}, LISTO, null,
      { source: 'WEB-DL', tag: 'GRP', title: 'Serie', provider: undefined, idiomas: { 1: 'spa' } },
      undefined, undefined, { anonimo: null, personalRelease: null }, 'emu', '', false, undefined, undefined, false)
  })

  it('«Ver nombre de todos los capítulos» pide los nombres con lo elegido', async () => {
    m(temporada.getSeasonEpisodeNames).mockResolvedValue({ episodes: [
      { episode_id: 21, display_title: 'E01', torrent_name: 'Serie S01E01 [GRP]', internal_mkv_title: 'Serie.S01E01' },
      { episode_id: 22, display_title: 'E02', torrent_name: 'Serie S01E02 [GRP]', internal_mkv_title: 'Serie.S01E02' },
    ] } as never)
    await abrir(TEMPORADA, { preselect: { season: 1 } })
    await pulsar(await esperar(() => boton('Continuar')))
    await esperar(() => boton('Ver nombre de todos los capítulos'))
    await elegir(campo('Tag'), 'OTRO')
    await pulsar(boton('Ver nombre de todos los capítulos'))
    await esperar(() => texto().includes('Serie S01E01 [GRP]'))
    expect(temporada.getSeasonEpisodeNames).toHaveBeenCalledWith(
      20, { provider: 'AMZN', idiomas: undefined })
    await elegir(dialogoDeArriba().querySelector('select') ?? undefined, '22')
    await esperar(() => texto().includes('Serie S01E02 [GRP]'))
  })

  describe('abiertos mientras se recalcula el idioma del pack', () => {
    // Se puede abrir «Ver nombre…» o «Ver Pistas» con el recálculo en vuelo: lo que piden entonces lleva el
    // idioma de antes y se descarta al confirmarse el nuevo. Tienen que volver a pedirse solos, no quedarse vacíos.
    async function cambiarIdiomaYAbrir(abrirDetalle: () => Promise<void>) {
      const audio = diferida<unknown>()
      m(temporada.getSeasonPackAudio).mockReturnValue(audio.promesa as never)
      await abrir(TEMPORADA, { preselect: { season: 1 } })
      await pulsar(await esperar(() => boton('Continuar')))
      await esperar(() => boton('Ver nombre de todos los capítulos'))
      await elegir(campo('Pista de audio 1'), 'spa')
      await abrirDetalle()
      await esperar(() => texto().includes('del capítulo viejo'))
      audio.resolver({
        audio_summary: 'Castellano DD 5.1', custom: false, audio_warning: null, pistas_sin_idioma: [],
        idiomas_audio: { 1: 'spa' },
      })
    }

    it('«Ver nombre de todos los capítulos» se recarga con el idioma confirmado', async () => {
      m(temporada.getSeasonEpisodeNames).mockImplementation(async (_id, ov) => ({ episodes: [{
        episode_id: 21, display_title: 'E01', internal_mkv_title: 'Serie.S01E01',
        torrent_name: ov?.idiomas ? 'Serie S01E01 Castellano del capítulo nuevo' : 'Serie S01E01 del capítulo viejo',
      }] }) as never)
      await cambiarIdiomaYAbrir(async () => { await pulsar(boton('Ver nombre de todos los capítulos')) })
      await esperar(() => texto().includes('Serie S01E01 Castellano del capítulo nuevo'))
      expect(temporada.getSeasonEpisodeNames).toHaveBeenLastCalledWith(
        20, { provider: 'AMZN', idiomas: { 1: 'spa' } })
    })

    it('«Ver Pistas» se recarga con el idioma confirmado', async () => {
      m(temporada.getSeasonEpisodeRemuxPreview).mockImplementation(async (_id, idiomas) => ({ episodes: [{
        episode_id: 21, display_title: 'E01',
        plan: { status: 'preview', errors: [], warnings: [], ordered_tracks: [{
          id: 1, type: 'audio', language: 'spa', current_name: '', default_after: true,
          new_name: idiomas ? 'Castellano del capítulo nuevo' : 'Pista del capítulo viejo',
        }] },
      }] }) as never)
      await cambiarIdiomaYAbrir(() => abrirPestana('Pistas'))
      await esperar(() => texto().includes('Castellano del capítulo nuevo'))
      expect(temporada.getSeasonEpisodeRemuxPreview).toHaveBeenLastCalledWith(20, { 1: 'spa' })
    })
  })

  it('un plan bloqueado que pasa con el idioma elegido se vuelve a pedir con él', async () => {
    m(temporada.previewSeasonPack)
      .mockResolvedValueOnce(plan({ status: 'blocked', errors: ['El capítulo 1 no tiene castellano.'] }))
      .mockResolvedValueOnce(plan())
    m(temporada.getSeasonPackAudio).mockResolvedValue({
      audio_summary: 'Castellano DD 5.1', custom: false, audio_warning: null, pistas_sin_idioma: [],
      idiomas_audio: { 1: 'spa' },
    } as never)
    await abrir(TEMPORADA, { preselect: { season: 1 } })
    await pulsar(await esperar(() => boton('Continuar')))
    await esperar(() => texto().includes('El capítulo 1 no tiene castellano.'))
    await elegir(campo('Pista de audio 1'), 'spa')
    await esperar(() => texto().includes('✓ 2 capítulo(s) listos'))
    expect(temporada.previewSeasonPack).toHaveBeenLastCalledWith(20, undefined, { 1: 'spa' }, 'emu', undefined)
    await esperar(() => !boton('Continuar')!.disabled)
  })

  it('un plan bloqueado por proveedores distintos deja elegir uno y lo vuelve a pedir', async () => {
    m(temporada.previewSeasonPack)
      .mockResolvedValueOnce(plan({ status: 'blocked', errors: ['Proveedores distintos.'], provider_conflict: ['AMZN', 'NF'] }))
      .mockResolvedValueOnce(plan({ provider: 'NF' }))
    await abrir(TEMPORADA, { preselect: { season: 1 } })
    await pulsar(await esperar(() => boton('Continuar')))
    await esperar(() => texto().includes('Proveedores distintos.'))
    await elegir(campo('Proveedor'), 'NF')
    await esperar(() => texto().includes('✓ 2 capítulo(s) listos'))
    expect(temporada.previewSeasonPack).toHaveBeenLastCalledWith(20, 'NF', undefined, 'emu', undefined)
  })

  it('un plan bloqueado por el grupo se vuelve a pedir con el Tag elegido, que también va a las comprobaciones', async () => {
    m(temporada.previewSeasonPack)
      .mockResolvedValueOnce(plan({ status: 'blocked', errors: ['Capítulos 1-2: grupo no admitido.'], fix: 'tag', pistas_sin_idioma: [] }))
      .mockResolvedValueOnce(plan({ release_tag: 'OTRO', pistas_sin_idioma: [] }))
    await abrir(TEMPORADA, { preselect: { season: 1 } })
    await pulsar(await esperar(() => boton('Continuar')))
    await esperar(() => texto().includes('grupo no admitido'))
    await elegir(campo('Tag'), 'OTRO')
    await esperar(() => texto().includes('✓ 2 capítulo(s) listos'))
    expect(temporada.previewSeasonPack).toHaveBeenLastCalledWith(20, undefined, undefined, 'emu', 'OTRO')
    // The detected one is still offered back.
    expect(texto()).toContain('Detectado: GRP')
    await pulsar(boton('Continuar'))
    await esperar(() => texto().includes('✓ Todo listo para subir'))
    expect(subidas.runUploadChecks).toHaveBeenCalledWith(20, undefined, undefined, { tag: 'OTRO' }, 'emu')
    await pulsar(boton('Subir a eMuwarez'))
    await esperar(() => onClose.mock.calls.length > 0)
    // A pack has no proposal of its own: nothing is saved for the season row.
    expect(nom.saveNomenclatureFields).not.toHaveBeenCalled()
    expect(m(subidas.queueUpload).mock.calls[0][4]).toMatchObject({ tag: 'OTRO' })
  })

  it('«Reintentar» tras un fallo conserva el Tag elegido', async () => {
    m(temporada.previewSeasonPack)
      .mockResolvedValueOnce(plan({ status: 'blocked', errors: ['Capítulos 1-2: grupo no admitido.'], fix: 'tag', pistas_sin_idioma: [] }))
      .mockRejectedValueOnce(new Error('Sin conexión'))
      .mockResolvedValueOnce(plan({ release_tag: 'OTRO', pistas_sin_idioma: [] }))
    await abrir(TEMPORADA, { preselect: { season: 1 } })
    await pulsar(await esperar(() => boton('Continuar')))
    await esperar(() => texto().includes('grupo no admitido'))
    await elegir(campo('Tag'), 'OTRO')
    await pulsar(await esperar(() => texto().includes('Sin conexión') && boton('↻ Reintentar')))
    await esperar(() => texto().includes('✓ 2 capítulo(s) listos'))
    expect(temporada.previewSeasonPack).toHaveBeenLastCalledWith(20, undefined, undefined, 'emu', 'OTRO')
  })

  it('el Tag detectado elegido a mano también se manda: otro capítulo puede ser el del grupo vetado', async () => {
    m(temporada.previewSeasonPack)
      .mockResolvedValueOnce(plan({ status: 'blocked', errors: ['Capítulo 2: grupo no admitido.'], fix: 'tag', pistas_sin_idioma: [] }))
      .mockResolvedValueOnce(plan({ status: 'blocked', errors: ['Capítulo 2: grupo no admitido.'], fix: 'tag', pistas_sin_idioma: [] }))
      .mockResolvedValueOnce(plan({ pistas_sin_idioma: [] }))
    await abrir(TEMPORADA, { preselect: { season: 1 } })
    await pulsar(await esperar(() => boton('Continuar')))
    await esperar(() => texto().includes('grupo no admitido'))
    await elegir(campo('Tag'), 'OTRO')
    await esperar(() => m(temporada.previewSeasonPack).mock.calls.length === 2 && !!campo('Tag'))
    await elegir(campo('Tag'), 'GRP')
    await esperar(() => texto().includes('✓ 2 capítulo(s) listos'))
    expect(temporada.previewSeasonPack).toHaveBeenLastCalledWith(20, undefined, undefined, 'emu', 'GRP')
  })

  it('a pack with its Source emptied tells the checks so, instead of keeping the plan\'s', async () => {
    m(temporada.previewSeasonPack).mockResolvedValue(plan({ pistas_sin_idioma: [] }))
    m(subidas.runUploadChecks).mockResolvedValueOnce(SIN_TIPO as never)
    await abrir(TEMPORADA, { preselect: { season: 1 } })
    await pulsar(await esperar(() => boton('Continuar')))
    await esperar(() => texto().includes('✓ 2 capítulo(s) listos'))
    await elegir(campo('Source'), '')
    await pulsar(boton('Continuar'))
    await esperar(selectorDeTipo)
    expect(m(subidas.runUploadChecks).mock.calls[0]).toEqual([20, undefined, undefined, { source: '' }, 'emu'])
  })

  it('sin tipo conocido, el Source elegido en el Resumen va a las comprobaciones y a la cola', async () => {
    m(temporada.previewSeasonPack).mockResolvedValue(plan({ source: null, provider: null, pistas_sin_idioma: [] }))
    m(subidas.runUploadChecks).mockResolvedValueOnce(SIN_TIPO as never)
    await abrir(TEMPORADA)
    await pulsar(await esperar(() => tarjeta('Temporada entera')))
    await pulsar(boton('Continuar'))
    await esperar(() => texto().includes('✓ 2 capítulo(s) listos'))
    await pulsar(boton('Continuar'))

    await elegir(await esperar(selectorDeTipo), 'BluRay')
    await esperar(() => texto().includes('✓ Todo listo para subir'))
    expect(m(subidas.runUploadChecks).mock.calls).toEqual([[20, undefined, undefined, undefined, 'emu'], [20, undefined, undefined, { source: 'BluRay' }, 'emu']])
    expect(nom.saveNomenclatureFields).not.toHaveBeenCalled()

    await pulsar(boton('Subir a eMuwarez'))
    await esperar(() => onClose.mock.calls.length > 0)
    expect(m(subidas.queueUpload).mock.calls[0][4]).toEqual(expect.objectContaining({ source: 'BluRay' }))
  })
})

describe('varios capítulos de una temporada', () => {
  beforeEach(() => {
    m(biblioteca.getLibrary).mockResolvedValue({ items: [E1, E2], total: 2 } as never)
    m(nom.getNomenclatureFields).mockImplementation(async id => respuestaCampos({ title: 'Serie', tag: `G${id}` }) as never)
  })

  it('genera la nomenclatura de todos, comprueba el entorno una vez y los sube en una sola petición', async () => {
    await abrir(TEMPORADA)
    await pulsar(await esperar(() => tarjeta('Selección de capítulos')))
    // Sin capítulos marcados no hay a dónde continuar.
    expect(boton('Continuar')!.disabled).toBe(true)
    await pulsar(boton('E01'))
    await pulsar(boton('E02'))
    expect(texto()).toContain('2 de 2 seleccionados')
    await pulsar(boton('Continuar'))
    await esperar(() => texto().includes('Serie WEB-DL AMZN [G21]'))
    expect(nom.getNomenclatureFields).toHaveBeenCalledWith(21)
    expect(nom.getNomenclatureFields).toHaveBeenCalledWith(22)

    await elegirCapitulo(22)
    await esperar(() => texto().includes('Serie WEB-DL AMZN [G22]'))

    await pulsar(boton('Continuar'))
    await esperar(() => texto().includes('✓ Todo listo: 2 capítulos'))
    expect(m(subidas.runUploadChecks).mock.calls).toEqual([
      [21, 'environment', undefined, undefined, 'emu'], [21, 'content', undefined, { tag: 'G21' }, 'emu'], [22, 'content', undefined, { tag: 'G22' }, 'emu'],
    ])

    await pulsar(boton('Subir todos'))
    await esperar(() => texto().includes('2 de 2 capítulo(s) encolado(s)'))
    const { elementos, trackers, ids } = tandaEnviada()
    expect([ids, trackers]).toEqual([[21, 22], ['emu']])
    // Los campos de cada capítulo viajan con la tanda: los guarda el servidor al encolarlo.
    expect(elementos.map(e => e.campos)).toEqual([
      expect.objectContaining({ title: 'Serie', tag: 'G21' }), expect.objectContaining({ title: 'Serie', tag: 'G22' }),
    ])
    expect(elementos[0].checks).toEqual({ ready: true, checks: [...LISTO.checks, ...ENTORNO.checks] })

    await pulsar(boton('Ir a Subidas'))
    expect(onNavigate).toHaveBeenCalledWith('uploads')
    expect(onClose).toHaveBeenCalled()
  })
})

describe('una tanda no se para en el paso 1 por el elemento que se ve', () => {
  it('un capítulo con una subida en curso no la para, ni se le guarda la nomenclatura', async () => {
    m(biblioteca.getLibrary).mockResolvedValue({ items: [E1, E2], total: 2 } as never)
    m(nom.getNomenclatureFields).mockImplementation(async id => respuestaCampos({ title: 'Serie', tag: `G${id}` }) as never)
    m(subidas.getExistingJobForItem).mockImplementation(async id => (id === 21 ? { id: 5, status: 'running' } : null) as never)
    await abrir(TEMPORADA)
    await pulsar(await esperar(() => tarjeta('Selección de capítulos')))
    await pulsar(boton('E01'))
    await pulsar(boton('E02'))
    await pulsar(boton('Continuar'))
    await esperar(() => texto().includes('Serie WEB-DL AMZN [G21]'))
    await esperar(() => texto().includes('la tanda lo saltará'))
    expect(boton('Continuar')!.disabled).toBe(false)
    await pulsar(boton('Continuar'))
    await esperar(() => !!document.getElementById('asist-comprobaciones-de'))
    // That upload still has to apply its own nomenclature: «Subir todos» sends the fields, and the server skips it.
    expect(nom.saveNomenclatureFields).not.toHaveBeenCalled()
  })

  it('una temporada con el plan bloqueado no la para', async () => {
    m(biblioteca.getLibrary).mockResolvedValue({ items: [T1, T2], total: 2 } as never)
    m(temporada.previewSeasonPack).mockImplementation(async id =>
      (id === 31 ? plan({ status: 'blocked', errors: ['Proveedores distintos.'] }) : plan()) as never)
    await abrir(SERIE)
    await pulsar(await esperar(() => boton('Temporada 1')))
    await pulsar(boton('Temporada 2'))
    await pulsar(boton('Continuar'))
    await esperar(() => texto().includes('Proveedores distintos.'))
    expect(boton('Continuar')!.disabled).toBe(false)
  })
})

describe('varios capítulos: respuestas tardías al cambiar de capítulo', () => {
  it('el proveedor que TMDb sugiere para un capítulo no cae en el siguiente', async () => {
    m(biblioteca.getLibrary).mockResolvedValue({ items: [E1, E2], total: 2 } as never)
    m(nom.getNomenclatureFields).mockImplementation(async id => respuestaCampos({
      title: 'Serie', tag: `G${id}`, provider: id === 21 ? undefined : 'AMZN' }) as never)
    const sugerencia = diferida<Awaited<ReturnType<typeof biblioteca.suggestProvider>>>()
    m(biblioteca.suggestProvider).mockImplementation(() => sugerencia.promesa)
    await abrir(TEMPORADA)
    await pulsar(await esperar(() => tarjeta('Selección de capítulos')))
    await pulsar(boton('E01'))
    await pulsar(boton('E02'))
    await pulsar(boton('Continuar'))
    await esperar(() => texto().includes('Serie WEB-DL [G21]'))
    await esperar(() => m(biblioteca.suggestProvider).mock.calls.length === 1, 3000)
    expect(biblioteca.suggestProvider).toHaveBeenCalledWith(21)

    await elegirCapitulo(22)
    await esperar(() => texto().includes('Serie WEB-DL AMZN [G22]'))
    await act(async () => { sugerencia.resolver({ suggested: 'NF' } as never) })
    await act(async () => { await new Promise(r => setTimeout(r, 20)) })
    expect(campo('Proveedor')!.value).toBe('AMZN')
    expect(texto()).toContain('Serie WEB-DL AMZN [G22]')
  })
})

describe('varias temporadas de una serie', () => {
  beforeEach(() => {
    m(biblioteca.getLibrary).mockResolvedValue({ items: [T1, T2], total: 2 } as never)
  })

  it('marca las temporadas, recorre sus packs y sube todas saltando la que falla', async () => {
    m(subidas.runUploadChecks).mockImplementation(async (id, alcance) => {
      if (alcance === 'environment') return ENTORNO as never
      return (id === 32
        ? { ready: false, checks: [{ id: 'season_pack', label: 'Pack', status: 'fail', message: 'Falta un capítulo' }] }
        : LISTO) as never
    })
    await abrir(SERIE, { preselect: { season: 1 } })
    await esperar(() => boton('Temporada 1'))
    expect(texto()).toContain('Elige qué temporada(s) de Serie subir.')
    await pulsar(boton('Temporada 2'))
    await pulsar(boton('Continuar'))
    await esperar(() => texto().includes('✓ 2 capítulo(s) listos'))
    expect(temporada.previewSeasonPack).toHaveBeenCalledWith(31, undefined, undefined, 'emu', undefined)

    await pulsar(filaDeLaTanda('Temporada 2'))
    await esperar(() => m(temporada.previewSeasonPack).mock.calls.some(c => c[0] === 32))
    await esperar(() => texto().includes('✓ 2 capítulo(s) listos'))

    await pulsar(boton('Continuar'))
    await esperar(() => texto().includes('✗ 1 de 2 no se puede subir'))
    expect(texto()).toContain('Falta un capítulo')
    expect(texto()).toContain('Se saltarán. El resto se subirá igualmente.')

    await pulsar(boton('Subir todas'))
    await esperar(() => texto().includes('1 de 2 temporada(s) encolada(s)'))
    const { elementos, ids } = tandaEnviada()
    expect(ids).toEqual([31])
    expect(elementos[0]).toEqual({
      item_id: 31, checks: expect.objectContaining({ ready: true }), request_item_id: undefined,
      source: 'WEB-DL', provider: undefined, tag: 'GRP', title: 'Serie',
    })
  })

  it('desde una petición de la temporada 2, subir solo la 1 no la enlaza a la petición', async () => {
    m(getRequestDetail).mockResolvedValue({ title: 'Serie S02', points: null } as never)
    await abrir(SERIE, { preselect: { season: 2 }, requestId: 8 })
    await pulsar(await esperar(() => boton('Temporada 2')))
    await pulsar(boton('Temporada 1'))
    await pulsar(boton('Continuar'))
    await esperar(() => texto().includes('✓ 2 capítulo(s) listos'))
    expect(temporada.previewSeasonPack).toHaveBeenCalledWith(31, undefined, undefined, 'emu', undefined)
    await pulsar(boton('Continuar'))
    await esperar(() => texto().includes('✓ Todo listo para subir'))
    const peticion = () => [...document.querySelectorAll('.asist-datos dt')].find(d => d.textContent === 'Petición')
      ?.nextElementSibling?.textContent ?? ''
    await esperar(() => peticion())
    expect(peticion()).not.toContain('Cubre')

    await pulsar(boton('Subir a eMuwarez'))
    await esperar(() => onClose.mock.calls.length > 0)
    expect(m(subidas.queueUpload).mock.calls.map(c => [c[0], c[5]])).toEqual([[31, undefined]])
  })

  it('a varios trackers: una subida por temporada y tracker en el mismo lote; la que uno no admite se salta para él', async () => {
    m(subidas.fetchTrackersParaSubir).mockResolvedValue([{ id: 'emu', nombre: 'eMuwarez' },
      { id: 'nobs', nombre: 'N.O.B.S', validation: { min_screens: 4 } }])
    m(subidas.queueTanda).mockImplementation(
      tandaEncolada((id, tracker) => (id === 32 && tracker === 'nobs' ? 'N.O.B.S no lo admite.' : undefined)))
    await abrir(SERIE, { preselect: { season: 1 } })
    await pulsar(await esperar(() => boton('Temporada 2')))
    await pulsar(boton('Continuar'))
    await esperar(() => texto().includes('✓ 2 capítulo(s) listos'))
    await pulsar(boton('Continuar'))
    await esperar(() => texto().includes('✓ Todo listo: 2 temporadas'))
    const casilla = (nombre: string) => [...document.querySelectorAll<HTMLLabelElement>('.asist-marcas label')]
      .find(l => l.textContent?.includes(nombre))!.querySelector('input')!
    expect(casilla('eMuwarez').checked).toBe(true)

    await pulsar(casilla('N.O.B.S'))
    expect(trackerReport('N.O.B.S')).toBe('N.O.B.S · Comprueba las capturas al subir (mínimo 4).')
    await pulsar(boton('Subir todas a eMuwarez y N.O.B.S'))
    await esperar(() => texto().includes('3 de 4 subida(s) encolada(s)'))
    const { ids, trackers } = tandaEnviada()
    expect([ids, trackers]).toEqual([[31, 32], ['emu', 'nobs']])
    expect(texto()).toContain('✗ Serie - Temporada 2 (N.O.B.S): N.O.B.S no lo admite.')
  })

  it('cambiar el Proveedor en el paso 1 vuelve a comprobar el contenido de esa temporada', async () => {
    await abrir(SERIE, { preselect: { season: 1 } })
    await pulsar(await esperar(() => boton('Temporada 2')))
    await pulsar(boton('Continuar'))
    await esperar(() => texto().includes('✓ 2 capítulo(s) listos'))
    await pulsar(boton('Continuar'))
    await esperar(() => texto().includes('✓ Todo listo: 2 temporadas'))
    await pulsar(boton('← Volver'))
    await elegir(await esperar(() => campo<HTMLSelectElement>('Proveedor')), 'NF')
    await pulsar(boton('Continuar'))
    await esperar(() => m(subidas.runUploadChecks).mock.calls.some(c => c[0] === 31 && c[2] === 'NF'))
    await esperar(() => texto().includes('✓ Todo listo: 2 temporadas'))
    // Un pack se comprueba con lo editado (Source, Tag y el Título de la serie, común a todas) para que su nombre sea el real.
    const pack = { source: 'WEB-DL', tag: 'GRP', title: 'Serie' }
    expect(m(subidas.runUploadChecks).mock.calls).toEqual([
      [31, 'environment', undefined, undefined, 'emu'], [31, 'content', undefined, pack, 'emu'], [32, 'content', undefined, { title: 'Serie' }, 'emu'], [31, 'content', 'NF', pack, 'emu'],
    ])
  })

  it('si falla la comprobación con el Proveedor nuevo, no se sube con la del anterior', async () => {
    m(subidas.runUploadChecks).mockImplementation(async (id, alcance, proveedor) => {
      if (alcance === 'environment') return ENTORNO as never
      if (id === 31 && proveedor === 'NF') throw new Error('Sin conexión')
      return LISTO as never
    })
    await abrir(SERIE, { preselect: { season: 1 } })
    await pulsar(await esperar(() => boton('Temporada 2')))
    await pulsar(boton('Continuar'))
    await esperar(() => texto().includes('✓ 2 capítulo(s) listos'))
    await pulsar(boton('Continuar'))
    await esperar(() => texto().includes('✓ Todo listo: 2 temporadas'))
    await pulsar(boton('← Volver'))
    await elegir(await esperar(() => campo<HTMLSelectElement>('Proveedor')), 'NF')
    await pulsar(boton('Continuar'))
    await esperar(() => texto().includes('Sin conexión'))
    expect(boton('Subir todas')!.disabled).toBe(true)
  })

  it('una pasada abandonada que responde tarde no pisa la nueva', async () => {
    const vieja = diferida<unknown>()
    let veces = 0
    m(subidas.runUploadChecks).mockImplementation(async (id, alcance) => {
      if (alcance === 'environment') return ENTORNO as never
      if (id === 32 && veces++ === 0) return vieja.promesa as never
      return LISTO as never
    })
    await abrir(SERIE, { preselect: { season: 1 } })
    await pulsar(await esperar(() => boton('Temporada 2')))
    await pulsar(boton('Continuar'))
    await esperar(() => texto().includes('✓ 2 capítulo(s) listos'))
    await pulsar(boton('Continuar'))
    await esperar(() => veces === 1)
    await pulsar(boton('← Volver'))
    await pulsar(await esperar(() => boton('Continuar')))
    await esperar(() => texto().includes('✓ Todo listo: 2 temporadas'))
    await act(async () => {
      vieja.resolver({ ready: false, checks: [{ id: 'season_pack', label: 'Pack', status: 'fail', message: 'Respuesta vieja' }] })
    })
    expect(texto()).toContain('✓ Todo listo: 2 temporadas')
    expect(texto()).not.toContain('Respuesta vieja')
  })

  it('sin marcar ninguna, «Continuar» está deshabilitado', async () => {
    await abrir(SERIE)
    await esperar(() => boton('Temporada 1'))
    expect(boton('Continuar')!.disabled).toBe(true)
    await pulsar(boton('Temporada 1'))
    expect(boton('Continuar')!.disabled).toBe(false)
  })

  // A season tile by its name (below it there may be the reason's tag or the size).
  const seasonTile = (name: string) => [...document.querySelectorAll<HTMLButtonElement>('button.asist-opcion-temporada')]
    .find(b => b.querySelector('.asist-opcion-nombre')?.textContent === name)

  it('una temporada que no se puede subir dice por qué a la vista, no solo en un tooltip', async () => {
    const parcial = { local_status: 'Parcial' }
    m(biblioteca.getLibrary).mockResolvedValue({ items: [{ ...T1, ...parcial }, { ...T2, ...parcial }], total: 2 } as never)
    await abrir(SERIE)
    const t1 = await esperar(() => seasonTile('Temporada 1'))
    // Still a button the keyboard reaches: blocked with aria-disabled, and a click doesn't select it.
    expect(t1!.disabled).toBe(false)
    expect(t1!.getAttribute('aria-disabled')).toBe('true')
    expect(t1!.getAttribute('aria-pressed')).toBeNull()
    expect(t1!.textContent).toContain('Incompleta')
    const motivo = document.getElementById(t1!.getAttribute('aria-describedby')!)
    expect(motivo?.textContent).toContain('Temporada incompleta')
    await pulsar(t1)
    expect(texto()).toContain('0 de 0 seleccionadas')
    // Nada que subir entero: dice qué hacer en vez de dejar «Continuar» como única salida.
    expect(texto()).toContain('Para subir capítulos sueltos, abre la ficha de la temporada')
    expect(boton('Continuar')!.disabled).toBe(true)
  })

  it('says each blocked-season reason once in the whole DOM, naming its seasons, and the tiles point at that line', async () => {
    const partialSeason = { local_status: 'Parcial' }
    const T3 = { ...T2, id: T2.id + 100, season_number: 3, title: 'Serie - Temporada 3' }
    m(biblioteca.getLibrary).mockResolvedValue({ items: [{ ...T1, ...partialSeason }, { ...T2, ...partialSeason }, T3], total: 3 } as never)
    await abrir(SERIE)
    await esperar(() => seasonTile('Temporada 3'))
    const reasons = document.querySelectorAll('.asist-motivos > li')
    expect(reasons).toHaveLength(1)
    expect(reasons[0].textContent).toContain('Temporadas 1 y 2')
    expect(reasons[0].textContent).toContain('Temporada incompleta')
    // Once in the WHOLE DOM (no hidden copy per tile, no tooltip description): both blocked tiles are described by
    // that same line.
    const copies = [...document.body.querySelectorAll('*')].filter(e =>
      [...e.childNodes].some(n => n.nodeType === Node.TEXT_NODE && n.textContent?.includes('Temporada incompleta')))
    expect(copies).toHaveLength(1)
    for (const name of ['Temporada 1', 'Temporada 2']) {
      expect(seasonTile(name)!.getAttribute('aria-describedby')).toBe(reasons[0].id)
    }
    // The reasons come before the tiles in the DOM (reading order = visual order, no CSS reordering).
    const panel = document.querySelector('.asist-motivos')!
    expect(panel.compareDocumentPosition(seasonTile('Temporada 1')!) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    expect(seasonTile('Temporada 3')!.getAttribute('aria-pressed')).toBe('false')
    expect(seasonTile('Temporada 3')!.hasAttribute('aria-describedby')).toBe(false)
    expect(texto()).toContain('0 de 1 seleccionadas')
    await pulsar(seasonTile('Temporada 3'))
    expect(texto()).toContain('1 de 1 seleccionada')
  })
})

// Lo que pasa cuando eMuwarez o la red fallan, o una respuesta llega tarde (#139).
describe('fallos de red y respuestas tardías', () => {
  const FALLO = { ready: false, checks: [{ id: 'emuwarez', label: 'eMuwarez responde', status: 'fail', message: 'eMuwarez no responde' }] }

  describe('una película', () => {
    // Dos pasadas de comprobaciones: la primera sigue en vuelo cuando se vuelve al paso 1 y se pide la segunda.
    async function dosPasadas() {
      const vieja = diferida<unknown>()
      const nueva = diferida<unknown>()
      m(subidas.runUploadChecks).mockReturnValueOnce(vieja.promesa as never).mockReturnValueOnce(nueva.promesa as never)
      await abrir(PELICULA)
      await esperar(() => texto().includes('Dune WEB-DL AMZN [GRP]'))
      await pulsar(boton('Continuar'))
      await pulsar(await esperar(() => boton('← Volver')))
      await pulsar(await esperar(() => boton('Continuar')))
      await esperar(() => m(subidas.runUploadChecks).mock.calls.length === 2)
      return { vieja, nueva }
    }

    it('la pasada vieja que acaba antes no termina la nueva', async () => {
      const { vieja, nueva } = await dosPasadas()
      await act(async () => { vieja.resolver(LISTO) })
      expect(texto()).not.toContain('Todo listo')
      expect(boton('Subir a eMuwarez')!.disabled).toBe(true)
      nueva.resolver(FALLO)
      await esperar(() => texto().includes('✗ No se puede subir: eMuwarez responde'))
    })

    it('la pasada vieja que acaba después no habilita la subida', async () => {
      const { vieja, nueva } = await dosPasadas()
      nueva.resolver(FALLO)
      await esperar(() => texto().includes('✗ No se puede subir: eMuwarez responde'))
      await act(async () => { vieja.resolver(LISTO) })
      expect(texto()).not.toContain('Todo listo')
      expect(texto()).toContain('✗ No se puede subir: eMuwarez responde')
      expect(boton('Subir a eMuwarez')!.disabled).toBe(true)
    })
  })

  describe('si la petición de comprobaciones no llega', () => {
    it('una película enseña el error y «Volver a comprobar» lo repite', async () => {
      m(subidas.runUploadChecks).mockRejectedValueOnce(new Error('Sin conexión'))
      await abrir(PELICULA)
      await esperar(() => texto().includes('Dune WEB-DL AMZN [GRP]'))
      await pulsar(boton('Continuar'))
      await esperar(() => texto().includes('✗ No se pudieron completar las comprobaciones: Sin conexión'))
      expect(texto()).not.toContain('Todo listo')
      expect(boton('Subir a eMuwarez')!.disabled).toBe(true)
      await pulsar(await esperar(() => boton('↻ Volver a comprobar')))
      await esperar(() => texto().includes('✓ Todo listo para subir'))
      expect(texto()).not.toContain('No se pudieron completar')
      expect(boton('Subir a eMuwarez')!.disabled).toBe(false)
    })

    it('un pack de temporada también', async () => {
      m(biblioteca.getLibrary).mockResolvedValue({ items: [E1, E2], total: 2 } as never)
      m(subidas.runUploadChecks).mockRejectedValueOnce(new Error('Sin conexión'))
      await abrir(TEMPORADA)
      await pulsar(await esperar(() => tarjeta('Temporada entera')))
      await pulsar(boton('Continuar'))
      await esperar(() => texto().includes('Serie S01 WEB-DL DD 5.1 [GRP]'))
      await pulsar(boton('Continuar'))
      await esperar(() => texto().includes('✗ No se pudieron completar las comprobaciones: Sin conexión'))
      expect(boton('Subir a eMuwarez')!.disabled).toBe(true)
      await pulsar(await esperar(() => boton('↻ Volver a comprobar')))
      await esperar(() => texto().includes('✓ Todo listo para subir'))
    })
  })

  describe('varios capítulos', () => {
    beforeEach(() => {
      m(biblioteca.getLibrary).mockResolvedValue({ items: [E1, E2], total: 2 } as never)
      m(nom.getNomenclatureFields).mockImplementation(async id => respuestaCampos({ title: 'Serie', tag: `G${id}` }) as never)
    })


    async function elegirDosCapitulos() {
      await abrir(TEMPORADA)
      await pulsar(await esperar(() => tarjeta('Selección de capítulos')))
      await pulsar(boton('E01'))
      await pulsar(boton('E02'))
      await pulsar(boton('Continuar'))
    }

    it('si no llegan los sources, la precarga avisa y «Reintentar» la repite entera', async () => {
      m(nom.getEmuSources).mockRejectedValueOnce(new Error('Sin conexión'))
      await elegirDosCapitulos()
      await esperar(() => texto().includes('Sin conexión') && boton('↻ Reintentar'))
      // Nothing was generated: the batch can't go on until it is.
      expect(boton('Continuar')!.disabled).toBe(true)
      await pulsar(boton('↻ Reintentar'))
      await esperar(() => texto().includes('Serie WEB-DL AMZN [G21]'))
      expect(nom.getNomenclatureFields).toHaveBeenCalledWith(22)
      await elegirCapitulo(22)
      await esperar(() => texto().includes('Serie WEB-DL AMZN [G22]'))
    })

    it('si falla un capítulo, «Reintentar» lo vuelve a generar y no queda el fallo guardado', async () => {
      m(nom.getNomenclatureFields).mockRejectedValueOnce(new Error('Sin conexión'))
      await elegirDosCapitulos()
      await pulsar(await esperar(() => texto().includes('Sin conexión') && boton('↻ Reintentar')))
      await esperar(() => texto().includes('Serie WEB-DL AMZN [G21]'))
      await elegirCapitulo(22)
      await esperar(() => texto().includes('Serie WEB-DL AMZN [G22]'))
      await elegirCapitulo(21)
      await esperar(() => texto().includes('Serie WEB-DL AMZN [G21]'))
      expect(texto()).not.toContain('Sin conexión')
      // El que salió bien no se vuelve a pedir: un fallo nuevo lo dejaría bloqueado.
      expect(m(nom.getNomenclatureFields).mock.calls.filter(c => c[0] === 22)).toHaveLength(1)
    })

    it('an episode left without a Source tells the checks so; the other one, nothing', async () => {
      await elegirDosCapitulos()
      await esperar(() => texto().includes('Serie WEB-DL AMZN [G21]'))
      await elegir(campo('Source'), '')
      await pulsar(boton('Continuar'))
      const source = (id: number) => m(subidas.runUploadChecks).mock.calls.find(c => c[0] === id && c[1] === 'content')
      await esperar(() => source(21) && source(22))
      expect(source(21)![3]?.source).toBe('')
      expect(source(22)![3]?.source).toBeUndefined()
    })

    it('un capítulo sin nomenclatura se salta aunque sus comprobaciones pasen', async () => {
      m(nom.getNomenclatureFields).mockImplementation(async id => (id === 22
        ? { fields: {}, torrent_name: '', internal_mkv_title: '', blocked: true, error: 'Sin audio detectado' }
        : respuestaCampos({ title: 'Serie', tag: `G${id}` })) as never)
      await elegirDosCapitulos()
      await esperar(() => texto().includes('Serie WEB-DL AMZN [G21]'))
      await pulsar(boton('Continuar'))
      // Its checks pass, but without a name it won't go up: the verdict says so.
      await esperar(() => texto().includes('✗ 1 de 2 no se puede subir'))
      // Its fields never came, so it has no Source to call empty: the checks are asked as usual.
      expect(m(subidas.runUploadChecks).mock.calls.find(c => c[0] === 22 && c[1] === 'content')?.[3]?.source).toBeUndefined()
      await pulsar(boton('Subir todos'))
      await esperar(() => texto().includes('1 de 2 capítulo(s) encolado(s)'))
      expect(texto()).toContain('Sin audio detectado')
      expect(tandaEnviada().ids).toEqual([21])
    })

    it('si el servidor rechaza la tanda entera, cada capítulo sale con el motivo', async () => {
      m(subidas.queueTanda).mockRejectedValue(new ApiClientError('Conflicto', 409, { detail: ['Falta la clave de eMuwarez.'] }))
      await elegirDosCapitulos()
      await esperar(() => texto().includes('Serie WEB-DL AMZN [G21]'))
      await pulsar(boton('Continuar'))
      await esperar(() => texto().includes('✓ Todo listo: 2 capítulos'))
      await pulsar(boton('Subir todos'))
      await esperar(() => texto().includes('0 de 2 capítulo(s) encolado(s)'))
      expect(texto()).toContain('✗ Serie (2021) - S01E01: Falta la clave de eMuwarez.')
    })

    it('si la respuesta no llega, dice que mire en Subidas antes de repetirlo', async () => {
      // Como lo deja api/client.ts cuando `fetch` falla: un ApiClientError sin estado.
      m(subidas.queueTanda).mockRejectedValue(new ApiClientError('No se pudo conectar con el servidor.', 0, new TypeError('Failed to fetch')))
      await elegirDosCapitulos()
      await esperar(() => texto().includes('Serie WEB-DL AMZN [G21]'))
      await pulsar(boton('Continuar'))
      await esperar(() => texto().includes('✓ Todo listo: 2 capítulos'))
      await pulsar(boton('Subir todos'))
      await esperar(() => texto().includes('0 de 2 capítulo(s) encolado(s)'))
      expect(texto()).toContain('No se pudo conectar con el servidor. Mira en Subidas si se han encolado antes de repetirlo.')
    })

    // El entorno falla la primera vez y responde bien después.
    function entornoQueFallaUnaVez(fallo: () => Promise<unknown>) {
      let veces = 0
      m(subidas.runUploadChecks).mockImplementation(async (_id, alcance) => {
        if (alcance !== 'environment') return LISTO as never
        return (veces++ === 0 ? fallo() : ENTORNO) as never
      })
    }

    it('un entorno fallido se puede volver a comprobar sin repetir el contenido', async () => {
      entornoQueFallaUnaVez(async () => FALLO)
      await elegirDosCapitulos()
      await esperar(() => texto().includes('Serie WEB-DL AMZN [G21]'))
      await pulsar(boton('Continuar'))
      await esperar(() => texto().includes('✗ No se puede subir: eMuwarez responde'))
      expect(boton('Subir todos')!.disabled).toBe(true)
      await pulsar(await esperar(() => boton('↻ Volver a comprobar')))
      await esperar(() => texto().includes('✓ Todo listo: 2 capítulos'))
      expect(m(subidas.runUploadChecks).mock.calls).toEqual([
        [21, 'environment', undefined, undefined, 'emu'], [21, 'content', undefined, { tag: 'G21' }, 'emu'], [22, 'content', undefined, { tag: 'G22' }, 'emu'], [21, 'environment', undefined, undefined, 'emu'],
      ])
    })

    it('volver al paso 1 y entrar otra vez repite el entorno fallido y conserva lo editado', async () => {
      entornoQueFallaUnaVez(async () => FALLO)
      await elegirDosCapitulos()
      await esperar(() => texto().includes('Serie WEB-DL AMZN [G21]'))
      await elegir(campo('Tag'), 'OTRO')
      await pulsar(boton('Continuar'))
      await esperar(() => texto().includes('✗ No se puede subir: eMuwarez responde'))
      await pulsar(boton('← Volver'))
      await pulsar(await esperar(() => boton('Continuar')))
      await esperar(() => texto().includes('✓ Todo listo: 2 capítulos'))
      await pulsar(boton('Subir todos'))
      await esperar(() => texto().includes('2 de 2 capítulo(s) encolado(s)'))
      expect(tandaEnviada().elementos[0].campos).toEqual(expect.objectContaining({ tag: 'OTRO' }))
    })

    it('si la petición del entorno no llega, no dice «Todo listo» y deja reintentar', async () => {
      entornoQueFallaUnaVez(() => Promise.reject(new Error('Sin conexión')))
      await elegirDosCapitulos()
      await esperar(() => texto().includes('Serie WEB-DL AMZN [G21]'))
      await pulsar(boton('Continuar'))
      await esperar(() => texto().includes('Sin conexión'))
      expect(texto()).not.toContain('Todo listo')
      expect(boton('Subir todos')!.disabled).toBe(true)
      await pulsar(await esperar(() => boton('↻ Volver a comprobar')))
      await esperar(() => texto().includes('✓ Todo listo: 2 capítulos'))
    })

    it('si la de un capítulo no llega, no dice «Todo listo» y al reintentar solo pide la que falta', async () => {
      let veces = 0
      m(subidas.runUploadChecks).mockImplementation(async (id, alcance) => {
        if (alcance === 'environment') return ENTORNO as never
        if (id === 22 && veces++ === 0) throw new Error('Sin conexión')
        return LISTO as never
      })
      await elegirDosCapitulos()
      await esperar(() => texto().includes('Serie WEB-DL AMZN [G21]'))
      await pulsar(boton('Continuar'))
      await esperar(() => texto().includes('Sin conexión'))
      expect(texto()).not.toContain('Todo listo')
      expect(boton('Subir todos')!.disabled).toBe(true)
      await pulsar(await esperar(() => boton('↻ Volver a comprobar')))
      await esperar(() => texto().includes('✓ Todo listo: 2 capítulos'))
      expect(m(subidas.runUploadChecks).mock.calls).toEqual([
        [21, 'environment', undefined, undefined, 'emu'], [21, 'content', undefined, { tag: 'G21' }, 'emu'], [22, 'content', undefined, { tag: 'G22' }, 'emu'], [22, 'content', undefined, { tag: 'G22' }, 'emu'],
      ])
    })
  })
})

describe('los pasos y el Resumen', () => {
  const pasos = () => [...document.querySelectorAll<HTMLElement>('.asist-pasos li')]
  const textos = () => pasos().map(p => p.textContent?.replace(/\s+/g, ' ').trim())
  const actual = () => document.querySelector<HTMLElement>('.asist-pasos [aria-current="step"]')
  /** Lo que dice el Resumen de un dato («Pistas», «Copia»…): el texto de su <dd>. */
  const dato = (nombre: string) => {
    const dt = [...document.querySelectorAll('.asist-datos dt')].find(d => d.textContent === nombre)
    return dt?.nextElementSibling?.textContent ?? ''
  }

  async function alResumenDePelicula(extra: Parameters<typeof abrir>[1] = {}) {
    await abrir(PELICULA, extra)
    await esperar(() => texto().includes('Dune WEB-DL AMZN [GRP]'))
    await pulsar(boton('Continuar'))
    await esperar(() => texto().includes('✓ Todo listo para subir'))
  }

  describe('el indicador de pasos', () => {
    it('una película tiene dos pasos y no hay «Contenido»', async () => {
      await abrir(PELICULA)
      await esperar(() => texto().includes('Dune WEB-DL AMZN [GRP]'))
      expect(textos()).toEqual(['1 · Nombre y pistas', '2 · Resumen'])
      expect(actual()?.textContent).toContain('Nombre y pistas')
      expect(document.querySelector('nav.asist-pasos')?.getAttribute('aria-label')).toBe('Pasos de la subida')
    })

    it('al pasar al Resumen el primero queda hecho, el Resumen es el actual y recibe el foco', async () => {
      await alResumenDePelicula()
      expect(textos()).toEqual(['✓ 1 · Nombre y pistas (hecho)', '2 · Resumen'])
      expect(actual()?.textContent).toContain('Resumen')
      expect(document.activeElement).toBe(actual())
    })

    it('una serie añade «Contenido» al principio y lo marca hecho en cuanto se elige', async () => {
      m(biblioteca.getLibrary).mockResolvedValue({ items: [T1, T2], total: 2 } as never)
      await abrir(SERIE, { preselect: { season: 1 } })
      await esperar(() => boton('Temporada 1'))
      expect(textos()).toEqual(['1 · Contenido', '2 · Nombre y pistas', '3 · Resumen'])
      expect(actual()?.textContent).toContain('Contenido')
      await pulsar(boton('Continuar'))
      await esperar(() => texto().includes('✓ 2 capítulo(s) listos'))
      expect(textos()).toEqual(['✓ 1 · Contenido (hecho)', '2 · Nombre y pistas', '3 · Resumen'])
      expect(actual()?.textContent).toContain('Nombre y pistas')
    })
  })

  describe('una película', () => {
    it('enseña lo que se sube tal como lo recibirá eMuwarez', async () => {
      await alResumenDePelicula()
      expect(document.querySelector('.asist-nombre-torrent')?.textContent).toBe('Dune WEB-DL AMZN [GRP]')
      expect(dato('Ficheros')).toBe('1 fichero')
      expect(dato('Categoría')).toBe('Película · WEB-DL · 1080p')
      expect(dato('Petición')).toBe('Ninguna abierta para esta película')
      expect(dato('Copia')).toContain('Se decide al preparar los ficheros')
      // Con el nombre y la calidad de lo que se sube, no con lo que dijo Radarr.
      expect(biblioteca.getEmuComparisons).toHaveBeenCalledWith([10], { resolution: '1080p', source: 'WEB-DL' }, 'emu')
      expect(boton('← Volver')).toBeDefined()
      expect(boton('Subir a eMuwarez')!.disabled).toBe(false)
    })

    it('usa el tamaño de la copia y el tipo de enlace que dijo la comprobación', async () => {
      m(subidas.runUploadChecks).mockResolvedValue({
        ready: true, checks: [{ id: 'carpeta_subida', label: 'Se puede preparar la carpeta de subida', status: 'ok', message: '/data/uploads (enlace duro)', link: 'hard' }],
      } as never)
      await abrir(elemento({ id: 10, size_bytes: 4_500_000_000 }))
      await esperar(() => texto().includes('Dune WEB-DL AMZN [GRP]'))
      await pulsar(boton('Continuar'))
      await esperar(() => dato('Copia').includes('Enlace duro'))
      expect(dato('Ficheros')).toBe('1 fichero · 4,2 GB')
      expect(dato('Copia')).toContain('sin espacio extra')
    })

    it('las pistas dicen el modo y lo que se editó a mano', async () => {
      m(nom.previewTrackRemux).mockResolvedValue({
        ...PISTAS, track_mode: 'reordenar_y_renombrar',
        ordered_tracks: PISTAS.ordered_tracks!.map(t => (t.id === 1 ? { ...t, changed: true } : { ...t, changed: false })),
      } as never)
      await abrir(PELICULA)
      await esperar(() => texto().includes('Dune WEB-DL AMZN [GRP]'))
      await abrirPestana('Pistas')
      await esperar(() => document.querySelector('table input.form-input'))
      await escribir([...document.querySelectorAll<HTMLInputElement>('table input.form-input')][2], 'Inglés')
      await pulsar(boton('Continuar'))
      await esperar(() => texto().includes('✓ Todo listo para subir'))
      expect(dato('Pistas')).toBe('Reordenar y renombrar · 2 pistas cambian · 1 editada a mano')
      expect(dato('Copia')).toContain('copia reflink')
    })

    it('con el modo «Ninguno» el original no se toca', async () => {
      m(nom.previewTrackRemux).mockResolvedValue({ ...PISTAS, track_mode: 'ninguno' } as never)
      await alResumenDePelicula()
      expect(dato('Pistas')).toBe('Sin cambios (Ninguno) · el original no se toca')
      expect(dato('Copia')).not.toContain('reflink')
    })

    it('si se abrió desde una petición dice cuál cubre y cuánto paga', async () => {
      m(getRequestDetail).mockResolvedValue({ title: 'Dune (2021)', points: 1200 } as never)
      await alResumenDePelicula({ requestId: 5 })
      await esperar(() => dato('Petición').includes('Cubre'))
      expect(dato('Petición')).toBe('Cubre «Dune (2021)» · 1200 pts')
      expect(getRequestDetail).toHaveBeenCalledWith(5)
    })

    it('una petición abierta que la subida no cubre se avisa', async () => {
      m(biblioteca.getLibraryItem).mockResolvedValue(elemento({ peticion: { id: 7, title: 'Dune 4K' } as never }))
      await alResumenDePelicula()
      await esperar(() => dato('Petición').includes('Hay una abierta'))
      expect(dato('Petición')).toContain('«Dune 4K»')
      expect(document.querySelector('.asist-aviso-dato')).not.toBeNull()
    })

    it('«En eMuwarez ya hay» pone mejor, igual o peor a cada torrent del catálogo local', async () => {
      const hace3h = new Date(Date.now() - 3 * 3600_000).toISOString()
      m(biblioteca.getEmuComparisons).mockResolvedValue(una({
        available: true, message: null, synced_at: hace3h, in_catalog: 1, matches: [
          { name: 'Dune 2021 720p HDTV', resolution: '720p', source: 'HDTV', codec: null, has_spanish: 1, size: 1, veredicto: 'mejor' },
          { name: 'Dune 2021 1080p WEB-DL', resolution: '1080p', source: 'WEB-DL', codec: null, has_spanish: 1, size: 1, veredicto: 'igual' },
          { name: 'Dune 2021 2160p BluRay', resolution: '2160p', source: 'BluRay', codec: null, has_spanish: 1, size: 1, veredicto: 'peor' },
        ],
      }, DUPLICADO))
      await alResumenDePelicula()
      const filas = await esperar(() => {
        const f = [...document.querySelectorAll('.asist-tabla-yahay tbody tr')]
        return f.length === 3 ? f.map(r => [...r.querySelectorAll('td')].map(c => c.textContent)) : null
      })
      expect(filas).toEqual([
        ['Dune 2021 720p HDTV', '720p HDTV', 'mejor'],
        ['Dune 2021 1080p WEB-DL', '1080p WEB-DL', 'igual'],
        ['Dune 2021 2160p BluRay', '2160p BluRay', 'peor'],
      ])
      expect(texto()).toContain('Del catálogo local, sincronizado hace 3 h. No cuenta como permiso: revisa las reglas de trumps.')
      // La conclusión es la del servidor, con su clase.
      const conclusion = document.querySelector('[data-testid="conclusion-duplicados"]')!
      expect(conclusion.textContent).toBe(DUPLICADO.texto)
      expect(conclusion.className).toContain('asist-veredicto-igual')
    })

    it('si lo tuyo mejora todo lo que hay, la conclusión dice que puede ser un trump', async () => {
      m(biblioteca.getEmuComparisons).mockResolvedValue(una({
        available: true, message: null, in_catalog: 1, matches: [
          { name: 'Dune 2021 720p HDTV', resolution: '720p', source: 'HDTV', codec: null, has_spanish: 1, size: 1, veredicto: 'mejor' },
        ],
      }, {
        nivel: 'trump', clase: 'mejor', ya_lo_tiene: false,
        texto: 'Tu copia mejora el torrent que hay: puede ser un trump. Revisa las reglas de trumps antes de subir.',
      }))
      await alResumenDePelicula()
      const c = await esperar(() => document.querySelector('[data-testid="conclusion-duplicados"]'))
      expect(c.textContent).toContain('puede ser un trump')
    })

    it('sin nada en el catálogo lo dice', async () => {
      await alResumenDePelicula()
      await esperar(() => texto().includes('Nada de esto está en eMuwarez todavía.'))
    })

    it('sin catálogo local sincronizado no afirma que sea único', async () => {
      m(biblioteca.getEmuComparisons).mockResolvedValue(una({ available: false, message: 'Sincroniza el catálogo de eMuwarez para ver la comparación.', matches: [] }))
      await alResumenDePelicula()
      await esperar(() => texto().includes('Sin catálogo local de eMuwarez: sincronízalo'))
      expect(texto()).not.toContain('Nada de esto está en eMuwarez')
    })

    it('si el catálogo no responde, el resto del Resumen sigue ahí', async () => {
      m(biblioteca.getEmuComparisons).mockRejectedValue(new Error('500'))
      await alResumenDePelicula()
      await esperar(() => texto().includes('No se pudo leer el catálogo local.'))
      expect(dato('Categoría')).toBe('Película · WEB-DL · 1080p')
    })

    it('si una comprobación falla se ve el Resumen pero no se puede subir', async () => {
      m(subidas.runUploadChecks).mockResolvedValue({
        ready: false, checks: [{ id: 'emuwarez', label: 'eMuwarez no disponible', status: 'fail', message: 'Sin clave' }],
      } as never)
      await abrir(PELICULA)
      await esperar(() => texto().includes('Dune WEB-DL AMZN [GRP]'))
      await pulsar(boton('Continuar'))
      await esperar(() => texto().includes('✗ No se puede subir: eMuwarez no disponible'))
      expect(dato('Categoría')).toBe('Película · WEB-DL · 1080p')
      expect(boton('Subir a eMuwarez')!.disabled).toBe(true)
      expect(document.querySelector('[role="status"]')?.textContent).toContain('✗ No se puede subir: eMuwarez no disponible')
    })

    it('«← Volver» regresa al paso de nombre y pistas', async () => {
      await alResumenDePelicula()
      await pulsar(boton('← Volver'))
      expect(campo('Tag')).toBeDefined()
      expect(textos()).toEqual(['1 · Nombre y pistas', '2 · Resumen'])
    })
  })

  describe('un pack de temporada', () => {
    it('cuenta los capítulos y la carpeta, y la categoría es la de una serie', async () => {
      await abrir(TEMPORADA, { preselect: { season: 1 } })
      await pulsar(await esperar(() => boton('Continuar')))
      await esperar(() => texto().includes('Serie S01 WEB-DL DD 5.1 [GRP]'))
      await pulsar(boton('Continuar'))
      await esperar(() => texto().includes('✓ Todo listo para subir'))
      expect(textos()).toEqual(['✓ 1 · Contenido (hecho)', '✓ 2 · Nombre y pistas (hecho)', '3 · Resumen'])
      expect(document.querySelector('.asist-nombre-torrent')?.textContent).toBe('Serie S01 WEB-DL DD 5.1 [GRP]')
      expect(dato('Ficheros')).toBe('2 capítulos en una carpeta')
      expect(dato('Categoría')).toBe('Serie · WEB-DL · 1080p')
      expect(dato('Petición')).toBe('Ninguna abierta para esta temporada')
      expect(dato('Pistas')).toBe('Solo renombrar')
      expect(biblioteca.getEmuComparisons).toHaveBeenCalledWith([20], { resolution: '1080p', source: 'WEB-DL' }, 'emu')
    })
  })

  describe('una tanda', () => {
    it('varios capítulos: los lista, cuenta cuáles no están en eMuwarez y pide el catálogo de cada uno', async () => {
      m(biblioteca.getLibrary).mockResolvedValue({ items: [E1, E2], total: 2 } as never)
      m(nom.getNomenclatureFields).mockImplementation(async id => respuestaCampos({ title: 'Serie', tag: `G${id}` }) as never)
      m(biblioteca.getEmuComparisons).mockResolvedValue({
        comparaciones: [
          {
            available: true, message: null, in_catalog: 1,
            matches: [{ name: 'Serie S01E01 1080p', resolution: '1080p', source: 'WEB-DL', codec: null, has_spanish: 1, size: 1, veredicto: 'igual' }],
          },
          { available: true, message: null, in_catalog: 0, matches: [] },
        ],
        conclusion: DUPLICADO,
      })
      m(getRequestDetail).mockResolvedValue({ title: 'Serie S01', points: null } as never)
      await abrir(TEMPORADA, { preselect: { season: 1 }, requestId: 8 })
      await pulsar(await esperar(() => tarjeta('Selección de capítulos')))
      await pulsar(boton('E01'))
      await pulsar(boton('E02'))
      await pulsar(boton('Continuar'))
      await esperar(() => texto().includes('Serie WEB-DL AMZN [G21]'))
      await pulsar(boton('Continuar'))
      await esperar(() => texto().includes('✓ Todo listo: 2 capítulos'))

      expect([...document.querySelectorAll('.asist-tabla-tanda tbody tr')].length).toBe(2)
      expect(dato('Ficheros')).toBe('2 capítulos')
      expect(dato('Categoría')).toBe('Serie')
      await esperar(() => dato('Petición').includes('Cubre'))
      expect(dato('Petición')).toBe('Cubre «Serie S01»')
      await esperar(() => texto().includes('1 de 2 no están en eMuwarez.'))
      expect(m(biblioteca.getEmuComparisons).mock.calls).toEqual([[[21, 22], undefined, 'emu']])
      expect(textos()).toEqual(['✓ 1 · Contenido (hecho)', '✓ 2 · Nombre y pistas (hecho)', '3 · Resumen'])
    })

    it('varias temporadas sin petición: no afirma que no haya otra abierta', async () => {
      m(biblioteca.getLibrary).mockResolvedValue({ items: [T1, T2], total: 2 } as never)
      await abrir(SERIE, { preselect: { season: 1 } })
      await pulsar(await esperar(() => boton('Temporada 2')))
      await pulsar(boton('Continuar'))
      await esperar(() => texto().includes('✓ 2 capítulo(s) listos'))
      await pulsar(boton('Continuar'))
      await esperar(() => texto().includes('✓ Todo listo: 2 temporadas'))
      expect(dato('Ficheros')).toBe('2 temporadas')
      await esperar(() => dato('Petición') === 'Ninguna enlazada')
      expect(biblioteca.getLibraryItem).not.toHaveBeenCalled()
    })
  })
})

// Nomenclatura, Pistas y MediaInfo viven como pestañas del paso «Nombre y pistas», no como modales encima.
describe('las pestañas del paso «Nombre y pistas»', () => {
  const INFORME = { available: true, message: null, rows: [{ field: 'Contenedor', mediainfo: 'Matroska', emu: 'MKV' }] }
  const pestanas = () => [...document.querySelectorAll<HTMLElement>('[role="tab"]')]
  const seleccionada = () => pestanas().find(t => t.getAttribute('aria-selected') === 'true')?.textContent?.trim()
  const dialogos = () => document.querySelectorAll('[role="dialog"]').length
  const tecla = async (el: Element, key: string) => {
    await act(async () => { el.dispatchEvent(new KeyboardEvent('keydown', { key, bubbles: true })) })
  }
  async function alPaso1() {
    m(biblioteca.getMediaInfoReport).mockResolvedValue(INFORME as never)
    await abrir(PELICULA)
    await esperar(() => texto().includes('Dune WEB-DL AMZN [GRP]'))
  }

  it('son tres pestañas del paso y no abren ningún diálogo', async () => {
    await alPaso1()
    expect(document.querySelector('[role="tablist"]')?.getAttribute('aria-label')).toBe('Detalle del archivo')
    await esperar(() => pestanas()[1]?.textContent?.includes('1 sin idioma'))
    expect(pestanas().map(t => t.textContent?.trim())).toEqual(['Nomenclatura', 'Pistas: 1 sin idioma', 'MediaInfo'])
    expect(seleccionada()).toBe('Nomenclatura')
    await abrirPestana('Pistas')
    await esperar(() => document.querySelector('table'))
    await abrirPestana('MediaInfo')
    await esperar(() => texto().includes('Matroska'))
    expect(dialogos()).toBe(0)
    expect(boton('Ver Pistas')).toBeUndefined()
    expect(boton('Ver MediaInfo')).toBeUndefined()
  })

  it('a track whose name says its language is not counted as missing it', async () => {
    m(nom.previewTrackRemux).mockResolvedValue({ ...PISTAS, ordered_tracks: PISTAS.ordered_tracks!.map(p =>
      p.id === 2 ? { ...p, current_name: 'English', language_after: 'eng' } : p) })
    await alPaso1()
    await abrirPestana('Pistas')
    await esperar(() => document.querySelector('table'))
    expect(pestanas().map(t => t.textContent?.trim())).toEqual(['Nomenclatura', 'Pistas', 'MediaInfo'])
  })

  it("a pack's selector names the episodes it applies to and says the others keep their language", async () => {
    m(temporada.previewSeasonPack).mockResolvedValue(plan({
      pistas_sin_idioma: [{ posicion: 2, pista: 'DD 5.1', capitulos: [2] }],
    }))
    await abrir(TEMPORADA, { preselect: { season: 1 } })
    await pulsar(await esperar(() => boton('Continuar')))
    const selector = await esperar(() => document.querySelector<HTMLSelectElement>('[id*="-pista-2"]'))
    const label = selector.closest('label')!
    expect(label.textContent).toContain('Pista de audio 2 (DD 5.1), capítulo 2')
    // The info text, in the DOM as the tooltip's description.
    expect(document.body.textContent).toContain('vale solo para los capítulos de la etiqueta')
    expect(document.body.textContent).toContain('En los demás se queda el idioma que ya trae la pista o el que dice su nombre')
  })

  it('el panel va enlazado a su pestaña y solo hay un panel', async () => {
    await alPaso1()
    await abrirPestana('Pistas')
    const activa = pestana('Pistas')!
    const paneles = document.querySelectorAll('[role="tabpanel"]')
    expect(paneles.length).toBe(1)
    expect(activa.getAttribute('aria-controls')).toBe(paneles[0].id)
    expect(paneles[0].getAttribute('aria-labelledby')).toBe(activa.id)
    // Solo la activa entra en el orden de Tab.
    expect(pestanas().map(t => t.tabIndex)).toEqual([-1, 0, -1])
  })

  it('las flechas, Inicio y Fin mueven el foco y abren la pestaña', async () => {
    await alPaso1()
    await esperar(() => pestanas()[1]?.textContent?.includes('1 sin idioma'))
    await tecla(pestanas()[0], 'ArrowRight')
    expect(seleccionada()).toBe('Pistas: 1 sin idioma')
    expect(document.activeElement).toBe(pestanas()[1])
    await tecla(pestanas()[1], 'End')
    expect(seleccionada()).toBe('MediaInfo')
    expect(document.activeElement).toBe(pestanas()[2])
    await tecla(pestanas()[2], 'ArrowRight')
    expect(seleccionada()).toBe('Nomenclatura')
    await tecla(pestanas()[0], 'ArrowLeft')
    expect(seleccionada()).toBe('MediaInfo')
    await tecla(pestanas()[2], 'Home')
    expect(seleccionada()).toBe('Nomenclatura')
    // Otras teclas no hacen nada.
    await tecla(pestanas()[0], 'a')
    expect(seleccionada()).toBe('Nomenclatura')
  })

  it('cambiar de pestaña no pierde lo editado ni repite lo ya cargado', async () => {
    await alPaso1()
    await elegir(campo('Tag'), 'OTRO')
    await abrirPestana('Pistas')
    const nombres = await esperar(() => {
      const l = [...document.querySelectorAll<HTMLInputElement>('table input.form-input')]
      return l.length ? l : null
    })
    await escribir(nombres[1], 'Castellano')
    await abrirPestana('MediaInfo')
    await esperar(() => texto().includes('Matroska'))
    await abrirPestana('Pistas')
    expect([...document.querySelectorAll<HTMLInputElement>('table input.form-input')][1].value).toBe('Castellano')
    await abrirPestana('Nomenclatura')
    expect(campo('Tag')!.value).toBe('OTRO')
    await abrirPestana('MediaInfo')
    expect(biblioteca.getMediaInfoReport).toHaveBeenCalledTimes(1)
    expect(nom.previewTrackRemux).toHaveBeenCalledTimes(1)
    // Y lo editado en Pistas llega a la cola.
    await pulsar(boton('Continuar'))
    await esperar(() => texto().includes('✓ Todo listo para subir'))
    await pulsar(boton('Subir a eMuwarez'))
    await esperar(() => m(subidas.queueUpload).mock.calls.length > 0)
    expect(m(subidas.queueUpload).mock.calls[0][1]).toEqual({ 1: { new_name: 'Castellano' } })
  })

  it('el nombre del torrent sigue a la vista en las tres pestañas', async () => {
    await alPaso1()
    for (const nombre of ['Pistas', 'MediaInfo', 'Nomenclatura']) {
      await abrirPestana(nombre)
      expect(texto()).toContain('Dune WEB-DL AMZN [GRP]')
    }
  })

  it('si MediaInfo falla, volver a la pestaña lo pide otra vez', async () => {
    await alPaso1()
    m(biblioteca.getMediaInfoReport).mockReset()
    m(biblioteca.getMediaInfoReport).mockRejectedValueOnce(new Error('Sin lectura')).mockResolvedValue(INFORME as never)
    await abrirPestana('MediaInfo')
    // El error se anuncia (role="alert"), no solo se pinta en rojo.
    await esperar(() => [...document.querySelectorAll('[role="alert"]')].some(e => e.textContent?.includes('Sin lectura')))
    await abrirPestana('Nomenclatura')
    await abrirPestana('MediaInfo')
    await esperar(() => texto().includes('Matroska'))
    expect(biblioteca.getMediaInfoReport).toHaveBeenCalledTimes(2)
  })

  it('en un pack de temporada cada pestaña pide sus capítulos una sola vez', async () => {
    m(temporada.getSeasonEpisodeMediaInfo).mockResolvedValue({ episodes: [{ episode_id: 21, display_title: 'E01', report: INFORME }] } as never)
    m(temporada.getSeasonEpisodeRemuxPreview).mockResolvedValue({ episodes: [{
      episode_id: 21, display_title: 'E01',
      plan: { status: 'preview', errors: [], warnings: [], track_mode: 'reorder_rename', ordered_tracks: [{
        id: 1, type: 'audio', language: 'spa', current_name: '', default_after: true, new_name: 'Castellano del capítulo',
      }] },
    }] } as never)
    await abrir(TEMPORADA, { preselect: { season: 1 } })
    await pulsar(await esperar(() => boton('Continuar')))
    await esperar(() => texto().includes('✓ 2 capítulo(s) listos'))
    expect(pestanas().map(t => t.textContent?.trim())).toEqual(['Nomenclatura', 'Pistas: 1 sin idioma', 'MediaInfo'])
    await abrirPestana('MediaInfo')
    await esperar(() => texto().includes('Matroska'))
    await abrirPestana('Pistas')
    await esperar(() => texto().includes('Castellano del capítulo'))
    await abrirPestana('MediaInfo')
    await abrirPestana('Nomenclatura')
    expect(texto()).toContain('✓ 2 capítulo(s) listos')
    expect(temporada.getSeasonEpisodeMediaInfo).toHaveBeenCalledTimes(1)
    expect(temporada.getSeasonEpisodeRemuxPreview).toHaveBeenCalledTimes(1)
    expect(dialogos()).toBe(0)
  })

  it('en una tanda de capítulos las pistas se ven pero no se editan', async () => {
    m(biblioteca.getLibrary).mockResolvedValue({ items: [E1, E2], total: 2 } as never)
    m(nom.getNomenclatureFields).mockImplementation(async id => respuestaCampos({ title: 'Serie', tag: `G${id}` }) as never)
    await abrir(TEMPORADA)
    await pulsar(await esperar(() => tarjeta('Selección de capítulos')))
    await pulsar(boton('E01'))
    await pulsar(boton('E02'))
    await pulsar(boton('Continuar'))
    await esperar(() => texto().includes('Serie WEB-DL AMZN [G21]'))
    await abrirPestana('Pistas')
    await esperar(() => texto().includes('Al subir varios capítulos a la vez'))
    expect(document.querySelector('table input.form-input')).toBeNull()
  })
})

describe('los controles de la tabla de pistas tienen nombre para el lector', () => {
  it('cada campo dice de qué pista es', async () => {
    await abrir(PELICULA)
    await esperar(() => texto().includes('Dune WEB-DL AMZN [GRP]'))
    await abrirPestana('Pistas')
    await esperar(() => document.querySelector('table input.form-input'))
    const etiquetas = [...document.querySelectorAll('table input, table select')].map(c => c.getAttribute('aria-label'))
    expect(etiquetas).toContain('Nombre nuevo de la pista 2 (Audio)')
    expect(etiquetas).toContain('Idioma de la pista 3 (Audio)')
    expect(etiquetas).toContain('Predeterminada: pista 2 (Audio)')
    expect(etiquetas.every(Boolean)).toBe(true)
  })

  it('el nombre del torrent no se traduce solo', async () => {
    await abrir(PELICULA)
    await esperar(() => texto().includes('Dune WEB-DL AMZN [GRP]'))
    const nombre = [...document.querySelectorAll('[translate="no"]')].find(e => e.textContent === 'Dune WEB-DL AMZN [GRP]')
    expect(nombre).toBeDefined()
  })
})

// El asistente es una pantalla, no un diálogo; el pie de cada paso va aparte del cuerpo para pegarse abajo.
describe('el marco: una pantalla con el pie de cada paso aparte', () => {
  it('lleva el fondo de la ficha de Biblioteca, el póster junto al título y sus tarjetas en el carril junto a la hoja', async () => {
    await abrir(elemento({ poster_url: 'https://image.tmdb.org/t/p/original/p.jpg', backdrop_url: 'https://image.tmdb.org/t/p/original/f.jpg', video_codec: 'x265' }))
    await esperar(() => texto().includes('Dune WEB-DL AMZN [GRP]'))
    const fondo = document.querySelector<HTMLElement>('.asist-pantalla > .detail-hero.asist-hero')!
    expect(fondo.style.getPropertyValue('--hero-image')).toContain('/f.jpg')
    const cabecera = fondo.querySelector('.asist-ficha > .asist-cabecera')!
    expect(cabecera.querySelector('img')!.getAttribute('src')).toBe('https://image.tmdb.org/t/p/w185/p.jpg')
    expect(cabecera.querySelector('h1')!.textContent).toContain('Dune')
    const lado = fondo.querySelector('.asist-ficha > .asist-lado')!
    // The rail comes after the sheet in reading order: on a phone, below the step.
    expect(fondo.querySelector('.asist-ficha > .asist-hoja + .asist-lado')).toBe(lado)
    for (const tarjeta of ['Estado de la biblioteca', 'Información técnica', 'Identificadores externos']) expect(lado.textContent).toContain(tarjeta)
    expect(lado.textContent).toContain('x265')
    expect(fondo.querySelector('.asist-ficha > .asist-hoja .asist-pie')).not.toBeNull()
  })

  it('the rail rows are a description list, and on a phone the rail folds behind «Ficha del contenido»', async () => {
    await abrir(elemento({ video_codec: 'x265' }))
    await esperar(() => texto().includes('Dune WEB-DL AMZN [GRP]'))
    const lado = document.querySelector('.asist-lado')!
    expect(lado.querySelectorAll('dl.detail-card-rows')).toHaveLength(3)
    const codec = [...lado.querySelectorAll('dt')].find(dt => dt.textContent?.startsWith('Códec de vídeo'))!
    expect(codec.nextElementSibling?.tagName).toBe('DD')
    expect(codec.nextElementSibling?.textContent).toContain('x265')
    // The fold button (shown only on a phone by CSS) controls the cards with aria-expanded.
    const plegar = lado.querySelector<HTMLButtonElement>('.asist-lado-plegar')!
    const datos = document.getElementById(plegar.getAttribute('aria-controls')!)!
    expect(plegar.getAttribute('aria-expanded')).toBe('false')
    expect(datos.classList.contains('asist-lado-plegado')).toBe(true)
    await pulsar(plegar)
    expect(plegar.getAttribute('aria-expanded')).toBe('true')
    expect(datos.classList.contains('asist-lado-plegado')).toBe(false)
  })

  it('el origen de la tarjeta de estado enlaza con su Radarr o Sonarr, como en la ficha', async () => {
    await abrir(elemento({ instance_type: 'radarr', instance_name: 'Radarr', instance_id: 3, tmdb_id: '438631' }))
    const enlace = await esperar(() => document.querySelector<HTMLAnchorElement>('.asist-lado a[href^="http://radarr.lan"]'))
    expect(enlace.getAttribute('href')).toBe('http://radarr.lan/movie/438631')
  })

  it('sin fondo, la ficha y la hoja van igual, sin el marco de la imagen', async () => {
    await abrir(PELICULA)
    await esperar(() => texto().includes('Dune WEB-DL AMZN [GRP]'))
    expect(document.querySelector('.detail-hero')).toBeNull()
    expect(document.querySelector('.asist-pantalla > .asist-ficha > .asist-hoja .asist-pie')).not.toBeNull()
  })

  const marco = () => document.querySelector<HTMLElement>('.asist-pantalla')!
  const pieFueraDelCuerpo = () => {
    const pie = marco().querySelector('.asist-pie')
    const cuerpo = marco().querySelector('.asist-cuerpo')
    return !!pie && !!cuerpo && !cuerpo.contains(pie) && pie.parentElement === cuerpo.parentElement
  }

  it('no es un diálogo: lleva su título de página, y el pie va aparte del cuerpo del paso', async () => {
    await abrir(PELICULA)
    await esperar(() => texto().includes('Dune WEB-DL AMZN [GRP]'))
    expect(document.querySelector('[role="dialog"]')).toBeNull()
    expect(marco().getAttribute('aria-labelledby')).toBe(marco().querySelector('h1')!.id)
    expect(marco().querySelector('h1')!.textContent).toBe(PELICULA.title)
    expect(marco().querySelectorAll('.asist-cuerpo').length).toBe(1)
    expect(pieFueraDelCuerpo()).toBe(true)
  })

  it('el pie del paso 1 está ya mientras carga, con Continuar apagado', async () => {
    const campos = diferida<unknown>()
    m(nom.getNomenclatureFields).mockReturnValue(campos.promesa as never)
    await abrir(PELICULA)
    await esperar(() => texto().includes('Generando Nomenclatura'))
    expect(pieFueraDelCuerpo()).toBe(true)
    expect(boton('Continuar')!.disabled).toBe(true)
    await act(async () => { campos.resolver(respuestaCampos()) })
    await esperar(() => !boton('Continuar')!.disabled)
  })

  it('el pie está en los tres pasos de una serie', async () => {
    m(biblioteca.getLibrary).mockResolvedValue({ items: [T1, T2], total: 2 } as never)
    await abrir(SERIE, { preselect: { season: 1 } })
    await esperar(() => boton('Temporada 1'))
    expect(pieFueraDelCuerpo()).toBe(true)
    await pulsar(boton('Temporada 2'))
    await pulsar(boton('Continuar'))
    await esperar(() => texto().includes('✓ 2 capítulo(s) listos'))
    expect(pieFueraDelCuerpo()).toBe(true)
    expect(boton('Volver a la selección')).toBeDefined()
    await pulsar(boton('Continuar'))
    await esperar(() => boton('Subir todas'))
    expect(pieFueraDelCuerpo()).toBe(true)
  })

  it('el veredicto de las comprobaciones va en el pie, junto a «Subir», y no en el cuerpo que se desplaza', async () => {
    await abrir(PELICULA)
    await esperar(() => texto().includes('Dune WEB-DL AMZN [GRP]'))
    await pulsar(boton('Continuar'))
    await esperar(() => marco().querySelector('.asist-pie [role="status"]')?.textContent === '✓ Todo listo para subir')
    expect(marco().querySelector('.asist-cuerpo')!.textContent).not.toContain('Todo listo')
  })

  it('el fallo al encolar también se ve en el pie', async () => {
    m(subidas.queueUpload).mockResolvedValue({ status: 'blocked', errors: ['qBittorrent no responde.'] } as never)
    await abrir(PELICULA)
    await esperar(() => texto().includes('Dune WEB-DL AMZN [GRP]'))
    await pulsar(boton('Continuar'))
    await esperar(() => !boton('Subir a eMuwarez')!.disabled)
    await pulsar(boton('Subir a eMuwarez'))
    await esperar(() => marco().querySelector('.asist-pie [role="status"]')?.textContent?.includes('✗ No se pudo encolar la subida'))
    expect(marco().querySelector('.asist-pie [role="status"]')!.textContent).toContain('qBittorrent no responde.')
  })

  it('el veredicto de una tanda también va en el pie', async () => {
    m(biblioteca.getLibrary).mockResolvedValue({ items: [T1, T2], total: 2 } as never)
    await abrir(SERIE, { preselect: { season: 1 } })
    await pulsar(await esperar(() => boton('Temporada 2')))
    await pulsar(boton('Continuar'))
    await esperar(() => texto().includes('✓ 2 capítulo(s) listos'))
    await pulsar(boton('Continuar'))
    await esperar(() => marco().querySelector('.asist-pie [role="status"]')?.textContent === '✓ Todo listo: 2 temporadas')
  })

  it('lo que se abre encima sí es un diálogo', async () => {
    m(temporada.getSeasonEpisodeNames).mockResolvedValue({ episodes: [{ episode_id: 21, display_title: 'E01', torrent_name: 'A', internal_mkv_title: 'B' }] } as never)
    await abrir(TEMPORADA, { preselect: { season: 1 } })
    await pulsar(await esperar(() => boton('Continuar')))
    await pulsar(await esperar(() => boton('Ver nombre de todos los capítulos')))
    await esperar(() => document.querySelectorAll('[role="dialog"]').length === 1)
    expect(dialogoDeArriba().textContent).toContain('Nombre de todos los capítulos')
  })
})

// En una tanda el Resumen dice el nombre del torrent de cada elemento, no solo su título.
describe('el Resumen de una tanda lista el nombre de cada torrent', () => {
  const lista = () => [...document.querySelectorAll('.asist-tabla-tanda tbody tr')].map(li => (
    [...li.querySelectorAll('span')].map(x => x.textContent).join(' | ')))
  const estados = () => [...document.querySelectorAll('.asist-celda-estado .solo-lector')].map(x => x.textContent)

  describe('temporadas', () => {
    beforeEach(() => { m(biblioteca.getLibrary).mockResolvedValue({ items: [T1, T2], total: 2 } as never) })
    afterEach(() => { m(seguirProgreso).mockImplementation(() => () => {}) })

    async function alResumen() {
      await abrir(SERIE, { preselect: { season: 1 } })
      await pulsar(await esperar(() => boton('Temporada 2')))
      await pulsar(boton('Continuar'))
      await esperar(() => texto().includes('✓ 2 capítulo(s) listos'))
      await pulsar(boton('Continuar'))
    }

    it('usa el `nombre` que devuelven las comprobaciones de cada pack', async () => {
      m(subidas.runUploadChecks).mockImplementation(async (id, alcance) => (alcance === 'environment'
        ? ENTORNO : { ...LISTO, nombre: `Serie (2020) S0${id - 30} 1080p WEB-DL-GRP` }) as never)
      await alResumen()
      await esperar(() => texto().includes('✓ Todo listo: 2 temporadas'))
      expect(lista()).toEqual([
        'Temporada 1 | Serie (2020) S01 1080p WEB-DL-GRP',
        'Temporada 2 | Serie (2020) S02 1080p WEB-DL-GRP',
      ])
    })

    it('si un pack no da nombre, dice que no se podrá subir', async () => {
      m(subidas.runUploadChecks).mockImplementation(async (id, alcance) => {
        if (alcance === 'environment') return ENTORNO as never
        return (id === 32
          ? { ready: false, nombre: null, checks: [{ id: 'season_pack', label: 'Pack', status: 'fail', message: 'Falta un capítulo' }] }
          : { ...LISTO, nombre: 'Serie (2020) S01 1080p WEB-DL-GRP' }) as never
      })
      await alResumen()
      await esperar(() => texto().includes('✗ 1 de 2 no se puede subir'))
      expect(lista()).toEqual([
        'Temporada 1 | Serie (2020) S01 1080p WEB-DL-GRP',
        'Temporada 2 | Sin nombre: este elemento no se podrá subir',
      ])
      expect(estados()).toEqual(['Lista', 'No se subirá'])
    })

    it('mientras se comprueban, cada pack en curso dice por qué capítulo va', async () => {
      m(seguirProgreso).mockImplementation((_tipo, _coincide, pedir) => { pedir(); return () => {} })
      m(temporada.getSeasonPlanProgress).mockImplementation(async id => (
        id === 31 ? { done: 12, total: 38 } : { done: 3, total: 10 }) as never)
      const primera = diferida<unknown>()
      const segunda = diferida<unknown>()
      m(subidas.runUploadChecks).mockImplementation(async (id, alcance) => (alcance === 'environment'
        ? ENTORNO : id === 31 ? primera.promesa : segunda.promesa) as never)
      await alResumen()
      await esperar(() => texto().includes('capítulo 13 de 38') && texto().includes('capítulo 4 de 10'))
      expect(lista()).toEqual([
        'Temporada 1 | Calculando el nombre… capítulo 13 de 38',
        'Temporada 2 | Calculando el nombre… capítulo 4 de 10',
      ])
      // La segunda acaba antes: su nombre sale ya, y la primera sigue con su cuenta.
      await act(async () => { segunda.resolver({ ...LISTO, nombre: 'Serie (2020) S02 1080p WEB-DL-GRP' }) })
      await esperar(() => lista()[1] === 'Temporada 2 | Serie (2020) S02 1080p WEB-DL-GRP')
      expect(lista()[0]).toBe('Temporada 1 | Calculando el nombre… capítulo 13 de 38')
      await act(async () => { primera.resolver({ ...LISTO, nombre: 'Serie (2020) S01 1080p WEB-DL-GRP' }) })
      await esperar(() => texto().includes('✓ Todo listo: 2 temporadas'))
    })

    it('se comprueban de tres en tres: la cuarta espera en cola hasta que acaba una', async () => {
      const T3 = elemento({ id: 33, item_type: 'season', title: 'Serie - Temporada 3', season_number: 3, parent_id: 30 })
      const T4 = elemento({ id: 34, item_type: 'season', title: 'Serie - Temporada 4', season_number: 4, parent_id: 30 })
      m(biblioteca.getLibrary).mockResolvedValue({ items: [T1, T2, T3, T4], total: 4 } as never)
      const pendientes = new Map([31, 32, 33, 34].map(id => [id, diferida<unknown>()]))
      m(subidas.runUploadChecks).mockImplementation(async (id, alcance) => (
        alcance === 'environment' ? ENTORNO : pendientes.get(id)!.promesa) as never)
      const enMarcha = () => m(subidas.runUploadChecks).mock.calls.filter(c => c[1] === 'content').map(c => c[0])
      await abrir(SERIE, { preselect: { season: 1 } })
      await pulsar(await esperar(() => boton('Temporada 2')))
      await pulsar(boton('Temporada 3'))
      await pulsar(boton('Temporada 4'))
      await pulsar(boton('Continuar'))
      await esperar(() => texto().includes('✓ 2 capítulo(s) listos'))
      await pulsar(boton('Continuar'))
      await esperar(() => enMarcha().length === 3)
      expect(enMarcha()).toEqual([31, 32, 33])
      expect(lista().map(l => l.endsWith('En cola'))).toEqual([false, false, false, true])

      await act(async () => { pendientes.get(32)!.resolver({ ...LISTO, nombre: 'Pack 32' }) })
      await esperar(() => enMarcha().length === 4)
      expect(lista().map(l => l.endsWith('En cola'))).toEqual([false, false, false, false])
      await act(async () => { for (const id of [31, 33, 34]) pendientes.get(id)!.resolver({ ...LISTO, nombre: `Pack ${id}` }) })
      await esperar(() => texto().includes('✓ Todo listo: 4 temporadas'))
    })

    it('un progreso ya completo es del plan anterior de esa temporada: no se enseña', async () => {
      m(seguirProgreso).mockImplementation((_tipo, _coincide, pedir) => { pedir(); return () => {} })
      m(temporada.getSeasonPlanProgress).mockResolvedValue({ done: 38, total: 38 } as never)
      const primera = diferida<unknown>()
      m(subidas.runUploadChecks).mockImplementation(async (id, alcance) => (alcance === 'environment'
        ? ENTORNO : id === 31 ? primera.promesa : LISTO) as never)
      await alResumen()
      await esperar(() => m(temporada.getSeasonPlanProgress).mock.calls.some(c => c[0] === 31) && lista().length === 2)
      expect(lista()[0]).toBe('Temporada 1 | Calculando el nombre…')
      await act(async () => { primera.resolver(LISTO) })
    })

    it('al volver atrás con packs a medio comprobar se deja de seguir su progreso', async () => {
      const parar = vi.fn()
      m(seguirProgreso).mockImplementation(() => () => parar())
      m(subidas.runUploadChecks).mockImplementation(async (_id, alcance) => (
        alcance === 'environment' ? ENTORNO : new Promise(() => {})) as never)
      await alResumen()
      await esperar(() => lista().length === 2 && lista().every(l => l.endsWith('Calculando el nombre…')))
      parar.mockClear()
      await pulsar(boton('← Volver'))
      // Los dos que estaban en marcha.
      expect(parar).toHaveBeenCalledTimes(2)
    })

    it('si una comprobación no llega, las que faltan dicen que se quedaron sin comprobar', async () => {
      m(subidas.runUploadChecks).mockImplementation(async (id, alcance) => {
        if (alcance === 'environment') return ENTORNO as never
        if (id === 32) throw new Error('sin red')
        return { ...LISTO, nombre: 'Serie (2020) S01 1080p WEB-DL-GRP' } as never
      })
      await alResumen()
      await esperar(() => texto().includes('No se pudieron completar las comprobaciones'))
      expect(lista()[1]).toBe('Temporada 2 | Sin comprobar')
    })

    it('un pack con nombre que no pasa sus comprobaciones se marca en su fila', async () => {
      m(subidas.runUploadChecks).mockImplementation(async (id, alcance) => {
        if (alcance === 'environment') return ENTORNO as never
        return (id === 32
          ? { ready: false, nombre: 'Serie (2020) S02 1080p WEB-DL-GRP', checks: [{ id: 'idioma', label: 'Idioma', status: 'fail', message: 'Sin castellano' }] }
          : { ...LISTO, nombre: 'Serie (2020) S01 1080p WEB-DL-GRP' }) as never
      })
      await alResumen()
      await esperar(() => texto().includes('✗ 1 de 2 no se puede subir'))
      expect(lista()).toEqual([
        'Temporada 1 | Serie (2020) S01 1080p WEB-DL-GRP',
        'Temporada 2 | Serie (2020) S02 1080p WEB-DL-GRP | ✗ No se subirá',
      ])
    })

    const filas = () => [...document.querySelectorAll<HTMLButtonElement>('.asist-lista-boton')]
    const elegida = () => filas().find(b => b.getAttribute('aria-current') === 'true')?.textContent

    it('en «Nombre y pistas» todas las temporadas están a la vista y la elegida va marcada, sin desplegable', async () => {
      await abrir(SERIE, { preselect: { season: 1 } })
      await pulsar(await esperar(() => boton('Temporada 2')))
      await pulsar(boton('Continuar'))
      await esperar(() => texto().includes('✓ 2 capítulo(s) listos'))
      expect(filas().map(b => b.textContent)).toEqual(['Temporada 1', 'Temporada 2'])
      expect(elegida()).toBe('Temporada 1')
      expect(document.querySelector('select[aria-label="Temporada"]')).toBeNull()
      await pulsar(filaDeLaTanda('Temporada 2'))
      await esperar(() => m(temporada.previewSeasonPack).mock.calls.some(c => c[0] === 32))
      expect(elegida()).toBe('Temporada 2')
    })

    it('«Usar este Source y Tag en todas» lleva lo editado en una a las demás, sin entrar en cada una', async () => {
      await abrir(SERIE, { preselect: { season: 1 } })
      await pulsar(await esperar(() => boton('Temporada 2')))
      await pulsar(boton('Continuar'))
      await esperar(() => texto().includes('✓ 2 capítulo(s) listos'))
      await elegir(campo('Tag'), 'OTRO')
      await pulsar(boton('Usar este Source y Tag en todas'))
      expect(texto()).toContain('Aplicado a las 2 temporadas.')
      expect(boton('Usar este Source y Tag en todas')!.disabled).toBe(true)
      await pulsar(boton('Continuar'))
      await esperar(() => texto().includes('✓ Todo listo: 2 temporadas'))
      const deLaSegunda = m(subidas.runUploadChecks).mock.calls.find(c => c[0] === 32 && c[1] === 'content')!
      expect(deLaSegunda[3]).toEqual({ source: 'WEB-DL', tag: 'OTRO', title: 'Serie' })
    })

    it('«en todas» también lleva el «sin Tag»: otra temporada no recupera el de su plan', async () => {
      m(temporada.previewSeasonPack).mockImplementation(async id => plan({ release_tag: id === 31 ? null : 'GRP' }) as never)
      await abrir(SERIE, { preselect: { season: 1 } })
      await pulsar(await esperar(() => boton('Temporada 2')))
      await pulsar(boton('Continuar'))
      await esperar(() => texto().includes('✓ 2 capítulo(s) listos'))
      await pulsar(boton('Usar este Source y Tag en todas'))
      await pulsar(boton('Continuar'))
      await esperar(() => texto().includes('✓ Todo listo: 2 temporadas'))
      const deLaSegunda = m(subidas.runUploadChecks).mock.calls.find(c => c[0] === 32 && c[1] === 'content')!
      expect(deLaSegunda[3]).toMatchObject({ tag: '' })
    })

    it('el Resumen va en el DOM en el orden en que se lee: ya hay, comprobaciones, lista y datos', async () => {
      m(subidas.runUploadChecks).mockImplementation(async (id, alcance) => (alcance === 'environment' ? ENTORNO : {
        ready: true, nombre: `Pack ${id}`, checks: [],
      }) as never)
      await alResumen()
      await esperar(() => texto().includes('✓ Todo listo: 2 temporadas'))
      const partes = [...document.querySelectorAll('.asist-resumen-tanda > *')].map(e =>
        ['asist-resumen-yahay', 'asist-comprobaciones-tanda', 'asist-resumen-lista', 'asist-resumen-datos'].find(c => e.classList.contains(c)))
      expect(partes).toEqual(['asist-resumen-yahay', 'asist-comprobaciones-tanda', 'asist-resumen-lista', 'asist-resumen-datos'])
    })

    it('en el Resumen, la fila elegida decide de quién se ven las comprobaciones', async () => {
      m(subidas.runUploadChecks).mockImplementation(async (id, alcance) => (alcance === 'environment' ? ENTORNO : {
        ready: true, nombre: `Pack ${id}`,
        checks: [{ id: 'renameable', label: `Se puede renombrar la ${id}`, status: 'pass', message: '' }],
      }) as never)
      await alResumen()
      await esperar(() => texto().includes('✓ Todo listo: 2 temporadas'))
      // The heading is just «Comprobaciones» (the batch-wide block is on top); the item's own checks carry its name.
      expect(document.getElementById('asist-comprobaciones-de')!.textContent).toBe('Comprobaciones')
      expect([...document.querySelectorAll('.asist-comprobaciones-tanda .asist-etiqueta')].map(e => e.textContent)).toEqual(['Comunes a todas las temporadas', 'Temporada 1'])
      expect(texto()).toContain('Se puede renombrar la 31')
      expect(texto()).not.toContain('Se puede renombrar la 32')
      await pulsar(filaDeLaTanda('Temporada 2'))
      // The heading is just «Comprobaciones» (the batch-wide block is on top); the item's own checks carry its name.
      expect(document.getElementById('asist-comprobaciones-de')!.textContent).toBe('Comprobaciones')
      expect([...document.querySelectorAll('.asist-comprobaciones-tanda .asist-etiqueta')].map(e => e.textContent)).toEqual(['Comunes a todas las temporadas', 'Temporada 2'])
      expect(texto()).toContain('Se puede renombrar la 32')
      expect(elegida()).toContain('Temporada 2')
    })

    it('«Editar» en una fila del Resumen lleva a «Nombre y pistas» con esa temporada', async () => {
      m(subidas.runUploadChecks).mockImplementation(async (_id, alcance) => (alcance === 'environment' ? ENTORNO : LISTO) as never)
      await alResumen()
      await esperar(() => texto().includes('✓ Todo listo: 2 temporadas'))
      // «Editar» va con las comprobaciones de la fila elegida.
      await pulsar(filaDeLaTanda('Temporada 2'))
      await pulsar(document.querySelector('[aria-label="Editar Serie (2021) - Temporada 2"]') ?? undefined)
      await esperar(() => m(temporada.previewSeasonPack).mock.calls.some(c => c[0] === 32))
      await esperar(() => boton('Usar este Source y Tag en todas'))
      expect(elegida()).toBe('Temporada 2')
    })

    describe('fuera de la pantalla', () => {
      const onAvance = vi.fn()
      const avances = () => onAvance.mock.calls.map(c => c[0])
      afterEach(() => { seccion.visible = true })
      async function alResumenCon(primera: Promise<unknown>) {
        m(subidas.runUploadChecks).mockImplementation(async (id, alcance) => (alcance === 'environment'
          ? ENTORNO : id === 31 ? primera : { ready: false, nombre: 'Pack 32', checks: [] }) as never)
        onAvance.mockClear()
        await abrir(SERIE, { preselect: { season: 1 }, onAvance })
        await pulsar(await esperar(() => boton('Temporada 2')))
        await pulsar(boton('Continuar'))
        await esperar(() => texto().includes('✓ 2 capítulo(s) listos'))
        await pulsar(boton('Continuar'))
        await esperar(() => avances().includes('comprobando 1 de 2'))
      }

      it('dice cómo va: comprobando N de M y, al acabar, cuántas no se pueden subir', async () => {
        const primera = diferida<unknown>()
        await alResumenCon(primera.promesa)
        await act(async () => { primera.resolver({ ...LISTO, nombre: 'Pack 31' }) })
        await esperar(() => avances()[avances().length - 1] === '1 de 2 no se puede subir')
        expect(avances()).toContain('comprobando 2 de 2')
        // A la vista no hace falta la campana: el veredicto está en el pie.
        expect(avisarSubidaPreparada).not.toHaveBeenCalled()
      })

      it('al acabar de encolar dice cuántas se encolaron de verdad, no «encolada» sin más', async () => {
        m(subidas.runUploadChecks).mockImplementation(async (_id, alcance) => (alcance === 'environment' ? ENTORNO : LISTO) as never)
        m(subidas.queueTanda).mockImplementation(tandaEncolada(id => (id === 32 ? 'Ya hay una subida en curso.' : undefined)))
        onAvance.mockClear()
        await abrir(SERIE, { preselect: { season: 1 }, onAvance })
        await pulsar(await esperar(() => boton('Temporada 2')))
        await pulsar(boton('Continuar'))
        await esperar(() => texto().includes('✓ 2 capítulo(s) listos'))
        await pulsar(boton('Continuar'))
        await pulsar(await esperar(() => (boton('Subir todas')?.disabled === false ? boton('Subir todas') : undefined)))
        await esperar(() => avances()[avances().length - 1] === '1 de 2 encoladas')
      })

      it('si la pasada se corta mientras se mira otra sección, la campana dice que quedó sin comprobar', async () => {
        const primera = diferida<unknown>()
        await alResumenCon(primera.promesa)
        seccion.visible = false
        await act(async () => { primera.rechazar(new Error('sin red')) })
        await esperar(() => m(avisarSubidaPreparada).mock.calls.length > 0)
        expect(avisarSubidaPreparada).toHaveBeenCalledWith(
          { item_id: SERIE.id, titulo: SERIE.title, total: 2, bloqueadas: 0, incompleta: true })
        expect(avances()[avances().length - 1]).toBe('no se pudo comprobar')
      })

      it('si termina de comprobar mientras se mira otra sección, lo dice la campana, una vez', async () => {
        const primera = diferida<unknown>()
        await alResumenCon(primera.promesa)
        seccion.visible = false
        await act(async () => { primera.resolver({ ...LISTO, nombre: 'Pack 31' }) })
        await esperar(() => m(avisarSubidaPreparada).mock.calls.length > 0)
        expect(avisarSubidaPreparada).toHaveBeenCalledTimes(1)
        expect(avisarSubidaPreparada).toHaveBeenCalledWith({ item_id: SERIE.id, titulo: SERIE.title, total: 2, bloqueadas: 1 })
      })
    })

    it('el pack se comprueba con lo editado a mano, para que su nombre sea el que saldrá', async () => {
      await abrir(SERIE, { preselect: { season: 1 } })
      await pulsar(await esperar(() => boton('Temporada 2')))
      await pulsar(boton('Continuar'))
      await esperar(() => texto().includes('✓ 2 capítulo(s) listos'))
      await elegir(campo('Tag'), 'OTRO')
      await pulsar(boton('Continuar'))
      await esperar(() => texto().includes('✓ Todo listo: 2 temporadas'))
      const deLaPrimera = m(subidas.runUploadChecks).mock.calls.find(c => c[0] === 31 && c[1] === 'content')!
      expect(deLaPrimera[3]).toEqual({ source: 'WEB-DL', tag: 'OTRO', title: 'Serie' })
      // Volver, cambiar el Tag y entrar otra vez: lo comprobado con el Tag de antes ya no vale.
      await pulsar(boton('← Volver'))
      await elegir(await esperar(() => campo('Tag')), 'GRP')
      await pulsar(boton('Continuar'))
      await esperar(() => m(subidas.runUploadChecks).mock.calls.some(c => c[0] === 31 && c[3]?.tag === 'GRP'))
    })

    it('una película suelta no cambia: su nombre sigue saliendo de la nomenclatura', async () => {
      await abrir(PELICULA)
      await esperar(() => texto().includes('Dune WEB-DL AMZN [GRP]'))
      await pulsar(boton('Continuar'))
      await esperar(() => texto().includes('✓ Todo listo para subir'))
      expect(document.querySelector('.asist-tabla-tanda')).toBeNull()
      expect(document.querySelector('.asist-nombre-torrent')?.textContent).toBe('Dune WEB-DL AMZN [GRP]')
      expect(m(subidas.runUploadChecks).mock.calls[0]).toEqual([10, undefined, undefined, undefined, 'emu'])
    })
  })

  describe('capítulos', () => {
    beforeEach(() => {
      m(biblioteca.getLibrary).mockResolvedValue({ items: [E1, E2], total: 2 } as never)
      m(nom.getNomenclatureFields).mockImplementation(async id => respuestaCampos({ title: 'Serie', tag: `G${id}` }) as never)
    })

    async function alResumen() {
      await abrir(TEMPORADA)
      await pulsar(await esperar(() => tarjeta('Selección de capítulos')))
      await pulsar(boton('E01'))
      await pulsar(boton('E02'))
      await pulsar(boton('Continuar'))
      await esperar(() => texto().includes('Serie WEB-DL AMZN [G21]'))
    }

    it('calcula el de cada uno con lo generado y lo editado', async () => {
      await alResumen()
      await elegir(campo('Tag'), 'OTRO')
      await pulsar(boton('Continuar'))
      await esperar(() => texto().includes('✓ Todo listo: 2 capítulos'))
      await esperar(() => lista().length === 2 && lista().every(l => !l.includes('Calculando')))
      expect(lista()).toEqual([
        'S01E01 · Piloto | Serie WEB-DL AMZN [OTRO]',
        'S01E02 · Segundo | Serie WEB-DL AMZN [G22]',
      ])
    })

    it('un capítulo con la nomenclatura bloqueada sale sin nombre', async () => {
      m(nom.getNomenclatureFields).mockImplementation(async id => (id === 22
        ? { fields: {}, torrent_name: '', internal_mkv_title: '', blocked: true, error: 'Sin acceso al archivo' }
        : respuestaCampos({ title: 'Serie', tag: `G${id}` })) as never)
      await alResumen()
      await pulsar(boton('Continuar'))
      await esperar(() => texto().includes('✗ 1 de 2 no se puede subir'))
      await esperar(() => lista().length === 2 && lista().every(l => !l.includes('Calculando')))
      expect(lista()).toEqual([
        'S01E01 · Piloto | Serie WEB-DL AMZN [G21]',
        'S01E02 · Segundo | Sin nombre: este elemento no se podrá subir',
      ])
      // Pasa sus comprobaciones, pero sin nombre no se encola: no se marca como lista.
      expect(estados()).toEqual(['Lista', 'No se subirá'])
    })

    it('si falla el cálculo de uno, ese sale sin nombre y el otro no se ve afectado', async () => {
      await alResumen()
      m(nom.previewNomenclatureFields).mockImplementation(async (id, f) => {
        if (id === 22) throw new Error('Sin conexión')
        return { torrent_name: `${f.title} ${f.source} [${f.tag}]`, internal_mkv_title: 'x' } as never
      })
      await pulsar(boton('Continuar'))
      await esperar(() => lista().length === 2 && lista().every(l => !l.includes('Calculando')))
      expect(lista()).toEqual([
        'S01E01 · Piloto | Serie WEB-DL [G21]',
        'S01E02 · Segundo | Sin nombre: este elemento no se podrá subir',
      ])
      // Y no se encola: la fila ya decía que no se subiría.
      await pulsar(await esperar(() => (boton('Subir todos')?.disabled === false ? boton('Subir todos') : undefined)))
      await esperar(() => texto().includes('1 de 2 capítulo(s) encolado(s)'))
      expect(tandaEnviada().ids).toEqual([21])
      expect(texto()).toContain('✗ Serie (2021) - S01E02: No se pudo calcular su nombre.')
    })
  })
})

describe('varios trackers con clave: el paso «Contenido» mira las normas de cada uno', () => {
  // Detective Conan T1: anime solo en catalán. Solo Milnueve lo admite («Anime en Catalan»).
  const SIN_CASTELLANO = { has_spanish_ok: 0, has_spanish_audio: 0, has_spanish_subs: 0, audio_languages: 'cat/jpn' }
  const TEMPORADA_CAT = elemento({ ...TEMPORADA, ...SIN_CASTELLANO })
  const CAPITULOS_CAT = [elemento({ ...E1, ...SIN_CASTELLANO }), elemento({ ...E2, ...SIN_CASTELLANO })]
  const TRES = [{ id: 'emu', nombre: 'eMuwarez' }, { id: 'nobs', nombre: 'N.O.B.S' }, { id: 'mnv', nombre: 'Milnueve' }]
  const reglas = (permite: Record<string, boolean>) => TRES.map(t => ({
    tracker: t.id, nombre: t.nombre, permitido: permite[t.id] ?? false,
    motivo: permite[t.id] ? 'Audio en catalán, sin castellano.' : `${t.nombre} no lo admite.`,
    variante: permite[t.id] && t.id === 'mnv' ? 'anime_catalan' : null,
  }))
  const SOLO_MNV = reglas({ mnv: true })

  beforeEach(() => {
    m(biblioteca.getLibrary).mockResolvedValue({ items: CAPITULOS_CAT, total: 2 } as never)
    m(subidas.fetchTrackersParaSubir).mockResolvedValue(TRES)
    m(subidas.fetchElegibilidad).mockResolvedValue({
      trackers: SOLO_MNV, capitulos: [{ item_id: 21, trackers: SOLO_MNV }, { item_id: 22, trackers: SOLO_MNV }],
    })
    m(subidas.fetchReglasTracker).mockImplementation(async (_id, tracker) => ({
      tracker, permitido: tracker === 'mnv', motivo: tracker === 'mnv' ? 'Audio en catalán, sin castellano.' : 'No.',
      variante: tracker === 'mnv' ? 'anime_catalan' : null,
    }))
  })

  it('con solo Milnueve admitiéndolo, deja elegir el pack y los capítulos y dice quién lo admite', async () => {
    await abrir(TEMPORADA_CAT)
    await esperar(() => texto().includes('Milnueve ✓ (Anime en Catalan) · eMuwarez ✗ sin castellano · N.O.B.S ✗'))
    expect(subidas.fetchElegibilidad).toHaveBeenCalledWith(20)
    expect(tarjeta('Temporada entera')!.disabled).toBe(false)
    expect(tarjeta('Selección de capítulos')!.disabled).toBe(false)
    expect(texto()).toContain('Milnueve ✓ 2 de 2 · eMuwarez ✗ sin castellano · N.O.B.S ✗')
    expect(texto()).not.toContain('eMuwarez lo exige')
    expect(texto()).not.toContain('Ningún capítulo de esta temporada cumple las condiciones de subida.')

    await pulsar(tarjeta('Selección de capítulos'))
    expect([...document.querySelectorAll<HTMLButtonElement>('.asist-opcion-capitulo')].every(b => !b.disabled)).toBe(true)
  })

  it('una temporada no deja continuar hasta saber qué admite cada tracker', async () => {
    const respuesta = diferida<Awaited<ReturnType<typeof subidas.fetchElegibilidad>>>()
    m(subidas.fetchElegibilidad).mockReturnValue(respuesta.promesa)
    m(biblioteca.getLibrary).mockResolvedValue({ items: [E1, E2], total: 2 } as never)
    await abrir(TEMPORADA)
    await pulsar(await esperar(() => tarjeta('Temporada entera')))
    // Its Resumen would start with eMuwarez ticked whatever the answer says.
    expect(boton('Continuar')!.disabled).toBe(true)
    await act(async () => { respuesta.resolver({ trackers: reglas({ emu: true }), capitulos: [] }) })
    await esperar(() => !boton('Continuar')!.disabled)
  })

  it('el pack se prepara con las normas de Milnueve y el Resumen lo marca solo a él, sin eMuwarez', async () => {
    await abrir(TEMPORADA_CAT)
    await esperar(() => texto().includes('Milnueve ✓ (Anime en Catalan)'))
    await pulsar(tarjeta('Temporada entera'))
    await pulsar(boton('Continuar'))
    await esperar(() => texto().includes('Serie S01 WEB-DL DD 5.1 [GRP]'))
    expect(temporada.previewSeasonPack).toHaveBeenCalledWith(20, undefined, undefined, 'mnv', undefined)

    await pulsar(boton('Continuar'))
    await esperar(() => texto().includes('✓ Todo listo para subir'))
    const casilla = (nombre: string) => [...document.querySelectorAll<HTMLLabelElement>('.asist-marcas label')]
      .find(l => l.textContent?.includes(nombre))!.querySelector('input')!
    expect(casilla('Milnueve').checked).toBe(true)
    expect(casilla('eMuwarez').checked).toBe(false)
    expect(casilla('N.O.B.S').checked).toBe(false)
    expect(texto()).toContain('eMuwarez: ✗ No.')
    expect(texto()).toContain('Milnueve: ✓ Audio en catalán, sin castellano.')
    expect(m(subidas.runUploadChecks).mock.calls.some(c => c[0] === 20 && c[4] === 'mnv')).toBe(true)
    // A pack doesn't save its Tag before uploading: the rules of each tracker get it along.
    expect(subidas.fetchReglasTracker).toHaveBeenCalledWith(20, 'mnv', undefined, 'GRP', 'WEB-DL')

    await pulsar(boton('Subir a Milnueve'))
    await esperar(() => onClose.mock.calls.length > 0)
    expect(m(subidas.queueUpload).mock.calls.map(c => c[8])).toEqual(['mnv'])
  })

  it('refreshes tracker rules when Source is chosen in the season summary', async () => {
    m(subidas.fetchTrackersParaSubir).mockResolvedValue([{ id: 'emu', nombre: 'eMuwarez' }, { id: 'dark', nombre: 'DarkPeers' }])
    m(subidas.fetchElegibilidad).mockResolvedValue({
      trackers: [{ tracker: 'dark', nombre: 'DarkPeers', permitido: true, motivo: '', variante: null }], capitulos: [],
    })
    m(temporada.previewSeasonPack).mockResolvedValue(plan({ source: null }))
    m(subidas.runUploadChecks).mockResolvedValueOnce(SIN_TIPO as never)
    m(subidas.fetchReglasTracker).mockImplementation(async (_id, tracker, _languages, _tag, source) => ({
      tracker, permitido: source === 'WEB-DL', motivo: '', variante: null,
    }))

    await abrir(TEMPORADA)
    await pulsar(await esperar(() => tarjeta('Temporada entera')))
    await esperar(() => !boton('Continuar')!.disabled)
    await pulsar(boton('Continuar'))
    await esperar(() => texto().includes('S01'))
    await pulsar(boton('Continuar'))
    const selector = await esperar(() => document.querySelector<HTMLSelectElement>('[aria-label="Tipo de la copia"]'))
    expect(boton('Subir a DarkPeers')?.disabled).toBe(true)
    await elegir(selector, 'WEB-DL')
    await esperar(() => boton('Subir a DarkPeers')?.disabled === false)
    expect(subidas.fetchReglasTracker).toHaveBeenLastCalledWith(20, 'dark', undefined, 'GRP', 'WEB-DL')

    await pulsar(boton('Subir a DarkPeers'))
    await esperar(() => onClose.mock.calls.length > 0)
    expect(m(subidas.queueUpload).mock.lastCall?.[4]?.source).toBe('WEB-DL')
    expect(m(subidas.queueUpload).mock.lastCall?.[8]).toBe('dark')
  })

  it('si no lo admite ninguno, el pack no se puede elegir y no habla de eMuwarez', async () => {
    const NINGUNO = reglas({})
    m(subidas.fetchElegibilidad).mockResolvedValue({
      trackers: NINGUNO, capitulos: [{ item_id: 21, trackers: NINGUNO }, { item_id: 22, trackers: NINGUNO }],
    })
    await abrir(TEMPORADA_CAT)
    await esperar(() => texto().includes('Ningún tracker con clave admite los idiomas de todos los capítulos'))
    expect(tarjeta('Temporada entera')!.disabled).toBe(true)
    expect(tarjeta('Selección de capítulos')!.disabled).toBe(true)
    expect(texto()).not.toContain('eMuwarez lo exige')
  })

  it('a preselected season that no keyed tracker takes is dropped: «Continuar» stays off and never queues it', async () => {
    const TODOS = reglas({ emu: true, nobs: true, mnv: true })
    m(biblioteca.getLibrary).mockResolvedValue({ items: [T1, T2], total: 2 } as never)
    // The request asks for season 2, which is ready on disk (so it starts ticked) but no keyed tracker takes.
    m(subidas.fetchElegibilidad).mockImplementation(async id => ({ trackers: id === 32 ? reglas({}) : TODOS, capitulos: [] }))
    await abrir(SERIE, { preselect: { season: 2 } })
    const tile = (nombre: string) => [...document.querySelectorAll<HTMLButtonElement>('button.asist-opcion-temporada')]
      .find(b => b.querySelector('.asist-opcion-nombre')?.textContent === nombre)
    await esperar(() => tile('Temporada 2')?.getAttribute('aria-disabled') === 'true')
    expect(texto()).toContain('0 de 1 seleccionadas')
    expect(boton('Continuar')!.disabled).toBe(true)
    await pulsar(boton('Temporada 1'))
    await pulsar(boton('Continuar'))
    await esperar(() => texto().includes('✓ 2 capítulo(s) listos'))
    expect(temporada.previewSeasonPack).toHaveBeenCalledWith(31, undefined, undefined, 'emu', undefined)
    expect(m(temporada.previewSeasonPack).mock.calls.some(c => c[0] === 32)).toBe(false)
  })

  describe('another main tracker chosen while the ticking is half done', () => {
    // The section is left and shown again with the list in another order, so the rules are asked for once more.
    const comeBack = async (item: LibraryItemResponse) => {
      for (const visible of [false, true]) {
        seccion.visible = visible
        m(subidas.fetchTrackersParaSubir).mockResolvedValue([TRES[2], TRES[0], TRES[1]])
        await repintar(<PantallaAsistente item={item} onClose={onClose} onDone={onDone} onNavigate={onNavigate} />)
      }
    }
    afterEach(() => { seccion.visible = true })

    it('keeps the episodes ticked by hand that only another tracker takes', async () => {
      await abrir(TEMPORADA_CAT)
      await pulsar(await esperar(() => tarjeta('Selección de capítulos')))
      await pulsar(document.querySelector<HTMLButtonElement>('.asist-opcion-capitulo')!)
      expect(texto()).toContain('1 de 2 seleccionado')
      const asked = m(subidas.fetchElegibilidad).mock.calls.length
      await comeBack(TEMPORADA_CAT)
      await esperar(() => !boton('Continuar')!.disabled)
      expect(m(subidas.fetchElegibilidad).mock.calls.length).toBeGreaterThan(asked)
      expect(texto()).toContain('1 de 2 seleccionado')
    })

    it('a whole season nobody takes any more can no longer continue', async () => {
      await abrir(TEMPORADA_CAT)
      await pulsar(await esperar(() => tarjeta('Temporada entera')))
      await esperar(() => !boton('Continuar')!.disabled)
      m(subidas.fetchElegibilidad).mockResolvedValue({ trackers: reglas({}), capitulos: [] })
      await comeBack(TEMPORADA_CAT)
      await esperar(() => tarjeta('Temporada entera')?.disabled)
      expect(boton('Continuar')!.disabled).toBe(true)
    })

    it('keeps the seasons too', async () => {
      const seasons = [T1, T2].map(s => elemento({ ...s, ...SIN_CASTELLANO }))
      m(biblioteca.getLibrary).mockResolvedValue({ items: seasons, total: 2 } as never)
      m(subidas.fetchElegibilidad).mockResolvedValue({ trackers: SOLO_MNV, capitulos: [] })
      await abrir(SERIE)
      await pulsar(await esperar(() => boton('Temporada 1')))
      expect(texto()).toContain('1 de 2 seleccionada')
      const asked = m(subidas.fetchElegibilidad).mock.calls.length
      await comeBack(SERIE)
      await esperar(() => !boton('Continuar')!.disabled)
      expect(m(subidas.fetchElegibilidad).mock.calls.length).toBeGreaterThan(asked)
      expect(texto()).toContain('1 de 2 seleccionada')
    })
  })

  it('a preselected episode that no keyed tracker takes is dropped even when the rules arrive before the episodes', async () => {
    const episodes = diferida<unknown>()
    m(biblioteca.getLibrary).mockReturnValue(episodes.promesa as never)
    // E1 (the request's episode, the only one) is ready on disk, but no keyed tracker takes it: the eligible list is
    // empty before and after the episodes load.
    m(subidas.fetchElegibilidad).mockResolvedValue({ trackers: reglas({}), capitulos: [{ item_id: 21, trackers: reglas({}) }] })
    await abrir(TEMPORADA, { preselect: { season: 1, episode: 1 } })
    await act(async () => { await Promise.resolve() })
    await act(async () => { episodes.resolver({ items: [E1], total: 1 }) })
    await esperar(() => texto().includes('0 de 0 seleccionados'))
    expect(boton('Continuar')!.disabled).toBe(true)
  })

  it('una tanda de temporadas: la que solo admite Milnueve entra, se comprueba con sus normas y solo va a él', async () => {
    const T2_CAT = elemento({ ...T2, ...SIN_CASTELLANO })
    const TODOS = reglas({ emu: true, nobs: true, mnv: true })
    m(biblioteca.getLibrary).mockResolvedValue({ items: [T1, T2_CAT], total: 2 } as never)
    m(subidas.fetchElegibilidad).mockImplementation(async id => ({ trackers: id === 32 ? SOLO_MNV : TODOS, capitulos: [] }))
    await abrir(SERIE)
    await esperar(() => !boton('Temporada 2')!.disabled)
    expect(texto()).toContain('Milnueve ✓ (Anime en Catalan) · eMuwarez ✗ sin castellano · N.O.B.S ✗')
    expect(subidas.fetchElegibilidad).not.toHaveBeenCalledWith(30)
    await pulsar(boton('Temporada 1'))
    await pulsar(boton('Temporada 2'))
    await pulsar(boton('Continuar'))
    await esperar(() => texto().includes('✓ 2 capítulo(s) listos'))
    await pulsar(boton('Continuar'))
    await esperar(() => texto().includes('✓ Todo listo: 2 temporadas'))
    // De entrada, eMuwarez para la 1 y Milnueve para la 2; cada una con las normas del primero que la admite.
    const casilla = (nombre: string) => [...document.querySelectorAll<HTMLLabelElement>('.asist-marcas label')]
      .find(l => l.textContent?.includes(nombre))!.querySelector('input')!
    expect([casilla('eMuwarez').checked, casilla('N.O.B.S').checked, casilla('Milnueve').checked]).toEqual([true, false, true])
    expect(m(subidas.runUploadChecks).mock.calls.filter(c => c[1] === 'content').map(c => [c[0], c[4]]))
      .toEqual([[31, 'emu'], [32, 'mnv']])
    expect(document.querySelectorAll('.asist-tabla-tanda tbody tr')[1].textContent).toContain('Solo a Milnueve')
    expect(document.querySelectorAll('.asist-tabla-tanda tbody tr')[0].textContent).not.toContain('Solo a')

    m(subidas.queueTanda).mockImplementation(
      tandaEncolada((id, tracker) => (id === 32 && tracker === 'emu' ? 'eMuwarez no lo admite.' : undefined)))
    await pulsar(boton('Subir todas a eMuwarez y Milnueve'))
    await esperar(() => texto().includes('3 de 4 subida(s) encolada(s)'))
    const { ids, trackers } = tandaEnviada()
    expect([ids, trackers]).toEqual([[31, 32], ['emu', 'mnv']])
    expect(texto()).toContain('✗ Serie - Temporada 2 (eMuwarez): eMuwarez no lo admite.')
  })

  it('solo con eMuwarez no se pide la elegibilidad y sale el mensaje de siempre', async () => {
    m(subidas.fetchTrackersParaSubir).mockResolvedValue([{ id: 'emu', nombre: 'eMuwarez' }])
    await abrir(TEMPORADA_CAT)
    await esperar(() => texto().includes('eMuwarez lo exige en todos para aceptar el pack.'))
    expect(texto()).toContain('Ningún capítulo de esta temporada cumple las condiciones de subida.')
    expect(tarjeta('Temporada entera')!.disabled).toBe(true)
    expect(subidas.fetchElegibilidad).not.toHaveBeenCalled()
  })
})

describe('el valor detectado de cada campo', () => {
  // La línea «Detectado: X · restaurar» bajo el campo, si la hay.
  const linea = (nombre: string) => campo(nombre)?.closest('.asist-campo')?.querySelector('.asist-detectado')?.textContent ?? null
  const restaurar = (nombre: string) =>
    [...document.querySelectorAll('button')].find(b => b.getAttribute('aria-label')?.startsWith(`Restaurar el ${nombre} detectado`))

  it('en una película, cada campo cambiado dice su detectado y «restaurar» lo devuelve', async () => {
    await abrir(PELICULA)
    await esperar(() => texto().includes('Dune WEB-DL AMZN [GRP]'))
    expect(document.querySelector('.asist-detectado')).toBeNull()

    await elegir(campo('Título'), 'Dune: Part One')
    expect(linea('Título')).toBe('Detectado: Dune · restaurar')
    await elegir(campo('Proveedor'), 'NF')
    expect(linea('Proveedor')).toBe('Detectado: Amazon (AMZN) · restaurar')
    expect(restaurar('Proveedor')!.getAttribute('aria-label')).toBe('Restaurar el Proveedor detectado: Amazon (AMZN)')
    await elegir(campo('Tag'), 'OTRO')
    expect(linea('Tag')).toBe('Detectado: GRP · restaurar')
    await esperar(() => texto().includes('Dune: Part One WEB-DL NF [OTRO]'))

    for (const nombre of ['Título', 'Proveedor', 'Tag']) {
      await pulsar(restaurar(nombre))
      expect(linea(nombre)).toBeNull()
      // El botón se va: el foco queda en el campo.
      expect(document.activeElement).toBe(campo(nombre))
    }
    await esperar(() => texto().includes('Dune WEB-DL AMZN [GRP]'))
    expect(document.querySelector('.asist-detectado')).toBeNull()

    await elegir(campo('Source'), 'BluRay')
    expect(linea('Source')).toBe('Detectado: WEB-DL · restaurar')
    await pulsar(restaurar('Source'))
    expect(campo('Source')!.value).toBe('WEB-DL')
    // El Proveedor se fue con el BluRay, como si se hubiera elegido a mano: vuelve con su propio «restaurar».
    expect(linea('Proveedor')).toBe('Detectado: Amazon (AMZN) · restaurar')
    await pulsar(restaurar('Proveedor'))
    await esperar(() => texto().includes('Dune WEB-DL AMZN [GRP]'))
    await pulsar(boton('Continuar'))
    await esperar(() => texto().includes('✓ Todo listo para subir'))
    expect(nom.saveNomenclatureFields).toHaveBeenLastCalledWith(10, expect.objectContaining(
      { title: 'Dune', source: 'WEB-DL', provider: 'AMZN', tag: 'GRP' }))
  })

  it('sin proveedor detectado, la línea lo dice y «restaurar» vuelve a «Sin proveedor»', async () => {
    m(nom.getNomenclatureFields).mockResolvedValue(respuestaCampos({ provider: undefined }) as never)
    m(biblioteca.suggestProvider).mockResolvedValue({ suggested: null } as never)
    await abrir(PELICULA)
    await esperar(() => m(biblioteca.suggestProvider).mock.calls.length === 1)
    await esperar(() => campo('Proveedor'))
    expect(linea('Proveedor')).toBeNull()
    await elegir(campo('Proveedor'), 'NF')
    expect(linea('Proveedor')).toBe('Detectado: sin proveedor · restaurar')
    await pulsar(restaurar('Proveedor'))
    expect(campo('Proveedor')!.value).toBe('')
  })

  it('el proveedor que sugiere TMDb cuenta como el detectado', async () => {
    m(nom.getNomenclatureFields).mockResolvedValue(respuestaCampos({ provider: undefined }) as never)
    m(biblioteca.suggestProvider).mockResolvedValue({ suggested: 'NF' } as never)
    await abrir(PELICULA)
    await esperar(() => texto().includes('Dune WEB-DL NF [GRP]'))
    expect(linea('Proveedor')).toBeNull()
    await elegir(campo('Proveedor'), 'AMZN')
    expect(linea('Proveedor')).toBe('Detectado: Netflix (NF) · restaurar')
  })

  it('en una tanda de capítulos, el proveedor de TMDb sigue siendo el detectado al volver al capítulo', async () => {
    m(biblioteca.getLibrary).mockResolvedValue({ items: [E1, E2], total: 2 } as never)
    m(nom.getNomenclatureFields).mockImplementation(async id => respuestaCampos({
      title: 'Serie', tag: `G${id}`, provider: id === 21 ? undefined : 'AMZN' }) as never)
    m(biblioteca.suggestProvider).mockResolvedValue({ suggested: 'NF' } as never)
    await abrir(TEMPORADA)
    await pulsar(await esperar(() => tarjeta('Selección de capítulos')))
    await pulsar(boton('E01'))
    await pulsar(boton('E02'))
    await pulsar(boton('Continuar'))
    await esperar(() => texto().includes('Serie WEB-DL NF [G21]'))
    await elegirCapitulo(22)
    await esperar(() => texto().includes('Serie WEB-DL AMZN [G22]'))
    await elegirCapitulo(21)
    await esperar(() => texto().includes('Serie WEB-DL NF [G21]'))
    expect(linea('Proveedor')).toBeNull()
  })

  it('la sugerencia de TMDb que llega con otro capítulo en pantalla se ofrece al volver', async () => {
    m(biblioteca.getLibrary).mockResolvedValue({ items: [E1, E2], total: 2 } as never)
    m(nom.getNomenclatureFields).mockImplementation(async id => respuestaCampos({
      title: 'Serie', tag: `G${id}`, provider: id === 21 ? undefined : 'AMZN' }) as never)
    const sugerencia = diferida<Awaited<ReturnType<typeof biblioteca.suggestProvider>>>()
    m(biblioteca.suggestProvider).mockImplementation(() => sugerencia.promesa)
    await abrir(TEMPORADA)
    await pulsar(await esperar(() => tarjeta('Selección de capítulos')))
    await pulsar(boton('E01'))
    await pulsar(boton('E02'))
    await pulsar(boton('Continuar'))
    await esperar(() => m(biblioteca.suggestProvider).mock.calls.length === 1)
    await elegirCapitulo(22)
    await esperar(() => texto().includes('Serie WEB-DL AMZN [G22]'))
    await act(async () => { sugerencia.resolver({ suggested: 'NF' } as never) })
    await elegirCapitulo(21)
    await esperar(() => linea('Proveedor') === 'Detectado: Netflix (NF) · restaurar')
    await pulsar(restaurar('Proveedor'))
    expect(campo('Proveedor')!.value).toBe('NF')
  })

  it('en un pack, restaurar el Proveedor deja que lo decida el servidor y no lo manda como elegido', async () => {
    m(biblioteca.getLibrary).mockResolvedValue({ items: [E1, E2], total: 2 } as never)
    m(temporada.previewSeasonPack).mockResolvedValue(plan({
      pistas_sin_idioma: [], provider_source_detail: 'detectado en el nombre del archivo del capítulo 1' }))
    await abrir(TEMPORADA)
    await pulsar(await esperar(() => tarjeta('Temporada entera')))
    await pulsar(boton('Continuar'))
    await esperar(() => texto().includes('✓ 2 capítulo(s) listos'))
    expect(texto()).toContain('Proveedor: AMZN (detectado en el nombre del archivo del capítulo 1)')
    expect(linea('Proveedor')).toBeNull()

    await elegir(campo('Proveedor'), 'NF')
    // Una sola línea, con el detectado y para qué vale lo elegido.
    expect(linea('Proveedor')).toBe('Elegido a mano; se aplica a todos los capítulos. Detectado: Amazon (AMZN) · restaurar')
    expect(texto()).not.toContain('Proveedor: NF')
    await pulsar(restaurar('Proveedor'))
    expect(campo('Proveedor')!.value).toBe('AMZN')
    expect(texto()).toContain('Proveedor: AMZN (detectado en el nombre del archivo del capítulo 1)')

    await pulsar(boton('Continuar'))
    await esperar(() => texto().includes('✓ Todo listo para subir'))
    const delPack = m(subidas.runUploadChecks).mock.calls.filter(c => c[0] === 20)
    expect(delPack.length).toBeGreaterThan(0)
    expect(delPack.every(c => c[2] === undefined)).toBe(true)
    await pulsar(boton('Subir a eMuwarez'))
    await esperar(() => onClose.mock.calls.length > 0)
    expect(m(subidas.queueUpload).mock.calls[0][4]!.provider).toBeUndefined()
  })

  it('en una tanda, cada temporada restaura lo suyo, también tras «en todas» y al volver con un Proveedor elegido', async () => {
    m(biblioteca.getLibrary).mockResolvedValue({ items: [T1, T2], total: 2 } as never)
    m(temporada.previewSeasonPack).mockImplementation(async (id, proveedor) => plan({
      source: id === 31 ? 'WEB-DL' : 'BluRay', release_tag: `G${id}`, provider: proveedor ?? 'AMZN', pistas_sin_idioma: [],
    }) as never)
    await abrir(SERIE, { preselect: { season: 1 } })
    await pulsar(await esperar(() => boton('Temporada 2')))
    await pulsar(boton('Continuar'))
    await esperar(() => texto().includes('✓ 2 capítulo(s) listos'))
    await elegir(campo('Proveedor'), 'NF')
    await elegir(campo('Source'), 'BluRay')
    await elegir(campo('Tag'), 'OTRO')
    await pulsar(boton('Usar este Source y Tag en todas'))
    expect(linea('Source')).toBe('Detectado: WEB-DL · restaurar')
    expect(linea('Tag')).toBe('Detectado: G31 · restaurar')

    await pulsar(filaDeLaTanda('Temporada 2'))
    await esperar(() => texto().includes('✓ 2 capítulo(s) listos') && campo('Tag')!.value === 'OTRO')
    // El BluRay es también el suyo; el Tag no.
    expect(linea('Source')).toBeNull()
    expect(linea('Tag')).toBe('Detectado: G32 · restaurar')
    await pulsar(restaurar('Tag'))
    expect(campo('Tag')!.value).toBe('G32')

    // De vuelta en la primera, el plan llega con el NF elegido: el detectado sigue siendo el de su primera carga.
    await pulsar(filaDeLaTanda('Temporada 1'))
    await esperar(() => m(temporada.previewSeasonPack).mock.calls.some(c => c[0] === 31 && c[1] === 'NF'))
    await esperar(() => linea('Tag') === 'Detectado: G31 · restaurar')
    // Su BluRay vuelve a WEB-DL, y con él aparece el Proveedor: el NF elegido, con el AMZN de su primera carga.
    await pulsar(restaurar('Source'))
    expect(campo('Proveedor')!.value).toBe('NF')
    expect(linea('Proveedor')).toBe('Elegido a mano; se aplica a todos los capítulos. Detectado: Amazon (AMZN) · restaurar')
  })
})

describe('cada comprobación fallida lleva a donde se arregla', () => {
  const fallo = (id: string, label: string, message = '', fix?: string) => ({ id, label, status: 'fail', message, ...(fix ? { fix } : {}) })
  const conFallos = (...checks: ReturnType<typeof fallo>[]) => ({ ready: false, checks: [
    { id: 'accesible', label: 'El archivo es accesible', status: 'ok', message: '/data/peli.mkv' }, ...checks] })
  const botonesIrA = () => [...document.querySelectorAll<HTMLButtonElement>('.asist-check-ir')].map(b => b.textContent)
  const alResumen = async () => {
    await abrir(PELICULA)
    await esperar(() => texto().includes('Dune WEB-DL AMZN [GRP]'))
    await pulsar(boton('Continuar'))
  }

  it('una que se arregla en un paso cambia a ese paso, abre su pestaña y enfoca el campo', async () => {
    m(subidas.runUploadChecks).mockResolvedValueOnce(conFallos(
      fallo('idioma_audio', 'Hay pistas de audio sin idioma', 'La pista de audio 2 no tiene idioma.')) as never)
    await alResumen()
    await pulsar(await esperar(() => boton('Ir a Pistas')))
    await esperar(() => document.activeElement?.getAttribute('aria-label')?.startsWith('Idioma de la'))
    expect(pestana('Pistas')!.getAttribute('aria-selected')).toBe('true')
    expect(document.querySelector('[aria-current="step"]')!.textContent).toContain('Nombre y pistas')
  })

  it('si mientras carga se elige otra pestaña a mano, el salto se abandona', async () => {
    const lentas = diferida<TrackRemuxPreview>()
    m(nom.previewTrackRemux).mockReturnValueOnce(lentas.promesa)
    m(subidas.runUploadChecks).mockResolvedValueOnce(conFallos(
      fallo('idioma_audio', 'Hay pistas de audio sin idioma', 'La pista de audio 2 no tiene idioma.')) as never)
    await alResumen()
    await pulsar(await esperar(() => boton('Ir a Pistas')))
    await esperar(() => pestana('Pistas')!.getAttribute('aria-selected') === 'true')
    await pulsar(pestana('Nomenclatura'))
    await act(async () => { lentas.resolver(PISTAS) })
    await act(async () => { await new Promise(r => setTimeout(r, 50)) })
    expect(pestana('Nomenclatura')!.getAttribute('aria-selected')).toBe('true')
    expect(document.activeElement?.getAttribute('aria-label')?.startsWith('Idioma de la')).toBeFalsy()
  })

  it('si la pestaña pedida ya estaba abierta y cargando, elegir otra a mano también abandona el salto', async () => {
    const lentas = diferida<TrackRemuxPreview>()
    m(nom.previewTrackRemux).mockReturnValueOnce(lentas.promesa)
    m(subidas.runUploadChecks).mockResolvedValueOnce(conFallos(
      fallo('idioma_audio', 'Hay pistas de audio sin idioma', 'La pista de audio 2 no tiene idioma.')) as never)
    await abrir(PELICULA)
    await esperar(() => texto().includes('Dune WEB-DL AMZN [GRP]'))
    await pulsar(pestana('Pistas'))
    await pulsar(boton('Continuar'))
    await pulsar(await esperar(() => boton('Ir a Pistas')))
    await esperar(() => pestana('Pistas')!.getAttribute('aria-selected') === 'true')
    await pulsar(pestana('Nomenclatura'))
    await act(async () => { lentas.resolver(PISTAS) })
    await act(async () => { await new Promise(r => setTimeout(r, 50)) })
    expect(pestana('Nomenclatura')!.getAttribute('aria-selected')).toBe('true')
    expect(document.activeElement?.getAttribute('aria-label')?.startsWith('Idioma de la')).toBeFalsy()
  })

  it('with the tracks on «Ninguno» it leads to Subida in Configuración and, back again, asks for the track plan again', async () => {
    m(subidas.runUploadChecks).mockResolvedValueOnce(conFallos(fallo('idioma_audio', 'Hay pistas de audio sin idioma',
      'La pista 2 no tiene idioma. Con «Renombrar/Ordenar pistas» en «Ninguno» (Configuración) no se puede poner: cámbialo para elegirlo.',
      'tracks_mode_none')) as never)
    sessionStorage.clear()
    await alResumen()
    const pedidas = m(nom.previewTrackRemux).mock.calls.length
    try {
      seccion.visible = false
      await pulsar(await esperar(() => boton('Ir a Subida en Configuración')))
      expect(sessionStorage.getItem('emuwarez_ajustes_seccion')).toBe('subida')
      // Algo que repinte la pantalla oculta (en la app, ocultarla ya la repinta) y luego otra vez a la vista.
      await pulsar(boton('↻ Volver a comprobar'))
      await esperar(() => texto().includes('✓ Todo listo para subir'))
      expect(m(nom.previewTrackRemux).mock.calls.length).toBe(pedidas)
      seccion.visible = true
      await pulsar(boton('↻ Volver a comprobar'))
      await esperar(() => m(nom.previewTrackRemux).mock.calls.length === pedidas + 1)
    } finally { seccion.visible = true }
  })

  it('sin tipo, lleva al selector del tipo del propio Resumen', async () => {
    m(subidas.runUploadChecks).mockResolvedValueOnce(SIN_TIPO as never)
    await alResumen()
    await pulsar(await esperar(() => boton('Ir a Tipo')))
    await esperar(() => document.activeElement === selectorDeTipo())
  })

  it('una que se arregla en Configuración lleva a su sección sin cerrar el asistente', async () => {
    m(subidas.runUploadChecks).mockResolvedValueOnce(conFallos(
      fallo('qbittorrent', 'qBittorrent no conectado', 'Credenciales incorrectas')) as never)
    sessionStorage.clear()
    await alResumen()
    await pulsar(await esperar(() => boton('Ir a qBittorrent en Configuración')))
    expect(onNavigate).toHaveBeenCalledWith('settings')
    expect(sessionStorage.getItem('emuwarez_ajustes_seccion')).toBe('qbittorrent')
    expect(onClose).not.toHaveBeenCalled()
  })

  it('una que no se arregla en la app no lleva botón', async () => {
    m(subidas.runUploadChecks).mockResolvedValueOnce({ ready: false, checks: [
      fallo('accesible', 'El archivo no es accesible', '/data/peli.mkv'),
    ] } as never)
    await alResumen()
    await esperar(() => texto().includes('El archivo no es accesible'))
    expect(botonesIrA()).toEqual([])
  })

  it('eMuwarez sin responder no lleva a Configuración; con la clave mal, sí', async () => {
    m(subidas.runUploadChecks)
      .mockResolvedValueOnce(conFallos(fallo('emuwarez', 'eMuwarez no disponible', 'Timeout al conectar con eMuwarez')) as never)
      .mockResolvedValueOnce(conFallos(fallo('emuwarez', 'eMuwarez no disponible', 'API key de eMuwarez no configurada', 'api_key')) as never)
    await alResumen()
    await esperar(() => texto().includes('Timeout al conectar'))
    expect(botonesIrA()).toEqual([])
    await pulsar(boton('↻ Volver a comprobar'))
    await esperar(() => boton('Ir a Trackers en Configuración'))
  })

  describe('en una tanda de temporadas', () => {
    beforeEach(() => {
      m(biblioteca.getLibrary).mockResolvedValue({ items: [T1, T2], total: 2 } as never)
      m(subidas.runUploadChecks).mockImplementation(async (id, alcance) => {
        if (alcance === 'environment') {
          return { ready: false, checks: [fallo('imghosts', 'Repo de imágenes no disponible', 'Ningún host de imágenes responde')] } as never
        }
        return (id === 32
          ? { ready: false, checks: [fallo('season_pack', 'No se puede preparar el pack de temporada',
            'Los capítulos vienen de proveedores distintos (AMZN, NF): elige uno en Proveedor.', 'provider')] }
          : LISTO) as never
      })
    })
    const alResumenDeLaTanda = async () => {
      await abrir(SERIE, { preselect: { season: 1 } })
      await pulsar(await esperar(() => boton('Temporada 2')))
      await pulsar(boton('Continuar'))
      await esperar(() => texto().includes('✓ 2 capítulo(s) listos'))
      await pulsar(boton('Continuar'))
      await esperar(() => texto().includes('Se saltarán.'))
    }

    it('con varios fallos se ven todos, cada uno con su botón', async () => {
      await alResumenDeLaTanda()
      expect(texto()).toContain('Repo de imágenes no disponible')
      expect(texto()).toContain('elige uno en Proveedor')
      expect(botonesIrA()).toEqual(['Ir a Proveedores de imágenes en Configuración', 'Ir a Proveedor'])
      expect(document.querySelector('[aria-label^="Ir a Proveedor de "]')!.getAttribute('aria-label')).toContain('Temporada 2')
    })

    it('el botón de un elemento elige ese elemento en el paso 1 y enfoca el campo', async () => {
      await alResumenDeLaTanda()
      m(temporada.previewSeasonPack).mockClear()
      await pulsar(document.querySelector<HTMLButtonElement>('[aria-label^="Ir a Proveedor de "]')!)
      await esperar(() => document.activeElement?.id.endsWith('-proveedor'))
      expect(temporada.previewSeasonPack).toHaveBeenCalledWith(32, undefined, undefined, 'emu', undefined)
      expect(filaDeLaTanda('Temporada 2')!.getAttribute('aria-current')).toBeTruthy()
    })
  })
})

describe('al volver a comprobar, el resultado anterior se queda atenuado', () => {
  const QBIT_CAIDO = { ready: false, checks: [
    { id: 'qbittorrent', label: 'qBittorrent no conectado', status: 'fail', message: 'Credenciales incorrectas' }] }
  const estado = () => document.querySelector<HTMLElement>('.asist-pie [role="status"]')!
  // Lo que oye el lector en la región: sin lo marcado aria-hidden.
  const oido = (el: Element) => [...el.childNodes].map(n => n instanceof HTMLElement
    ? (n.getAttribute('aria-hidden') === 'true' ? '' : n.textContent) : n.textContent).join('').trim()
  type Checks = Awaited<ReturnType<typeof subidas.runUploadChecks>>

  it('la primera vez el veredicto espera vacío, como siempre', async () => {
    const primera = diferida<Checks>()
    m(subidas.runUploadChecks).mockReturnValueOnce(primera.promesa)
    await abrir(PELICULA)
    await esperar(() => texto().includes('Dune WEB-DL AMZN [GRP]'))
    await pulsar(boton('Continuar'))
    expect(estado().textContent).toBe('')
    expect(document.querySelector('.asist-anterior')).toBeNull()
    await act(async () => { primera.resolver(LISTO as never) })
    await esperar(() => estado().textContent === '✓ Todo listo para subir')
  })

  it('un fichero suelto: veredicto y lista anteriores atenuados, y el lector oye que se comprueba', async () => {
    const segunda = diferida<Checks>()
    m(subidas.runUploadChecks).mockResolvedValueOnce(QBIT_CAIDO as never).mockReturnValueOnce(segunda.promesa)
    await abrir(PELICULA)
    await esperar(() => texto().includes('Dune WEB-DL AMZN [GRP]'))
    await pulsar(boton('Continuar'))
    await esperar(() => estado().textContent?.includes('qBittorrent no conectado'))
    await pulsar(boton('↻ Volver a comprobar'))

    expect(estado().classList).toContain('asist-anterior')
    expect(estado().textContent).toContain('qBittorrent no conectado')
    expect(oido(estado())).toBe('Comprobando de nuevo…')
    const lista = document.querySelector('.asist-tarjeta .asist-anterior')!
    expect(lista.textContent).toContain('Resultado anterior, se está comprobando de nuevo:')
    expect(lista.textContent).toContain('Credenciales incorrectas')
    expect(boton('Ir a qBittorrent en Configuración')!.disabled).toBe(true)
    expect(boton('Subir a eMuwarez')!.disabled).toBe(true)

    await act(async () => { segunda.resolver(LISTO as never) })
    await esperar(() => estado().textContent === '✓ Todo listo para subir')
    expect(document.querySelector('.asist-anterior')).toBeNull()
    expect(texto()).not.toContain('Credenciales incorrectas')
  })

  it('una tanda: lo de cada elemento y lo común se quedan atenuados hasta la pasada nueva', async () => {
    m(biblioteca.getLibrary).mockResolvedValue({ items: [T1, T2], total: 2 } as never)
    const segunda = diferida<Checks>()
    let entornos = 0
    m(subidas.runUploadChecks).mockImplementation(async (id, alcance) => {
      if (alcance === 'environment') return (++entornos === 1 ? QBIT_CAIDO : await segunda.promesa) as never
      return (id === 32
        ? { ready: false, checks: [{ id: 'season_pack', label: 'Pack', status: 'fail', message: 'Falta un capítulo' }] }
        : LISTO) as never
    })
    await abrir(SERIE, { preselect: { season: 1 } })
    await pulsar(await esperar(() => boton('Temporada 2')))
    await pulsar(boton('Continuar'))
    await esperar(() => texto().includes('✓ 2 capítulo(s) listos'))
    await pulsar(boton('Continuar'))
    await esperar(() => estado().textContent?.includes('qBittorrent no conectado'))
    await pulsar(boton('↻ Volver a comprobar'))

    await esperar(() => estado().classList.contains('asist-anterior'))
    expect(oido(estado())).toBe('Comprobando de nuevo…')
    expect([...document.querySelectorAll('.asist-anterior')].map(e => e.textContent).join(' '))
      .toMatch(/Credenciales incorrectas[\s\S]*Falta un capítulo/)

    await act(async () => { segunda.resolver(ENTORNO as never) })
    await esperar(() => estado().textContent === '✗ 1 de 2 no se puede subir')
    expect(document.querySelector('.asist-anterior')).toBeNull()
  })

  it('una tanda: una pasada que se dejó a medias no se enseña como resultado anterior', async () => {
    m(biblioteca.getLibrary).mockResolvedValue({ items: [T1, T2], total: 2 } as never)
    const lenta = diferida<Checks>()
    m(subidas.runUploadChecks).mockImplementation(async (id, alcance) =>
      (alcance === 'environment' ? ENTORNO : id === 32 ? await lenta.promesa : LISTO) as never)
    await abrir(SERIE, { preselect: { season: 1 } })
    await pulsar(await esperar(() => boton('Temporada 2')))
    await pulsar(boton('Continuar'))
    await esperar(() => texto().includes('✓ 2 capítulo(s) listos'))
    await pulsar(boton('Continuar'))
    // El entorno y la primera temporada ya están; la segunda sigue comprobándose.
    await esperar(() => m(subidas.runUploadChecks).mock.calls.some(c => c[0] === 32))
    await act(async () => { await new Promise(r => setTimeout(r, 50)) })
    await pulsar(boton('← Volver'))
    await pulsar(await esperar(() => boton('Continuar')))
    await act(async () => { await new Promise(r => setTimeout(r, 50)) })
    expect(document.querySelector('.asist-anterior')).toBeNull()
    await act(async () => { lenta.resolver(LISTO as never) })
  })
})
