import { api } from './client'

// Phase 10A — Sources, Providers, Fields, MKV title

export interface EmuSource {
  code: string
  label: string
}

export interface EmuProvider {
  code: string
  name: string
  domain?: string | null
}

export interface NomenclatureFields {
  title?: string
  year?: string
  resolution?: string
  source?: string
  provider?: string | null
  video_codec?: string
  audio_summary?: string
  subs?: string
  tag?: string
  [key: string]: string | null | undefined
}

export interface FieldsPreviewResult {
  torrent_name: string
  internal_mkv_title: string
  fields: NomenclatureFields
  provider_options: Array<{ code: string; name: string; label: string; tmdb_available: boolean }>
}

// Name vs Radarr/Sonarr cross-check for Source.
export interface SourceComparison {
  from_name: string | null
  from_radarr: string | null
  agree: boolean
  // The hand encoder in the video (x264…, "" unnamed, null untouched).
  encoder?: string | null
  // Which Source notice the server wrote (source_assistant.tipo_aviso_source).
  aviso?: 'encode' | null
}

export async function getEmuSources(): Promise<{ sources: EmuSource[] }> {
  return api.get<{ sources: EmuSource[] }>('/nomenclature/sources')
}

export async function getEmuProviders(): Promise<{ providers: EmuProvider[] }> {
  return api.get<{ providers: EmuProvider[] }>('/nomenclature/providers')
}

// `idiomas`: {posición de la pista de audio: código}, lo elegido en Ver Pistas
// para las pistas que no traen idioma.
export async function getNomenclatureFields(itemId: number, idiomas?: Record<number, string>): Promise<{
  fields: NomenclatureFields
  torrent_name: string
  internal_mkv_title: string
  tmdb_available_providers?: string[]
  title_warning?: string | null
  // Título dropdown: the Spanish title first (the default) then the original.
  // A single entry when both are the same string, which is what a series never
  // retitled in Spanish looks like.
  title_options?: { value: string; kind: 'spanish' | 'english'; label: string }[]
  source_warning?: string | null
  // Una pista de audio sin idioma: el nombre no la incluye hasta elegirlo.
  audio_warning?: string | null
  // Y bloquea hasta elegirlo en Ver pistas (solo un MKV: los demás no se pueden etiquetar).
  audio_sin_idioma?: boolean
  source_comparison?: SourceComparison | null
  // MediaInfo apunta a otro source que el nombre o Radarr/Sonarr. Solo avisa.
  source_mismatch_warning?: string | null
  // Set when the file isn't accessible / MediaInfo can't read it: no name is
  // generated and `error` explains why.
  blocked?: boolean
  error?: string
}> {
  const query = idiomas && Object.keys(idiomas).length
    ? `?idiomas=${encodeURIComponent(JSON.stringify(idiomas))}` : ''
  return api.get(`/library/${itemId}/nomenclature/fields${query}`)
}

// `conProveedores: false` salta la consulta a TMDb de los proveedores: el
// asistente de subida llama en cada edición y no los usa.
export async function previewNomenclatureFields(
  itemId: number,
  fields: NomenclatureFields,
  conProveedores = true,
): Promise<FieldsPreviewResult> {
  const query = conProveedores ? '' : '?provider_options=false'
  return api.post<FieldsPreviewResult>(`/library/${itemId}/nomenclature/preview-fields${query}`, { fields })
}

export async function saveNomenclatureFields(
  itemId: number,
  fields: NomenclatureFields,
): Promise<{ ok: boolean; torrent_name: string; internal_mkv_title: string; fields: NomenclatureFields }> {
  return api.post(`/library/${itemId}/nomenclature/save-fields`, { fields })
}

// Phase 12A — track reorder/rename (remux via mkvmerge)

export interface TrackRemuxTrack {
  id: number
  type: 'video' | 'audio' | 'subtitles'
  codec: string | null
  language: string | null
  /** El BCP-47 de la pista si el archivo lo trae ("ca-valencia", "es-419").
   *  Es lo único que distingue el valenciano del catalán y el latino del
   *  castellano: `language` es el mismo código para los dos. */
  language_ietf?: string | null
  current_name: string | null
  new_name: string
  default_before: boolean
  default_after: boolean
  forced: boolean
  changed: boolean
  /** Audio sin idioma en su etiqueta: Ver Pistas deja elegirlo. */
  sin_idioma?: boolean
  /** The language that will be written: the chosen one, or the one its name says. */
  language_after?: string | null
}

export interface TrackRemuxPreview {
  status: string
  library_item_id?: number
  prepared_path?: string | null
  using_prepared_copy?: boolean
  mkvmerge_available?: boolean
  order_changed?: boolean
  /** El ajuste "Renombrar/Ordenar pistas" de Configuración → Otros, que es lo
   *  que decide qué enseña la tabla y si la columna de nombre se puede editar.
   *  Uno de utils/modoPistas.ts::MODOS_PISTAS. */
  track_mode?: string
  /** Las dos mitades de `track_mode`, ya resueltas por el servidor. */
  reorder_enabled?: boolean
  rename_enabled?: boolean
  tracks?: TrackRemuxTrack[]
  ordered_tracks?: TrackRemuxTrack[]
  command_preview?: string | null
  errors?: string[]
  warnings?: string[]
  /** Lo que se puede elegir para una pista de audio sin idioma. */
  idiomas_elegibles?: { code: string; label: string }[]
}

export async function previewTrackRemux(itemId: number): Promise<TrackRemuxPreview> {
  return api.get<TrackRemuxPreview>(`/library/${itemId}/track-remux/preview`)
}

export interface TrackRemuxOverride {
  new_name?: string
  default_after?: boolean
  /** El idioma elegido para una pista de audio sin idioma (uno de idiomas_elegibles). */
  language?: string
}

export async function applyTrackRemux(
  itemId: number,
  options: {
    dryRun?: boolean
    apply?: boolean
    confirmation?: string | null
    /** Ediciones a mano de la tabla del asistente, por id de pista. */
    overrides?: Record<number, TrackRemuxOverride>
  } = {},
): Promise<TrackRemuxPreview> {
  const { dryRun = true, apply = false, confirmation = null, overrides } = options
  const overridesPayload = overrides && Object.keys(overrides).length > 0
    ? Object.fromEntries(Object.entries(overrides).map(([id, ov]) => [String(id), ov]))
    : undefined
  return api.post(`/library/${itemId}/track-remux/apply`, {
    dry_run: dryRun, apply, confirmation, overrides: overridesPayload,
  })
}
