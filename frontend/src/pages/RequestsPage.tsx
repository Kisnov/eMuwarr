import { useState, useEffect, useCallback, useMemo, useRef } from 'react'
import { getRequests, getRequestDetail } from '../api/requests'
import { getCandidates, getReadiness } from '../api/requestReadiness'
import type {
  RequestItemResponse, RequestDetailResponse,
  RequestReadinessResponse, RequestCandidateResponse,
} from '../types/api'
import { LoadingState } from '../components/LoadingState'
import { ErrorState } from '../components/ErrorState'
import { EmptyState, FilaVacia } from '../components/EmptyState'
import { SyncInfo } from '../components/SyncInfo'
import { StatusBadge } from '../components/StatusBadge'
import { getReadinessActionLabel, getReadinessLabel, getReclamadaInfo, getRequestStatusInfo } from '../utils/status'
import { HoverTitle, Tooltip, useTooltip } from '../components/Tooltip'
import { ChipTracker } from '../components/ChipTracker'
import { useSync } from '../context/SyncContext'
import { abrirAsistente, hasPendingOpening, SECCION_ASISTENTE, useAlEncolarSubida, useSesionAsistente } from '../utils/asistenteSesion'
import { previousSection } from '../utils/previousSection'
import { getLibraryItem } from '../api/library'
import { ApiClientError } from '../api/client'
import { useInstancias } from '../hooks/useInstancias'
import type { LibraryItemResponse, InstanceSafeResponse } from '../types/api'
import { posterUrl, idVerifyUrl, buildDeepLink } from '../utils/libraryItem'
import { ServiceLabel } from '../components/ServiceIcon'
import { ExternalIdLink } from '../components/ExternalIdLink'
import { InfoIcon } from '../components/InfoIcon'
import { GruposDeRelease } from '../components/GruposDeRelease'
import {
  Card, FieldRow, ValueChip, ValueIcon, TechChip, CheckStatusIcon, DetailHero, DetailTitle, DetailTitleText,
  StatusCardIcon, RequestCardIcon, ExternalIdsCardIcon,
  UploadButtonIcon, ExternalLinkButtonIcon, LibraryButtonIcon,
  TypeValueIcon, AuthorValueIcon, CalendarValueIcon,
  SeasonValueIcon, EpisodeValueIcon, ResolutionValueIcon, SourceValueIcon, AnyValueIcon,
  VideoCodecValueIcon, LanguageValueIcon, SizeValueIcon,
  ThumbsUpValueIcon, CommentValueIcon,
} from '../components/DetailCard'
import { HeaderFilter } from '../components/HeaderFilter'
import { SortButton } from '../components/HeaderSort'
import { formatBytes, timeAgo, formatDate, formatNumero } from '../utils/format'
import { getDetailIdFromPath, pushDetailPath, closeDetailPath, esDeLaSeccion } from '../utils/detailUrl'
import {
  agruparPeticiones, requestDisplayTitle, requestTitleParts, motivoDeLaPreparacion, grupoDePeticion, GRUPOS_PETICION, type GrupoPeticion,
  claveDeElemento, claveDeGrupo, elementosDeLista, type ElementoDeLista,
} from '../utils/peticiones'
import { FilasVirtuales } from '../components/FilasVirtuales'
import { UMBRAL_VIRTUAL } from '../utils/ventana'
import { FichaPoster } from '../components/FichaPoster'
import { useAlEntrar, useAlSalir } from '../context/SeccionVisible'
import { EMU_URL } from '../constants/emu'
import { IconoBloqueado, IconoDesplegar, IconoDocumental, IconoPelicula, IconoPuntos, IconoSerie } from '../components/Iconos'
import { Modal } from '../components/Modal'
import { BarraLote } from '../components/lote/BarraLote'
import { CasillaLote } from '../components/lote/CasillaLote'
import { SubidaPorLotesModal } from '../components/lote/SubidaPorLotesModal'
import { useSeleccionLote } from '../hooks/useSeleccionLote'
import { entradaDePeticion, peticionSeleccionableEnLote, type EntradaLote } from '../utils/lote'
import { desplazarAlContenedor } from '../utils/desplazar'
import { medir } from '../utils/uiScale'
import { getUploads } from '../api/uploads'
import { ACTIVE_JOB_STATUSES } from '../utils/uploadStatus'
import type { PreseleccionDePeticion } from '../components/asistente/useAsistente'
import { locale, t } from '../i18n'
import { AutoRequestsModal } from '../components/AutoRequestsModal'
import { getAutoRequestCandidates } from '../api/autoRequests'

// Fallback for "Consultar en eMuwarez" while we don't have the exact
// per-request URL yet — points at the general requests listing instead of
// leaving the button disabled.
const EMU_REQUESTS_FALLBACK_URL = `${EMU_URL}/requests`

// Normalize raw categories too: older responses called series 'TV', hiding their TVDB and MAL links.
type ContentKind = 'movie' | 'series' | 'doc' | null

export function contentKind(category: string | null): ContentKind {
  const c = (category || '').toLowerCase()
  if (c.includes('serie') || c.includes('tv') || c.includes('show')) return 'series'
  if (c.includes('docu')) return 'doc'
  if (c.includes('pel') || c.includes('movie') || c.includes('film')) return 'movie'
  return null
}

function tipoOf(category: string | null): { icon: React.ReactNode; label: string } {
  switch (contentKind(category)) {
    case 'series': return { icon: <IconoSerie />, label: t('Serie') }
    case 'doc': return { icon: <IconoDocumental />, label: t('Documental') }
    case 'movie': return { icon: <IconoPelicula />, label: t('Película') }
    // Something we don't recognise: show it verbatim rather than guessing.
    default: return { icon: <IconoPelicula />, label: category || '—' }
  }
}

function requestContentKind(item: RequestItemResponse | RequestDetailResponse): ContentKind {
  const categoryKind = contentKind(item.category)
  return categoryKind === 'doc' ? categoryKind : item.content_kind ?? categoryKind
}

function typeLabel(item: RequestItemResponse | RequestDetailResponse) {
  const kind = requestContentKind(item)
  return kind === 'doc' ? t('Documental') : tipoOf(kind ?? item.category).label
}

function RequestPoster({ url, category, size = 'sm' }: { url: string | null; category: string | null; size?: 'sm' | 'lg' }) {
  const dims = size === 'lg'
    ? { width: 120, height: 180, radius: 8, font: 44 }
    : { width: 28, height: 42, radius: 4, font: 14 }
  const tipo = tipoOf(category)
  return (
    <div className="poster-thumb pet-poster" style={{ width: dims.width, height: dims.height, borderRadius: dims.radius }}>
      {url ? (
        <img
          src={posterUrl(url, size === 'lg' ? 'w342' : 'w92')}
          alt=""
          loading="lazy"
          decoding="async"
          className="pet-poster-img"
          onError={e => { (e.currentTarget as HTMLImageElement).style.display = 'none' }}
        />
      ) : (
        <span className="pet-poster-icono" style={{ fontSize: dims.font }}>{tipo.icon}</span>
      )}
    </div>
  )
}

// Sin orden elegido: la lista va en grupos por lo que se puede hacer y, dentro de cada uno, por recompensa.
// Elegir cualquier otro orden (el selector o una cabecera) la deja plana: la cabecera manda.
const ORDEN_POR_GRUPOS = 'grupos'

const SORT_OPTIONS = [
  { value: ORDEN_POR_GRUPOS, label: t('Orden: Por estado y recompensa') },
  { value: 'created_desc', label: t('Orden: Más recientes') },
  { value: 'created_asc', label: t('Orden: Más antiguas') },
  { value: 'title', label: t('Orden: Título (A-Z)') },
  { value: 'points_desc', label: t('Orden: Más puntos') },
  { value: 'points_asc', label: t('Orden: Menos puntos') },
]

const fmtNum = (n: number | null | undefined) => formatNumero(n)

// Iconos de las columnas de votos y comentarios: de trazo, como el resto de la app y como los mismos valores en el
// detalle de la petición (los emoji 👍💬 se pintaban como un contorno blanco en algunos sistemas, y los rellenos de
// antes no casaban con ellos). La moneda de los puntos es IconoPuntos (Iconos.tsx): la comparte el Panel.
// El color, de los tokens (pet-icono-*).
function Svg({ children, clase }: { children: React.ReactNode; clase: string }) {
  return (
    <svg viewBox="0 0 24 24" width={15} height={15} fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" className={`pet-svg-medio ${clase}`} aria-hidden="true">
      {children}
    </svg>
  )
}
const VotesIcon = () => (
  <Svg clase="pet-icono-votos"><path d="M7 10v12" /><path d="M15 5.88 14 10h5.83a2 2 0 0 1 1.92 2.56l-2.33 8A2 2 0 0 1 17.5 22H4a2 2 0 0 1-2-2v-8a2 2 0 0 1 2-2h2.76a2 2 0 0 0 1.79-1.11L12 2h0a3.13 3.13 0 0 1 3 3.88Z" /></Svg>
)
const CommentsIcon = () => (
  <Svg clase="pet-icono-comentarios"><path d="M21 11.5a8.38 8.38 0 0 1-.9 3.8 8.5 8.5 0 0 1-7.6 4.7 8.38 8.38 0 0 1-3.8-.9L3 21l1.9-5.7a8.38 8.38 0 0 1-.9-3.8 8.5 8.5 0 0 1 4.7-7.6 8.38 8.38 0 0 1 3.8-.9h.5a8.48 8.48 0 0 1 8 8v.5z" /></Svg>
)

// Author cell — your own requests (author === emu.username) show in green + "(Yo)".
function AuthorCell({ author, isMine }: { author: string | null; isMine: boolean }) {
  if (!author) return <span className="pet-muted">—</span>
  if (isMine) return <span className="pet-mio">{author} {t('(Yo)')}</span>
  return <span>{author}</span>
}

// Comparison-table helpers.
const isAny = (v: string | null | undefined) =>
  !v || ['any', 'cualquiera', 'todos', 'all'].includes(v.trim().toLowerCase())

function noReq(v: string | null): string {
  return isAny(v) ? t('Cualquiera') : (v as string)
}

// The facet value goes to the server when filtering, so it stays Spanish; only its label is translated.
const valorPedido = (v: string | null) => (isAny(v) ? 'Cualquiera' : (v as string))
const etiquetaPedido = (v: string) => (v === 'Cualquiera' ? t('Cualquiera') : v)

// Resolución/Source pedidos — same mini-tarjeta as the dedicated detail page
// (ValueChip + field icon), swapping in AnyValueIcon (∞) instead of the
// Resolución/Source glyph when the request has no real restriction, so
// "Cualquiera" reads as "no restriction" rather than "no data".
function SpecValueChip({ value, icon: BaseIcon }: { value: string | null; icon: React.ComponentType }) {
  const Icon = isAny(value) ? AnyValueIcon : BaseIcon
  return <ValueChip><ValueIcon><Icon /></ValueIcon><span className="txt">{noReq(value)}</span></ValueChip>
}

// What is asked, in the list's «Lo que piden» cell (resolution over source): no restriction reads «Cualquiera» with
// the ∞ glyph, muted, so it doesn't look like missing data.
function AskedValue({ value }: { value: string | null }) {
  if (isAny(value)) return <span className="pet-any"><AnyValueIcon />{t('Cualquiera')}</span>
  return <>{value}</>
}

// Whether your library value satisfies the request. If the request has no
// restriction ("Cualquiera") it's satisfied as long as you have the content
// (any resolution/source you own counts) → green ✓.
function satisfies(requested: string | null, local: string | null, specMatch: boolean | null): boolean | null {
  if (isAny(requested)) return local ? true : null
  return specMatch
}

// Small ✓/✗ shown inside a comparison cell.
function cellMark(v: boolean | null) {
  if (v === null) return null
  return <span className="pet-marca"><CheckStatusIcon status={v ? 'ok' : 'fail'} /></span>
}

const baseName = (path: string | null) => (path ? path.split('/').pop() || null : null)

function CompatibilityBadge({ status, reclamada }: { status: string | null; reclamada?: string | null }) {
  // No status at all means nothing in your library matches — the backend now
  // says so explicitly ("Sin coincidencia" → "No importada"), and this only
  // covers rows that predate that.
  const estado = status || 'Sin coincidencia'
  const quien = getReclamadaInfo(reclamada)
  const { triggerProps, tooltipNode } = useTooltip(estado === 'Reclamado' ? quien?.hint ?? null : null)
  if (estado === 'Reclamado' && quien) {
    // La petición reclamada por otro (o sin saber por quién) dice quién, en vez de un «Reclamado» a secas.
    return <span className={`badge ${getRequestStatusInfo(estado).cssClass}`} {...triggerProps}>{quien.label}{tooltipNode}</span>
  }
  if (reclamada === 'ti') {
    // La que has reclamado tú se puede subir: se enseña su estado de siempre y que es tuya.
    return (
      <span className="pet-badges">
        <StatusBadge status={estado} type="request" />
        <span className={`badge ${getRequestStatusInfo('Reclamado').cssClass}`}>{quien?.label}</span>
      </span>
    )
  }
  return <StatusBadge status={estado} type="request" />
}

