import { api } from './client'
import { guardarArchivo } from '../utils/descargar'
import type {
  UploadJob,
  UploadJobLogsResponse,
  UploadStartRequest,
  UploadStartResult,
  OkResponse,
  LoteResumen,
  LoteAccionResult,
  LoteBorrarResult,
  TrailerEstado,
} from '../types/api'
import type { NomenclatureFields, TrackRemuxOverride } from './nomenclature'
import { ACTIVE_JOB_STATUSES, latestInChain, puntasPorTracker } from '../utils/uploadStatus'

export interface UploadQueueResult {
  status: string
  job: UploadJob | null
  errors: string[]
  // With status 'incierta': the last upload's torrent IS on the tracker (it failed or was cancelled afterwards), not a
  // send cut off that may not have arrived; `puede_reenviar_qbit`, whether «Reenviar a qBittorrent» can seed it.
  ya_subido?: boolean
  puede_reenviar_qbit?: boolean
  // With status 'incierta': the attempt it is about; confirming sends it back (`confirmadoJobId`).
  incierta_job_id?: number | null
}

// Queues "Subir a eMuwarez": the job appears immediately in Subidas as
// 'queued' with a grace period (see services/upload_queue.py) before the
// server actually renames/remuxes/starts it — nothing runs synchronously here.
// `checks` — the pre-upload checks result the wizard already computed and
// showed the user before they confirmed, persisted on the new job so its
// detail page's "Verificación pre-subida" section can show exactly that,
// without re-running anything server-side.
// null: lo que digan los grupos de Configuración.
export interface OpcionesTracker {
  anonimo: boolean | null
  personalRelease: boolean | null
  personalSignature?: boolean
}

export async function queueUpload(
  itemId: number,
  remuxOverrides?: Record<number, TrackRemuxOverride>,
  checks?: UploadChecksResult | null,
  // The wizard's already-merged (base plan + remuxOverrides) track table —
  // persisted immediately so the job detail page doesn't show "Pendiente"
  // until the pipeline actually runs the remux step.
  remuxSnapshot?: { ordered_tracks: unknown[] } | null,
  // Season-pack-only: Título/Source/Proveedor/Tag confirmed in the wizard's
  // editable season fields, applied uniformly across every episode.
  // Undefined/omitted for a single movie/episode, whose Título already
  // persists through saveNomenclatureFields instead.
  seasonOverrides?: {
    source?: string | null; provider?: string | null; tag?: string | null; title?: string | null
    // El idioma elegido para cada pista de audio sin idioma, por posición.
    idiomas?: Record<number, string>
  },
  // La petición desde la que se abrió el asistente: la subida la cubre y
  // Subidas la enseña.
  requestItemId?: number | null,
  // El lote al que pertenece (las tandas del asistente): solo viaja si se da, una subida suelta no lo manda.
  loteId?: string,
  // Anónimo / Personal release cambiados a mano en el Resumen. Sin ellos (null), lo que digan los grupos de
  // Configuración para el tag de la subida.
  opciones?: OpcionesTracker,
  // El id del tracker (emu, nobs…). Sin él, eMuwarez. Una subida por tracker: para varios, una llamada por cada uno.
  tracker?: string,
  // La descripción propia (BBCode) de esta subida; vacía, solo la que genera Uploadrr.
  descripcion?: string,
  // Subir aunque la última subida a ese tracker quedara incierta (sin él, el servidor contesta `status` 'incierta').
  confirmarIncierta = false,
  // The YouTube trailer pasted in the Resumen (its id); without it, TMDb's (or AniList's for an anime).
  trailer?: string,
  // The attempt `confirmarIncierta` is about (the warning's `incierta_job_id`): a newer one is warned about again.
  confirmadoJobId?: number | null,
  // Whether the warning confirmed said its torrent IS on the tracker; one that turned out so since is warned about again.
  confirmadoYaSubido = false,
): Promise<UploadQueueResult> {
  return api.post<UploadQueueResult>(`/library/${itemId}/upload/queue`, {
    ...(confirmarIncierta
      ? { confirmar_incierta: true, confirmado_job_id: confirmadoJobId ?? null, confirmado_ya_subido: confirmadoYaSubido }
      : {}),
    ...(tracker ? { tracker } : {}),
    ...(descripcion?.trim() ? { descripcion } : {}),
    ...(descripcion?.trim() && opciones?.personalSignature ? { personal_signature: true } : {}),
    ...(trailer ? { trailer } : {}),
    request_item_id: requestItemId ?? null,
    ...(loteId ? { lote_id: loteId } : {}),
    anonimo: opciones?.anonimo ?? null,
    personal_release: opciones?.personalRelease ?? null,
    remux_overrides: remuxOverrides ?? null,
    checks: checks ?? null,
    remux_snapshot: remuxSnapshot ?? null,
    source: seasonOverrides?.source ?? null,
    provider: seasonOverrides?.provider ?? null,
    tag: seasonOverrides?.tag ?? null,
    title: seasonOverrides?.title ?? null,
    idiomas: seasonOverrides?.idiomas ?? null,
  })
}

