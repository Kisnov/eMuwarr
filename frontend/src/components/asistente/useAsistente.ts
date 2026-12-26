// Todo el estado y la lógica del asistente de subida; los pasos (Paso*.tsx)
// solo pintan lo que esto les da.
import { useState, useEffect, useCallback, useRef } from 'react'
import { t } from '../../i18n'
import type { EmuSource, EmuProvider, NomenclatureFields, FieldsPreviewResult, TrackRemuxPreview, TrackRemuxOverride, SourceComparison } from '../../api/nomenclature'
import {
  getEmuSources,
  getEmuProviders,
  getNomenclatureFields,
  previewNomenclatureFields,
  saveNomenclatureFields,
  previewTrackRemux,
  applyTrackRemux,
} from '../../api/nomenclature'
import {
  queueUpload, queueTanda, getExistingJobForItem, runUploadChecks, fetchReglasTracker, fetchElegibilidad,
  type OpcionesTracker, type ReglasDeTracker, type ElegibilidadSubida, type ReglasConNombre,
  type ElementoTanda, type LoteEncolado, type UploadChecksResult,
} from '../../api/uploads'
import { ApiClientError } from '../../api/client'
import { motivosDelRechazo } from '../../utils/lote'
import { getLibrary, getMediaInfoReport, suggestProvider } from '../../api/library'
import type { MediaInfoReport } from '../../api/library'
import {
  previewSeasonPack, getSeasonPlanProgress, cancelSeasonPackPreview, previewSeasonPackFields, getSeasonPackAudio,
  type SeasonPlanProgress,
} from '../../api/seasonPack'
import type { LibraryItemResponse, SeasonPackPlanResponse, UploadJob } from '../../types/api'
import { isSeasonReady, seasonNotReadyReason, episodeNotReadyReason, listDisplayTitle, tituloEnFicha } from '../../utils/libraryItem'
import { ACTIVE_JOB_STATUSES } from '../../utils/uploadStatus'
import { seguirProgreso } from '../../api/eventos'
import { fetchSettings, type MarcasTracker } from '../../api/settings'
import { ajustesDeTemporada, proveedorParaServidor, type ProveedoresElegidos } from '../../utils/origenProveedor'
import {
  SIN_SELECCION, seleccionUnica, seleccionTemporadas, seleccionCapitulos,
  colaTemporadas, colaCapitulos, esTanda, mismaSeleccion, conObjetivo,
  cacheCubre, conAjustes, peticionCubre, type Seleccion, type Ajustes,
} from '../../utils/seleccionSubida'
import {
  SIN_IDIOMAS, conIdioma, idiomasDePistas, idiomasDelServidor, idiomasParaServidor, type IdiomasPorPosicion,
} from '../../utils/idiomasPack'
import { avisoSourceVisible } from '../../utils/avisoSource'
import { destinosDeEntradaDeVarios, destinosQueAdmiten } from '../../utils/elegibilidad'
import { PROVIDER_SOURCES } from './constantes'
import { mergeRemuxTracks } from './RemuxTable'
import { useElegibilidadLote } from '../lote/useLote'
import { useComprobaciones, useComprobacionesTanda } from './useComprobaciones'
import { youtubeId } from './trailer'
import { useDestinos } from './useDestinos'
import { useDetallesTemporada } from './useDetallesTemporada'
import { useNombresTanda } from './useNombresTanda'
import { guardarBorrador, leerBorrador, olvidarBorrador, type BorradorSubida } from '../../utils/borradorSubida'

// Las pestañas del paso «Nombre y pistas».
export type PestanaArchivo = 'nomenclatura' | 'pistas' | 'mediainfo'

export interface PropsAsistente {
  item: LibraryItemResponse
  onClose: () => void
  onDone?: () => void
  // Switches the app to the Subidas tab right after queueing — same
  // onNavigate(page) callback AppShell hands its pages.
  onNavigate?: (page: string) => void
  // Optional pre-selection (e.g. from a request's scope): season number and,
  // for a single episode, its episode number. Used to auto-fill step 0.
  preselect?: PreseleccionDePeticion
  // La petición desde la que se abrió, si fue así: todo lo que se suba aquí la
  // cubre, y Subidas lo enseña.
  requestId?: number
  // Cómo va la subida, en pocas palabras, para quien lo enseña fuera de la pantalla (el menú).
  onAvance?: (avance: string | null) => void
}

// Lo que una petición deja elegido en el asistente: su temporada o capítulo, y su tracker como destino.
export type PreseleccionDePeticion = { season?: number | null; episode?: number | null; tracker?: string | null }

// A choice of trackers, whatever its order.
const idsDe = (trackers: readonly { id: string }[]) =>
  trackers.map(d => d.id).sort((a, b) => a.localeCompare(b, 'en')).join(',')

// Lo editado en unos campos, tal como se guarda por elemento.
const fieldAdjustments = (f: NomenclatureFields): Ajustes =>
  ({ source: f.source, provider: f.provider, tag: f.tag, title: f.title })