// Why a closed request is closed, when the badge alone doesn't say it: an upload of yours running or done, or a
// tracker that already has it. (`motivoDeLaPreparacion` covers the reasons a request isn't ready yet.)
function closedReason(item: Pick<RequestItemResponse, 'readiness_status' | 'tracker_nombre'>): string | null {
  switch (item.readiness_status) {
    case 'uploading': return t('Subida en marcha o en cola')
    case 'uploaded': return t('Ya la subiste')
    case 'already_exists': return t('Ya está en {tracker}', { tracker: item.tracker_nombre ?? 'eMuwarez' })
    default: return null
  }
}

// The compatibility badge says nothing new when it only repeats the group the row sits in («Compatible» under «Lista
// para subir», «No importada» under «No la tienes», any badge next to the reason a «Parcial» row gives: that reason is
// the specific statement, and a «Compatible» beside «Sin castellano» would read as contradicting it). Grouped, the list
// drops it there and keeps the reason; flat (another order), every row has its badge.
function badgeRepeatsGroup(item: Pick<RequestItemResponse, 'compatibility_status'>, group: GrupoPeticion, reason: string | null): boolean {
  const status = item.compatibility_status || 'Sin coincidencia'
  switch (group) {
    case 'lista': return status === 'Compatible'
    case 'parcial': return reason != null
    case 'sin_copia': return status === 'Sin coincidencia'
    case 'cerrada': return status === 'Compatible' && reason != null
  }
}

// The state line of the Compatibilidad cell: the badge (unless it repeats the group) and the reason. Empty on most
// «Lista para subir» rows, where the group says it all: those get a muted ✓ «Lista» so the cell doesn't read as
// missing data (`readyCue`).
function CompatibilityState({ item, grouped }: { item: RequestItemResponse; grouped: boolean }) {
  const pending = motivoDeLaPreparacion(item)
  const reason = pending ?? closedReason(item)
  const group = grupoDePeticion(item)
  const hideBadge = grouped && badgeRepeatsGroup(item, group, reason)
  const claimedByYou = item.reclamada_por === 'ti' ? getReclamadaInfo('ti') : null
  const badge = !hideBadge
    ? <CompatibilityBadge status={item.compatibility_status} reclamada={item.reclamada_por} />
    // Claimed by you still says so: it is why nobody else will fill it.
    : claimedByYou && <span className={`badge ${getRequestStatusInfo('Reclamado').cssClass}`}>{claimedByYou.label}</span>
  const readyCue = !badge && !reason && group === 'lista'
  if (!badge && !reason && !readyCue) return null
  return (
    <div className="pet-state-line">
      {badge}
      {readyCue && <span className="pet-ready-cue"><CheckStatusIcon status="ok" quiet size={12} />{t('Lista')}</span>}
      {/* Something to fix reads in amber; why a closed one is closed, in grey: there is nothing to do about it. */}
      {reason && <span className={pending ? 'pet-motivo' : 'pet-motivo pet-reason-closed'}>{reason}</span>}
    </div>
  )
}

// Which rows offer «Subir» right on the list: those ready to upload (the same ones «Seleccionar» can mark) and a
// series or season you have part of (the wizard lets you pick what you have). A request whose upload is already
// running or queued is under «Cerradas» and offers none; the click checks that again before opening the wizard.
type RowUpload = 'ready' | 'partial' | null
function rowUpload(item: Pick<RequestItemResponse, 'compatibility_status' | 'library_item_id' | 'readiness_status'>): RowUpload {
  if (peticionSeleccionableEnLote(item)) return 'ready'
  if (item.library_item_id != null && item.readiness_status === 'partially_available') return 'partial'
  return null
}

// Origen: la instancia de Radarr/Sonarr donde tienes el contenido. Mismo
// aspecto y mismo enlace que la columna Origen de Biblioteca y Subidas, para
// que las cuatro pantallas digan lo mismo del mismo dato. Una petición que no
// cruza con nada ("No importada") no tiene instancia: guion, como cualquier
// otra celda sin valor. Es un componente y no JSX suelto porque useTooltip no
// puede vivir dentro del .map() de la tabla.
function OriginCell({ item, instances, size = 13, quiet = false }: {
  item: RequestItemResponse | RequestDetailResponse
  instances: InstanceSafeResponse[]
  size?: number
  // The detail shows every field in a box; the list shows the instance as a plain link, muted, so a column of
  // identical Radarr/Sonarr buttons doesn't compete with the row's own action.
  quiet?: boolean
}) {
  const deepLink = buildDeepLink({
    instance_id: item.instance_id,
    instance_type: item.instance_type,
    // El tmdb del item de biblioteca, que es el que existe en esa instancia;
    // el de la petición solo como respaldo.
    tmdb_id: item.library_tmdb_id ?? item.tmdb_id,
    title_slug: item.title_slug,
  }, instances)
  const label = item.instance_name ?? item.instance_type ?? ''
  const { triggerProps, tooltipNode } = useTooltip(deepLink ? t('Abrir en {label}', { label }) : null)
  if (!item.instance_type) return <span className="pet-muted">—</span>
  const inner = deepLink
    ? <a className={quiet ? 'pet-origin-link' : 'hover-link'} href={deepLink} target="_blank" rel="noreferrer" onClick={e => e.stopPropagation()} {...triggerProps}><ServiceLabel type={item.instance_type} label={label} size={size} />{tooltipNode}</a>
    : <span className={quiet ? 'pet-origin-link' : undefined}><ServiceLabel type={item.instance_type} label={label} size={size} /></span>
  if (quiet) return inner
  return <ValueChip linkable={!!deepLink}>{inner}</ValueChip>
}

function ReadinessBadge({ status, tracker }: { status: string | null | undefined; tracker: string }) {
  if (!status) return <span className="pet-muted-11">—</span>
  const color =
    status === 'ready_to_upload' ? 'var(--color-available-soft)' :
    status === 'needs_nomenclature' ? 'var(--color-warning)' :
    status === 'preflight_needed' ? 'var(--color-accent-soft)' :
    status === 'downloading' ? 'var(--color-downloading)' :
    status === 'uploaded' ? 'var(--color-available-pale)' :
    status === 'no_local_match' || status === 'claimed' || status === 'filled' ? 'var(--text-muted)' :
    status === 'spec_mismatch' || status === 'no_castellano' || status === 'excluded_group' || status === 'not_allowed' ? 'var(--color-warning)' :
    status.includes('error') || status.includes('missing') || status === 'blocked' ? 'var(--color-missing)' :
    'var(--text-secondary)'
  return <span className="pet-estado-11" style={{ color }}>{getReadinessLabel(status, tracker)}</span>
}