// Un tracker al que se puede subir ahora: los que tienen su clave puesta (GET /upload/trackers).
export interface TrackerParaSubir {
  id: string
  nombre: string
  // Uploadrr names its torrent by that tracker's rules: it doesn't take eMuwarez's name (web/schemas.py::UploadTarget).
  nombre_propio?: boolean
  validation?: {
    name_fields?: string[]
    min_screens?: number
    max_screens?: number
    movie_trailer?: boolean
    english_description?: boolean
    synopsis?: boolean
  }
  // Screenshots Uploadrr takes by itself; null when the app can't tell (web/schemas.py::SummaryTarget).
  capturas?: number | null
  // A pack also gets screenshots of each episode, so its total isn't known.
  capturas_por_capitulo?: boolean
}

export async function fetchTrackersParaSubir(): Promise<TrackerParaSubir[]> {
  return api.get<TrackerParaSubir[]>('/upload/trackers')
}

// «Subir también a…» (services/also_upload.py): lo que ya está en un tracker, a otro con el mismo fichero.
export interface SubirTambienCandidata {
  job_id: number
  title: string | null
  nombre: string
  result_url: string | null
  finished_at: string | null
  origen: TrackerParaSubir
  trackers: TrackerParaSubir[]
  // «ya_lo_tiene» y «no_admite»: por qué no se ofrece ese tracker. «revisar»: se ofrece, pero ya tiene algo que esta
  // no mejora con claridad.
  notas?: { tracker: string; tipo: 'ya_lo_tiene' | 'no_admite' | 'revisar'; texto: string }[]
  item_type?: string | null
  poster_url?: string | null
  // La serie de una temporada o un capítulo: la vista las agrupa bajo ella.
  serie_id?: number | null
  serie_titulo?: string | null
  // «1080p BluRay»: la del nombre con que se subió.
  calidad?: string | null
}

export interface SubirTambienCandidatas {
  trackers: TrackerParaSubir[]
  subidas: SubirTambienCandidata[]
  // Los trackers sin catálogo local leído: en ellos no se ha mirado si ya está.
  avisos?: string[]
}

export interface SubirTambienResultado {
  job_id: number
  tracker: string
  status: 'queued' | 'blocked'
  nuevo_job_id: number | null
  motivo: string | null
}

export interface SubirTambienRespuesta {
  lote_id: string | null
  encolados: number
  saltados: number
  resultados: SubirTambienResultado[]
}

export async function getSubirTambien(): Promise<SubirTambienCandidatas> {
  // One read at a time (useAlsoUploadCandidates): one that never answers has to end, or it would hold back the rest.
  return api.get<SubirTambienCandidatas>('/uploads/subir-tambien', { signal: AbortSignal.timeout(120_000) })
}

// `loteId`: el lote de una petición anterior, para seguir en él (más de un lote va en varias peticiones).
export async function subirTambien(jobIds: number[], trackers: string[], loteId?: string | null): Promise<SubirTambienRespuesta> {
  return api.post<SubirTambienRespuesta>('/uploads/subir-tambien', {
    job_ids: jobIds, trackers, ...(loteId ? { lote_id: loteId } : {}),
  })
}