export function useAsistente({ item, onClose: onCloseProp, onDone, onNavigate, preselect, requestId }: PropsAsistente) {
  const isSeries = item.item_type === 'series'
  const isSeason = item.item_type === 'season'
  const needsSelection = isSeries || isSeason
  // Una serie SIEMPRE significa elegir temporadas. Esto dependía de una
  // propiedad `multiSeason` que solo pasaba Biblioteca, así que la misma serie
  // abierta desde Peticiones o desde el Panel caía en los desplegables
  // antiguos de Temporada/Episodio. Y la propiedad ya era redundante: sus dos
  // llamantes la calculaban como item_type === 'series'.
  const allowMultiSeason = isSeries


  // Multi-season selection (a series): a checklist of seasons. The seasons
  // chosen go to the queue in `seleccion` — for Manual, step 1 shows a
  // season-switcher dropdown to review/edit each one's nomenclature (their
  // Source/Proveedor/Tag edits kept in ajustesPorId below, restored when
  // switching back), and step 2 becomes a single "Subir todas" that checks +
  // queues each one in turn, skipping a failed check instead of blocking the
  // rest.
  const [multiSelected, setMultiSelected] = useState<Set<number>>(new Set())
  // Lo que se sube, en un solo valor: un elemento, una cola de temporadas o una
  // de capítulos. Todo lo que cuelga de ello se descarta junto al cambiarlo
  // (elegirSeleccion), así dos colas no pueden convivir.
  const [seleccion, setSeleccion] = useState<Seleccion>(needsSelection ? SIN_SELECCION : seleccionUnica(item.id))
  const targetId = seleccion.objetivo
  const targetIsSeason = seleccion.esTemporada
  const seasonQueue = colaTemporadas(seleccion)
  const episodeQueue = colaCapitulos(seleccion)
  // Source/Proveedor/Tag/Título editados por elemento (temporada o capítulo),
  // por id — persisten al cambiar en el desplegable (loadSeasonPlan los
  // pisaría con lo autodetectado cada vez que vuelves).
  const [ajustesPorId, setAjustesPorId] = useState<Map<number, Ajustes>>(new Map())
  // Proveedor elegido A MANO por temporada (campo Proveedor o selector del
  // conflicto). Va aparte de ajustesPorId, que guarda también el detectado:
  // solo este viaja como provider_override (ver ajustesDeTemporada).
  const [proveedorElegido, setProveedorElegido] = useState<ProveedoresElegidos>(new Map())
  const elegirProveedor = (id: number, valor: string | null) =>
    setProveedorElegido(prev => new Map(prev).set(id, valor))
  // Lo que detectó la app en cada elemento, sin lo editado: lo que ofrece «restaurar» bajo cada campo.
  const [detectados, setDetectados] = useState<Map<number, Ajustes & { detalleProveedor?: string | null }>>(new Map())
  // De quién son los campos que hay ahora en `fields`: no se apuntan como
  // ajustes de otro elemento mientras este aún carga.
  const camposDe = useRef<number | null>(null)
  // Solo cuando `fields` ya es de ese elemento: justo al cambiar de uno a otro aún tiene lo del anterior.
  const detectado = targetId != null && camposDe.current === targetId ? detectados.get(targetId) : undefined
  // El objetivo vigente: la respuesta lenta de otro elemento no pisa lo que
  // hay en pantalla.
  const objetivoActual = useRef(targetId)
  objetivoActual.current = targetId

  // Season upload mode. A season that can't ship as a PACK (it's incomplete,
  // or its episodes disagree on HDR/DV) can still have its episodes uploaded
  // one by one.
  const [seasonUploadMode, setSeasonUploadMode] = useState<'whole' | 'episodes' | null>(null)
  const [episodeSelected, setEpisodeSelected] = useState<Set<number>>(new Set())
  // Nomenclature is generated for EVERY selected episode up front, not lazily
  // as the user switches between them: it's real work per episode, and doing
  // it on switch made the dropdown feel broken (a spinner every time you moved)
  // and hid failures until you happened to land on the broken one. Same shape
  // as the season pack's own "Comprobando N de M capítulos…".
  const [episodeFieldsById, setEpisodeFieldsById] = useState<Map<number, Awaited<ReturnType<typeof getNomenclatureFields>>>>(new Map())
  const [episodePrepIndex, setEpisodePrepIndex] = useState(0)
  const [episodePrepping, setEpisodePrepping] = useState(false)
  // The one Título the whole batch shares (see setField). Null until the user
  // actually picks one, so each item keeps its own auto-resolved title before
  // that.
  const [sharedTitle, setSharedTitle] = useState<string | null>(null)
  // "Subir todas" (multi-season) batch state.
  const [batchPhase, setBatchPhase] = useState<'idle' | 'processing' | 'done'>('idle')
  const [batchResults, setBatchResults] = useState<{ seasonId: number; title: string; status: 'queued' | 'failed'; reason?: string }[]>([])

  // targetId (el elemento sobre el que corre la nomenclatura: una película o
  // un capítulo, la fila de una temporada para el pack) y targetIsSeason (si
  // es un pack y no un fichero: cambia por completo el paso 1) salen de
  // `seleccion`, arriba.
  const [step, setStep] = useState<0 | 1 | 2>(needsSelection ? 0 : 1)

  // Step 0 — series/season selection
  const [seasons, setSeasons] = useState<LibraryItemResponse[]>([])
  const [episodes, setEpisodes] = useState<LibraryItemResponse[]>([])
  const [selError, setSelError] = useState<string | null>(null)

  // Step 1 — nomenclature fields
  const [sources, setSources] = useState<EmuSource[]>([])
  const [providers, setProviders] = useState<EmuProvider[]>([])
  const [fields, setFields] = useState<NomenclatureFields>({})
  // What `fields` holds right now, for a reload that must keep what was edited and not banked yet.
  const camposActuales = useRef(fields)
  camposActuales.current = fields
  // Tag becomes a locked dropdown (Título/Año/Resolución/Códec/Audio/Subs are
  // also locked) — this captures the resolved value at load time so the
  // dropdown always offers it as an option alongside the "EMUWAREZ" fallback,
  // even after the user picks the other one.
  const [initialTag, setInitialTag] = useState('')
  // Los grupos de subida guardados en Configuración, para el desplegable de Tag.
  const [gruposDeSubida, setGruposDeSubida] = useState<string[]>([])
  // El ajuste de pistas de Configuración: el Resumen lo dice en un pack y en una tanda, que no cargan las pistas.
  const [modoPistasAjuste, setModoPistasAjuste] = useState<string | undefined>()
  // Los grupos marcados en Configuración como Personal release / anónimos: dan el valor de las casillas del Resumen.
  const [gruposPersonalRelease, setGruposPersonalRelease] = useState<string[]>([])
  const [gruposAnonimos, setGruposAnonimos] = useState<string[]>([])
  // Las de los otros trackers con marcas propias (null o sin entrada: las de eMuwarez).
  const [marcasPorTracker, setMarcasPorTracker] = useState<Record<string, MarcasTracker>>({})
  // Anónimo / Personal release: lo cambiado a mano en el Resumen (null mientras no se toque: entonces manda el grupo,
  // aquí para enseñarlo y en el servidor para cada subida, también las de una tanda con grupos distintos). Otra
  // selección lo vuelve a null (elegirSeleccion).
  const [opcionesTracker, setOpcionesTracker] = useState<OpcionesTracker>({ anonimo: null, personalRelease: null })
  useEffect(() => {
    fetchSettings().then(s => {
      setGruposDeSubida(s.upload_tags ?? [])
      setModoPistasAjuste(s.remux_track_mode)
      setGruposPersonalRelease(s.upload_tags_personal_release ?? [])
      setGruposAnonimos(s.upload_tags_anonimos ?? [])
      setMarcasPorTracker(s.marcas_por_tracker ?? {})
      plantilla.current = s.descripcion_plantilla ?? ''
      templateSigned.current = Boolean(plantilla.current.trim() && s.template_personal_signature)
      if (borradorDe.current == null && templateSigned.current) setSignedDescriptions([''])
      // A description kept from an earlier opening wins, even an emptied one.
      if (borradorDe.current == null) setDescripcion(d => d || plantilla.current)
    }).catch(() => { /* quedan los de siempre */ })
  }, [])
  const {
    trackersParaSubir, principal, trackersElegidos, setTrackersElegidos, elegirTracker: elegirDestino, destinos, destinoSubida,
    hayOtros, listo: destinosListos, sinLista, leyendo: leyendoTrackers, leerTrackers,
  } = useDestinos(preselect?.tracker)
  // The item whose Resumen was typed in (description, trailer, trackers): it is kept for the next opening of the
  // wizard on it (utils/borradorSubida.ts). Not for a batch, which has no description of its own.
  const borradorDe = useRef<number | null>(null)
  const trackersTocados = useRef(false)
  // Ticked or unticked here, not restored from a draft: an answer that arrives later doesn't change it.
  const elegidosAMano = useRef(false)
  // The draft's trackers are what a partial queue left to upload (BorradorSubida.pendientes).
  const colaParcial = useRef(false)
  const esTandaAhora = useRef(false)
  // Something of this item's draft was changed: closing the browser tab warns, since sessionStorage dies with it.
  const escritoEnResumen = useRef(false)
  const tanda = esTanda(seleccion)
  esTandaAhora.current = tanda
  // A change in the Resumen: one item's is kept as its draft (closing the wizard won't ask, closing the tab will);
  // a batch keeps none, so there it counts as an unsaved change like any other.
  const tocarBorrador = () => {
    if (esTandaAhora.current) { editado.current = true; return }
    borradorDe.current = targetId
    escritoEnResumen.current = true
  }
  const elegirTracker = (id: string, si: boolean) => {
    tocarBorrador(); trackersTocados.current = true; elegidosAMano.current = true
    elegirDestino(id, si)
  }
  // The trackers chosen last time for this item, if they were changed by hand, less those its rules no longer admit
  // (`reglas`, when known); null: the usual ones.
  // Opened from a request, its tracker is the starting choice, not the draft's, unless the draft holds what was left
  // to upload after a partial queue.
  const valenGuardados = (b: BorradorSubida | null) => !!b?.trackers && (!preselect?.tracker || !!b.pendientes)
  const trackersGuardados = (id: number | null, reglas?: readonly ReglasConNombre[]) => {
    const borrador = id != null ? leerBorrador(id) : null
    const guardados = valenGuardados(borrador) ? borrador!.trackers : null
    if (!guardados) return null
    const admitidos = reglas ? guardados.filter(d => reglas.some(r => r.tracker === d && r.permitido)) : guardados
    // All unticked on purpose stays so; all no longer admitted, the usual ones.
    return admitidos.length || !guardados.length ? admitidos : null
  }
  // Con otro tracker que eMuwarez, qué admite cada uno (el pack, cada capítulo, la película): el paso «Contenido» deja elegir
  // lo que admite alguno, no solo eMuwarez, y el Resumen marca de entrada los que lo admiten. Solo con eMuwarez no se
  // pide: todo sigue con su regla, como siempre.
  const [elegibilidad, setElegibilidad] = useState<ElegibilidadSubida | null>(null)
  // Another set of trackers, or another order, is asked again: a key or the principal can change in Ajustes meanwhile.
  const trackersMirados = trackersParaSubir.map(d => d.id).join(',')
  // The list it answered for (or failed: then eMuwarez's rule, as always): an answer for an earlier list doesn't count.
  const [miradaDe, setMiradaDe] = useState<string | null>(null)
  const elegibilidadMirada = miradaDe === trackersMirados
  const [huboMirada, setHuboMirada] = useState(false)  // some list was answered for (or failed)
  useEffect(() => {
    setElegibilidad(null); setMiradaDe(null)
    // Una serie se sube en tanda de temporadas: lo que un tracker no admite lo salta el servidor al encolar.
    if (!hayOtros || isSeries) return
    let vigente = true
    fetchElegibilidad(item.id)
      .then(r => { if (vigente) setElegibilidad(r) })
      .catch(() => { /* sin respuesta, la regla de eMuwarez, como siempre */ })
      .finally(() => { if (vigente) { setMiradaDe(trackersMirados); setHuboMirada(true) } })
    return () => { vigente = false }
  }, [item.id, hayOtros, isSeries, trackersMirados])
  // A season opened on its own: step 0 waits to know what each tracker accepts, as a series does (temporadasMiradas):
  // its cards and the Resumen's starting trackers come from it, and aren't redone once it arrives.
  const capitulosMirados = isSeries || (destinosListos && (!hayOtros || elegibilidadMirada))
  // Lo de cada temporada de la serie: la tanda deja elegir las que admite alguno.
  const { reglas: elegibilidadTemporadas, listo: temporadasLeidas } = useElegibilidadLote({
    activo: hayOtros && isSeries, ids: seasons.map(s => s.id), trackers: trackersMirados,
  })
  const temporadasMiradas = destinosListos && temporadasLeidas
  // Nothing goes up while the rules are asked again: which tracker takes what isn't known. A film opened just now
  // doesn't wait for them: it starts with the principal, and each tracker's own rules are read anyway.
  const mirandoNormas = !(isSeries ? temporadasMiradas : capitulosMirados) && (needsSelection || huboMirada)
  // Las normas de cada tracker para un elemento de este asistente (el abierto, una temporada o un capítulo suyo);
  // undefined si no se sabe (un solo tracker, o aún sin respuesta).
  const reglasDe = (id: number | null): ReglasConNombre[] | undefined => {
    if (id == null) return undefined
    if (elegibilidadTemporadas.has(id)) return elegibilidadTemporadas.get(id)
    if (!elegibilidad) return undefined
    if (id === item.id) return elegibilidad.trackers
    return elegibilidad.capitulos.find(c => c.item_id === id)?.trackers
  }
  // A film or an episode opened on its own: its starting trackers once it is known which ones accept it. If that
  // can't be read, the principal: an earlier answer's could be the one before it was changed in Ajustes.
  useEffect(() => {
    if (needsSelection || !(elegibilidad || elegibilidadMirada) || elegidosAMano.current || colaParcial.current) return
    setTrackersElegidos(trackersGuardados(item.id, elegibilidad?.trackers)
      ?? destinosDeEntradaDeVarios([elegibilidad?.trackers], principal, preselect?.tracker))
    // eslint-disable-next-line react-hooks/exhaustive-deps -- the draft is read once, when the eligibility arrives
  }, [needsSelection, elegibilidad, elegibilidadMirada, setTrackersElegidos, preselect?.tracker])
  // La descripción propia (BBCode) del Resumen: la misma para todos los trackers, salvo los que tengan la suya.
  const [descripcion, setDescripcion] = useState('')
  // La plantilla de Configuración: con ella empieza la de cada contenido.
  const plantilla = useRef('')
  const templateSigned = useRef(false)
  // The empty key represents the shared description. Each override gets its own independent choice.
  const [signedDescriptions, setSignedDescriptions] = useState<string[]>([])
  const markSigned = (id: string, checked: boolean) => {
    tocarBorrador()
    setSignedDescriptions(prev => [...prev.filter(key => key !== id), ...(checked ? [id] : [])])
  }
  const withSignature = (signed: boolean) => signed ? { ...opcionesTracker, personalSignature: true } : opcionesTracker
  const [descripcionPorTracker, setDescripcionPorTracker] = useState<Record<string, string>>({})
  // Marcar «otra para X» la empieza con la común; desmarcarla vuelve a la común.
  const descripcionPropia = (id: string, si: boolean) => setDescripcionPorTracker(d => {
    const { [id]: _quitada, ...resto } = d
    return si ? { ...resto, [id]: descripcion } : resto
  })
  const elegirDescripcionPropia = (id: string, si: boolean) => { markSigned(id, si && signedDescriptions.includes('')); descripcionPropia(id, si) }
  const escribirDescripcion = (texto: string) => { tocarBorrador(); setDescripcion(texto); if (!texto.trim()) markSigned('', false) }
  // The trailer pasted in the Resumen (a YouTube link): it replaces TMDb's in the description. Empty: TMDb's.
  const [trailer, setTrailer] = useState('')
  const editTrailer = (texto: string) => { tocarBorrador(); setTrailer(texto) }
  const trailerId = youtubeId(trailer)
  const trailerInvalid = trailer.trim() !== '' && trailerId == null
  const editarDescripcionDe = (id: string, texto: string) => {
    tocarBorrador()
    if (!texto.trim()) markSigned(id, false)
    setDescripcionPorTracker(d => ({ ...d, [id]: texto }))
  }
  // What was typed is kept for this item as it changes, so closing the wizard in any way doesn't lose it.
  useEffect(() => {
    if (targetId == null || tanda || borradorDe.current !== targetId) return
    const guardado = guardarBorrador(targetId, {
      descripcion, descripcionPorTracker, signedDescriptions, trailer, trackers: trackersTocados.current ? trackersElegidos : null,
      pendientes: colaParcial.current,
    })
    // Not kept (the browser refused it): closing the wizard asks again before losing it.
    if (!guardado) editado.current = true
  }, [targetId, tanda, descripcion, descripcionPorTracker, signedDescriptions, trailer, trackersElegidos])
  // La propia de un tracker solo cuenta mientras se ve: con un solo destino, el Resumen enseña solo la común.
  const descripcionDe = (id: string) => tanda ? plantilla.current
    : (destinos.length > 1 ? descripcionPorTracker[id] : undefined) ?? descripcion
  const opcionesTag = Array.from(new Set([fields.tag, initialTag, ...(gruposDeSubida.length ? gruposDeSubida : ['EMUWAREZ'])].filter(Boolean))) as string[]
  const [titleWarning, setTitleWarning] = useState<string | null>(null)
  const [titleOptions, setTitleOptions] = useState<{ value: string; kind: string; label: string }[]>([])
  const [sourceWarning, setSourceWarning] = useState<string | null>(null)
  const [audioWarning, setAudioWarning] = useState<string | null>(null)
  // El source dice «sin tocar» y el vídeo lleva parámetros de encoder (lo redacta el servidor).
  const [sourceMismatch, setSourceMismatch] = useState<string | null>(null)
  const [sourceComparison, setSourceComparison] = useState<SourceComparison | null>(null)
  const [showSourceCompare, setShowSourceCompare] = useState(false)
  const [preview, setPreview] = useState<FieldsPreviewResult | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)

  // Step 1 — la pestaña abierta (Nomenclatura, Pistas, MediaInfo). El estado de cada una vive aquí, no en la
  // pestaña: cambiar de una a otra no pierde lo editado ni lo ya cargado.
  const [pestana, setPestana] = useState<PestanaArchivo>('nomenclatura')

  // Step 1 — on-demand MediaInfo report (se pide al abrir su pestaña)
  const [miReport, setMiReport] = useState<MediaInfoReport | null>(null)
  const [miLoading, setMiLoading] = useState(false)
  const [miError, setMiError] = useState<string | null>(null)

  // Step 1 — on-demand track remux preview (reorder + rename audio/subs/video),
  // editable by hand; applied automatically as part of "Subir" (see doUpload).
  const [remuxPreview, setRemuxPreview] = useState<TrackRemuxPreview | null>(null)
  const [remuxLoading, setRemuxLoading] = useState(false)
  const [remuxError, setRemuxError] = useState<string | null>(null)
  const [remuxEdits, setRemuxEdits] = useState<Record<number, TrackRemuxOverride>>({})
  // Para elegirIdioma: lo último elegido, y qué respuesta es la de la última elección.
  const edicionesActuales = useRef(remuxEdits)
  edicionesActuales.current = remuxEdits
  const versionIdioma = useRef(0)
  // Sube cada vez que cambian los datos del pack (idioma elegido, otro objetivo): una carga de nombres
  // o de pistas por capítulo pedida antes de eso llega con los datos viejos y no se aplica.
  const versionDatosPack = useRef(0)
  // Mientras se recalcula el nombre con el idioma elegido, Continuar y Subir esperan: si no, se
  // guardaría el nombre con el audio de antes y el remux aplicaría el idioma nuevo.
  const [recalculandoIdioma, setRecalculandoIdioma] = useState(false)
  // Cambiar de elemento invalida las respuestas pendientes del anterior, aunque se vuelva a él.
  // Los idiomas con los que el nombre se recalculó bien por última vez, por pista. Si un recálculo
  // falla, TODAS las pistas vuelven a esto: no solo la última elegida.
  const idiomasConfirmados = useRef<Record<number, string | undefined>>({})
  // Pack: el idioma elegido para las pistas de audio sin idioma, por temporada y
  // por posición. Solo lo CONFIRMADO (el nombre ya se recalculó con ello): es lo
  // que viaja a la cola, así el nombre y el remux del servidor dicen lo mismo.
  const [idiomasPorTemporada, setIdiomasPorTemporada] = useState<ReadonlyMap<number, IdiomasPorPosicion>>(new Map())
  // Lo elegido mientras se recalcula; null cuando no hay nada en vuelo.
  const [idiomasPackEnVuelo, setIdiomasPackEnVuelo] = useState<IdiomasPorPosicion | null>(null)
  useEffect(() => {
    versionIdioma.current++
    versionDatosPack.current++
    setRecalculandoIdioma(false)
    idiomasConfirmados.current = {}
    setIdiomasPackEnVuelo(null)
  }, [targetId])
  // Step 1 (season target only) — the pack plan: consistency across
  // episodes, completeness, and the single pack torrent name. Built with a
  // live "N de M capítulos" counter (real work per episode server-side).
  const [seasonPlan, setSeasonPlan] = useState<SeasonPackPlanResponse | null>(null)
  const [seasonPlanLoading, setSeasonPlanLoading] = useState(false)
  // Which season (if any) has a plan being built right now, so closing the
  // wizard can tell the server to stop. A ref, not state: the close handler
  // must read the value at the moment of the click, not the one captured when
  // it was last rendered.
  const buildingPlanFor = useRef<number | null>(null)
  // Cuenta las cargas de plan: la respuesta de una temporada ya abandonada no pisa la actual.
  const planPedido = useRef(0)
  // The tracker whose rules the last plan was asked with.
  const planTracker = useRef<string | null>(null)
  // The Tag the shown plan was asked for (undefined: the pack's own). The checks send the same one, so they reuse
  // that plan instead of building it again.
  const tagDelPlan = useRef<string | undefined>(undefined)
  // The packs whose Tag was chosen by hand in this wizard.
  const tagsElegidos = useRef(new Set<number>())
  // Lo que ya se cargó en el paso 1. Volver al 1 (desde el 2, o desde el 0 con
  // lo mismo elegido) no recarga: pisaba lo elegido (título, fuente, etiqueta, pistas).
  const cargadoPara = useRef<string | null>(null)
  const objetivo = `${targetIsSeason ? 's' : 'e'}${targetId}`
  const [seasonPlanError, setSeasonPlanError] = useState<string | null>(null)
  const [seasonProgress, setSeasonProgress] = useState<SeasonPlanProgress>({ done: 0, total: 0, current_title: null })
  // Live-recomputed pack title while editing Source/Proveedor/Tag (null
  // until the first edit-triggered recompute lands — seasonPlan's own
  // season_pack_title covers display until then).
  const [seasonTitlePreview, setSeasonTitlePreview] = useState<string | null>(null)

  // Step 1 — automatic TMDB provider detection for WEB-DL with no provider.
  const [detectingProvider, setDetectingProvider] = useState(false)
  // Which target we've already fired the TMDB detection for — guarantees at
  // most ONE TMDB call per resolved item while this wizard stays open.
  const detectedTargetRef = useRef<number | null>(null)

  // Step 2 — checks + (on upload) apply + preflight + start
  const [preparing, setPreparing] = useState(false)
  const [uploading, setUploading] = useState(false)
  const [uploadMsg, setUploadMsg] = useState<string | null>(null)
  // El tracker cuya última subida de esto quedó incierta: se pregunta antes de volver a subir (ConfirmarIncierta).
  // `yaSubido`: its torrent is on the tracker for sure (the dialog says so); `reenviable`: its resend can seed it.
  const [preguntaIncierta, setIncierta] = useState<{
    id: string; nombre: string; targetId: number; destinos: string; titulo: string; yaSubido?: boolean; reenviable?: boolean; jobId?: number | null
  } | null>(null)
  // Las comprobaciones van con las normas del primero de los elegidos; las de cada uno, en `reglas`.
  const trackerPrincipal = destinos[0]?.id ?? 'emu'
  // En una tanda, las de cada uno van con las del primero que lo admite (sin ninguno, del primero, que dicen por qué).
  const trackerDe = (id: number) => (destinosQueAdmiten(destinos, reglasDe(id))[0] ?? destinos[0])?.id ?? 'emu'
  // El plan del pack de la tanda, igual: el de una temporada que solo admite Milnueve, con las de Milnueve.
  const trackerDelPack = esTanda(seleccion) && targetId != null ? trackerDe(targetId) : trackerPrincipal
  // Every tracker ticked is probed at the end of the checks (one check each); one that isn't ticked isn't asked.
  const destinosIds = destinos.map(d => d.id).join(',')
  // Its answer uploads what is chosen now: if that or its trackers change meanwhile (Ajustes), the question goes for good.
  const incierta = preguntaIncierta?.targetId === targetId && preguntaIncierta?.destinos === idsDe(destinos) ? preguntaIncierta : null
  useEffect(() => { if (preguntaIncierta && !incierta) setIncierta(null) }, [preguntaIncierta, incierta])
  const {
    checks, checksLoading, checksError, liveChecks, runChecks: comprobar, anterior: checksAnteriores,
  } = useComprobaciones(targetId, proveedorElegido, trackerPrincipal, destinosIds)
  // Las normas de idioma de cada tracker que se ofrece para este elemento (sin red, en el Resumen junto a su casilla).
  const [reglas, setReglas] = useState<Map<string, ReglasDeTracker>>(new Map())
  const [lecturaDeReglas, setLecturaDeReglas] = useState(0)  // «Volver a comprobar» reads them again

  // --- Step 0: load seasons (series) or episodes (season) ---
  useEffect(() => {
    if (!needsSelection) return
    const load = async () => {
      try {
        if (isSeries) {
          const r = await getLibrary({ parent_id: item.id, type: 'season', limit: 500 })
          setSeasons(r.items)
          // La temporada de la petición, ya marcada si se puede subir.
          if (preselect?.season != null) {
            const s = r.items.find(x => x.season_number === preselect.season)
            if (s && isSeasonReady(s)) setMultiSelected(new Set([s.id]))
          }
        } else {
          const r = await getLibrary({ parent_id: item.id, type: 'episode', limit: 500 })
          setEpisodes(r.items)
          // Lo que pide la petición, ya elegido: el capítulo si es de un
          // capítulo, y si no el pack de la temporada.
          if (preselect?.episode != null) {
            const e = r.items.find(x => x.episode_number === preselect.episode)
            if (e && !episodeNotReadyReason(e)) {
              setSeasonUploadMode('episodes')
              setEpisodeSelected(new Set([e.id]))
            }
          } else if (preselect?.season != null && !seasonNotReadyReason(item)) {
            setSeasonUploadMode('whole')
          }
        }
      } catch (e: unknown) {
        setSelError(e instanceof Error ? e.message : t('Error cargando temporadas'))
      }
    }
    load()
    // eslint-disable-next-line react-hooks/exhaustive-deps -- la preselección solo vale al abrir; recargar con ella pisaría lo que elijas
  }, [item.id, isSeries, needsSelection])

  // La tanda activa: capítulos sueltos o temporadas, nunca las dos.
  const batchIsEpisodes = episodeQueue.length > 1
  const batchQueue = batchIsEpisodes ? episodeQueue : seasonQueue
  const batchItemTitle = (id: number) => {
    const row = (batchIsEpisodes ? episodes : seasons).find(x => x.id === id)
    return row ? listDisplayTitle(row) : `#${id}`
  }
  // Without the series (the wizard's title already names it): «Temporada 2», «S01E03 · Its title». For the batch's
  // lists and labels; what is read out of context (an aria-label, a skipped item) keeps batchItemTitle.
  const batchItemLabel = (id: number) => {
    const row = (batchIsEpisodes ? episodes : seasons).find(x => x.id === id)
    return row ? tituloEnFicha(row) : `#${id}`
  }
  const {
    batchEnvChecks, batchContentChecks, batchChecksLoading, batchChecksIndex, batchEnCurso, batchProgreso, batchViewId, setBatchViewId,
    batchChecksError, batchAnterior, repetir: repetirComprobacionesTanda, mergedChecksFor, olvidar: olvidarComprobacionesTanda,
  } = useComprobacionesTanda({
    step, batchQueue, batchPhase, proveedorElegido, tracker: trackerPrincipal, destinos: destinosIds, trackerDe, sonPacks: !batchIsEpisodes,
    // Un pack da su nombre con lo editado a mano (no los capítulos, que lo calculan useNombresTanda).
    ajustesDe: id => batchIsEpisodes ? sourceEditado(id) : ajustesDeLaTanda(id),
  })
  // El Source editado en el paso 1 de un capítulo de la tanda, que no se guarda hasta «Subir todos»: de él sale el
  // tipo de la copia que se comprueba.
  // Its Tag too: the tracker's banned groups go by it, and the saved one isn't the one that will go up.
  function sourceEditado(id: number): Ajustes | undefined {
    const propios = conAjustes(ajustesPorId, targetId, camposDe.current, ajustesDeFields()).get(id)
    const generacion = episodeFieldsById.get(id)
    const generados = generacion?.fields
    const elegido = propios?.source ?? generados?.source
    // Without a Source ('': the server deduces none) or with another than the generated one. An episode whose fields
    // could not be generated says nothing: its own error is what has to be read.
    const source = generados && !generacion.blocked && !elegido ? '' : elegido !== generados?.source ? elegido : undefined
    // The Tag that will go up, even when it matches the generated one: a proposal saved earlier may hold another.
    const tag = propios?.tag ?? generados?.tag ?? undefined
    return source != null || tag !== undefined
      ? { ...(source != null ? { source } : {}), ...(tag !== undefined ? { tag } : {}) } : undefined
  }
  // Lo editado a mano para un elemento de la tanda, tal como lo aplica «Subir todas/todos»: lo de ese elemento (el
  // activo, lo que hay en `fields`), con el Título, que es de la serie, igual para todos.
  function ajustesDeLaTanda(id: number): Ajustes | undefined {
    const propios = conAjustes(ajustesPorId, targetId, camposDe.current, ajustesDeFields()).get(id)
    const title = sharedTitle ?? fields.title ?? propios?.title
    const idiomas = idiomasParaServidor(idiomasPorTemporada.get(id))
    const salida = { source: propios?.source, tag: propios?.tag, title, ...(idiomas ? { idiomas } : {}) }
    return salida.source != null || salida.tag != null || salida.title || salida.idiomas ? salida : undefined
  }
  // Los capítulos de una tanda: sus campos con lo editado y el Título común (lo mismo que guarda «Subir todos»).
  const nombresTanda = useNombresTanda({
    activo: step === 2 && batchIsEpisodes && batchPhase === 'idle',
    ids: batchQueue,
    camposDe: id => {
      const generado = episodeFieldsById.get(id)
      if (!generado || generado.blocked) return null
      const propios = conAjustes(ajustesPorId, targetId, camposDe.current, ajustesDeFields()).get(id)
      const title = sharedTitle || fields.title || propios?.title || undefined
      return {
        ...(generado.fields || {}),
        ...(propios?.source != null ? { source: propios.source } : {}),
        ...(propios?.provider != null ? { provider: propios.provider } : {}),
        ...(propios?.tag != null ? { tag: propios.tag } : {}),
        ...(title ? { title } : {}),
      }
    },
  })

  // Un único sitio donde cambia lo que se sube. Si es otra cosa que antes se
  // descarta todo lo que colgaba de lo anterior (ajustes, caché de
  // nomenclatura, comprobaciones de la tanda); si es lo mismo (volver al paso 0
  // y pulsar Continuar) se conserva lo cargado y editado.
  const elegirSeleccion = (nueva: Seleccion) => {
    setSelError(null)
    if (!mismaSeleccion(seleccion, nueva)) {
      setSeleccion(nueva)
      setOpcionesTracker({ anonimo: null, personalRelease: null })
      setAjustesPorId(new Map())
      setProveedorElegido(new Map())
      setEpisodeFieldsById(new Map())
      olvidarComprobacionesTanda()
      setBatchPhase('idle'); setBatchResults([])
      camposDe.current = null
      cargadoPara.current = null
      // Los destinos de entrada de lo elegido (ver destinosDeEntrada); de una tanda, los de cada uno.
      elegidosAMano.current = false  // what was ticked was for the earlier choice
      setTrackersElegidos(destinosDe(nueva))
    }
    setStep(1)
  }
  const destinosDe = (s: Seleccion) => (esTanda(s) ? null : trackersGuardados(s.objetivo, reglasDe(s.objetivo)))
    ?? destinosDeEntradaDeVarios((esTanda(s) ? s.ids : [s.objetivo]).map(reglasDe), principal, preselect?.tracker)
  // Another principal or key set in Ajustes after choosing: the starting trackers follow it, as a film's do, unless
  // they were ticked by hand, are what a partial queue left to upload, or it is already going up.
  const trackersVistos = useRef(trackersMirados)
  useEffect(() => {
    if (!needsSelection || mirandoNormas || trackersVistos.current === trackersMirados) return
    trackersVistos.current = trackersMirados
    if (seleccion && !elegidosAMano.current && !colaParcial.current && batchPhase === 'idle' && !uploading) setTrackersElegidos(destinosDe(seleccion))
    // eslint-disable-next-line react-hooks/exhaustive-deps -- only when another list of trackers has its rules read
  }, [needsSelection, mirandoNormas, trackersMirados])

  const confirmSeasonWhole = () => elegirSeleccion(seleccionUnica(item.id, true))

  const confirmEpisodeSelection = () => {
    if (episodeSelected.size === 0) { setSelError(t('Selecciona al menos un capítulo')); return }
    elegirSeleccion(seleccionCapitulos(episodes.filter(ep => episodeSelected.has(ep.id)).map(ep => ep.id)))
  }

  const confirmMultiSelection = () => {
    if (multiSelected.size === 0) { setSelError(t('Selecciona al menos una temporada')); return }
    elegirSeleccion(seleccionTemporadas(seasons.filter(s => multiSelected.has(s.id)).map(s => s.id)))
  }

  // Lo editado en `fields` ahora mismo, tal como se guarda por elemento.
  const ajustesDeFields = (): Ajustes => fieldAdjustments(fields)
  const bancarAjustes = (id: number | null) => {
    const dueno = camposDe.current
    const ajustes = ajustesDeFields()
    setAjustesPorId(prev => conAjustes(prev, id, dueno, ajustes))
  }

  // Cambiar de temporada o capítulo en el desplegable del paso 1: antes de
  // irse se apuntan los ajustes del que sale (solo ocupa `fields` hasta
  // entonces), si de verdad son suyos.
  const cambiarElemento = (id: number) => {
    if (targetId != null && targetId !== id) bancarAjustes(targetId)
    setSeleccion(prev => conObjetivo(prev, id))
  }

  // El Source y el Tag de la temporada que se está viendo, para todas las de la tanda: con 30 temporadas del mismo
  // origen no hay que entrar en cada una. Cada cual conserva su Proveedor, que sale de su nombre de fichero.
  const aplicarATodas = () => {
    editado.current = true
    const { source } = fields
    // Sin Tag se apunta como «Sin Tag» elegido a mano (""): sin apuntar, otra temporada recuperaría el de su plan.
    const tag = fields.tag ?? ''
    setAjustesPorId(prev => {
      const copia = new Map(prev)
      for (const id of seasonQueue) copia.set(id, { ...copia.get(id), source, tag })
      return copia
    })
  }
  // «Editar» en una fila del Resumen: al paso «Nombre y pistas» con ese elemento.
  const editarElemento = (id: number) => { cambiarElemento(id); setStep(1) }

  // "Ya existe una subida" precheck (ACTIVE_JOB_STATUSES /
  // _find_latest_job_for_item en upload_queue.py).
  const [existingJob, setExistingJob] = useState<UploadJob | null>(null)
  // The item the lookup last answered for: until it answers for the one in view, its job isn't known yet.
  const [existingJobFor, setExistingJobFor] = useState<number | null>(null)
  useEffect(() => {
    // Until it answers, nothing: the previous item's job isn't this one's.
    setExistingJob(null)
    if (targetId == null) return
    let alive = true
    const answer = (j: UploadJob | null) => { if (alive) { setExistingJob(j); setExistingJobFor(targetId) } }
    getExistingJobForItem(targetId).then(answer).catch(() => answer(null))
    return () => { alive = false }
  }, [targetId])
  // Every episode of a batch has its nomenclature (or its own failure): a global failure leaves none, and goes on nowhere.
  const precargaCompleta = cacheCubre(episodeQueue, episodeFieldsById)
  const existingJobActive = !!existingJob && ACTIVE_JOB_STATUSES.has(existingJob.status)
  // A live upload of the item stops Continuar: going on would save a nomenclature that upload still has to apply. Not
  // in a batch: the server skips that item (batches) and the rest goes on, so the item in view doesn't hold them up.
  // Nor before the lookup answers for this item: a quick Continuar would get past an upload not seen yet.
  const existingJobBlocking = (existingJobActive || (targetId != null && existingJobFor !== targetId)) && !esTanda(seleccion)

  // Shared by the single-target load and the multi-episode cache, so both
  // paths put exactly the same things on screen.
  const applyFieldsResponse = useCallback((
    resp: Awaited<ReturnType<typeof getNomenclatureFields>>,
    saved: Ajustes | undefined,
    id: number,
  ) => {
    camposDe.current = id
    if (resp.blocked) {
      setError(resp.error || t('No se puede generar la nomenclatura.'))
      setFields({})
      setInitialTag('')
      return
    }
    setError(null)
    const f = resp.fields || {}
    setDetectados(prev => new Map(prev).set(id, { source: f.source, provider: f.provider ?? prev.get(id)?.provider ?? null, tag: f.tag ?? null, title: f.title }))
    // Restore this item's own previously-edited values instead of falling back
    // to what the backend auto-detected.
    setFields({
      ...(resp.fields || {}),
      ...(saved?.source !== undefined && saved.source !== null ? { source: saved.source } : {}),
      ...(saved?.provider !== undefined && saved.provider !== null ? { provider: saved.provider } : {}),
      ...(saved?.tag != null ? { tag: saved.tag } : {}),
      ...(sharedTitle ? { title: sharedTitle } : saved?.title ? { title: saved.title } : {}),
    })
    setInitialTag(saved?.tag || resp.fields?.tag || 'EMUWAREZ')
    setTitleWarning(resp.title_warning ?? null)
    setTitleOptions(resp.title_options ?? [])
    setSourceWarning(resp.source_warning ?? null)
    setAudioWarning(resp.audio_warning ?? null)
    setSourceComparison(resp.source_comparison ?? null)
    setSourceMismatch(resp.source_mismatch_warning ?? null)
  }, [sharedTitle])

  // The current one, for loadFields: it keeps its identity per target, and the shared Título can change meanwhile.
  const aplicarCampos = useRef(applyFieldsResponse)
  aplicarCampos.current = applyFieldsResponse

  // --- Step 1: load nomenclature for the resolved target ---
  const loadFields = useCallback(async () => {
    const id = targetId
    if (id == null) return
    setLoading(true); setError(null)
    try {
      const [srcResp, prvResp, fieldsResp] = await Promise.all([
        getEmuSources(), getEmuProviders(), getNomenclatureFields(id),
      ])
      if (objetivoActual.current !== id) return
      setSources(srcResp.sources)
      setProviders(prvResp.providers)
      aplicarCampos.current(fieldsResp, ajustesPorId.get(id), id)
    } catch (e: unknown) {
      if (objetivoActual.current === id) setError(e instanceof Error ? e.message : t('Error cargando la nomenclatura'))
    } finally {
      if (objetivoActual.current === id) setLoading(false)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- ajustesPorId a propósito fuera (ver abajo)
  }, [targetId])   // NOT ajustesPorId: it changes on every switch, and
                   // depending on it would reload the fields on top of the
                   // edits it was just asked to restore.

  // Single target: load it. Multi-episode: the prefetch below owns it, so this
  // must not also fire and race with it.
  useEffect(() => {
    if (step === 1 && cargadoPara.current !== objetivo && !targetIsSeason && episodeQueue.length <= 1) loadFields()
  }, [step, objetivo, targetIsSeason, episodeQueue.length, loadFields])

  // Multi-episode: generate the nomenclature for every selected episode in one
  // pass, reporting which one it's on, and cache the results so switching
  // between them afterwards is instant.
  // Sube con «Reintentar»: vuelve a generar todos, también los que fallaron.
  const [intentoPrecarga, setIntentoPrecarga] = useState(0)
  useEffect(() => {
    if (step !== 1 || targetIsSeason || episodeQueue.length <= 1) return
    if (cacheCubre(episodeQueue, episodeFieldsById)) return
    let alive = true
    const run = async () => {
      setEpisodePrepping(true); setEpisodePrepIndex(0); setError(null)
      try {
        const [srcResp, prvResp] = await Promise.all([getEmuSources(), getEmuProviders()])
        if (!alive) return
        setSources(srcResp.sources)
        setProviders(prvResp.providers)
        // Lo que ya se generó bien se queda (ver reintentarNomenclatura).
        const cache = new Map(episodeFieldsById)
        for (let i = 0; i < episodeQueue.length; i++) {
          if (!alive) return
          if (cache.has(episodeQueue[i])) continue
          setEpisodePrepIndex(i)
          try {
            cache.set(episodeQueue[i], await getNomenclatureFields(episodeQueue[i]))
          } catch (e: unknown) {
            // One episode failing must not sink the rest — it surfaces as its
            // own blocked entry when the user lands on it.
            cache.set(episodeQueue[i], {
              fields: {}, torrent_name: '', internal_mkv_title: '',
              blocked: true,
              error: e instanceof Error ? e.message : t('Error generando la nomenclatura'),
            })
          }
        }
        if (!alive) return
        setEpisodeFieldsById(cache)
        const first = cache.get(episodeQueue[0])
        if (first) applyFieldsResponse(first, ajustesPorId.get(episodeQueue[0]), episodeQueue[0])
      } catch (e: unknown) {
        if (alive) setError(e instanceof Error ? e.message : t('Error cargando la nomenclatura'))
      } finally {
        if (alive) setEpisodePrepping(false)
      }
    }
    run()
    return () => { alive = false }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- se genera al entrar en el paso o cambiar la tanda, no con cada ajuste
  }, [step, targetIsSeason, episodeQueue, intentoPrecarga])

  // «Reintentar» del paso 1. Con varios capítulos, loadFields solo traería el que se ve: se repite la
  // precarga, sin los que fallaron, para que no quede guardado su fallo. Los buenos no se vuelven a pedir:
  // un fallo nuevo en uno de ellos lo dejaría bloqueado y sin sus ediciones.
  const reintentarNomenclatura = () => {
    if (episodeQueue.length <= 1) { void loadFields(); return }
    setEpisodeFieldsById(prev => new Map([...prev].filter(([, r]) => !r.blocked)))
    setIntentoPrecarga(n => n + 1)
  }

  // Switching between already-generated episodes reads the cache — no refetch.
  useEffect(() => {
    if (step !== 1 || targetIsSeason || targetId == null) return
    if (episodeQueue.length <= 1 || episodePrepping) return
    const cached = episodeFieldsById.get(targetId)
    if (cached) applyFieldsResponse(cached, ajustesPorId.get(targetId), targetId)
    // eslint-disable-next-line react-hooks/exhaustive-deps -- solo al cambiar de capítulo: lee la caché y los ajustes de ese momento
  }, [targetId, episodePrepping])

  // --- Step 1 (season target): build the pack plan, polling progress while
  // it's in flight (real work per episode — build_nomenclature_proposal()).
  // `proveedor`: el elegido a mano para salir de un plan bloqueado por
  // proveedores distintos; si no, el que ya se eligió para esta temporada.
  // `idiomas`: los recién confirmados, que el estado aún no tiene.
  // `tag`: the Tag just chosen ('' = «Sin Tag»): a tracker's banned groups go by it, so a blocked plan is asked again.
  const loadSeasonPlan = useCallback(async (proveedor?: string, idiomas?: IdiomasPorPosicion, tag?: string) => {
    if (targetId == null) return
    if (proveedor) elegirProveedor(targetId, proveedor)
    const yaElegido = proveedorElegido.has(targetId)
    const proveedorPedido = proveedor ?? proveedorParaServidor(proveedorElegido, targetId)
    // Lo ya elegido para esta temporada (al volver a ella desde el desplegable).
    const idiomasPedidos = idiomas ?? idiomasPorTemporada.get(targetId)
    // Asked again from this same season (a new Tag, provider or languages, or «Reintentar»): what is edited in
    // `fields` stays, not only what was banked.
    const deNuevo = camposDe.current === targetId
    const saved: Ajustes | undefined = deNuevo
      ? { ...ajustesPorId.get(targetId), ...fieldAdjustments(camposActuales.current), ...(tag !== undefined ? { tag } : {}) }
      : ajustesPorId.get(targetId)
    // The upload goes with the pack's Tag: the plan is judged with it too when it isn't the detected one, or when it
    // was chosen by hand (the detected one is the most common group: another episode's may be the refused one). Not on
    // the first visit, which has to find out the detected one (a banked Tag still goes to the checks and the upload).
    const conocido = detectados.get(targetId)
    const tagPedido = (deNuevo || conocido) && saved?.tag != null
      && (tagsElegidos.current.has(targetId) || saved.tag !== (conocido?.tag ?? '')) ? saved.tag : undefined
    const pedido = ++planPedido.current
    planTracker.current = trackerDelPack
    setSeasonPlanLoading(true); setSeasonPlanError(null)
    buildingPlanFor.current = targetId
    setSeasonProgress({ done: 0, total: 0, current_title: null })
    setSeasonTitlePreview(null)
    const pedirPlan = async () => {
      try { setSeasonProgress(await getSeasonPlanProgress(targetId)) } catch { /* fallo pasajero */ }
    }
    const dejarDeSeguirPlan = seguirProgreso(
      'plan-temporada-progreso', a => a.season_id === targetId, pedirPlan, 400)
    try {
      const [plan, srcResp, prvResp] = await Promise.all([
        // Con las normas del primero de los destinos que lo admite: un pack que solo admite otro tracker no se bloquea
        // por las de eMuwarez.
        previewSeasonPack(targetId, proveedorPedido, idiomasParaServidor(idiomasPedidos),
          trackerDelPack, tagPedido),
        getEmuSources(), getEmuProviders(),
      ])
      if (pedido !== planPedido.current) return
      tagDelPlan.current = tagPedido
      setSeasonPlan(plan)
      // Con un proveedor pedido el plan trae ese: se queda el de la primera carga (ninguno si hubo conflicto).
      const sinPedir = proveedorPedido === undefined
      const conflicto = !!plan.provider_conflict?.length
      setDetectados(prev => new Map(prev).set(targetId, {
        source: plan.source, title: plan.series_title,
        // With a Tag asked for, the plan brings that one: the detected one is still the first load's.
        tag: tagPedido === undefined ? plan.release_tag ?? null : prev.get(targetId)?.tag,
        provider: sinPedir ? (conflicto ? undefined : plan.provider ?? null) : prev.get(targetId)?.provider,
        detalleProveedor: sinPedir ? plan.provider_source_detail : prev.get(targetId)?.detalleProveedor,
      }))
      setSources(srcResp.sources)
      setProviders(prvResp.providers)
      // Source/Proveedor/Tag now editable (same dropdowns a movie/episode
      // shows) — seed `fields` from the pack's own resolved values so
      // setField('source'|'provider'|'tag', ...) below works the same way.
      // `season_episode` deliberately left unset (a season pack has no
      // single SxxExx, unlike one episode).
      // Multi-season: restore this season's own previously-edited Source/
      // Proveedor/Tag (if the user already visited it via the dropdown and
      // changed something) instead of always falling back to the plan's own
      // auto-detected values.
      camposDe.current = targetId
      setFields({
        title: sharedTitle ?? saved?.title ?? plan.series_title ?? undefined,
        year: plan.year != null ? String(plan.year) : undefined,
        resolution: plan.resolution ?? undefined,
        source: saved?.source ?? plan.source ?? undefined,
        // El elegido a mano; si no, el que decide el servidor (nunca el
        // detectado de una visita anterior, que ya no tiene por qué valer).
        provider: proveedor ?? (yaElegido ? proveedorElegido.get(targetId) : plan.provider) ?? undefined,
        video_codec: plan.video_codec ?? undefined,
        dynamic_range: plan.dynamic_range ?? undefined,
        audio_summary: plan.audio_summary ?? undefined,
        subs: plan.subtitle_summary ?? undefined,
        tag: saved?.tag ?? plan.release_tag ?? undefined,
      })
      setInitialTag(saved?.tag || plan.release_tag || 'EMUWAREZ')
      setSourceComparison(plan.source_comparison ?? null)
      setSourceMismatch(plan.source_mismatch_warning ?? null)
      setAudioWarning(null)
      // Lo que el servidor aplicó de verdad: lo que no era una opción válida se cae.
      setIdiomasPorTemporada(prev => new Map(prev).set(targetId, idiomasDelServidor(plan.idiomas_audio)))
      // 'cancelled' isn't a failure: the user closed the wizard mid-build and
      // the server stopped. Showing it as an error would flash a red message
      // over a modal that's already going away.
      if (plan.status !== 'valid' && plan.status !== 'cancelled') {
        setSeasonPlanError(plan.errors.join(' '))
      }
    } catch (e: unknown) {
      if (pedido !== planPedido.current) return
      setSeasonPlan(null)
      setSeasonPlanError(e instanceof Error ? e.message : t('Error preparando la temporada'))
    } finally {
      dejarDeSeguirPlan()
      if (pedido === planPedido.current) {
        buildingPlanFor.current = null
        setSeasonPlanLoading(false)
      }
    }
  }, [targetId, ajustesPorId, proveedorElegido, idiomasPorTemporada, sharedTitle, trackerDelPack, detectados])

  // Closing the wizard while a season plan is being built has to stop the
  // server too: it runs one real nomenclature proposal per episode, so a 24
  // episode season kept the CPU busy long after the modal was gone. Wraps
  // EVERY exit (the ✕, the overlay click, Cancelar) — they all called onClose
  // directly before.
  const onClose = useCallback(() => {
    const seasonId = buildingPlanFor.current
    if (seasonId != null) {
      buildingPlanFor.current = null
      void cancelSeasonPackPreview(seasonId)
    }
    onCloseProp()
  }, [onCloseProp])
  // Lo que cierra el Modal (✕, Escape, clic fuera): no mientras se encola, que
  // el bucle seguiría sin que se viera el resultado ni se fuera a Subidas.
  const ocupado = uploading || batchPhase === 'processing'
  // Algo del formulario tocado a mano: un clic fuera o Escape lo perdería todo, así que antes se pregunta.
  const editado = useRef(false)
  const [confirmandoCierre, setConfirmandoCierre] = useState(false)
  const cerrarModal = () => {
    if (ocupado) return
    if (editado.current && batchPhase !== 'done') setConfirmandoCierre(true)
    else onClose()
  }
  // «Cerrar y descartar» means it: the saved draft goes too, so reopening starts from the template again.
  const descartarYCerrar = () => {
    if (targetId != null && !esTandaAhora.current) olvidarBorrador(targetId)  // a batch owns no draft: an item's stays
    borradorDe.current = null
    onClose()
  }
  // Lo que la sesión necesita saber de este asistente (utils/asistenteSesion.ts).
  const estadoParaLaSesion = () => ({
    cambios: (editado.current || escritoEnResumen.current) && batchPhase !== 'done', ocupado, terminado: batchPhase === 'done',
  })
  // Desmontado sin cerrarse (se dejó por otra subida): el plan a medias tampoco sigue en el servidor.
  useEffect(() => () => {
    if (buildingPlanFor.current != null) void cancelSeasonPackPreview(buildingPlanFor.current)
  }, [])

  useEffect(() => {
    if (step === 1 && cargadoPara.current !== objetivo && targetIsSeason) loadSeasonPlan()
  }, [step, objetivo, targetIsSeason, loadSeasonPlan])
  // A plan refused by one tracker's rules (a banned Tag) is asked again when the pack goes to another one.
  const planRechazado = !!seasonPlan && seasonPlan.status !== 'valid' && seasonPlan.status !== 'cancelled'
  useEffect(() => {
    if (step !== 1 || !targetIsSeason || !planRechazado || seasonPlanLoading || mirandoNormas) return
    if (planTracker.current !== trackerDelPack) void loadSeasonPlan()
  }, [step, targetIsSeason, planRechazado, seasonPlanLoading, mirandoNormas, trackerDelPack, loadSeasonPlan])

  // Reset all per-target state (both single-file and season) whenever the
  // resolved target changes — a different item means unrelated data.
  useEffect(() => {
    setMiReport(null); setMiError(null); setMiLoading(false); setPestana('nomenclatura')
    // Otro contenido, otras pistas: las ediciones a mano no se arrastran, que
    // haría que un capítulo heredara los nombres que escribiste para el
    // anterior sin decírtelo.
    setRemuxPreview(null); setRemuxError(null); setRemuxEdits({}); setRemuxLoading(false)
    setSeasonPlan(null); setSeasonPlanError(null)
    // Nor the previous item's name: until this one's arrives, «Continuar» waits.
    setPreview(null)
  }, [targetId])

  // Nor the description: one episode's notes aren't the next one's. What was written before for this one, yes. Also
  // when the selection turns into a batch on the same target (no draft: a batch owns none) or back into that item.
  const resumenDe = useRef<number | null | undefined>(undefined)
  useEffect(() => {
    const otro = resumenDe.current !== targetId
    resumenDe.current = targetId
    const borrador = targetId != null && !tanda ? leerBorrador(targetId) : null
    borradorDe.current = borrador ? targetId : null
    trackersTocados.current = valenGuardados(borrador)
    colaParcial.current = !!borrador?.pendientes && trackersTocados.current
    // A restored draft is still only in this tab: closing it warns.
    escritoEnResumen.current = !!borrador
    // A batch keeps what was typed for it, except on another target, which starts from the template as always.
    if (tanda && !otro) return
    setDescripcion(borrador?.descripcion ?? plantilla.current); setDescripcionPorTracker(borrador?.descripcionPorTracker ?? {})
    setSignedDescriptions(borrador ? borrador.signedDescriptions ?? [] : templateSigned.current ? [''] : [])
    setTrailer(borrador?.trailer ?? '')
    // A film or an episode opened alone: the trackers ticked last time, even before (or without) the eligibility
    // answer, which then drops those it no longer admits. A season or episode picked in step 0 gets them on picking.
    if (!needsSelection && trackersTocados.current && borrador?.trackers) setTrackersElegidos(borrador.trackers)
    // eslint-disable-next-line react-hooks/exhaustive-deps -- read once per target; a request's tracker doesn't change
  }, [targetId, tanda, needsSelection, setTrackersElegidos])

  const detalles = useDetallesTemporada({
    targetId, targetIsSeason, objetivoActual, versionDatosPack, fields, proveedorElegido, idiomasPorTemporada,
    pistasAbiertas: pestana === 'pistas',
  })

  // Abrir una pestaña pide lo que aún no tiene: MediaInfo y las pistas se leen del fichero (o de cada capítulo del
  // pack), que puede tardar. Si ya están cargados, o cargando, no se repite; si fallaron, volver a la pestaña reintenta.
  const elegirPestana = (p: PestanaArchivo) => {
    setPestana(p)
    if (p === 'mediainfo') {
      if (targetIsSeason) { if (!detalles.seasonMi && !detalles.seasonMiLoading) detalles.loadSeasonMi() }
      else if (!miReport && !miLoading) void runMediaInfo()
    } else if (p === 'pistas') {
      if (targetIsSeason) { if (!detalles.seasonRemux && !detalles.seasonRemuxLoading) detalles.loadSeasonRemux() }
      else if (!remuxPreview && !remuxLoading) void runTrackRemux()
    }
  }

  // Auto-detect the provider via TMDB when Source is WEB-DL and none was
  // detected from the filename. Debounced 500ms and fired at most once per
  // resolved target, so clicking "Subir" never triggers a burst of TMDB calls.
  useEffect(() => {
    if (targetIsSeason) return
    if (targetId == null || loading) return
    if (!PROVIDER_SOURCES.has(fields.source || '')) return
    if (fields.provider) return                       // already have one
    if (detectedTargetRef.current === targetId) return // already tried this item
    const timer = setTimeout(async () => {
      detectedTargetRef.current = targetId            // lock before the call
      setDetectingProvider(true)
      try {
        const res = await suggestProvider(targetId)
        // Como setField('provider', …, false) fuera de una temporada, sin depender de él: se recrea en cada pintado.
        if (res.suggested) {
          // Aunque ya se vea otro capítulo: al volver a este, «restaurar» lo ofrece.
          setDetectados(prev => new Map(prev).set(targetId, { ...prev.get(targetId), provider: res.suggested }))
          // Si mientras tanto se eligió uno a mano, se queda ese.
          if (objetivoActual.current === targetId) setFields(prev => (prev.provider ? prev : { ...prev, provider: res.suggested }))
        }
      } catch { /* non-blocking — leave "Sin provider" */ }
      finally { setDetectingProvider(false) }
    }, 500)
    return () => clearTimeout(timer)
  }, [targetId, targetIsSeason, loading, fields.source, fields.provider])

  const runMediaInfo = async () => {
    const id = targetId
    if (id == null) return
    setMiLoading(true); setMiError(null); setMiReport(null)
    try {
      const r = await getMediaInfoReport(id)
      if (objetivoActual.current === id) setMiReport(r)
    } catch (e: unknown) {
      if (objetivoActual.current === id) setMiError(e instanceof Error ? e.message : t('Error ejecutando MediaInfo'))
    } finally {
      if (objetivoActual.current === id) setMiLoading(false)
    }
  }

  const runTrackRemux = useCallback(async () => {
    const id = targetId
    if (id == null) return
    setRemuxLoading(true); setRemuxError(null); setRemuxEdits({})
    try {
      const r = await previewTrackRemux(id)
      if (objetivoActual.current === id) setRemuxPreview(r)
    } catch (e: unknown) {
      if (objetivoActual.current === id) {
        setRemuxPreview(null)
        setRemuxError(e instanceof Error ? e.message : t('Error calculando el remux de pistas'))
      }
    } finally {
      if (objetivoActual.current === id) setRemuxLoading(false)
    }
  }, [targetId])

  // Prefetch the track remux plan IN PARALLEL with the nomenclature fields
  // (reading a real .mkv's tracks — mkvmerge -J — can be slow over a remote
  // mount) so it's usually already loaded (or well underway) by the time the
  // user opens "Ver Pistas", instead of only starting the read on click.
  useEffect(() => {
    if (step === 1 && cargadoPara.current !== objetivo && !targetIsSeason) runTrackRemux()
  }, [step, objetivo, targetIsSeason, runTrackRemux])

  // Después de los efectos de carga, para que aún vean lo cargado antes.
  useEffect(() => { if (step === 1) cargadoPara.current = objetivo }, [step, objetivo])

  // Lo que el usuario haya escrito a mano en la tabla. No hace falta filtrarlo
  // por el modo: la columna solo es editable si el modo renombra, y el
  // servidor descarta las ediciones igualmente cuando no
  // (mkv_remux.py::apply_remux), que es lo que cubre el caso de cambiar el
  // ajuste con un trabajo ya encolado.
  const edicionesFinales = (): Record<number, TrackRemuxOverride> => remuxEdits

  const setRemuxEdit = (trackId: number, patch: TrackRemuxOverride) => {
    editado.current = true
    setRemuxEdits(prev => ({ ...prev, [trackId]: { ...prev[trackId], ...patch } }))
  }

  // Idioma de una pista de audio sin idioma: cuenta para el nombre del release
  // (se pide el audio de nuevo) y para el nombre y la etiqueta de la pista.
  const elegirIdioma = async (trackId: number, code: string) => {
    const id = targetId
    if (id == null) return
    editado.current = true
    setRecalculandoIdioma(true)
    const previas = edicionesActuales.current
    const nuevas = { ...previas, [trackId]: { ...previas[trackId], language: code || undefined } }
    edicionesActuales.current = nuevas
    setRemuxEdits(nuevas)
    // Solo vale la respuesta de la última elección: una anterior que llegue tarde no la pisa.
    const version = ++versionIdioma.current
    try {
      const [campos, plan] = await Promise.all([
        getNomenclatureFields(id, idiomasDePistas(remuxPreview?.tracks, nuevas)),
        applyTrackRemux(id, { dryRun: true, overrides: nuevas }),
      ])
      if (objetivoActual.current !== id || version !== versionIdioma.current) return
      // La vista previa vieja tiene el audio de antes: se quita y «Continuar» (que la exige)
      // espera a la que salga con los campos nuevos.
      setPreview(null)
      setFields(prev => ({ ...prev, audio_summary: campos.fields?.audio_summary }))
      setAudioWarning(campos.audio_warning ?? null)
      setRemuxPreview(plan)
      idiomasConfirmados.current = Object.fromEntries(
        Object.entries(nuevas).map(([pista, ed]) => [Number(pista), ed?.language]))
    } catch {
      // Sin recálculo, el nombre no lleva esos idiomas: todas las pistas vuelven a los del último
      // recálculo bueno (las demás ediciones de la tabla se quedan), para que el remux no aplique
      // un idioma que el nombre no dice. Solo si nadie ha elegido otra cosa después.
      if (objetivoActual.current !== id || version !== versionIdioma.current) return
      const revertidas = { ...edicionesActuales.current }
      for (const pista of Object.keys(revertidas).map(Number)) {
        const ed = { ...revertidas[pista], language: idiomasConfirmados.current[pista] }
        if (ed.language === undefined) delete ed.language
        if (Object.keys(ed).length) revertidas[pista] = ed
        else delete revertidas[pista]
      }
      edicionesActuales.current = revertidas
      setRemuxEdits(revertidas)
      setAudioWarning(t('No se pudo recalcular el nombre con ese idioma; la pista sigue sin idioma. Vuelve a elegirlo.'))
    } finally {
      // Solo la última elección apaga la espera; una anterior que acabe antes no la quita.
      if (version === versionIdioma.current) setRecalculandoIdioma(false)
    }
  }

  // Pack: idioma de una pista de audio sin idioma, para los capítulos donde
  // no lo dice (una elección por posición). Mismas reglas que elegirIdioma: Continuar espera al
  // recálculo, solo vale la última respuesta, y si falla vuelve a lo último que
  // se recalculó bien. A la cola solo viaja lo confirmado (idiomasPorTemporada).
  const elegirIdiomaPack = async (posicion: number, codigo: string) => {
    const id = targetId
    if (id == null) return
    editado.current = true
    const base = idiomasPackEnVuelo ?? idiomasPorTemporada.get(id) ?? SIN_IDIOMAS
    const nuevas = conIdioma(base, posicion, codigo)
    setIdiomasPackEnVuelo(nuevas)
    setRecalculandoIdioma(true)
    const version = ++versionIdioma.current
    try {
      const r = await getSeasonPackAudio(id, nuevas)
      if (objetivoActual.current !== id || version !== versionIdioma.current) return
      setIdiomasPorTemporada(prev => new Map(prev).set(id, idiomasDelServidor(r.idiomas_audio)))
      setFields(prev => ({ ...prev, audio_summary: r.audio_summary ?? undefined }))
      setSeasonPlan(prev => prev && {
        ...prev, audio_summary: r.audio_summary, custom: r.custom,
        audio_warning: r.audio_warning, pistas_sin_idioma: r.pistas_sin_idioma,
      })
      setAudioWarning(null)
      detalles.olvidarPorIdioma()
      // Un plan bloqueado puede dejar de estarlo con el idioma (la norma del castellano lo cuenta): se vuelve a pedir.
      if (seasonPlan?.status !== 'valid') void loadSeasonPlan(undefined, idiomasDelServidor(r.idiomas_audio), camposActuales.current.tag ?? '')
    } catch {
      if (objetivoActual.current !== id || version !== versionIdioma.current) return
      setAudioWarning(t('No se pudo recalcular el nombre con ese idioma; se queda lo que había. Vuelve a elegirlo.'))
    } finally {
      // Solo la última elección apaga la espera y suelta lo que estaba en vuelo
      // (si falló, el selector vuelve a lo confirmado).
      if (version === versionIdioma.current) {
        setIdiomasPackEnVuelo(null)
        setRecalculandoIdioma(false)
      }
    }
  }

  // Debounced live preview of the final torrent name + internal title.
  useEffect(() => {
    if (targetIsSeason) return
    if (targetId == null || !Object.keys(fields).length) return
    // Una respuesta lenta de lo editado antes no pisa la de ahora.
    let vigente = true
    const timer = setTimeout(async () => {
      try {
        const r = await previewNomenclatureFields(targetId, fields, false)
        if (vigente) setPreview(r)
      } catch { /* non-blocking */ }
    }, 400)
    return () => { vigente = false; clearTimeout(timer) }
  }, [targetId, targetIsSeason, fields])

  // Season target: same debounced live recompute, but cheap (no disk/DB
  // work — just the title string, given the pack's own already-loaded base
  // values plus whatever Source/Proveedor/Tag the user is editing).
  useEffect(() => {
    if (!targetIsSeason) return
    if (targetId == null || !Object.keys(fields).length) return
    // '' = recalculando o sin título: nunca se enseña el de antes de editar.
    let vigente = true
    setSeasonTitlePreview('')
    const timer = setTimeout(async () => {
      try {
        const r = await previewSeasonPackFields(targetId, {
          title: fields.title, year: fields.year ? Number(fields.year) : null,
          // seasonPlan?.season_number, NOT item.season_number — a season
          // opened from its series' own ficha (single or multi-season
          // picker) has `item` = the series, which has no season_number of
          // its own. Using it unconditionally silently dropped the "Sxx"
          // from the live-recomputed title in that case (regression: made
          // the title look like it was for the whole series).
          season_number: seasonPlan?.season_number ?? null,
          resolution: fields.resolution, source: fields.source, provider: fields.provider,
          video_codec: fields.video_codec, dynamic_range: fields.dynamic_range,
          audio_summary: fields.audio_summary, subtitle_summary: fields.subs, tag: fields.tag,
          // El CUSTOM lo decide el plan comparando capítulos; editar
          // Source/Proveedor/Tag no lo cambia, pero hay que reenviarlo o el
          // título recalculado lo perdería.
          custom: seasonPlan?.custom ?? false,
        })
        if (vigente) setSeasonTitlePreview(r.torrent_name)
      } catch { /* non-blocking */ }
    }, 400)
    return () => { vigente = false; clearTimeout(timer) }
  }, [targetId, targetIsSeason, fields, seasonPlan?.season_number, seasonPlan?.custom])

  const setField = (key: string, value: string | null, deUsuario = true) => {
    if (deUsuario) editado.current = true
    // Título is a property of the SERIES, so it is shared by every item in a
    // multi-episode or multi-season batch: picking it on episode 5 has to show
    // up on episode 1 too, and go up with all of them. Everything else
    // (Source, Proveedor, Tag) belongs to the individual file.
    if (key === 'title') setSharedTitle(value)
    if (targetIsSeason && targetId != null) {
      if (key === 'provider') elegirProveedor(targetId, value)
    }
    setFields(prev => {
      const updated = { ...prev, [key]: value }
      // En un pack el Source solo cambia su nombre: el proveedor de los capítulos se queda.
      if (key === 'source' && !targetIsSeason && !PROVIDER_SOURCES.has(value || '')) updated.provider = null
      return updated
    })
    if (key === 'tag' && targetIsSeason && targetId != null && deUsuario) tagsElegidos.current.add(targetId)
    // A blocked pack can stop being so with another Tag (a group the tracker refuses): the plan is asked again with it.
    if (key === 'tag' && targetIsSeason && seasonPlan && seasonPlan.status !== 'valid' && !seasonPlanLoading) {
      void loadSeasonPlan(undefined, undefined, value ?? '')
    }
  }

  // «Restaurar» bajo un campo: como elegir el detectado a mano, salvo el Proveedor de un pack, que deja de ir como elegido.
  const restaurar = (key: 'source' | 'provider' | 'tag' | 'title') => {
    setField(key, detectado?.[key] ?? null)
    if (key === 'provider' && targetIsSeason && targetId != null) {
      setProveedorElegido(prev => { const sin = new Map(prev); sin.delete(targetId); return sin })
    }
  }

  const sourceRequiresProvider = PROVIDER_SOURCES.has(fields.source || '')
  // Se oculta en cuanto Source ya dice lo mismo que MediaInfo.
  const avisoSource = avisoSourceVisible(sourceMismatch, fields.source)

  // Entering step 2 only stores the edited fields and runs the read-only
  // checks. It does NOT apply the nomenclature nor create an upload job — a job
  // must only appear in "Subidas" once the user actually uploads.
  // The latest runChecks: after an await, the trackers ticked may no longer be those of the render that called.
  const comprobarAhora = useRef<(source?: string) => Promise<void>>(async () => {})
  const goToUpload = async () => {
    if (targetId == null) return
    setPreparing(true); setUploadMsg(null)
    // saveNomenclatureFields persists into nomenclature_proposals, keyed by
    // a single library item — a season pack has no proposal row of its own
    // (source/provider/tag edits there flow through queueUpload's own
    // seasonOverrides param instead, applied uniformly across episodes).
    // A batch doesn't save here: «Subir todos» sends each episode's fields, and only for the ones it doesn't skip
    // (one with a live upload keeps the nomenclature that upload has to apply).
    if (!targetIsSeason && !esTanda(seleccion)) {
      try { await saveNomenclatureFields(targetId, fields) } catch { /* non-blocking */ }
    }
    // Tanda: persist whichever item is still active when leaving step 1 —
    // "Subir todas" reads every OTHER item's edits from this same cache, but
    // the active one's latest edits only ever live in `fields`.
    if (esTanda(seleccion)) bancarAjustes(targetId)
    setPreparing(false)
    setStep(2)
    setBatchPhase('idle'); setBatchResults([])
    // "Subir todos" runs its own per-item checks — no single-target check to
    // kick off here.
    if (!esTanda(seleccion)) void comprobarAhora.current()
  }

  const tagActual = (fields.tag ?? '').trim().toLowerCase()
  const enGrupo = (lista: string[]) => !!tagActual && lista.some(g => g.trim().toLowerCase() === tagActual)
  // Lo que dice el grupo en cada tracker elegido; null si no coinciden (entonces cada subida lleva la del suyo).
  const marcaDelGrupo = (cual: 'anonimos' | 'personal_release') => {
    const deEmu = cual === 'anonimos' ? gruposAnonimos : gruposPersonalRelease
    const valores = new Set(trackersElegidos.map(id => enGrupo(marcasPorTracker[id]?.[cual] ?? deEmu)))
    return valores.size > 1 ? null : valores.size ? [...valores][0] : enGrupo(deEmu)
  }
  const anonimoDelGrupo = marcaDelGrupo('anonimos')
  const personalReleaseDelGrupo = marcaDelGrupo('personal_release')
  // Sin tocar y sin coincidir, la casilla sale a medias (indeterminate).
  const marcasMixtas = { anonimo: anonimoDelGrupo === null, personalRelease: personalReleaseDelGrupo === null }
  const anonimoMarcado = opcionesTracker.anonimo ?? !!anonimoDelGrupo
  const personalReleaseMarcado = opcionesTracker.personalRelease ?? !!personalReleaseDelGrupo
  const elegirAnonimo = (v: boolean) => setOpcionesTracker(o => ({ ...o, anonimo: v }))
  const elegirPersonalRelease = (v: boolean) => setOpcionesTracker(o => ({ ...o, personalRelease: v }))

  // Un pack no guarda sus campos antes de comprobar: si su Source no es el del plan, se le pasa, porque de él sale el
  // tipo de la copia.
  const runChecks = (source = fields.source) => {
    const idiomas = idiomasElegidos()
    const tag = targetIsSeason ? tagDelPack() : undefined
    // Left at «— Seleccionar —» (null: not detected; undefined: the fields aren't there) it goes too, for any upload.
    const sinSource = source !== undefined && !source
    const ajustes = { ...(sinSource ? { source: '' } : targetIsSeason && source && source !== seasonPlan?.source ? { source } : {}),
      // The pack's Tag and Título, as the upload sends them: the tracker's banned groups go by the Tag.
      ...(tag !== undefined ? { tag } : {}),
      ...(targetIsSeason && fields.title && fields.title !== seasonPlan?.series_title ? { title: fields.title } : {}),
      ...(idiomas ? { idiomas } : {}) }
    return comprobar(Object.keys(ajustes).length ? ajustes : undefined)
  }
  comprobarAhora.current = runChecks
  // A pack's Tag for the checks: the chosen one when it isn't the plan's, was chosen by hand or the plan was asked with
  // one, so an unchanged pack reuses the plan from step 1.
  const tagDelPack = (): string | undefined => {
    const elegido = fields.tag ?? ''
    return tagDelPlan.current !== undefined || (targetId != null && tagsElegidos.current.has(targetId))
      || elegido !== (seasonPlan?.release_tag ?? '') ? elegido : undefined
  }
  // Los idiomas elegidos para las pistas de audio sin idioma, por posición: los del pack o los de «Ver pistas».
  const idiomasElegidos = () => targetIsSeason
    ? idiomasParaServidor(targetId == null ? undefined : idiomasPorTemporada.get(targetId))
    : idiomasDePistas(remuxPreview?.tracks, remuxEdits)

  // El tipo elegido en el Resumen cuando no se sabe: es el Source, el mismo que el del paso 1 (y el del nombre).
  const elegirTipo = async (source: string) => {
    if (targetId == null) return
    setField('source', source)
    if (!targetIsSeason) {
      const nuevos = { ...fields, source, ...(PROVIDER_SOURCES.has(source) ? {} : { provider: null }) }
      try { await saveNomenclatureFields(targetId, nuevos) } catch { /* «Subir» lo vuelve a guardar */ }
      setTipoGuardado(n => n + 1)
    }
    await comprobarAhora.current(source)
  }

  // Las de cada tracker para este elemento, cuando hay dónde elegir (con eMuwarez solo, bastan las comprobaciones): se piden al llegar al paso 2 de una subida suelta, y otra vez al
  // cambiar el tipo en el Resumen (N.O.B.S y Milnueve no tienen todos los de eMuwarez).
  const [tipoGuardado, setTipoGuardado] = useState(0)
  const conReglas = hayOtros ? trackersParaSubir.map(d => d.id).join(',') : ''
  const packSource = targetIsSeason ? fields.source || undefined : undefined
  useEffect(() => {
    setReglas(new Map())
    if (step !== 2 || targetId == null || esTanda(seleccion) || !conReglas) return
    let vigente = true
    for (const tracker of conReglas.split(',')) {
      // A pack doesn't save its Tag or Source before uploading, so the rules need the wizard values.
      fetchReglasTracker(targetId, tracker, idiomasElegidos(), targetIsSeason ? fields.tag ?? '' : undefined, packSource)
        .then(r => { if (vigente) setReglas(m => new Map(m).set(tracker, r)) })
        // Without an answer nothing is known: that tracker stays blocked, saying so, until «Volver a comprobar».
        .catch(() => { if (vigente) setReglas(m => new Map(m).set(tracker, {
          tracker, permitido: false, motivo: t('No se pudieron leer sus normas: vuelve a comprobar.'), variante: null })) })
    }
    return () => { vigente = false }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [step, targetId, conReglas, tipoGuardado, packSource, lecturaDeReglas])
  // If the trackers ticked change, the checks run again: with the first one's rules and a connection
  // check for each one now ticked.
  const destinosComprobados = useRef(destinosIds)
  useEffect(() => {
    if (destinosComprobados.current === destinosIds) return
    destinosComprobados.current = destinosIds
    // With none ticked nothing can go up (canUpload): no tracker is asked.
    if (step === 2 && !esTanda(seleccion) && destinosIds) void runChecks()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [destinosIds])

  // Cada tracker elegido tiene que admitirlo por sus normas: las comprobaciones solo miran las del primero.
  const canUpload = !!checks?.ready && destinos.length > 0 && !trailerInvalid && !mirandoNormas
    && (!hayOtros || destinos.every(d => reglas.get(d.id)?.permitido === true))
  // Queues the upload and hands off to Subidas immediately — nomenclature
  // rename, track remux, and the actual Uploadrr start all run server-side
  // afterwards (services/upload_queue.py), against the SAME job the user
  // lands on, with a grace period the user can still cancel from there.
  // `confirmada`: el tracker para el que ya se dijo «Ya lo he comprobado»; `confirmadoJobId`, the attempt it was about.
  const doUpload = async (confirmada?: string, confirmadoJobId?: number | null, confirmadoYaSubido = false) => {
    if (targetId == null || !canUpload) return
    setUploading(true); setUploadMsg(null); setIncierta(null)
    // Los ya encolados, si uno posterior falla, salen de la elección: reintentar sube solo a los que faltan (volver
    // a eMuwarez lo bloquearía la subida que ya tiene en cola, y el que faltaba no se intentaría).
    const encolados: { id: string; nombre: string }[] = []
    const yaEnCola = () => {
      if (!encolados.length) return ''
      // The draft keeps what is still to upload, not the usual ones (the queued tracker would be refused again).
      tocarBorrador(); trackersTocados.current = true; colaParcial.current = true
      setTrackersElegidos(prev => prev.filter(x => !encolados.some(e => e.id === x)))
      // Si queda un solo destino con descripción propia, pasa a ser la común: con uno solo es la que se enseña y se sube.
      const quedan = destinos.filter(d => !encolados.some(e => e.id === d.id))
      const propia = quedan.length === 1 ? descripcionPorTracker[quedan[0].id] : undefined
      if (propia !== undefined) {
        markSigned('', signedDescriptions.includes(quedan[0].id))
        setDescripcion(propia); descripcionPropia(quedan[0].id, false)
      }
      return ` ${t('Ya en cola: {list}; «Subir» reintenta solo lo que falta.', { list: encolados.map(e => e.nombre).join(', ') })}`
    }
    // Como en la tanda: una petición de otra temporada o capítulo no queda enlazada.
    const fila = [item, ...seasons, ...episodes].find(x => x.id === targetId)
    const peticion = !fila || peticionCubre(preselect, fila) ? requestId : undefined
    try {
      // A pack has no proposal of its own (its edits travel in ajustesDeTemporada); saving one for the season row
      // left a stray proposal that the tracker rules then read as the season's.
      if (!targetIsSeason) await saveNomenclatureFields(targetId, fields)
      const remuxSnapshot = remuxPreview
        ? { ordered_tracks: mergeRemuxTracks(remuxPreview, edicionesFinales()) }
        : null
      // Una subida por tracker, en el orden de la lista (el principal primero): el servidor hace esperar cada una a la
      // anterior del mismo contenido y reutiliza su fichero, así que los torrents tienen las mismas piezas.
      for (const { id: tracker, nombre } of destinos) {
        const r = await queueUpload(
          targetId, edicionesFinales(), checks, remuxSnapshot,
          targetIsSeason
            ? ajustesDeTemporada(
                { source: fields.source, tag: fields.tag, title: fields.title }, proveedorElegido, targetId,
                idiomasPorTemporada.get(targetId))
            : undefined,
          peticion,
          undefined,
          withSignature(signedDescriptions.includes(destinos.length > 1 && tracker in descripcionPorTracker ? tracker : '')),
          tracker,
          descripcionDe(tracker),
          tracker === confirmada,
          trailerId ?? undefined,
          tracker === confirmada ? confirmadoJobId : undefined,
          tracker === confirmada && confirmadoYaSubido,
        )
        if (r.status === 'incierta') {
          setUploadMsg(`✗ ${r.errors.join(' ')}${yaEnCola()}`)
          setIncierta({ id: tracker, nombre, titulo: fila?.title ?? item.title,
            targetId, destinos: idsDe(destinos.filter(d => !encolados.some(e => e.id === d.id))),
            yaSubido: !!r.ya_subido, reenviable: !!r.puede_reenviar_qbit, jobId: r.incierta_job_id ?? null })
          return
        }
        if (r.status !== 'queued' || !r.job?.id) {
          setUploadMsg(`✗ ${t('No se pudo encolar la subida a {tracker} (estado: {status}).', { tracker: nombre, status: r.status })} ${(r.errors || []).join(' ')}${yaEnCola()}`)
          return
        }
        encolados.push({ id: tracker, nombre })
      }
      // Queued: the next opening starts afresh.
      olvidarBorrador(targetId)
      borradorDe.current = null
      onDone?.()
      onNavigate?.('uploads')
      onClose()
    } catch (e: unknown) {
      setUploadMsg(`✗ ${e instanceof Error ? e.message : t('Error encolando la subida')}${yaEnCola()}`)
    } finally {
      setUploading(false)
    }
  }

  // «Subir todas»: la tanda entera va al servidor en una petición (POST /uploads/tanda), que la encola aunque se deje
  // esta pantalla o se recargue la pestaña. `fallos`: lo que no se manda, con su motivo. Lo que un tracker no admite lo
  // salta el servidor, y dice por qué.
  const encolarTanda = async (
    cola: readonly number[], tituloDe: (id: number) => string, elementos: ElementoTanda[], fallos: Map<number, string>,
  ) => {
    let respuesta: LoteEncolado | null = null
    if (elementos.length) {
      try {
        respuesta = await queueTanda(elementos, destinos.map(d => d.id), withSignature(templateSigned.current), plantilla.current)
      } catch (e: unknown) {
        // Un error del servidor (4xx, 5xx) dice por qué. Sin respuesta, o con una que no se pudo leer, no se sabe si
        // llegó: si llegó, el servidor las encola igual.
        const motivo = e instanceof ApiClientError && e.status >= 400
          ? motivosDelRechazo(e).join(' ')
          : t('{error}. Mira en Subidas si se han encolado antes de repetirlo.', { error: (e instanceof Error ? e.message : t('Error inesperado')).replace(/\.$/, '') })
        for (const el of elementos) fallos.set(el.item_id, motivo)
      }
    }
    // An item queued with the batch leaves nothing pending: its own draft goes, as when it is queued alone.
    for (const r of respuesta?.resultados ?? []) if (r.status === 'queued') olvidarBorrador(r.item_id)
    const results: typeof batchResults = []
    for (const id of cola) {
      const title = tituloDe(id)
      const fallo = fallos.get(id)
      if (fallo !== undefined) { results.push({ seasonId: id, title, status: 'failed', reason: fallo }); continue }
      for (const r of respuesta?.resultados.filter(x => x.item_id === id) ?? []) {
        const nombre = destinos.find(d => d.id === r.tracker)?.nombre
        const titulo = destinos.length > 1 && nombre ? `${title} (${nombre})` : title
        results.push(r.status === 'queued'
          ? { seasonId: id, title: titulo, status: 'queued' }
          : { seasonId: id, title: titulo, status: 'failed', reason: r.errors.join(' ') || t('No se pudo encolar') })
      }
    }
    setBatchResults(results)
    setBatchPhase('done')
  }

  const motivoDe = (checks: UploadChecksResult) =>
    checks.checks.find(c => c.status === 'fail')?.message || t('Alguna comprobación falló')

  // Varias temporadas: cada una con lo editado a mano (la que está en `fields` y las ya repasadas en la lista). La que
  // no pasa sus comprobaciones se salta con su motivo y el resto sigue.
  const uploadAllSeasons = async () => {
    const overridesMap = conAjustes(ajustesPorId, targetId, camposDe.current, ajustesDeFields())
    // Título is a property of the SERIES, and every season in this batch
    // belongs to the same one — so the pick applies to all of them, including
    // seasons the user never opened via the dropdown. Without this, choosing
    // the original title would silently upload season 1 as "The Tudors" and
    // the rest as "Los Tudor".
    const batchTitle = sharedTitle ?? fields.title
    if (batchTitle) {
      for (const seasonId of seasonQueue) {
        overridesMap.set(seasonId, { ...(overridesMap.get(seasonId) ?? {}), title: batchTitle })
      }
    }

    setBatchPhase('processing'); setBatchResults([])
    const elementos: ElementoTanda[] = []
    const fallos = new Map<number, string>()
    for (const seasonId of seasonQueue) {
      const s = seasons.find(x => x.id === seasonId)
      try {
        // Ya comprobado al entrar en el paso 2: el contenido de cada
        // temporada una vez, y el entorno una sola vez para toda la tanda. Si
        // por lo que sea no está cacheado, se hace la pasada completa.
        const checks = mergedChecksFor(seasonId) ?? await runUploadChecks(seasonId, undefined, proveedorParaServidor(proveedorElegido, seasonId), undefined, trackerDe(seasonId))
        if (!checks.ready) { fallos.set(seasonId, motivoDe(checks)); continue }
        elementos.push({
          item_id: seasonId, checks, request_item_id: s && peticionCubre(preselect, s) ? requestId : undefined,
          ...ajustesDeTemporada(overridesMap.get(seasonId), proveedorElegido, seasonId, idiomasPorTemporada.get(seasonId)),
        })
      } catch (e: unknown) {
        fallos.set(seasonId, e instanceof Error ? e.message : t('Error inesperado'))
      }
    }
    await encolarTanda(seasonQueue, id => {
      const s = seasons.find(x => x.id === id)
      return s?.title || t('Temporada {n}', { n: s?.season_number ?? id })
    }, elementos, fallos)
  }

  // Varios capítulos: como las temporadas, pero un capítulo lleva su Título en su PROPIA propuesta de nomenclatura.
  // El servidor la rehace entera con lo que recibe (no mezcla), así que viaja el juego completo de campos del capítulo
  // con lo cambiado encima (`campos`): mandar solo el título vaciaría el resto.
  const uploadAllEpisodes = async () => {
    const overridesMap = conAjustes(ajustesPorId, targetId, camposDe.current, ajustesDeFields())
    // Título belongs to the SERIES, so the pick applies to every episode in the
    // batch, including ones the user never opened via the dropdown.
    const batchTitle = sharedTitle ?? fields.title
    if (batchTitle) {
      for (const id of episodeQueue) {
        overridesMap.set(id, { ...(overridesMap.get(id) ?? {}), title: batchTitle })
      }
    }

    setBatchPhase('processing'); setBatchResults([])
    const elementos: ElementoTanda[] = []
    const fallos = new Map<number, string>()
    for (const episodeId of episodeQueue) {
      const ep = episodes.find(x => x.id === episodeId)
      try {
        const ov = overridesMap.get(episodeId)
        const current = episodeFieldsById.get(episodeId) ?? (ov ? await getNomenclatureFields(episodeId) : undefined)
        // Sin nomenclatura no hay nombre que subir, aunque sus comprobaciones pasen.
        if (current?.blocked) { fallos.set(episodeId, current.error || t('No se puede generar la nomenclatura.')); continue }
        // Ni sin el nombre que el Resumen no pudo calcular: su fila ya dice que no se subirá.
        if (nombresTanda.get(episodeId) === null) { fallos.set(episodeId, t('No se pudo calcular su nombre.')); continue }
        // Igual que las temporadas: se reutiliza lo comprobado al entrar en
        // el paso 2 en vez de repetir las 4 de entorno por cada capítulo.
        const checks = mergedChecksFor(episodeId) ?? await runUploadChecks(episodeId, undefined, undefined, undefined, trackerDe(episodeId))
        if (!checks.ready) { fallos.set(episodeId, motivoDe(checks)); continue }
        elementos.push({
          item_id: episodeId, checks, request_item_id: ep && peticionCubre(preselect, ep) ? requestId : undefined,
          ...(ov && current ? { campos: {
            ...(current.fields || {}),
            ...(ov.source !== undefined && ov.source !== null ? { source: ov.source } : {}),
            ...(ov.provider !== undefined && ov.provider !== null ? { provider: ov.provider } : {}),
            ...(ov.tag != null ? { tag: ov.tag } : {}),
            ...(ov.title ? { title: ov.title } : {}),
          } } : {}),
        })
      } catch (e: unknown) {
        fallos.set(episodeId, e instanceof Error ? e.message : t('Error inesperado'))
      }
    }
    await encolarTanda(episodeQueue, id => {
      const ep = episodes.find(x => x.id === id)
      return ep ? listDisplayTitle(ep) : t('Capítulo {n}', { n: id })
    }, elementos, fallos)
  }

  // Just the single pack torrent name (season level): the live recompute
  // while editing, or the plan's own until then.
  const seasonDisplayTitle = seasonTitlePreview ?? seasonPlan?.season_pack_title

  return {
    item, onDone, onNavigate, onClose, needsSelection, allowMultiSeason, step, setStep, requestId, preselect, modoPistasAjuste,
    seleccion, targetId, targetIsSeason, seasonQueue, episodeQueue,
    // Paso 0
    seasons, episodes, selError, multiSelected, setMultiSelected, seasonUploadMode, setSeasonUploadMode, temporadasMiradas,
    capitulosMirados,
    episodeSelected, setEpisodeSelected, confirmMultiSelection, confirmEpisodeSelection, confirmSeasonWhole,
    // Paso 1
    existingJob, existingJobBlocking, existingJobActive, precargaCompleta, cambiarElemento,
    episodePrepping, episodePrepIndex, loading, error, reintentarNomenclatura,
    fields, setField, detectado, restaurar, titleOptions, titleWarning, sources, providers, opcionesTag, detectingProvider,
    sourceRequiresProvider, sourceWarning, avisoSource, audioWarning, preview,
    sourceComparison, setSourceComparison, showSourceCompare, setShowSourceCompare,
    pestana, elegirPestana, miReport, miLoading, miError, runMediaInfo,
    remuxPreview, remuxLoading, remuxError, remuxEdits, runTrackRemux,
    setRemuxEdit, elegirIdioma, recalculandoIdioma,
    seasonPlan, seasonPlanLoading, seasonPlanError, seasonProgress, loadSeasonPlan, seasonDisplayTitle,
    idiomasPackEnVuelo, idiomasPorTemporada, elegirIdiomaPack, detalles,
    goToUpload, preparing,
    // Paso 2
    checks, checksLoading, checksError, liveChecks, checksAnteriores, runChecks, elegirTipo, canUpload, uploading, uploadMsg, doUpload,
    incierta, setIncierta,
    anonimoMarcado, personalReleaseMarcado, marcasMixtas, elegirAnonimo, elegirPersonalRelease, opcionesTracker,
    trackersParaSubir, destinosListos, sinLista, leyendoTrackers, leerTrackers, hayOtros, trackersElegidos, elegirTracker, destinos, destinoSubida, reglas, releerReglas: () => setLecturaDeReglas(n => n + 1), reglasDe,
    signedDescriptions, markSigned, descripcion, descripcionDe, escribirDescripcion, descripcionPorTracker, descripcionPropia: elegirDescripcionPropia, editarDescripcionDe,
    trailer, editTrailer, trailerInvalid,
    batchQueue, batchIsEpisodes, batchItemTitle, batchItemLabel, batchPhase, batchResults,
    batchViewId, setBatchViewId, batchEnvChecks, batchContentChecks, batchChecksLoading, batchChecksIndex, batchEnCurso, batchProgreso,
    batchChecksError, batchAnterior, repetirComprobacionesTanda, mirandoNormas, uploadAllSeasons, uploadAllEpisodes, nombresTanda,
    // Cerrar
    cerrarModal, descartarYCerrar, estadoParaLaSesion, confirmandoCierre, setConfirmandoCierre, aplicarATodas, editarElemento,
  }
}

export type Asistente = ReturnType<typeof useAsistente>