function CandidatesPanel({ requestId }: { requestId: number }) {
  const [candidates, setCandidates] = useState<RequestCandidateResponse[]>([])
  const [loading, setLoading] = useState(true)
  // A failed read says so, with a retry, instead of «Sin candidatos».
  const [error, setError] = useState<string | null>(null)
  const [intento, setIntento] = useState(0)
  const cuerpo = useRef<HTMLDivElement>(null)

  useEffect(() => {
    let vigente = true
    setLoading(true)
    setError(null)
    getCandidates(requestId)
      .then(c => { if (vigente) setCandidates(c) })
      .catch((e: unknown) => {
        if (!vigente) return
        setCandidates([])
        setError((e instanceof Error && e.message) || t('error desconocido'))
      })
      .finally(() => { if (vigente) setLoading(false) })
    return () => { vigente = false }
  }, [requestId, intento])

  return (
    <div className="modal-body pet-cand-cuerpo" ref={cuerpo} tabIndex={-1}>
      {loading ? <LoadingState label={t('Cargando candidatos…')} /> : error ? (
        <ErrorState title={t('No se pudo cargar')} message={error} onRetry={() => {
          // The retry button goes with the error: the focus stays in the dialog, on its body.
          setIntento(n => n + 1)
          cuerpo.current?.focus()
        }} />
      ) : candidates.length === 0 ? (
        <div className="empty-inline">{t('Sin candidatos en la biblioteca.')}</div>
      ) : (
        <div className="pet-cand-lista">
          {candidates.map(c => (
            <div key={c.id} className="detail-card pet-cand">
              <div className="pet-cand-titulo">#{c.candidate_rank}: {c.lib_title || t('Lib #{id}', { id: c.library_item_id })}</div>
              <div className="pet-cand-datos">
                <span>{t('Compat:')} <strong>{c.compatibility_score?.toFixed(0) ?? '—'}</strong></span>
                <span>{t('Readiness:')} <strong>{c.readiness_score?.toFixed(0) ?? '—'}</strong></span>
                <span>{t('Estado:')} {c.local_status || '—'}</span>
                <span>{t('Resolución:')} {c.resolution || '—'}</span>
              </div>
              {c.blockers.length > 0 && (
                <div className="pet-cand-bloq">
                  <IconoBloqueado /> {c.blockers.join(', ')}
                </div>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

// External-ID field with a mini button to open its public page. Renders nothing
// when the ID isn't available (e.g. MAL isn't provided by Radarr/Sonarr).
function IdField({ label, id, href }: { label: string; id: string | null; href: string | null }) {
  if (!id) return null
  return (
    <FieldRow label={label}>
      <ValueChip linkable={Boolean(href)}><ExternalIdLink id={id} href={href} label={label} /></ValueChip>
    </FieldRow>
  )
}

// «hace 2 meses» under the author, with the exact date on hover.
function CreatedAt({ createdAt }: { createdAt: string | null | undefined }) {
  const { triggerProps, tooltipNode } = useTooltip(createdAt ? formatDate(createdAt) : null)
  return (
    <span className="pet-creada" {...triggerProps}>
      {timeAgo(createdAt)}
      {tooltipNode}
    </span>
  )
}

// Lo primero de la ficha: qué se puede hacer con esta petición y por qué, con la recompensa al lado. El tono es el
// único color del recuadro y siempre va con símbolo y texto (el mismo patrón que el resultado de una subida).
// The verdict's reason, which «Subir a eMuwarez» points at when an upload of the request already started.
const VERDICT_REASON_ID = 'pet-veredicto-motivo'
const VEREDICTO_SIMBOLO: Record<GrupoPeticion, string> = { lista: '✓', parcial: '!', sin_copia: '○', cerrada: '■' }

function VeredictoPeticion({ item, estado, preparacion }: {
  item: RequestDetailResponse
  estado: string | null
  preparacion: RequestReadinessResponse | null
}) {
  const grupo = grupoDePeticion({ readiness_status: preparacion?.status ?? item.readiness_status ?? null, compatibility_status: estado })
  const info = GRUPOS_PETICION.find(g => g.id === grupo)!
  const readinessNow = { readiness_status: preparacion?.status ?? item.readiness_status ?? null, tracker_nombre: item.tracker_nombre }
  const pendingReason = motivoDeLaPreparacion(readinessNow)
  const reason = pendingReason ?? closedReason(readinessNow)
  const quien = getReclamadaInfo(item.reclamada_por)
  // The title above already says «Lista para subir» (or «No la tienes»…): a badge that only repeats it goes.
  const showBadge = !badgeRepeatsGroup({ compatibility_status: estado }, grupo, reason)
  return (
    <section className={`detail-card pet-veredicto pet-tono-${grupo}`} aria-label={t('Qué se puede hacer con esta petición')}>
      <span className="pet-veredicto-simbolo" aria-hidden="true">{VEREDICTO_SIMBOLO[grupo]}</span>
      <div className="pet-veredicto-texto">
        <p className="pet-veredicto-titulo">
          {info.titulo}
          <InfoIcon text={t('Aunque salga «Compatible», revisa la petición: el audio y el códec no se pueden comparar del todo (suelen indicarse en la descripción del torrent), y si pide la serie completa puede que no quiera la temporada especial.')} />
        </p>
        <p className="pet-veredicto-ayuda">{info.ayuda}</p>
        {(showBadge || reason || (item.reclamada_por === 'ti' && quien)) && (
          <div className="pet-veredicto-estado">
            {showBadge && <CompatibilityBadge status={estado} reclamada={item.reclamada_por} />}
            {reason && <span id={VERDICT_REASON_ID} className={pendingReason ? 'pet-motivo' : 'pet-motivo pet-reason-closed'}>{reason}</span>}
            {item.reclamada_por === 'ti' && quien && <span className="pet-motivo">{quien.label}</span>}
          </div>
        )}
      </div>
      <div className="pet-veredicto-premio">
        <span className="pet-veredicto-premio-etiqueta">{t('Recompensa')}</span>
        <span className="pet-veredicto-premio-valor">
          {item.points != null ? <><IconoPuntos />{fmtNum(item.points)}</> : <span className="pet-muted">{t('Sin puntos')}</span>}
        </span>
      </div>
    </section>
  )
}

// Full dedicated request page — same visual format as the library item detail
// page (back button, big poster left, title + fields grid right).
function RequestDetailPage({ item, readiness, instances, onBack, onShowCandidates, onUpload, onOpenLibraryItem, onViewUpload, viewingUpload }: {
  item: RequestDetailResponse
  readiness: RequestReadinessResponse | null
  instances: InstanceSafeResponse[]
  onBack: () => void
  onShowCandidates: () => void
  onUpload: (libraryItemId: number, preselect?: PreseleccionDePeticion, requestId?: number) => void
  onOpenLibraryItem?: (id: number) => void
  // «Ver la subida» (the list's `viewUpload`), with the rows its job may be on: the matched one and the one asked for.
  onViewUpload: (libraryIds: (number | null | undefined)[]) => void
  viewingUpload: boolean
}) {
  const m = item.match
  const effectiveStatus = m ? m.status : (item.compatibility_status ?? null)
  const libId = m?.library_item_id ?? item.library_item_id
  // What a link out of this request should open: the season's own row for a
  // season request, the matched row otherwise.
  const libraryTargetId = m?.library_target_id ?? libId
  const tipo = tipoOf(item.content_kind ?? item.category)
  // External IDs: prefer the request's own, fall back to the matched library
  // item. TVDB only ever comes from the library item (Radarr/Sonarr); MAL
  // comes from eMuwarez on the request side, or from the library item's own
  // Fribb/anime-lists resolution (see services/anime_lists.py) otherwise.
  const kind = item.content_kind ?? contentKind(item.category)
  const isTv = kind === 'series'
  const isSeriesLike = kind === 'series' || kind === 'doc'
  const tmdbId = item.tmdb_id || m?.local_tmdb_id || null
  const imdbId = item.imdb_id || m?.local_imdb_id || null
  const tvdbId = item.tvdb_id || m?.local_tvdb_id || null
  const malId = item.mal_id || m?.local_mal_id || null
  const hasSeason = item.req_scope === 'season' || item.req_scope === 'episode'
  const temporadaLabel = hasSeason ? String(item.req_season ?? '?') : t('Todas')
  const tracker = item.tracker_nombre ?? 'eMuwarez'
  const consultarTip = useTooltip(item.url
    ? t('Abrir la petición en {tracker} (reclamarla, marcarla como llena, ver el ID del torrent…)', { tracker })
    : t('Todavía no tenemos la URL exacta de esta petición: abre el listado general de peticiones en {tracker}', { tracker }))
  // Sin el contenido en la biblioteca el botón no hace nada, y el motivo va escrito a su lado: en un tooltip no llegaba
  // ni al dedo ni a un botón deshabilitado, que no recibe el ratón.
  const subirTip = useTooltip(libraryTargetId
    ? t('Subir el contenido de tu biblioteca a {tracker} (mismo asistente que en Biblioteca)', { tracker })
    : null)
  // An upload of this request running, queued or done: «Subir» stays (another file, a retry), but it is no longer the
  // page's main action; why is the verdict card's reason, which the button points at. A running or queued one gets
  // «Ver la subida» beside it.
  const uploadState = readiness?.status ?? item.readiness_status ?? null
  const uploadStarted = uploadState === 'uploading' || uploadState === 'uploaded'
  const reqNameTip = useTooltip(m?.content_name || null)
  const libNameTip = useTooltip(m?.content_name || baseName(m?.local_path ?? null) || m?.library_title || null)
  // Opening a request moves the focus to its title, so a keyboard or screen-reader user lands on what opened (the list
  // it came from is gone). Only when another request opens: a refresh after a sync keeps the focus where it is.
  const headingRef = useRef<HTMLHeadingElement>(null)
  useEffect(() => { headingRef.current?.focus({ preventScroll: true }) }, [item.id])
  return (
    <div className="pet-detalle">
      <DetailHero backdropUrl={item.backdrop_url}>
      <div className="pet-barra">
        <div className="pet-grupo">
          <button className="btn btn-ghost btn-sm btn-volver" onClick={onBack}>{t('Volver a Peticiones')}</button>
        </div>
        <div className="pet-grupo pet-no-encoge">
          {!libraryTargetId && <span className="pet-motivo-apagado" id="pet-motivo-subir">{t('No tienes este contenido en tu biblioteca')}</span>}
          {/* Secundario: la acción principal de la ficha es «Subir a eMuwarez», y solo ella brilla. */}
          <a
            className="btn btn-secondary btn-sm pet-sin-subrayado"
            href={item.url || EMU_REQUESTS_FALLBACK_URL}
            target="_blank"
            rel="noreferrer"
            {...consultarTip.triggerProps}
          >
            <ExternalLinkButtonIcon /> {t('Consultar en {tracker}', { tracker })}
            {consultarTip.tooltipNode}
          </a>
          <button
            className={`btn ${uploadStarted ? 'btn-secondary' : 'btn-primary'} btn-sm`}
            aria-disabled={!libraryTargetId || undefined}
            // libraryTargetId, no libId: el asistente tiene que abrirse sobre
            // la fila a la que se refiere la petición (la temporada, o el
            // capítulo), no sobre la que cruzó el emparejador, que para una
            // serie es la serie entera. Si no, pedir la Temporada 2 abría el
            // flujo de serie con una preselección, en vez de las tarjetas de
            // "Temporada entera" / "Selección de capítulos" que salen al
            // pulsar Subir en la ficha de esa temporada en Biblioteca.
            onClick={() => libraryTargetId && onUpload(libraryTargetId, {
              season: item.req_season,
              episode: item.req_scope === 'episode' ? item.req_episode : null,
              tracker: item.tracker,
            }, item.id)}
            {...subirTip.triggerProps}
            aria-describedby={!libraryTargetId ? 'pet-motivo-subir' : uploadStarted ? VERDICT_REASON_ID : subirTip.triggerProps['aria-describedby']}
          >
            <UploadButtonIcon /> {t('Subir a {tracker}', { tracker })}
            {subirTip.tooltipNode}
          </button>
          {uploadState === 'uploading' && (
            <button
              type="button"
              className="btn btn-secondary btn-sm pet-view-upload"
              aria-busy={viewingUpload || undefined}
              onClick={() => onViewUpload([libId, libraryTargetId])}
            >
              {t('Ver la subida')}
            </button>
          )}
        </div>
      </div>

      <div className="pet-mb-20">
        {/* Follows library_target_id, not the match's library_item_id: for a
            season request the matcher lands on the SERIES row (every season
            shares the series' tmdb_id), so linking that opened the whole
            series instead of the season you clicked. */}
        <DetailTitle>
          <h1 className="detcard-h1 pet-detail-title" ref={headingRef} tabIndex={-1}>
            {libraryTargetId && onOpenLibraryItem ? (
              <HoverTitle
                as="span"
                className="lib-title-link"
                href={`/library/${libraryTargetId}`}
                onClick={() => onOpenLibraryItem(libraryTargetId)}
                tip={t('Ver en la biblioteca')}
              >
                <DetailTitleText title={item.display_title || requestDisplayTitle(item)} />
              </HoverTitle>
            ) : (
              <DetailTitleText title={item.display_title || requestDisplayTitle(item)} />
            )}
          </h1>
        </DetailTitle>
      </div>

      <div className="pet-ficha">
        <FichaPoster url={item.poster_url ? posterUrl(item.poster_url, 'w500') : null} alt={item.title} fallbackIcon={tipo.icon} />

        <div className="pet-ficha-col">
          <VeredictoPeticion item={item} estado={effectiveStatus} preparacion={readiness} />
          <div className="pet-ficha-grid">
            <Card title={t('La petición')} icon={<StatusCardIcon />}>
              <FieldRow label={t('Tipo')}>
                <ValueChip><ValueIcon><TypeValueIcon /></ValueIcon><span className="txt">{typeLabel(item)}</span></ValueChip>
              </FieldRow>
              <FieldRow label={t('Origen')}>
                <OriginCell item={item} instances={instances} size={15} />
              </FieldRow>
              <FieldRow label={t('Autor')}>
                <ValueChip><ValueIcon><AuthorValueIcon /></ValueIcon><span className="txt"><AuthorCell author={item.author} isMine={item.is_mine} /></span></ValueChip>
              </FieldRow>
              {item.created_at && (
                <FieldRow label={t('Creada')}>
                  <ValueChip><ValueIcon><CalendarValueIcon /></ValueIcon><span className="txt">{new Date(item.created_at).toLocaleDateString(locale())}</span></ValueChip>
                </FieldRow>
              )}
            </Card>

            <Card title={t('Lo que piden')} icon={<RequestCardIcon />}>
              {isSeriesLike && (
                <FieldRow label={t('Temporada')}>
                  <ValueChip><ValueIcon><SeasonValueIcon /></ValueIcon><span className="txt">{temporadaLabel}</span></ValueChip>
                </FieldRow>
              )}
              {isSeriesLike && (
                <FieldRow label={t('Capítulo')}>
                  <ValueChip><ValueIcon><EpisodeValueIcon /></ValueIcon><span className="txt">{item.req_scope === 'episode' ? (item.req_episode ?? '?') : t('Todos')}</span></ValueChip>
                </FieldRow>
              )}
              <FieldRow label={t('Resolución pedida')}>
                <SpecValueChip value={item.requested_resolution} icon={ResolutionValueIcon} />
              </FieldRow>
              <FieldRow label={t('Source pedido')}>
                <SpecValueChip value={item.requested_source} icon={SourceValueIcon} />
              </FieldRow>
              {/* eMuwarez no da votos ni comentarios: sin dato, sin fila. */}
              {item.votes != null && (
                <FieldRow label={t('Votos')}>
                  <ValueChip><ValueIcon><ThumbsUpValueIcon /></ValueIcon><span className="txt">{item.votes}</span></ValueChip>
                </FieldRow>
              )}
              {item.comments != null && (
                <FieldRow label={t('Comentarios')}>
                  <ValueChip><ValueIcon><CommentValueIcon /></ValueIcon><span className="txt">{item.comments}</span></ValueChip>
                </FieldRow>
              )}
            </Card>

            <Card title={t('Identificadores externos')} icon={<ExternalIdsCardIcon />}>
              <IdField label="TMDb" id={tmdbId} href={idVerifyUrl('tmdb', tmdbId, isTv)} />
              <IdField label="IMDb" id={imdbId} href={idVerifyUrl('imdb', imdbId, isTv)} />
              <IdField label="TVDB" id={tvdbId} href={idVerifyUrl('tvdb', tvdbId, isTv)} />
              {/* MAL always shown (mainly for anime); "—" when the request had none. */}
              <FieldRow label="MAL">
                {malId
                  ? <ValueChip linkable={Boolean(idVerifyUrl('mal', malId, isTv))}><ExternalIdLink id={malId} href={idVerifyUrl('mal', malId, isTv)} label="MAL" /></ValueChip>
                  : <span className="muted">—</span>}
              </FieldRow>
            </Card>
          </div>
        </div>
      </div>
      </DetailHero>

      {item.description && (
        <div className="pet-descripcion">
          <div className="pet-comparar-titulo">{t('Descripción de la petición')}</div>
          <div className="detail-card pet-descripcion-card">
            <p className="pet-descripcion-aviso">{t('Lo escribió quien la pidió: léelo antes de subir (audio, códec y otros detalles).')}</p>
            <div className="pet-descripcion-texto">{item.description}</div>
          </div>
        </div>
      )}

      <div className="pet-comparar">
        <div className="pet-comparar-titulo">
          {t('Petición vs. tu biblioteca')}
        </div>
        <div className="detail-card pet-comparar-card">
          {!m ? (
            <span className="pet-sin-coincidencia">{t('Sin coincidencia en tu biblioteca local, no tienes este contenido importado en tus instancias de Radarr o Sonarr.')}</span>
          ) : (
            <>
              <div className="pet-scroll-x">
                <table className="data-table pet-tabla-comparar">
                  <thead>
                    <tr>
                      <th>{t('Contenido')}</th><th>{t('Título')}</th><th>{t('Resolución')}</th><th>{t('Source')}</th><th>{t('Grupo')}</th>
                      <th><span className="pet-th-flex">{t('Códec')} <InfoIcon text={t('El códec no se puede comparar de forma fiable: en eMuwarez suele indicarse en la descripción del torrent, no en los campos.')} /></span></th>
                      <th><span className="pet-th-flex">{t('Idiomas')} <InfoIcon text={t('El audio/idiomas no se pueden comparar de forma fiable: suelen indicarse en la descripción del torrent.')} /></span></th>
                      <th>{t('Tamaño')}</th>
                    </tr>
                  </thead>
                  <tbody>
                    <tr>
                      <td className="pet-negrita pet-nowrap">{t('Petición')}</td>
                      <td className="pet-nombre" {...reqNameTip.triggerProps}>
                        <ValueChip>
                          <ValueIcon><LibraryButtonIcon /></ValueIcon>
                          <span className="txt">{m.content_name || '—'}</span>
                        </ValueChip>
                        {reqNameTip.tooltipNode}
                      </td>
                      <td className="pet-nowrap"><SpecValueChip value={item.requested_resolution} icon={ResolutionValueIcon} /></td>
                      <td className="pet-nowrap"><SpecValueChip value={item.requested_source} icon={SourceValueIcon} /></td>
                      <td className="pet-muted">—</td>
                      <td className="pet-muted">—</td>
                      <td className="pet-muted">—</td>
                      <td className="pet-muted">—</td>
                    </tr>
                    <tr className="pet-fila-lib">
                      <td className="pet-negrita pet-nowrap">{t('Tu biblioteca')}</td>
                      <td className="pet-nombre" {...libNameTip.triggerProps}>
                        {libId
                          ? (
                            <ValueChip as="button" linkable onClick={() => libraryTargetId && onOpenLibraryItem?.(libraryTargetId)} title={t('Ver ficha del contenido')}>
                              <ValueIcon><LibraryButtonIcon /></ValueIcon>
                              <span className="txt">{m.content_name || baseName(m.local_path) || m.library_title || '—'}</span>
                            </ValueChip>
                          )
                          : (
                            <ValueChip>
                              <ValueIcon><LibraryButtonIcon /></ValueIcon>
                              <span className="txt">{m.content_name || baseName(m.local_path) || m.library_title || '—'}</span>
                            </ValueChip>
                          )}
                        {libNameTip.tooltipNode}
                      </td>
                      <td className="pet-nowrap"><TechChip icon={ResolutionValueIcon} value={m.local_resolution} />{cellMark(satisfies(item.requested_resolution, m.local_resolution, m.resolution_match))}</td>
                      <td className="pet-nowrap"><TechChip icon={SourceValueIcon} value={m.local_source} />{cellMark(satisfies(item.requested_source, m.local_source, m.source_match))}</td>
                      <td className="pet-nowrap">
                        {m.local_release_groups?.length
                          ? <GruposDeRelease grupos={m.local_release_groups} junto />
                          : <span className="detcard-atenuado">—</span>}
                      </td>
                      <td className="pet-nowrap"><TechChip icon={VideoCodecValueIcon} value={m.local_video_codec} /></td>
                      <td className="pet-nowrap"><TechChip icon={LanguageValueIcon} value={m.local_audio_languages} /></td>
                      <td className="pet-nowrap"><TechChip icon={SizeValueIcon} value={m.local_size ? formatBytes(m.local_size) : null} /></td>
                    </tr>
                  </tbody>
                </table>
                {/* The library row's specs come from a file that isn't on
                    disk, so there is nothing real to compare against. Without
                    saying so, the table reads as a contradiction. */}
                {m.local_status === 'Faltante' && (
                  <p className="pet-aviso">
                    {t('Este contenido está con el estado de Faltante en tu biblioteca local, así que no es posible hacer la comparación.')}
                  </p>
                )}
              </div>
            </>
          )}
        </div>
      </div>

      {readiness && (
        <details className="cmp-readiness pet-preparacion">
          <summary>{t('Preparación de subida (avanzado)')}</summary>
          <div className="pet-mt-8">
            <div className="detail-row"><span>{t('Estado')}</span><ReadinessBadge status={readiness.status} tracker={tracker} /></div>
            <div className="detail-row"><span>{t('Acción')}</span><span className="pet-accion">{readiness.recommended_action ? getReadinessActionLabel(readiness.recommended_action) : '—'}</span></div>
            <div className="detail-row"><span>{t('Compat. score')}</span><span>{readiness.compatibility_score?.toFixed(0) ?? '—'}/100</span></div>
            <div className="detail-row"><span>{t('Readiness score')}</span><span>{readiness.upload_readiness_score?.toFixed(0) ?? '—'}/100</span></div>
            {readiness.blockers.length > 0 && (
              <div className="pet-mt-8">
                <div className="pet-bloq-titulo">{t('Bloqueadores')}</div>
                {readiness.blockers.map((b, i) => (
                  <div key={i} className="pet-bloq"><IconoBloqueado /> {b}</div>
                ))}
              </div>
            )}
            <div className="pet-mt-8">
              <button className="btn btn-ghost btn-sm" onClick={onShowCandidates}>{t('Ver candidatos')}</button>
            </div>
          </div>
        </details>
      )}
    </div>
  )
}

const CLAVE_GRUPOS_PLEGADOS = 'emuwarez_pet_grupos_plegados'
// Lo que mide una fila antes de pintarla (FilasVirtuales la corrige con la media de las que va midiendo).
const ALTO_FILA = 57
// Las claves de las cabeceras de grupo, que se pintan siempre (ver elementosDeLista).
const CABECERAS_FIJAS: ReadonlySet<number> = new Set(GRUPOS_PETICION.map(g => claveDeGrupo(g.id)))
const PAGE_SIZE = 2000  // show everything in one scrollable container (like Biblioteca)
const NINGUNO: string[] = []

export function RequestsPage({ onNavigate }: { onNavigate?: (page: string) => void } = {}) {
  // Open a library item's dedicated detail page from a request (its "Tu
  // biblioteca" name): stash the id and switch to the Biblioteca tab.
  const goToLibraryItem = (id: number) => {
    try { sessionStorage.setItem('emuwarez_open_library_item', String(id)) } catch { /* ignore */ }
    onNavigate?.('library')
  }
  // Volver aquí no vuelve a enseñar "Cargando…" ni reinicia los filtros: la
  // sección no se desmonta al cambiar de pestaña, se queda montada y oculta
  // (ver AppShell). Esto solo corre la PRIMERA vez que se entra.
  const [items, setItems] = useState<RequestItemResponse[]>([])
  const [total, setTotal] = useState(0)
  // Cuántas hay sin filtro: con un filtro puesto el subtítulo dice «3 de 141», también con 0 resultados.
  const [totalSinFiltro, setTotalSinFiltro] = useState<number | null>(null)
  const [offset, setOffset] = useState(0)
  const [search, setSearch] = useState('')
  // The input stays bound to `search` for instant typing feedback; loadItems
  // only reacts to `debouncedSearch`, same convention as Biblioteca's search
  // box (LibraryPage.tsx) — searching here used to require pressing Enter.
  const [debouncedSearch, setDebouncedSearch] = useState('')
  useEffect(() => {
    const espera = setTimeout(() => setDebouncedSearch(search), 350)
    return () => clearTimeout(espera)
  }, [search])
  // Las columnas admiten varios valores, como en Biblioteca: lista vacía = sin filtro.
  const [statusFilter, setStatusFilter] = useState<string[]>(NINGUNO)
  const [categoryFilter, setCategoryFilter] = useState<string[]>(NINGUNO)
  const [resolutionFilter, setResolutionFilter] = useState<string[]>(NINGUNO)
  const [sourceFilter, setSourceFilter] = useState<string[]>(NINGUNO)
  const [authorFilter, setAuthorFilter] = useState<string[]>(NINGUNO)
  const [instanceFilter, setInstanceFilter] = useState<string[]>(NINGUNO)
  const [sortBy, setSortBy] = useState(ORDEN_POR_GRUPOS)
  const [facets, setFacets] = useState<{
    categories: { value: string; label: string }[]
    resolutions: string[]; sources: string[]; authors: string[]; statuses: string[]
    instances: { value: string; label: string }[]
  }>({
    categories: [], resolutions: [], sources: [], authors: [], statuses: [], instances: [],
  })
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  // Requests sync is global (shared with the Dashboard's "Peticiones" button
  // and the progress banner), so it can't be launched twice across tabs.
  const { requestsSyncing, requestsStatus, startRequestsSync, lastInvalidatedAt, isAnySyncing } = useSync()

  // Solo para el enlace de la columna Origen, igual que en Subidas: el nombre
  // de la instancia ya viene en cada petición, pero su URL no.
  const instances = useInstancias()
  const [selectedId, setSelectedId] = useState<number | null>(null)
  const [detail, setDetail] = useState<RequestDetailResponse | null>(null)
  const [readiness, setReadiness] = useState<RequestReadinessResponse | null>(null)
  const [detailLoading, setDetailLoading] = useState(false)
  const [showCandidates, setShowCandidates] = useState(false)
  // «Subir seleccionadas»: el botón «Seleccionar» pone casillas en las peticiones que se pueden subir (las mismas que
  // «Listo para subir» del Panel). Lo marcado sobrevive a filtrar y ordenar, y se limpia al salir de Peticiones y al
  // encolar el lote.
  const [modoSeleccion, setModoSeleccion] = useState(false)
  const {
    seleccion, total: totalSeleccion, lleno: loteLleno, alternar: alternarLote, limpiar: limpiarLote,
    podar: podarLote, vigente: seleccionVigente,
  } = useSeleccionLote<RequestItemResponse>()
  // A reload that shows a marked request can't be batched any more (its upload started elsewhere) unmarks it: its
  // checkbox is gone, so it couldn't be unmarked by hand, and «Subir seleccionadas» would still take it.
  useEffect(() => { podarLote(items, peticionSeleccionableEnLote) }, [items, podarLote])
  const [loteAbierto, setLoteAbierto] = useState<EntradaLote[] | null>(null)
  // Si ya se están pidiendo las fichas del lote, y por qué no se pudo abrir alguna.
  const abriendoLote = useRef(false)
  const [errorLote, setErrorLote] = useState<string | null>(null)
  // Cada salida de Peticiones lo sube: un «Subir seleccionadas» que aún esperaba sus fichas no abre el lote al volver.
  const salidas = useRef(0)
  const alternarModoSeleccion = () => {
    if (modoSeleccion) limpiarLote()
    setRowNotice(null)
    setErrorLote(null)
    setModoSeleccion(m => !m)
  }
  // Los grupos plegados se recuerdan en este navegador: es una comodidad de quien mira, no un dato.
  const [plegados, setPlegados] = useState<Set<GrupoPeticion>>(() => {
    try {
      const guardado = JSON.parse(localStorage.getItem(CLAVE_GRUPOS_PLEGADOS) ?? '[]')
      return new Set(Array.isArray(guardado) ? guardado.filter((g): g is GrupoPeticion => typeof g === 'string') : [])
    } catch { return new Set() }
  })
  // El actualizador de estado debe ser puro: el siguiente conjunto se calcula aquí y se guarda aparte.
  const alternarGrupo = (id: GrupoPeticion, plegar?: boolean) => {
    const sig = new Set(plegados)
    if (plegar ?? !sig.has(id)) sig.add(id); else sig.delete(id)
    setPlegados(sig)
    try { localStorage.setItem(CLAVE_GRUPOS_PLEGADOS, JSON.stringify([...sig])) } catch { /* ignore */ }
  }
  // «Ir a»: despliega el grupo y lleva la vista a su cabecera. Con la lista virtualizada la cabecera siempre está en
  // el DOM (es fija), pero lo de encima se pintó con alturas estimadas: al medirse las filas que aparecen, la
  // cabecera puede moverse unos píxeles, así que se vuelve a llevar a su sitio dos fotogramas después.
  // The frames of the last jump still to run: a new jump, or leaving the page (unmount), cancels them. A frame left
  // over from an unmounted list found the next list's group by its id and moved it without the header's margin.
  const jumpFrames = useRef<number[]>([])
  const cancelJump = () => { jumpFrames.current.forEach(cancelAnimationFrame); jumpFrames.current = [] }
  useEffect(() => cancelJump, [])
  const irAlGrupo = (id: GrupoPeticion) => {
    alternarGrupo(id, false)
    cancelJump()
    // Under the sticky column header, not behind it: its measured height is the margin, so the group's header sticks
    // right under it and the group's first row shows whole below that.
    const llevar = () => {
      const list = scrollRef.current
      if (!list) return
      desplazarAlContenedor(list.querySelector<HTMLElement>(`#pet-grupo-${id}`), { block: 'start', margen: stickyHeaderHeight() })
    }
    const frame = (f: () => void) => { jumpFrames.current.push(requestAnimationFrame(f)) }
    frame(() => {
      llevar()
      frame(() => frame(llevar))
    })
  }
  // What the sticky column header covers at the top of the list. On a phone the header is a strip of filters that
  // scrolls away with the cards (only the group's header sticks): nothing.
  const stickyHeaderHeight = () => {
    const thead = theadRef.current
    if (!thead || getComputedStyle(thead).display === 'block') return 0
    return medir(thead).height
  }
  const votesHeaderTip = useTooltip(t('Votos (otros usuarios que la quieren)'))
  const commentsHeaderTip = useTooltip(t('Comentarios'))

  // «Subir»: el mismo asistente que en Biblioteca, sobre el elemento de la biblioteca que casa con la petición y con
  // su alcance (temporada / capítulo) ya elegido.
  // `openUploadOrThrow` lets a failed library read through, so a row's «Subir» can say it didn't open; the detail's
  // button only shows when a match exists, so there it is ignored.
  // `stillCurrent`: a row's «Subir» passes its own check, so a read that comes back after the user moved on (another
  // section, a request's detail) opens nothing.
  const openUploadOrThrow = useCallback(async (libraryItemId: number, preselect?: PreseleccionDePeticion, requestId?: number,
    stillCurrent?: () => boolean) => {
    const libItem = await getLibraryItem(libraryItemId)
    if (stillCurrent && !stillCurrent()) return
    abrirAsistente({ item: libItem, preselect, requestId, origen: 'requests' })
  }, [])

  // «Subir» on a row: the detail is read first, as «Subir seleccionadas» does, for two things the list doesn't carry or
  // may have stale: the row the request refers to (`match.library_target_id`, the season or episode asked for, the one
  // the detail's «Subir a eMuwarez» opens) and whether it can still be uploaded (an upload of it may have started
  // since the list loaded). If it can't, the row doesn't open a second upload: it says so and the list reloads.
  const [rowUploading, setRowUploading] = useState<number | null>(null)
  // The notice names the request it is about, so its «Abrir ficha» opens that one.
  const [rowNotice, setRowNotice] = useState<{ text: string; requestId: number } | null>(null)
  // The «Subir» didn't do what it said: the focus goes to the notice's «Abrir ficha», the way forward. The notice floats
  // over the bottom of the list, so nothing moves under the pointer when it appears.
  const noticeOpenRef = useRef<HTMLButtonElement>(null)
  useEffect(() => { if (rowNotice) noticeOpenRef.current?.focus() }, [rowNotice])
  // Closed by hand: back to the row it is about (its «Subir» if it still has one, else its title).
  const closeRowNotice = () => {
    const id = rowNotice?.requestId
    setRowNotice(null)
    if (id == null) return
    const row = scrollRef.current?.querySelector(`tr[data-request-id="${id}"]`)
    const control = row?.querySelector<HTMLElement>('.pet-upload') ?? row?.querySelector<HTMLElement>('.lib-title-link')
    control?.focus({ preventScroll: true })
  }
  // A wizard that didn't open (another upload in preparation is waiting for its «Dejarla y empezar esta», or the
  // section changed meanwhile) keeps no place for it, or a later ordinary exit would keep the list as it was. While
  // that confirmation is pending the place stays: confirming opens the wizard after all.
  const dropUnopenedWizardPlace = () => {
    if (esDeLaSeccion(window.location.pathname, SECCION_ASISTENTE) || hasPendingOpening()) return
    const place = returnTo.current
    if (!place?.wizard) return
    returnTo.current = place.control === 'upload' ? null : { ...place, wizard: false }
  }
  // The question about the other upload is answered: only «Dejarla y empezar esta» opens this request's wizard. Closing
  // the question or «Volver a la que estaba» (which also lands on the wizard, the other upload's) opens nothing for it,
  // so the place kept for it goes too.
  const { sesion, pendiente } = useSesionAsistente()
  const hadPending = useRef(false)
  useEffect(() => {
    if (hadPending.current && !pendiente) {
      const place = returnTo.current
      if (place?.wizard && sesion?.requestId !== place.wizardFor) {
        returnTo.current = place.control === 'upload' ? null : { ...place, wizard: false }
      }
    }
    hadPending.current = !!pendiente
  }, [pendiente, sesion])
  // Where the user is, as a mark: a detail opened or closed, or Peticiones left, changes it. A row's action that comes back
  // after it changed (even to the same address) does nothing: the user moved on.
  const viewMark = () => `${ultimoDetalle.current}:${salidas.current}`
  const stillAt = (mark: string) => mark === viewMark() && esDeLaSeccion(window.location.pathname, 'requests')
  const uploadFromRow = async (item: RequestItemResponse) => {
    if (rowUploading !== null) return
    setRowUploading(item.id)
    setRowNotice(null)
    const title = `«${requestDisplayTitle(item)}»`
    const mark = viewMark()
    const stillOnList = () => stillAt(mark) && getDetailIdFromPath('requests') == null
    try {
      let d: Awaited<ReturnType<typeof getRequestDetail>>
      try {
        d = await getRequestDetail(item.id)
      } catch {
        if (stillOnList()) setRowNotice({ text: t('No se pudo abrir {title}. Prueba de nuevo.', { title }), requestId: item.id })
        return
      }
      // The user moved on while the request was read: the wizard doesn't take over what they chose instead.
      if (!stillOnList()) return
      const target = d.match ? (d.match.library_target_id ?? d.match.library_item_id ?? item.library_item_id) : null
      const fresh = {
        // The detail's top-level state is the request's own («Sin coincidencia», «Reclamado»…); the list's is the
        // match's, which the detail carries in `match.status` (as RequestDetailPage reads it).
        compatibility_status: d.match ? d.match.status : (d.compatibility_status ?? item.compatibility_status),
        library_item_id: d.library_item_id ?? item.library_item_id,
        readiness_status: d.readiness_status ?? item.readiness_status,
      }
      if (target == null || rowUpload(fresh) === null) {
        setRowNotice({
          text: t('{title} ya no se puede subir desde la lista (su subida ya empezó o cambió su estado).', { title }),
          requestId: item.id,
        })
        // With the list as it is now (its search or filters may have changed while the request was read).
        latestList.current.loadItems(requestedOffset.current, true)
        return
      }
      // Leaving for the wizard: if it closes without uploading, the focus comes back to this «Subir», in its place.
      rememberPlace(item.id, 'upload')
      try {
        await openUploadOrThrow(target, {
          season: item.req_season,
          episode: item.req_scope === 'episode' ? item.req_episode : null,
          tracker: item.tracker,
        }, item.id, stillOnList)
      } catch (e) {
        if (!stillOnList()) return
        // Only a 404 means the library row is gone; anything else is a failed read worth retrying.
        const gone = e instanceof ApiClientError && e.status === 404
        setRowNotice({
          text: gone
            ? t('No se pudo abrir {title}: puede que ya no esté en la biblioteca tras la última sincronización.', { title })
            : t('No se pudo abrir {title}. Prueba de nuevo.', { title }),
          requestId: item.id,
        })
      } finally {
        dropUnopenedWizardPlace()
      }
    } finally {
      setRowUploading(null)
    }
  }
  // The detail's «Subir a eMuwarez»: closing the wizard without uploading comes back to the list where the detail was
  // opened from, like a row's «Subir» does, at that request's title.
  const uploadFromDetail = async (libraryItemId: number, preselect?: PreseleccionDePeticion, requestId?: number) => {
    if (returnTo.current) returnTo.current = { ...returnTo.current, wizard: true, wizardFor: requestId }
    try { await openUploadOrThrow(libraryItemId, preselect, requestId) } catch { /* the detail's button only shows with a match */ }
    finally { dropUnopenedWizardPlace() }
  }

  // The «Subir» link of a request notice on Discord/Telegram: /requests/<id>?subir=1 opens the wizard for that request,
  // like its row's «Subir». When it can't be uploaded now (no match any more, its upload already started) or the read
  // fails, the request's detail opens instead: it says why.
  const uploadFromLink = async (requestId: number) => {
    const mark = viewMark()
    const stillHere = () => stillAt(mark)
    try {
      const d = await getRequestDetail(requestId)
      if (!stillHere()) return
      const target = d.match ? (d.match.library_target_id ?? d.match.library_item_id ?? d.library_item_id) : null
      const fresh = {
        compatibility_status: d.match ? d.match.status : d.compatibility_status,
        library_item_id: d.library_item_id ?? d.match?.library_item_id ?? null,
        readiness_status: d.readiness_status,
      }
      if (target != null && rowUpload(fresh) !== null) {
        // Like a row's «Subir»: closing the wizard without uploading comes back to Peticiones at this request.
        rememberPlace(requestId, 'upload')
        try {
          await openUploadOrThrow(target, {
            season: d.req_season,
            episode: d.req_scope === 'episode' ? d.req_episode : null,
            tracker: d.tracker,
          }, requestId, stillHere)
        } finally {
          dropUnopenedWizardPlace()
        }
        return
      }
    } catch { /* the detail below says what it can */ }
    if (stillHere()) openRequestDetail(requestId)
  }

  // «Ver la subida», on a row or in the detail of a request whose upload is running or queued. The list doesn't carry
  // the job's id, so the active uploads are read once: the one linked to this request opens in Subidas; for an older
  // job not linked to it, the one of its library row (the matched row or the season asked for) to the same tracker,
  // never another tracker's upload of the same file. Without one, Subidas opens on its list, where it is. While the
  // read is out, further presses do nothing (`viewingUpload`).
  const [viewingUpload, setViewingUpload] = useState<number | null>(null)
  // «Para pedir»: how many missing items are due for a request (the count on its button), and whether it is open.
  const [paraPedir, setParaPedir] = useState<number | null>(null)
  const [paraPedirAbierto, setParaPedirAbierto] = useState(false)
  // One generation for both writers of the count: a sync's read and the open window's own read. The latest wins.
  const paraPedirGen = useRef(0)
  useEffect(() => {
    const gen = ++paraPedirGen.current
    getAutoRequestCandidates()
      .then(r => { if (gen === paraPedirGen.current) setParaPedir(r.candidates.length) })
      .catch(() => { if (gen === paraPedirGen.current) setParaPedir(null) })
  }, [requestsStatus?.last_sync_at, lastInvalidatedAt])
  const paraPedirLeido = useCallback((n: number) => {
    ++paraPedirGen.current
    setParaPedir(n)
  }, [])
  const viewingRef = useRef(false)
  const viewUpload = async (item: RequestItemResponse, libraryIds: (number | null | undefined)[] = [item.library_item_id]) => {
    if (viewingRef.current) return
    viewingRef.current = true
    setViewingUpload(item.id)
    const mark = viewMark()
    let jobId: number | null = null
    try {
      // A job waiting for its slot ('ready' at stage 'queued') counts as uploading too, as the readiness says.
      const jobs = (await getUploads({ status: [...ACTIVE_JOB_STATUSES, 'ready'].join(','), limit: 200 }))
        .filter(j => j.status !== 'ready' || j.stage === 'queued')
      const tracker = item.tracker ?? 'emu'
      const rows = new Set(libraryIds.filter((id): id is number => id != null))
      // A row knows only the matched row; a season or episode asked for is in the request's detail.
      if (libraryIds.length === 1 && item.req_scope && item.req_scope !== 'all') {
        const d = await getRequestDetail(item.id).catch(() => null)
        if (d?.match?.library_target_id != null) rows.add(d.match.library_target_id)
      }
      const job = jobs.find(j => j.request_item_id === item.id && (j.tracker ?? 'emu') === tracker)
        ?? jobs.find(j => j.request_item_id == null && j.library_item_id != null && rows.has(j.library_item_id)
          && (j.tracker ?? 'emu') === tracker)
      jobId = job?.id ?? null
    } catch { /* Subidas opens anyway: the upload is in its list */ }
    viewingRef.current = false
    setViewingUpload(null)
    // The user moved on while the uploads were read (another section, another detail, the list): they stay there.
    if (!stillAt(mark)) return
    // No job found: Subidas opens on its list, not on a job an earlier press left waiting there.
    try {
      if (jobId != null) sessionStorage.setItem('emuwarez_open_upload', String(jobId))
      else sessionStorage.removeItem('emuwarez_open_upload')
    } catch { /* ignore */ }
    onNavigate?.('uploads')
  }

  // Where the list was when a request's detail or the wizard took its place: which row, which of its controls (its
  // title, or the «Subir» that opened the wizard) and how far down. Coming back («Volver a Peticiones», Back, or the
  // wizard closed without uploading) puts the list there again and the focus on that control.
  // `wizard`: the place was kept for the upload wizard (a row's «Subir», or the «Subir a eMuwarez» of a detail opened from it).
  // `wizardFor`: the request whose wizard the place waits for (the row's own, or a detail opened from its detail).
  const returnTo = useRef<{
    id: number; control: 'title' | 'upload'; scrollTop: number | null; wizard?: boolean; wizardFor?: number
  } | null>(null)
  const rememberPlace = (id: number, control: 'title' | 'upload') => {
    const list = scrollRef.current
    // Only from the list: a request opened from another request's detail goes back to the row the list was left on.
    if (list) {
      returnTo.current = { id, control, scrollTop: list.scrollTop, wizard: control === 'upload', wizardFor: control === 'upload' ? id : undefined }
    }
  }
  // `fallbackId`: the request whose detail just closed, when no place was kept for it (opened by its URL, from a
  // notification or the Panel): its row, wherever it is in the list.
  const restorePlace = (fallbackId?: number | null) => {
    const place = returnTo.current ?? (fallbackId != null ? { id: fallbackId, control: 'title' as const, scrollTop: null } : null)
    returnTo.current = null
    const list = scrollRef.current
    if (!place) return
    // The list is still loading (a detail opened by its address can come back before it): the place waits for it.
    if (!list) { pendingRestore.current = place; return }
    // Its row is in a folded group: the group's header, which shows it, takes the focus.
    const group = gruposRef.current.find(g => g.items.some(i => i.id === place.id))
    if (group && plegadosRef.current.has(group.id)) {
      const toggle = list.querySelector<HTMLElement>(`#pet-grupo-${group.id} .pet-grupo-boton`)
      if (toggle) {
        toggle.focus({ preventScroll: true })
        desplazarAlContenedor(toggle, { block: 'nearest', margen: stickyHeaderHeight() + 44 })
        return
      }
    }
    // Where the row should be in a virtualized list that hasn't painted it: its place among the rows, at the estimated
    // height, in the middle of the view. Close enough: the list paints well past what shows.
    const estimate = () => {
      const i = elementosRef.current.findIndex(e => e.tipo === 'peticion' && e.item.id === place.id)
      return i < 0 ? null : Math.max(0, i * ALTO_FILA - list.clientHeight / 2)
    }
    let estimated = place.scrollTop == null
    const top = place.scrollTop ?? estimate()
    if (top == null) return
    list.scrollTop = top
    // A virtualized list paints the rows of the new position after its scroll event: a few frames at most.
    let frames = 0
    const focusRow = () => {
      const row = list.querySelector(`tr[data-request-id="${place.id}"]`)
      const control = (place.control === 'upload' ? row?.querySelector<HTMLElement>('.pet-upload') : null)
        ?? row?.querySelector<HTMLElement>('.lib-title-link')
      if (control) {
        control.focus({ preventScroll: true })
        // If the list changed meanwhile (a reload, another order), bring the row into view under the sticky headers.
        desplazarAlContenedor(row as HTMLElement, { block: 'nearest', margen: stickyHeaderHeight() + 44 })
      } else if (++frames < 6) requestAnimationFrame(focusRow)
      else if (!estimated) {
        // The kept position doesn't show it any more (the list moved on): look where it is now.
        estimated = true
        const again = estimate()
        if (again == null) return
        frames = 0
        list.scrollTop = again
        requestAnimationFrame(focusRow)
      }
    }
    focusRow()
  }
  // A place waiting for the list to mount; dropped when the user opens another detail or leaves Peticiones.
  const pendingRestore = useRef<{ id: number; control: 'title' | 'upload'; scrollTop: number | null } | null>(null)
  useEffect(() => {
    const place = pendingRestore.current
    if (!place || !scrollRef.current) return
    pendingRestore.current = null
    returnTo.current = place
    restorePlace()
  })
  const [restoreTick, setRestoreTick] = useState(0)
  useEffect(() => { if (restoreTick > 0) restorePlace(closedDetailId.current) }, [restoreTick])  // eslint-disable-line react-hooks/exhaustive-deps -- only when a detail closed; it reads refs

  const computeFacets = (list: RequestItemResponse[]) => {
    const uniq = (vals: (string | null | undefined)[]) =>
      Array.from(new Set(vals.filter((v): v is string => !!v && v.trim() !== ''))).sort()
    const labels = new Map<string, string>()
    for (const item of list) {
      const kind = requestContentKind(item)
      if (!kind && !item.category?.trim()) continue
      const value = kind ? `@kind:${kind}` : `@kind:raw:${item.category}`
      labels.set(value, typeLabel(item))
    }
    return {
      categories: [...labels].map(([value, label]) => ({ value, label }))
        .sort((a, b) => a.label.localeCompare(b.label)),
      // Sin nada pedido la celda dice «Cualquiera», y por eso se filtra.
      resolutions: uniq(list.map(i => valorPedido(i.requested_resolution))),
      sources: uniq(list.map(i => valorPedido(i.requested_source))),
      authors: uniq(list.map(i => i.author)),
      // Null reads as "no library match", which the filter knows by name —
      // don't let uniq() drop it or that state stays unfilterable.
      statuses: uniq(list.map(i => i.compatibility_status || 'Sin coincidencia')),
      // Origen: las instancias que atienden alguna petición, con el nombre que enseña la columna.
      instances: Array.from(new Map(list.filter(i => i.instance_id != null)
        .map(i => [String(i.instance_id), i.instance_name ?? i.instance_type ?? String(i.instance_id)])))
        .map(([value, label]) => ({ value, label }))
        .sort((a, b) => a.label.localeCompare(b.label)),
    }
  }

  // No filter active — loadItems' own response IS the full unfiltered
  // dataset, so it can double as the facets source (see loadItems below)
  // instead of loadFacets firing a second, identical request for it.
  const isUnfiltered = !debouncedSearch && [statusFilter, categoryFilter, resolutionFilter, sourceFilter, authorFilter, instanceFilter]
    .every(f => f.length === 0)

  // Solo cuenta la última petición: marcar varias casillas seguidas lanza
  // varias, y una vieja más lenta no pisa la nueva (igual que en Biblioteca).
  // Con `silencioso`, una recarga en segundo plano que falla deja la tabla que ya había; si aún no hay respuesta
  // buena para los filtros de ahora (la de un filtro nuevo se ha tirado), avisa como cualquier otra.
  const ultimaCarga = useRef(0)
  const sinRespuestaBuena = useRef(true)
  // The page the newest load asked for: `offset` only moves when its answer lands, so a reload in between must not
  // ask for the old page (and, being newer, drop the first page a changed filter is waiting for).
  const requestedOffset = useRef(0)
  const loadItems = useCallback(async (off = 0, silencioso = false) => {
    const esta = ++ultimaCarga.current
    requestedOffset.current = off
    if (!silencioso) sinRespuestaBuena.current = true
    const callar = silencioso && !sinRespuestaBuena.current
    setLoading(true)
    if (!callar) setError(null)
    try {
      const res = await getRequests({
        search: debouncedSearch || undefined,
        status: statusFilter,
        category: categoryFilter,
        resolution: resolutionFilter,
        source: sourceFilter,
        author: authorFilter,
        instance_id: instanceFilter.map(Number),
        sort: sortBy === ORDEN_POR_GRUPOS ? 'points_desc' : sortBy,
        limit: PAGE_SIZE,
        offset: off,
      })
      if (esta !== ultimaCarga.current) return
      sinRespuestaBuena.current = false
      setError(null)
      setItems(res.items)
      setTotal(res.total)
      setOffset(off)
      if (isUnfiltered && off === 0) {
        setFacets(computeFacets(res.items))
        setTotalSinFiltro(res.total)
      }
    } catch (e: unknown) {
      if (esta === ultimaCarga.current && !callar) setError(e instanceof Error ? e.message : t('Error cargando peticiones'))
    } finally {
      if (esta === ultimaCarga.current) setLoading(false)
    }
  }, [debouncedSearch, statusFilter, categoryFilter, resolutionFilter, sourceFilter, authorFilter, instanceFilter, sortBy, isUnfiltered])
  // The reload a row's refused «Subir» asks for uses the list as it is when the answer comes, not when it was pressed.
  const latestList = useRef({ loadItems })
  latestList.current = { loadItems }

  // Populate filter dropdown options from the full (unfiltered) dataset so they
  // stay stable regardless of the active filters. Only needed when a filter
  // IS currently active — otherwise loadItems' own unfiltered response
  // already covers it (see isUnfiltered above), and calling this too would
  // just fire the exact same request twice.
  const loadFacets = useCallback(async () => {
    try {
      const res = await getRequests({ sort: 'created_desc', limit: PAGE_SIZE, offset: 0 })
      setFacets(computeFacets(res.items))
      setTotalSinFiltro(res.total)
    } catch { /* optional */ }
  }, [])

  // Reload the table whenever a filter, the search box (debounced), or the
  // sort order changes. On mount this IS the unfiltered load (all filters
  // start empty), so there's no separate loadFacets() call needed here.
  useEffect(() => {
    loadItems(0)
    // eslint-disable-next-line react-hooks/exhaustive-deps -- solo al cambiar un filtro o el orden
  }, [debouncedSearch, statusFilter, categoryFilter, resolutionFilter, sourceFilter, authorFilter, instanceFilter, sortBy])

  // Reload table + facets whenever what's loaded stops being valid: a global
  // sync finishing (peticiones u otra), or coming back to the tab.
  useEffect(() => {
    if (lastInvalidatedAt) {
      loadItems(0, true)
      if (!isUnfiltered) loadFacets()
      // La ficha abierta también; se descarta si mientras tanto se abre otra, se cierra o ya llegó una más nueva.
      if (selectedId !== null) {
        const esta = ultimoDetalle.current
        const pedida = ++pedidaFicha.current
        Promise.all([getRequestDetail(selectedId), getReadiness(selectedId).catch(() => null)]).then(([d, rr]) => {
          if (esta !== ultimoDetalle.current || pedida <= aplicadaFicha.current) return
          aplicadaFicha.current = pedida
          setDetail(d)
          setReadiness(rr as RequestReadinessResponse | null)
        }).catch(() => {})
      }
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- solo cuando algo invalida la lista
  }, [lastInvalidatedAt])

  // Keeps /requests/:id in sync with whichever request's detail is open.
  // Solo vale el detalle de la última petición abierta: la campana puede abrir dos seguidas, y la primera,
  // si llega la última, dejaba su ficha bajo el id de la segunda.
  const ultimoDetalle = useRef(0)
  // Abrir y refrescar la ficha piden en orden: una respuesta más vieja que la última aplicada se tira.
  const pedidaFicha = useRef(0)
  const aplicadaFicha = useRef(0)
  // `restore`: back to the list where it was left, with the focus on the row (not when leaving Peticiones). Only when a
  // detail was open: every change of section also passes through here (popstate), and must not take the place kept
  // for the wizard.
  const detailOpen = useRef(false)
  // Which request's detail is open, and the one that just closed (for its row, when no place was kept for it).
  const openDetailId = useRef<number | null>(null)
  const closedDetailId = useRef<number | null>(null)
  const closeRequestDetail = (restore = true) => {
    if (restore && detailOpen.current) {
      closedDetailId.current = openDetailId.current
      setRestoreTick(n => n + 1)
    }
    detailOpen.current = false
    openDetailId.current = null
    ultimoDetalle.current++
    closeDetailPath('requests')
    setSelectedId(null)
    setDetail(null)
    setReadiness(null)
    setDetailLoading(false)
    setShowCandidates(false)
  }

  const openRequestDetail = async (id: number) => {
    pendingRestore.current = null
    rememberPlace(id, 'title')
    detailOpen.current = true
    openDetailId.current = id
    const esta = ++ultimoDetalle.current
    const pedida = ++pedidaFicha.current
    pushDetailPath('requests', id)
    setSelectedId(id)
    setShowCandidates(false)
    setDetailLoading(true)
    try {
      const [d, rr] = await Promise.allSettled([
        getRequestDetail(id),
        getReadiness(id).catch(() => null),
      ])
      if (esta !== ultimoDetalle.current || pedida <= aplicadaFicha.current) return
      aplicadaFicha.current = pedida
      setDetail(d.status === 'fulfilled' ? d.value : null)
      setReadiness(rr.status === 'fulfilled' && rr.value !== null ? rr.value as RequestReadinessResponse : null)
    } catch { if (esta === ultimoDetalle.current) setDetail(null) }
    finally { if (esta === ultimoDetalle.current) setDetailLoading(false) }
  }

  const handleRowClick = async (id: number) => {
    if (selectedId === id) { closeRequestDetail(); return }
    await openRequestDetail(id)
  }

  // What the wizard queues changes the request's state. Its row has no «Subir» to come back to any more.
  useAlEncolarSubida(() => {
    if (returnTo.current?.wizard) returnTo.current = null
    loadItems(offset)
  })

  // Deep link from the Dashboard "Recomendaciones" panel: open a specific
  // request's detail when its id se apuntó antes de venir aquí. Al ENTRAR y
  // no al montar: la sección ya no se levanta de cero en cada visita (ver
  // context/SeccionVisible).
  useAlEntrar(() => {
    let stashed: string | null = null
    try {
      stashed = sessionStorage.getItem('emuwarez_open_request')
      if (stashed) sessionStorage.removeItem('emuwarez_open_request')
    } catch { /* ignore */ }
    const id = stashed ? parseInt(stashed, 10) : NaN
    const backFromWizard = keptForWizard.current
    keptForWizard.current = false
    // Kept only for a straight return from the wizard: through another section (the sidebar moves with pushState, so
    // no popstate saw it), the list starts afresh like after any other exit.
    if (backFromWizard && previousSection() !== SECCION_ASISTENTE) {
      returnTo.current = null
      resetList()
      if (Number.isNaN(id)) return
    }
    if (!Number.isNaN(id)) {
      returnTo.current = null
      if (backFromWizard) resetList()
      handleRowClick(id)
      return
    }
    // Back from the wizard a row's «Subir» opened, without uploading: the focus goes back to that «Subir».
    if (returnTo.current?.wizard) restorePlace()
  })

  function quitarFiltros() {
    setSearch(''); setDebouncedSearch('')
    setStatusFilter(NINGUNO); setCategoryFilter(NINGUNO); setResolutionFilter(NINGUNO)
    setSourceFilter(NINGUNO); setAuthorFilter(NINGUNO); setInstanceFilter(NINGUNO)
    setOffset(0)
  }
  // Al salir, de vuelta a la tabla sin filtros, con el orden por defecto y sin nada marcado.
  const resetList = () => {
    quitarFiltros()
    setSortBy(ORDEN_POR_GRUPOS)
  }
  // Leaving for the wizard from a row's «Subir» keeps the list as it was (search, filters, order), so closing the wizard
  // comes back to that same list, at the place of that «Subir». Only straight back: once the app moves on to another
  // section instead (every move passes through popstate), the list starts afresh like after any other exit.
  const keptForWizard = useRef(false)
  useEffect(() => {
    const onPopState = () => {
      if (!keptForWizard.current) return
      const path = window.location.pathname
      if (esDeLaSeccion(path, SECCION_ASISTENTE) || esDeLaSeccion(path, 'requests')) return
      keptForWizard.current = false
      returnTo.current = null
      resetList()
    }
    window.addEventListener('popstate', onPopState)
    return () => window.removeEventListener('popstate', onPopState)
    // eslint-disable-next-line react-hooks/exhaustive-deps -- one listener; it only reads refs and state setters
  }, [])
  useAlSalir(() => {
    // Leaving for the wizard keeps the place of the «Subir» that opened it; anything else starts afresh next time.
    const toWizard = !!returnTo.current?.wizard
    if (!toWizard) returnTo.current = null
    pendingRestore.current = null
    keptForWizard.current = toWizard
    closeRequestDetail(false)
    if (!toWizard) resetList()
    salidas.current++
    limpiarLote()
    setModoSeleccion(false)
    setLoteAbierto(null)
    setErrorLote(null)
  })

  // «Subir seleccionadas»: la fila a la que se refiere cada petición, la misma que abre su «Subir a eMuwarez» (la
  // temporada o el capítulo pedidos, `match.library_target_id`, que la lista no trae: sin temporada pedida es la fila
  // que cruzó), y el modal de «Subir por lotes» con la petición y su alcance. Las que ya no están se dicen y el resto
  // sigue.
  const subirSeleccionadas = async () => {
    if (abriendoLote.current) return
    abriendoLote.current = true
    setErrorLote(null)
    try {
      const fichas = new Map<number, Promise<LibraryItemResponse>>()
      const fichaDe = (id: number) => {
        if (!fichas.has(id)) fichas.set(id, getLibraryItem(id))
        return fichas.get(id)!
      }
      // Each one is read again first: one hidden by the filter isn't in the reloaded list, so its upload may have
      // started (or it may have been filled) since it was marked.
      const yaNoSeleccionables = new Set<number>()
      const filaDe = async (p: RequestItemResponse): Promise<LibraryItemResponse> => {
        // The detail carries the request's own readiness but not the list's match columns (`library_item_id` and
        // `compatibility_status` come from the list's join; the detail has its match under `match`).
        const d = await getRequestDetail(p.id)
        if (!d.match || !peticionSeleccionableEnLote({ ...p, readiness_status: d.readiness_status })) {
          yaNoSeleccionables.add(p.id)
          throw new Error('no seleccionable')
        }
        if (p.req_season == null) return fichaDe(p.library_item_id!)
        return fichaDe(d.match.library_target_id ?? d.match.library_item_id ?? p.library_item_id!)
      }
      const salidasAntes = salidas.current
      // Si lo marcado cambia mientras se piden las fichas, se prepara otra vez con lo de ahora (las fichas ya pedidas
      // no se repiten); salir de la página lo deja.
      let marcadas = seleccionVigente()
      let peticiones: RequestItemResponse[]
      let resultados: PromiseSettledResult<LibraryItemResponse>[]
      for (;;) {
        peticiones = [...marcadas.values()]
        // Only this attempt's reads count: a request found closed before may fail to load now.
        yaNoSeleccionables.clear()
        resultados = await Promise.allSettled(peticiones.map(filaDe))
        if (salidas.current !== salidasAntes) return
        const ahora = seleccionVigente()
        if (ahora === marcadas) break
        marcadas = ahora
      }
      const entradas: EntradaLote[] = []
      const perdidas: string[] = []
      const cerradas: RequestItemResponse[] = []
      resultados.forEach((r, i) => {
        if (r.status === 'fulfilled') entradas.push(entradaDePeticion(peticiones[i], r.value))
        else if (yaNoSeleccionables.has(peticiones[i].id)) cerradas.push(peticiones[i])
        else perdidas.push(`«${requestDisplayTitle(peticiones[i])}»`)
      })
      // Those that can't be batched any more are unmarked and named; the rest of the batch goes on.
      if (cerradas.length > 0) podarLote(cerradas, () => false)
      const avisos: string[] = []
      if (cerradas.length > 0) {
        const titulos = cerradas.map(p => `«${requestDisplayTitle(p)}»`)
        avisos.push(titulos.length === 1
          ? t('{title} ya no está lista para subir (su subida ya empezó o se cerró): se ha desmarcado.', { title: titulos[0] })
          : t('{titles} ya no están listas para subir (su subida ya empezó o se cerraron): se han desmarcado.', { titles: titulos.join(', ') }))
      }
      if (perdidas.length > 0) {
        avisos.push(perdidas.length === 1
          ? t('No se pudo abrir {title}: puede que ya no esté en la biblioteca tras la última sincronización.', { title: perdidas[0] })
          : t('No se pudieron abrir {titles}: puede que ya no estén en la biblioteca tras la última sincronización.', { titles: perdidas.join(', ') }))
      }
      if (avisos.length > 0) setErrorLote(avisos.join(' '))
      if (entradas.length > 0) setLoteAbierto(entradas)
    } finally {
      abriendoLote.current = false
    }
  }

  // Deep link: /requests/:id. On mount this only OPENS (never force-closes on
  // a bare /requests) — the sessionStorage/CustomEvent hand-offs above land
  // on a bare /requests path themselves and may resolve the same tick, so
  // unconditionally closing here on mount would win the race and wipe out
  // whatever they just opened. Closing on a bare path is left to real
  // back/forward navigation (popstate), which happens well after mount.
  useEffect(() => {
    const id = getDetailIdFromPath('requests')
    const params = new URLSearchParams(window.location.search)
    if (id != null && params.has('subir')) {
      // The address keeps the request, not the «open the wizard» order: a reload or Back doesn't open it again.
      window.history.replaceState({}, '', `/requests/${id}`)
      void uploadFromLink(id)
    } else if (id != null) openRequestDetail(id)

    const onPopState = () => {
      const popId = getDetailIdFromPath('requests')
      // Back to the list only within Peticiones: leaving for another section restores nothing on a hidden list.
      if (popId == null) closeRequestDetail(esDeLaSeccion(window.location.pathname, 'requests'))
      else openRequestDetail(popId)
    }
    window.addEventListener('popstate', onPopState)
    return () => window.removeEventListener('popstate', onPopState)
    // eslint-disable-next-line react-hooks/exhaustive-deps -- one listener; it only reads refs and state setters
  }, [])

  const displayItems = items
  const agrupada = sortBy === ORDEN_POR_GRUPOS
  // Memorizados: FilasVirtuales reajusta las columnas cuando cambia la lista, y una lista nueva en cada pintado lo
  // haría siempre.
  const gruposVisibles = useMemo(() => (agrupada ? agruparPeticiones(displayItems) : []), [agrupada, displayItems])
  // Pasadas las UMBRAL_VIRTUAL peticiones solo se pintan las que se ven (FilasVirtuales).
  const virtual = displayItems.length > UMBRAL_VIRTUAL
  const elementos = useMemo<ElementoDeLista<RequestItemResponse>[]>(() => (
    agrupada ? elementosDeLista(gruposVisibles, plegados) : displayItems.map(item => ({ tipo: 'peticion' as const, item }))
  ), [agrupada, gruposVisibles, plegados, displayItems])
  const elementosRef = useRef(elementos)
  elementosRef.current = elementos
  const gruposRef = useRef(gruposVisibles)
  gruposRef.current = gruposVisibles
  const plegadosRef = useRef(plegados)
  plegadosRef.current = plegados
  const scrollRef = useRef<HTMLDivElement>(null)
  const theadRef = useRef<HTMLTableSectionElement>(null)
  // Las peticiones reales no traen votos ni comentarios: sin dato, sin columna.
  const hayVotos = displayItems.some(i => i.votes != null)
  const hayComentarios = displayItems.some(i => i.comments != null)

  // Six columns, most of them two lines (as Biblioteca): the title with its type, season and tracker; the reward with
  // the votes and comments under it; what is asked (resolution over source); the state with its Radarr/Sonarr under
  // it; who asked and when; and the row's action.
  const columnas = 6
  // «Seleccionar» solo sale si hay algo que marcar (o el modo ya está puesto). Lo marcado que el filtro de ahora no
  // enseña se cuenta aparte en la barra.
  const haySeleccionables = displayItems.some(peticionSeleccionableEnLote)
  const idsALaVista = modoSeleccion ? new Set(displayItems.map(i => i.id)) : null
  const ocultasPorFiltro = idsALaVista ? [...seleccion.keys()].filter(id => !idsALaVista.has(id)).length : 0
  // The row's action. «Subir»: outlined in the accent on a ready row, neutral on a partial one; nothing on the rest,
  // whose reason is in the Compatibilidad cell. A request whose upload is running or queued gets «Ver la subida»
  // instead, never a second «Subir». Neither opens the row's detail (the whole row does that). Not while «Seleccionar»
  // is on: the checkbox is the row's action then, and leaving the page would drop what was marked.
  const actionKind = (item: RequestItemResponse): 'view' | 'upload' | null => {
    if (modoSeleccion) return null
    if (item.readiness_status === 'uploading') return 'view'
    return rowUpload(item) ? 'upload' : null
  }
  // On the phone the action sits at the end of the card's first line, after the reward. Every card of a group (of the
  // whole list, when flat) with any action keeps a slot of the same width for it, empty or not, so the rewards line up
  // on one right edge: `slots` says which slot, by the widest action there.
  const slots = useMemo(() => {
    const widest = (list: RequestItemResponse[]) => {
      const kinds = new Set(list.map(actionKind))
      return kinds.has('view') ? 'view' : kinds.has('upload') ? 'upload' : null
    }
    return new Map<GrupoPeticion | null, 'view' | 'upload' | null>(agrupada
      ? gruposVisibles.map(g => [g.id, widest(g.items)])
      : [[null, widest(displayItems)]])
    // eslint-disable-next-line react-hooks/exhaustive-deps -- actionKind only reads modoSeleccion
  }, [agrupada, gruposVisibles, displayItems, modoSeleccion])
  const rowAction = (item: RequestItemResponse) => {
    if (modoSeleccion) return null
    const title = requestDisplayTitle(item)
    if (item.readiness_status === 'uploading') {
      return (
        <button
          type="button"
          className="btn btn-secondary btn-sm pet-view-upload"
          aria-label={t('Ver la subida de «{title}»', { title })}
          aria-busy={viewingUpload === item.id || undefined}
          onClick={e => { e.stopPropagation(); viewUpload(item) }}
        >
          {t('Ver la subida')}
        </button>
      )
    }
    const kind = rowUpload(item)
    if (!kind) return null
    const tracker = item.tracker_nombre ?? 'eMuwarez'
    const busy = rowUploading === item.id
    return (
      <button
        type="button"
        className={`btn btn-sm pet-upload pet-upload-${kind}`}
        aria-label={kind === 'ready'
          ? t('Subir «{title}» a {tracker}', { title, tracker })
          : t('Subir lo que tienes de «{title}» a {tracker}', { title, tracker })}
        aria-busy={busy || undefined}
        aria-disabled={(rowUploading !== null && !busy) || undefined}
        onClick={e => { e.stopPropagation(); uploadFromRow(item) }}
      >
        <UploadButtonIcon /> {t('Subir')}
      </button>
    )
  }

  const fila = (item: RequestItemResponse) => {
    const partes = requestTitleParts(item)
    const hasExtra = partes.scope || (item.tracker && item.tracker !== 'emu')
    const slot = slots.get(agrupada ? grupoDePeticion(item) : null)
    return (
    <tr
      key={item.id}
      data-request-id={item.id}
      onClick={() => handleRowClick(item.id)}
      className={`clickable${selectedId === item.id ? ' row-selected' : ''}${slot ? ` pet-slot-${slot}` : ''}`}
    >
      {/* Below 760 px the row is a card (peticiones.css): the pet-col-* classes say what goes on each line. */}
      <td className="pet-col-titulo">
        <div className="pet-titulo-fila">
          {/* La casilla va dentro de la celda Título, no en una columna nueva: `columnas` cuenta las de la tabla. */}
          {modoSeleccion && (peticionSeleccionableEnLote(item) ? (
            <CasillaLote
              item={item} titulo={requestDisplayTitle(item)} seleccionado={seleccion.has(item.id)}
              bloqueada={loteLleno} onAlternar={alternarLote}
            />
          ) : (
            // El hueco de la casilla, para que los títulos sigan alineados: esta no se puede subir en lote.
            <span className="pet-casilla-hueco" aria-hidden="true" />
          ))}
          <RequestPoster url={item.poster_url} category={item.content_kind ?? item.category} />
          {/* The name on top; below it the type, then the season or episode asked for and the tracker, if any. */}
          <div className="pet-min-0 pet-titulo-texto">
            <HoverTitle
              className="lib-title-link"
              href={`/requests/${item.id}`}
              onClick={e => { e.stopPropagation(); handleRowClick(item.id) }}
              tip={t('Abrir ficha')}
            >
              <DetailTitleText title={partes.name} />
            </HoverTitle>
            <div className="pet-line2">
              <span className="pet-tipo">{typeLabel(item)}</span>
              {hasExtra && (
                <span className="pet-titulo-extra">
                  {partes.scope && <span className="pet-alcance">{partes.scope}</span>}
                  <ChipTracker tracker={item.tracker} nombre={item.tracker_nombre} />
                </span>
              )}
            </div>
          </div>
        </div>
      </td>
      <td className="pet-col-reward">
        <div className="pet-puntos">{item.points != null ? <><IconoPuntos />{fmtNum(item.points)}</> : <span className="pet-muted">—</span>}</div>
        {(hayVotos || hayComentarios) && (
          <div className="pet-line2 pet-stats">
            {hayVotos && <span className="pet-stat"><VotesIcon /><span className="solo-lector">{t('Votos')}</span>{item.votes ?? '—'}</span>}
            {hayComentarios && <span className="pet-stat"><CommentsIcon /><span className="solo-lector">{t('Comentarios')}</span>{item.comments ?? '—'}</span>}
          </div>
        )}
      </td>
      <td className="pet-col-asked">
        <div className="pet-asked-res"><AskedValue value={item.requested_resolution} /></div>
        <div className="pet-line2"><AskedValue value={item.requested_source} /></div>
      </td>
      <td className="pet-col-compat">
        <CompatibilityState item={item} grouped={agrupada} />
        {item.instance_type && (
          <div className="pet-line2 pet-col-origen"><OriginCell item={item} instances={instances} quiet /></div>
        )}
      </td>
      <td className={`pet-col-autor${item.is_mine && item.author ? ' pet-col-autor-mio' : ''}`}>
        <div className="pet-author"><AuthorCell author={item.author} isMine={item.is_mine} /></div>
        <div className="pet-line2"><CreatedAt createdAt={item.created_at} /></div>
      </td>
      <td className="pet-col-action">{rowAction(item)}</td>
    </tr>
    )
  }

  const cabeceraDeGrupo = (g: { id: GrupoPeticion; titulo: string; ayuda: string; items: RequestItemResponse[] }) => {
    const plegado = plegados.has(g.id)
    return (
      <tr className={`pet-grupo-cab pet-bloque-${g.id}`} id={`pet-grupo-${g.id}`}>
        <th scope="rowgroup" colSpan={columnas} className="pet-grupo-th">
          <button type="button" className="pet-grupo-boton" aria-expanded={!plegado} onClick={() => alternarGrupo(g.id)}>
            <IconoDesplegar abierto={!plegado} size={12} />
            <span className="pet-grupo-titulo">{g.titulo}</span>
            <span className="pet-grupo-n">{g.items.length}</span>
            <span className="pet-grupo-ayuda">{g.ayuda}</span>
          </button>
        </th>
      </tr>
    )
  }
  const pintarElemento = (e: ElementoDeLista<RequestItemResponse>) => (e.tipo === 'grupo' ? cabeceraDeGrupo(e.grupo) : fila(e.item))

  const totalPages = Math.ceil(total / PAGE_SIZE)
  const currentPage = Math.floor(offset / PAGE_SIZE) + 1

  return (
    <div data-tour="requests-content" className="pet-pagina">
      {selectedId !== null ? (
        (detailLoading || !detail) ? (
          <div className="pet-cargando"><LoadingState label={t('Cargando petición…')} /></div>
        ) : (
          <RequestDetailPage
            instances={instances}
            item={detail}
            readiness={readiness}
            onBack={() => closeRequestDetail()}
            onShowCandidates={() => setShowCandidates(true)}
            onUpload={uploadFromDetail}
            onOpenLibraryItem={goToLibraryItem}
            onViewUpload={ids => viewUpload(detail, ids)}
            viewingUpload={viewingUpload === detail.id}
          />
        )
      ) : (
      <>
        <div className="page-header">
          <div>
            <h1 className="page-title">{t('Peticiones')}</h1>
            <div className="page-subtitle">
              {!isUnfiltered && totalSinFiltro != null
                ? (totalSinFiltro === 1 ? t('{n} de 1 petición', { n: total }) : t('{n} de {total} peticiones', { n: total, total: totalSinFiltro }))
                : total === 1 ? t('1 petición') : total > 0 ? t('{n} peticiones', { n: total }) : t('Peticiones activas cruzadas con tu biblioteca local')}
            </div>
          </div>
          <div className="pet-fila">
            <Tooltip content={t('Lo que Radarr y Sonarr llevan días sin encontrar y el tracker no tiene: para pedirlo')}>
              <button type="button" className="btn btn-secondary btn-sm" onClick={() => setParaPedirAbierto(true)}>
                {paraPedir ? t('Para pedir ({n})', { n: paraPedir }) : t('Para pedir')}
              </button>
            </Tooltip>
            {paraPedirAbierto && <AutoRequestsModal onClose={() => setParaPedirAbierto(false)} onChanged={paraPedirLeido}
              refreshKey={`${requestsStatus?.last_sync_at ?? ''}|${lastInvalidatedAt ?? ''}`} />}
            <SyncInfo
              syncStatus={requestsStatus}
              onSync={startRequestsSync}
              syncing={requestsSyncing}
              blocked={isAnySyncing && !requestsSyncing}
              label={t('Sincronizar peticiones')}
              title={t('Descarga de eMuwarez las peticiones activas y las cruza con tu biblioteca local para ver cuáles puedes cubrir. Limitado a una vez por hora.')}
            />
          </div>
        </div>

        <div className="filters-bar">
          <input
            className="form-input pet-buscar"
            type="search"
            aria-label={t('Buscar peticiones por título')}
            autoComplete="off"
            placeholder={t('Buscar por título…')}
            value={search}
            onChange={e => setSearch(e.target.value)}
            onKeyDown={e => e.key === 'Enter' && loadItems(0)}
          />
          <select className="form-input form-select pet-orden" aria-label={t('Ordenar peticiones')} value={sortBy} onChange={e => setSortBy(e.target.value)}>
            {SORT_OPTIONS.map(s => <option key={s.value} value={s.value}>{s.label}</option>)}
          </select>
          {(haySeleccionables || modoSeleccion) && (
            <Tooltip content={t('Marca varias peticiones listas para subirlas de una vez')}>
              <button
                type="button"
                className={`btn btn-secondary btn-sm pet-seleccionar${modoSeleccion ? ' lote-boton-activo' : ''}`}
                onClick={alternarModoSeleccion}
                aria-pressed={modoSeleccion}
              >
                {t('Seleccionar')}
              </button>
            </Tooltip>
          )}
        </div>

        {/* Solo bloquea la PRIMERA vez, cuando todavía no hay nada que enseñar.
            Al ordenar o filtrar la tabla se queda puesta: cambiarla por un
            "Cargando…" para volver medio segundo después es un parpadeo, y
            encima te deja sin la referencia de lo que estabas mirando. */}
        {loading && items.length === 0 && isUnfiltered ? (
          <LoadingState label={t('Cargando peticiones…')} />
        ) : error ? (
          <ErrorState message={error} onRetry={() => loadItems()} />
        ) : displayItems.length === 0 && isUnfiltered ? (
          <EmptyState
            title={t('Sin peticiones')}
            body={t('Sincroniza las peticiones de tus trackers para verlas aquí.')}
            action={<button className="btn btn-primary btn-sm" onClick={() => startRequestsSync(false)} disabled={isAnySyncing}>{t('Sincronizar peticiones')}</button>}
          />
        ) : (
          <>
          {agrupada && gruposVisibles.length > 0 && (
          <nav className="pet-resumen" aria-label={t('Grupos de peticiones')}>
            {gruposVisibles.map(g => (
              <button key={g.id} type="button" className={`pet-resumen-chip pet-resumen-${g.id}`} onClick={() => irAlGrupo(g.id)}>
                <span className="pet-punto" aria-hidden="true" />
                {g.titulo}
                <span className="pet-resumen-n">{g.items.length}</span>
              </button>
            ))}
          </nav>
        )}

          <div className="activity-section pet-seccion">
            {rowNotice && (
              <div className="pet-row-notice" role="alert" onKeyDown={e => { if (e.key === 'Escape') closeRowNotice() }}>
                <span>{rowNotice.text}</span>
                <span className="pet-row-notice-actions">
                  <button
                    type="button" className="btn btn-secondary btn-sm" ref={noticeOpenRef}
                    onClick={() => { const id = rowNotice.requestId; setRowNotice(null); openRequestDetail(id) }}
                  >
                    {t('Abrir ficha')}
                  </button>
                  <button type="button" className="btn btn-ghost btn-sm" onClick={closeRowNotice}>{t('Cerrar aviso')}</button>
                </span>
              </div>
            )}
            <div className="pet-scroll" ref={scrollRef}>
              <table className="data-table pet-tabla">
                <thead ref={theadRef}>
                  {/* Each two-line column's header mirrors its cells: the control of the top line over the one of the
                      bottom line. Every filter and sort stays here at every width. */}
                  <tr>
                    <th className="pet-col-titulo" aria-label={t('Título')}>
                      <div className="pet-head-double">
                        <span className="pet-head-line"><span className="pet-head-name">{t('Título')}</span></span>
                        <span className="pet-head-line"><HeaderFilter label={t('Tipo')} value={categoryFilter} onChange={setCategoryFilter} options={[
                          { value: '', label: t('Todos') }, ...facets.categories,
                        ]} /></span>
                      </div>
                    </th>
                    <th
                      className="pet-col-reward" aria-label={t('Recompensa')}
                      aria-sort={sortBy === 'points_desc' ? 'descending' : sortBy === 'points_asc' ? 'ascending' : 'none'}
                    >
                      <div className="pet-head-double">
                        <span className="pet-head-line">
                          <SortButton label={<span className="pet-head-reward"><IconoPuntos />{t('Recompensa')}</span>} nombre={t('Puntos / recompensa')} desc="points_desc" asc="points_asc" sortBy={sortBy} onSort={setSortBy} />
                        </span>
                        {(hayVotos || hayComentarios) && (
                          <span className="pet-head-line pet-head-stats">
                            {/* Solo un icono: el nombre, para el lector de pantalla. */}
                            {hayVotos && <span className="pet-head-name" {...votesHeaderTip.triggerProps}><VotesIcon /><span className="solo-lector">{t('Votos')}</span>{votesHeaderTip.tooltipNode}</span>}
                            {hayComentarios && <span className="pet-head-name" {...commentsHeaderTip.triggerProps}><CommentsIcon /><span className="solo-lector">{t('Comentarios')}</span>{commentsHeaderTip.tooltipNode}</span>}
                          </span>
                        )}
                      </div>
                    </th>
                    <th className="pet-col-asked" aria-label={t('Lo que piden')}>
                      <div className="pet-head-double">
                        <span className="pet-head-line"><HeaderFilter label={t('Resolución')} value={resolutionFilter} onChange={setResolutionFilter} options={[
                          { value: '', label: t('Todas') }, ...facets.resolutions.map(r => ({ value: r, label: etiquetaPedido(r) })),
                        ]} /></span>
                        <span className="pet-head-line"><HeaderFilter label={t('Source')} value={sourceFilter} onChange={setSourceFilter} options={[
                          { value: '', label: t('Todos') }, ...facets.sources.map(s => ({ value: s, label: etiquetaPedido(s) })),
                        ]} /></span>
                      </div>
                    </th>
                    <th className="pet-col-compat" aria-label={t('Compatibilidad y origen')}>
                      <div className="pet-head-double">
                        <span className="pet-head-line"><HeaderFilter label={t('Compatibilidad')} value={statusFilter} onChange={setStatusFilter} options={[
                          // Labels, not raw values, or the filter would offer
                          // "No disponible" for a column that says "Faltante".
                          { value: '', label: t('Todas') }, ...facets.statuses.map(s => ({ value: s, label: getRequestStatusInfo(s).label })),
                        ]} /></span>
                        <span className="pet-head-line"><HeaderFilter label={t('Origen')} value={instanceFilter} onChange={setInstanceFilter} options={[
                          { value: '', label: t('Todos') }, ...facets.instances,
                        ]} /></span>
                      </div>
                    </th>
                    {/* Two columns' controls in one header: no aria-sort here, which would announce the author column as
                        sorted. «Creada» says its order with its own button. */}
                    <th className="pet-col-autor" aria-label={t('Autor y fecha')}>
                      <div className="pet-head-double">
                        <span className="pet-head-line"><HeaderFilter label={t('Autor')} value={authorFilter} onChange={setAuthorFilter} options={[
                          { value: '', label: t('Todos') }, ...facets.authors.map(a => ({ value: a, label: a })),
                        ]} /></span>
                        <span className="pet-head-line"><SortButton label={t('Creada')} nombre={sortBy === 'created_desc' ? t('Creada, más recientes primero') : sortBy === 'created_asc' ? t('Creada, más antiguas primero') : t('Creada')} desc="created_desc" asc="created_asc" sortBy={sortBy} onSort={setSortBy} /></span>
                      </div>
                    </th>
                    <th className="pet-col-action"><span className="solo-lector">{t('Acción')}</span></th>
                  </tr>
                </thead>
                {displayItems.length === 0 && (
                  <FilaVacia
                    columnas={columnas}
                    title={t('Sin peticiones')}
                    body={t('No hay peticiones que coincidan con los filtros.')}
                    action={<button className="btn btn-primary btn-sm" onClick={quitarFiltros}>{t('Quitar filtros')}</button>}
                  />
                )}
                {virtual ? (
                  <FilasVirtuales
                    items={elementos}
                    clave={claveDeElemento}
                    alturaEstimada={ALTO_FILA}
                    columnas={columnas}
                    contenedor={scrollRef}
                    cabecera={theadRef}
                    fijas={CABECERAS_FIJAS}
                    pintar={pintarElemento}
                  />
                ) : agrupada ? gruposVisibles.map(g => (
                  <tbody key={g.id} className={`pet-bloque pet-bloque-${g.id}`}>
                    {cabeceraDeGrupo(g)}
                    {!plegados.has(g.id) && g.items.map(fila)}
                  </tbody>
                )) : (
                  <tbody>
                    {displayItems.map(fila)}
                  </tbody>
                )}
              </table>
            </div>

            {totalPages > 1 && (
              <div className="pagination pet-paginacion">
                <button className="btn btn-secondary btn-sm" disabled={offset === 0} onClick={() => loadItems(offset - PAGE_SIZE)}>{t('Anterior')}</button>
                <span className="pet-paginacion-n">{currentPage} / {totalPages}</span>
                <button className="btn btn-secondary btn-sm" disabled={offset + PAGE_SIZE >= total} onClick={() => loadItems(offset + PAGE_SIZE)}>{t('Siguiente')}</button>
              </div>
            )}
          </div>
          </>
        )}

        {modoSeleccion && (
          <>
            {errorLote && <div className="pet-error-lote" role="alert">{errorLote}</div>}
            <BarraLote
              total={totalSeleccion}
              ocultas={ocultasPorFiltro}
              vacia={t('Marca las peticiones listas que quieras subir juntas')}
              textoSubir={t('Subir seleccionadas ({n})', { n: totalSeleccion })}
              onSubir={subirSeleccionadas}
              onLimpiar={limpiarLote}
            />
          </>
        )}
      </>
      )}

      {showCandidates && selectedId !== null && (
        <Modal titulo={t('Candidatos locales')} onClose={() => setShowCandidates(false)} className="pet-modal-candidatos">
          <CandidatesPanel requestId={selectedId} />
        </Modal>
      )}

      {loteAbierto && (
        <SubidaPorLotesModal
          entradas={loteAbierto}
          onClose={() => setLoteAbierto(null)}
          onDone={() => { limpiarLote(); setModoSeleccion(false); loadItems(offset) }}
          onNavigate={onNavigate}
        />
      )}
    </div>
  )
}