// Lo que dicen las normas de idioma de un tracker de un elemento (web/schemas.py::TrackerRulesResponse).
export interface ReglasDeTracker {
  tracker: string
  permitido: boolean
  motivo: string
  variante: string | null
}

// `idiomas`: los elegidos en «Ver pistas» para las pistas de audio sin idioma, por posición.
export async function fetchReglasTracker(
  itemId: number, tracker: string, idiomas?: Record<number, string>,
  // The Tag chosen in the wizard ('' = «Sin Tag»): a pack doesn't save it before uploading.
  tag?: string | null,
  source?: string,
): Promise<ReglasDeTracker> {
  const qs = new URLSearchParams({ tracker })
  if (idiomas) qs.set('idiomas', JSON.stringify(idiomas))
  if (tag != null) qs.set('tag', tag)
  if (source) qs.set('source', source)
  return api.get<ReglasDeTracker>(`/library/${itemId}/upload/reglas?${qs}`)
}

// Qué trackers con clave admiten un elemento y, de una temporada, cada capítulo (web/schemas.py::UploadEligibilityResponse).
export interface ReglasConNombre extends ReglasDeTracker {
  nombre: string
}

export interface ElegibilidadSubida {
  trackers: ReglasConNombre[]
  capitulos: { item_id: number; trackers: ReglasConNombre[] }[]
}

export async function fetchElegibilidad(itemId: number): Promise<ElegibilidadSubida> {
  return api.get<ElegibilidadSubida>(`/library/${itemId}/upload/elegibilidad`)
}

// Un elemento de «Subir por lotes» (web/schemas.py::UploadBatchItem).
export interface ElementoLote {
  item_id: number
  // La petición que cubre (desde el Panel). Sin ella (desde Biblioteca), el servidor enlaza la abierta del elemento
  // si hay una sola.
  request_item_id?: number | null
  // Las comprobaciones que vio el usuario: contenido del elemento más las de entorno. Sin `ready`, se salta.
  checks: UploadChecksResult
  // Película o capítulo: el juego COMPLETO de campos de nomenclatura con el proveedor sugerido; el servidor lo
  // guarda como «save-fields». Solo cuando la interfaz sugirió un proveedor.
  campos?: NomenclatureFields | null
  // Solo pack: el proveedor elegido.
  provider?: string | null
  // Los trackers cuyo catálogo local ya lo tiene igual o mejor: para ellos se salta.
  omitir?: string[]
}

// Lo que hizo el servidor con cada elemento y tracker, en el orden mandado (web/schemas.py::UploadBatchResult).
export interface ResultadoElementoLote {
  item_id: number
  tracker: string
  status: 'queued' | 'blocked'
  job_id: number | null
  errors: string[]
}

export interface LoteEncolado {
  // null si no se encoló ninguno: no queda un lote vacío.
  lote_id: string | null
  encolados: number
  saltados: number
  resultados: ResultadoElementoLote[]
}

// Encola varias subidas como un lote, en este orden (el de la cola). El que no se puede subir se salta con su
// motivo y el resto sigue. Si falta algo que haría fallar a todos (claves, Uploadrr), 409 con los motivos en
// `detail` (una lista) y nada encolado. `trackers`: a cuáles, en orden (una subida por elemento y tracker; las
// comprobaciones son las del primero). Sin ellos, eMuwarez. `opciones`: las marcas del Resumen, para todas.
export async function queueLote(elementos: ElementoLote[], trackers?: string[], opciones?: OpcionesTracker): Promise<LoteEncolado> {
  return api.post<LoteEncolado>('/uploads/lote', {
    elementos, ...(trackers ? { trackers } : {}),
    ...(opciones ? { anonimo: opciones.anonimo, personal_release: opciones.personalRelease } : {}),
  })
}

// Un elemento de «Subir todas» del asistente: el de un lote y, si es un pack, lo editado a mano en «Nombre y pistas»
// (web/schemas.py::QuickBatchItem).
export interface ElementoTanda extends Omit<ElementoLote, 'omitir'> {
  source?: string | null
  tag?: string | null
  title?: string | null
  // El idioma elegido para cada pista de audio sin idioma, por posición.
  idiomas?: Record<number, string>
}

// Encola la tanda entera de una vez, como un lote: una subida por elemento y tracker, con las marcas del Resumen y
// la descripción propia para todas. El servidor la encola aunque el navegador ya no espere la respuesta.
export async function queueTanda(
  elementos: ElementoTanda[], trackers: string[], opciones?: OpcionesTracker, descripcion?: string,
): Promise<LoteEncolado> {
  return api.post<LoteEncolado>('/uploads/tanda', {
    elementos, trackers,
    anonimo: opciones?.anonimo ?? null,
    personal_release: opciones?.personalRelease ?? null,
    ...(descripcion?.trim() ? { descripcion } : {}),
    ...(descripcion?.trim() && opciones?.personalSignature ? { personal_signature: true } : {}),
  })
}

export interface UploadsQuery {
  // Uno o varios estados separados por coma («running,preparing»).
  status?: string; limit?: number; offset?: number; search?: string; library_item_id?: number
  // Sin las filas de antes de que un trabajo solo naciera al pulsar Subir: se quitan en el servidor,
  // antes de aplicar el límite, para que no ocupen sitio en la página.
  hide_preparatory?: boolean
  // Solo las de ese lote, y de cada elemento solo su último intento (el servidor quita los anteriores).
  lote_id?: string
  // Solo las que salieron sin tráiler y nadie ha marcado todavía como «Ya lo he añadido».
  sin_trailer?: boolean
}

function uploadsQueryString(params?: UploadsQuery): string {
  const qs = new URLSearchParams()
  if (params?.status) qs.set('status', params.status)
  if (params?.hide_preparatory) qs.set('hide_preparatory', 'true')
  if (params?.limit != null) qs.set('limit', String(params.limit))
  if (params?.offset != null) qs.set('offset', String(params.offset))
  if (params?.search) qs.set('search', params.search)
  if (params?.library_item_id != null) qs.set('library_item_id', String(params.library_item_id))
  if (params?.lote_id) qs.set('lote_id', params.lote_id)
  if (params?.sin_trailer) qs.set('sin_trailer', 'true')
  const query = qs.toString()
  return query ? `?${query}` : ''
}

export async function getUploads(params?: UploadsQuery): Promise<UploadJob[]> {
  return api.get<UploadJob[]>(`/uploads${uploadsQueryString(params)}`)
}

// Cuántas subidas hay con esos filtros, sin el límite de la lista: el «M» de «N de M».
export async function countUploads(params?: Omit<UploadsQuery, 'limit' | 'offset'>): Promise<number> {
  return (await api.get<{ total: number }>(`/uploads/count${uploadsQueryString(params)}`)).total
}

// Cuántas subidas esperan a que se les ponga el tráiler a mano: el aviso de arriba de Subidas.
export async function contarSinTrailer(): Promise<number> {
  return countUploads({ hide_preparatory: true, sin_trailer: true })
}

// «Ya lo he añadido»: la subida deja de avisar de que le falta el tráiler. `puesto=false` lo deshace.
export async function marcarTrailerAMano(jobId: number, puesto = true): Promise<{ trailer_estado: TrailerEstado | null }> {
  return api.post<{ trailer_estado: TrailerEstado | null }>(`/uploads/${jobId}/trailer-a-mano`, { puesto })
}

// «Reenviar a qBittorrent»: vuelve a añadir el torrent de eMuwarez de una subida completada, sin subir nada.
export async function reenviarAQbit(jobId: number): Promise<{ message: string }> {
  return api.post<{ message: string }>(`/uploads/${jobId}/reenviar-qbit`)
}

// "Automático": no wizard involved. The job appears immediately in Subidas
// as 'staging' ("Preparando") while the server computes nomenclature/remux/
// checks previews in the background — see services/upload_queue.py.
// Precheck before opening/confirming the wizard: is there already a job for
// this item (any status, including Completado)? Used to show "ya existe una
// subida — al continuar se encadenará a su historial" instead of creating an
// unrelated duplicate row.
// Con subidas a varios trackers hay una cadena por tracker: si alguna sigue en curso, es esa (el asistente espera a
// que termine: «Continuar» reescribe la nomenclatura que esa subida aún tiene que aplicar).
export async function getExistingJobForItem(itemId: number): Promise<UploadJob | null> {
  const jobs = await getUploads({ library_item_id: itemId, limit: 50 })
  return [...puntasPorTracker(jobs).values()].find(j => ACTIVE_JOB_STATUSES.has(j.status)) ?? latestInChain(jobs)
}

export async function getUploadJob(jobId: number): Promise<UploadJob> {
  return api.get<UploadJob>(`/uploads/${jobId}`)
}

// `afterSequence`: solo las líneas posteriores a esa (la `sequence` de la última que ya se tiene), para seguir una
// subida en vivo sin bajar el registro entero cada vez.
export async function getUploadJobLogs(
  jobId: number,
  limit = 500,
  offset = 0,
  tail = false,
  afterSequence?: number,
): Promise<UploadJobLogsResponse> {
  const after = afterSequence != null ? `&after_sequence=${afterSequence}` : ''
  return api.get<UploadJobLogsResponse>(`/uploads/${jobId}/logs?limit=${limit}&offset=${offset}&tail=${tail}${after}`)
}

export async function startUploadJob(
  jobId: number,
  body: UploadStartRequest,
): Promise<UploadStartResult> {
  return api.post<UploadStartResult>(`/uploads/${jobId}/start`, body)
}

// Reintenta por el mismo camino en cola que queueUpload(), sin token de
// confirmación: solo crea un trabajo nuevo y no toca el original (fallido o cancelado).
// Por defecto reanuda desde el paso que falló si se puede; `desdeElPrincipio` lo rehace todo.
// `subirIgualmente`: «Subir igualmente» de una fallida por duplicado, sin buscar duplicados (-sdc).
// `confirmarIncierta`: la de resultado incierto (puede estar ya en el tracker) solo se reintenta con él.
export async function retryUploadJobQueued(jobId: number, desdeElPrincipio = false, subirIgualmente = false,
  confirmarIncierta = false): Promise<UploadQueueResult> {
  const consulta = new URLSearchParams()
  if (subirIgualmente) consulta.set('subir_igualmente', 'true')
  else if (desdeElPrincipio) consulta.set('desde_el_principio', 'true')
  if (confirmarIncierta) consulta.set('confirmar_incierta', 'true')
  const texto = consulta.toString()
  return api.post<UploadQueueResult>(`/uploads/${jobId}/retry-queued${texto ? `?${texto}` : ''}`, {})
}

// El resumen de un lote: cuántos de sus elementos hay en cada estado. 404 si no hay ninguno con ese lote_id.
export async function getLote(loteId: string): Promise<LoteResumen> {
  return api.get<LoteResumen>(`/uploads/lotes/${encodeURIComponent(loteId)}`)
}

// Cancela lo que queda del lote: con `soloPendientes`, solo las que esperan en la cola; sin él, también las que ya
// se preparan o suben.
export async function cancelarLote(loteId: string, soloPendientes: boolean): Promise<LoteAccionResult> {
  return api.post<LoteAccionResult>(`/uploads/lotes/${encodeURIComponent(loteId)}/cancelar`, { solo_pendientes: soloPendientes })
}

// Reencola cada elemento fallido o cancelado del lote, en su orden. Como el reintento de una sola, reanuda desde el
// paso que falló si se puede; `desdeElPrincipio` lo rehace todo.
export async function reintentarLote(loteId: string, desdeElPrincipio = false): Promise<LoteAccionResult> {
  return api.post<LoteAccionResult>(`/uploads/lotes/${encodeURIComponent(loteId)}/reintentar`, { desde_el_principio: desdeElPrincipio })
}

export async function cancelUploadJob(jobId: number): Promise<unknown> {
  return api.post<unknown>(`/uploads/${jobId}/cancel`, {})
}

// Only ever called after the styled confirmation card — the token itself
// isn't user-typed, it's the same constant the backend requires
// (services/upload_execution/comun.py::DELETE_CONFIRMATION_TOKEN).
const DELETE_CONFIRMATION_TOKEN = 'BORRAR_SUBIDA'

export async function deleteUploadJob(jobId: number): Promise<OkResponse> {
  return api.post<OkResponse>(`/uploads/${jobId}/delete`, { confirmation: DELETE_CONFIRMATION_TOKEN })
}

// «Borrar lote»: cada subida terminada del lote, como «Borrar» en su fila (con la cadena de intentos entera). Las que
// siguen en cola o en marcha no se tocan. Mismo token que el borrado suelto.
export async function borrarLote(loteId: string): Promise<LoteBorrarResult> {
  return api.post<LoteBorrarResult>(`/uploads/lotes/${encodeURIComponent(loteId)}/borrar`, { confirmation: DELETE_CONFIRMATION_TOKEN })
}

export interface UploadCheck {
  id: string
  label: string
  status: 'ok' | 'fail' | 'skip'
  message: string
  // Qué arregla «Ir a …» (arreglos.ts), con un código para no depender del idioma del mensaje.
  fix?: 'tracks_mode_none' | 'provider' | 'incomplete' | 'api_key' | 'tag' | 'source' | 'reflink_setting'
    | 'file_not_editable'
  // Carpeta de subidas: el enlace que se hizo, sin leerlo del mensaje.
  link?: 'hard' | 'symbolic'
}
export interface UploadChecksResult {
  checks: UploadCheck[]
  ready: boolean
  // Temporada: el nombre del torrent del pack (su `season_pack_title`) si el pack está listo; null si no, y en
  // lo demás. Lo usa «Subir por lotes», que no abre el asistente para cada pack.
  nombre?: string | null
  // Temporada con el pack listo: los avisos del plan (proveedor, fuente, audio sin idioma) y si uno es el del audio.
  avisos?: string[]
  sin_idioma?: boolean
}

export interface AjustesComprobacion {
  source?: string | null
  tag?: string | null
  title?: string | null
  idiomas?: Record<number, string>
}

// `scope` parte la pasada para una selección de varias temporadas o
// capítulos: 'content' son las del elemento (una por elemento) y
// 'environment' las compartidas (una sola vez para toda la tanda). Sin
// scope, las hace todas, que es lo que necesita un solo elemento.
export async function runUploadChecks(
  itemId: number,
  scope?: 'content' | 'environment',
  // Temporada: el Proveedor elegido (utils/origenProveedor.ts::proveedorParaServidor), el mismo que la vista previa y la cola.
  provider?: string,
  // Temporada: lo editado a mano en el asistente (Source, Tag, Título e idiomas de las pistas sin idioma), para que el
  // `nombre` del pack sea el que saldrá. Un fichero suelto, los idiomas de «Ver pistas». Sin nada, no viaja nada.
  ajustes?: AjustesComprobacion,
  // De quién son las normas de idioma (emu, nobs…). Sin él, eMuwarez.
  tracker?: string,
  // Every tracker ticked in the Resumen: each gets its own connection check at the end. Without them, only `tracker`'s.
  destinos?: readonly string[],
): Promise<UploadChecksResult> {
  const qs = new URLSearchParams()
  if (scope) qs.set('scope', scope)
  if (tracker && tracker !== 'emu') qs.set('tracker', tracker)
  if (destinos?.length) qs.set('trackers', destinos.join(','))
  if (provider !== undefined) qs.set('provider', provider)
  // '' is the Source left empty: the server then says the type isn't known instead of deducing one the name won't carry.
  if (ajustes?.source != null) qs.set('source', ajustes.source)
  // '' es «Sin Tag» elegido a mano: también se manda.
  if (ajustes?.tag != null) qs.set('tag', ajustes.tag)
  if (ajustes?.title) qs.set('title', ajustes.title)
  if (ajustes?.idiomas && Object.keys(ajustes.idiomas).length) qs.set('idiomas', JSON.stringify(ajustes.idiomas))
  const query = qs.toString()
  return api.post<UploadChecksResult>(`/library/${itemId}/upload/checks${query ? `?${query}` : ''}`, {})
}

export interface UploadChecksProgress {
  checks: UploadCheck[]
  done: boolean
  ready: boolean
}

// Poll this WHILE runUploadChecks() is in flight to see each check land as it
// actually completes (the full run is ~30s of real network calls).
export async function getUploadChecksProgress(itemId: number): Promise<UploadChecksProgress> {
  return api.get<UploadChecksProgress>(`/library/${itemId}/upload/checks/progress`)
}

// El registro entero de la subida como fichero de texto, sin claves (`ocultar`: tampoco rutas, release ni grupos).
export async function descargarRegistro(jobId: number, ocultar: boolean): Promise<void> {
  const texto = await api.get<string>(`/uploads/${jobId}/logs/descarga?ocultar=${ocultar}`)
  guardarArchivo(new Blob([texto], { type: 'text/plain' }), `subida-${jobId}.log`)
}

// Your uploads made outside eMuwarr and where each could also go (services/external_uploads.py). Read-only.
export type ExternalUploadState = 'ready' | 'nowhere' | 'no_item' | 'unreachable' | 'incomplete' | 'ambiguous' | 'no_torrent'
export type DestinationState = 'possible' | 'review' | 'already' | 'has_it' | 'refused'

export interface ExternalDestination {
  tracker: string
  state: DestinationState
  text: string | null
  // For one to review: the tracker's own search for the title.
  search_url?: string | null
  // What there is to review, as codes: sent back with what is ticked.
  doubts?: string[]
}

export interface ExternalUpload {
  source: string
  torrent_id: number
  name: string
  size: number | null
  url: string
  state: ExternalUploadState
  reason: string | null
  hash: string | null
  path: string | null
  item_id: number | null
  item_title: string | null
  item_type: string | null
  item_year?: number | null
  poster_url?: string | null
  // Where the library has it, when it was only matched by size (and name).
  library_path?: string | null
  // What it was matched to (torrent, content and library files): sent back with what is ticked.
  match: string | null
  destinations: ExternalDestination[]
}

export interface ExternalSource {
  tracker: string
  name: string
  read_at: string | null
  uploads: number
  made_with_app: number
  in_qbit: number
  matched: number
  ready: number
}

export interface ExternalUploadsReport {
  qbit_available: boolean
  message: string | null
  sources: ExternalSource[]
  targets: TrackerParaSubir[]
  ready_by_target: Record<string, number>
  notices: string[]
  // Names of the sources paused or without a key: their last reading is what is shown.
  not_read_now?: string[]
  rows: ExternalUpload[]
}

// Whether some upload of yours could go to another tracker, even from one that is paused or has no key now.
export async function uploadsForOtherTrackers(): Promise<boolean> {
  return (await api.get<{ available: boolean }>('/uploads/otros-trackers')).available
}

export async function getExternalUploads(): Promise<ExternalUploadsReport> {
  return api.get<ExternalUploadsReport>('/uploads/externas')
}

// «Subir también a…» for uploads made outside eMuwarr chosen in that report: each one still ready is recorded as a
// completed upload of its tracker and goes to each of its `trackers` its row offers, while it is still what was on
// screen: `match`, the row's, and the doubts shown for each tracker. `loteId`: the batch of an earlier request, to stay
// in it (a long selection goes in several).
export interface ExternalPick { source: string; torrent_id: number; trackers: Record<string, string[]>; match: string }

export interface ExternalAlsoUploadResult {
  source: string
  torrent_id: number
  tracker: string
  status: 'queued' | 'blocked'
  job_id: number | null
  nuevo_job_id: number | null
  motivo: string | null
}

export interface ExternalAlsoUploadResponse {
  lote_id: string | null
  encolados: number
  saltados: number
  resultados: ExternalAlsoUploadResult[]
}

export async function alsoUploadExternal(uploads: ExternalPick[], loteId?: string | null): Promise<ExternalAlsoUploadResponse> {
  return api.post<ExternalAlsoUploadResponse>('/uploads/externas/subir-tambien', {
    uploads, ...(loteId ? { lote_id: loteId } : {}),
  })
}
