import { Fragment, memo, useState, useEffect, useMemo, useRef, useCallback, useId } from 'react'
import { getUploads, countUploads, contarSinTrailer, getUploadJob, startUploadJob, retryUploadJobQueued, cancelUploadJob, getLote, fetchTrackersParaSubir, uploadsForOtherTrackers } from '../api/uploads'
import { useInstancias } from '../hooks/useInstancias'
import { ApiClientError } from '../api/client'
import type { UploadJob, InstanceSafeResponse, LoteResumen } from '../types/api'
import { EmptyState, FilaVacia } from '../components/EmptyState'
import { LoadingState } from '../components/LoadingState'
import { GruposDeRelease } from '../components/GruposDeRelease'
import { ErrorState } from '../components/ErrorState'
import { ChipTracker } from '../components/ChipTracker'
import { LogoTracker } from '../components/LogoTracker'
import { UploadJobDetailPage } from '../components/UploadJobDetailPage'
import { DeleteUploadModal } from '../components/DeleteUploadModal'
import { PeticionDeSubida } from '../components/PeticionDeSubida'
import { RellenarPeticion } from '../components/RellenarPeticion'
import { ServiceLabel } from '../components/ServiceIcon'
import { CancelButtonIcon, RetryButtonIcon, DeleteButtonIcon, ExternalLinkButtonIcon } from '../components/DetailCard'
import { HoverTitle, useTooltip } from '../components/Tooltip'
import { formatDateTimeSeconds, timeAgo } from '../utils/format'
import { posterUrl, buildDeepLink } from '../utils/libraryItem'
import { getDetailIdFromPath, pushDetailPath, closeDetailPath, esDeLaSeccion } from '../utils/detailUrl'
import { hayMasPorCargar } from '../utils/paginarSubidas'
import { CLAVE_ABRIR_LOTE, EVENTO_ABRIR_LOTE, PATRON_LOTE_ID } from '../utils/lote'
import {
  UPLOAD_TYPE_LABEL, STATUS_CLASS, statusLabel, phaseLabel, currentPhaseInfo,
  progressCounter, queuedWaitText, formatSecondsHM, ACTIVE_JOB_STATUSES, fundirPorId, conservarIguales,
} from '../utils/uploadStatus'
import { ChipEnTracker } from '../components/ChipEnTracker'
import { useSeeding, type SeedingEstado } from '../hooks/useSeeding'
import { SeedingCelda } from '../components/SaludSeeding'
import { observarCanal } from '../api/eventos'
import { useRefrescoPorAvisos, AVISOS_SUBIDA, AVISOS_SUBIDA_PROGRESO } from '../hooks/useRefrescoPorAvisos'
import { useAlSalir, useSeccionVisible } from '../context/SeccionVisible'
import { IconCheck, IconoDesplegar, IconoSubida, IconoTipo } from '../components/Iconos'
import { Modal } from '../components/Modal'
import { ConfirmarIncierta } from '../components/ConfirmarIncierta'
import { BannerLote } from '../components/BannerLote'
import { AlsoUploadNotice, SubirTambienView, useAlsoUploadCandidates, useAlsoUploadSend } from '../components/SubirTambien'
import { ExternalUploadsView, useExternalSend, useExternalUploads } from '../components/ExternalUploads'
import { BannerSinTrailer, ChipSinTrailer, faltaTrailer } from '../components/AvisoTrailer'
import { FilasVirtuales } from '../components/FilasVirtuales'
import { UMBRAL_VIRTUAL } from '../utils/ventana'
import { agruparPorSerie, estadosDeSerie, filasDeLista, type BloqueSerie, type FilaDeLista } from '../utils/subidasPorSerie'
import { t, tj } from '../i18n'

const contarSubidas = (n: number) => (n === 1 ? t('1 subida') : t('{n} subidas', { n }))

// Backend-real gates — mirror cancel_upload_job()/queue_retry_for_job() in
// services/upload_execution/ / upload_queue.py exactly, so the button is
// only enabled when the action would actually succeed.
//
// 'preparing' SÍ entra: no se interrumpe a media faena (puede estar
// renombrando o remuxeando), pero se marca y el trabajo se rinde en el
// siguiente punto limpio. Excluirlo dejaba un agujero real: si la aplicación
// se paraba durante esa fase, el job se quedaba en 'preparing' para siempre y
// no había ningún botón capaz de tocarlo.
// Reintentar excludes 'completed' on purpose: retrying an already-successful
// upload isn't supported server-side.
const CANCELLABLE_STATUSES = new Set(['staging', 'queued', 'running', 'preparing'])
const RETRYABLE_STATUSES = new Set(['failed', 'cancelled'])
// Cancelar asks first for these (each with its own explanation); 'staging' is a leftover with nothing to stop.
const CONFIRM_CANCEL_STATUSES = new Set(['queued', 'preparing', 'running'])
// Borrar solo lo terminado (mirror de delete_upload_job). 'completed' entra
// porque borrar el registro de una subida que salió bien no deshace nada: el
// torrent ya está en eMuwarez y el archivo sigue en su sitio; lo que se borra
// es el historial de esta aplicación.
const DELETABLE_STATUSES = new Set(['failed', 'cancelled', 'completed'])

const CONFIRMATION_TOKEN = 'INICIAR_UPLOADRR'
// The table's columns (for the rows that span the whole width): Título, Grupo, Petición, Estado, Seeding, Fecha,
// Acciones. Type and origin ride on the title's second line instead of two columns that repeated on every row.
const COLUMNAS = 7
// Lo que mide una fila antes de pintarla (FilasVirtuales la corrige con la media de las que va midiendo).
const ALTO_FILA = 65
// Los ids de subida son positivos: una serie va con el suyo en negativo.
const claveDeFila = (f: FilaDeLista) => ('serie' in f ? -f.serie.serieId : f.grupo[0].id!)

// Only real upload states — a job now only exists once the user uploads, so
// the preparatory "ready"/"blocked" states no longer appear here. 'preparing'
// isn't offered as its own filter option — it displays as "Subiendo" same as
// 'running' (see STATUS_LABEL), and the "Subiendo" filter option matches both.
const STATUS_OPTIONS = ['', 'staging', 'queued', 'running', 'completed', 'failed', 'cancelled']
// Preparatory states never represent a real upload — hide any stale leftovers.
const HIDDEN_STATES = new Set(['draft', 'preflight', 'blocked', 'ready', 'config_staging'])

// Cuántas subidas se piden de una vez, y cuántas como mucho (el máximo que acepta GET /uploads). Pasado el
// límite, «Cargar más» pide otra tanda: la lista es siempre las más recientes, sin huecos.
const PAGINA = 100
const MAX_LIMITE = 2000
// How many uploads that left the state filter are kept on screen (each is asked for by its id on every reload).
const MAX_KEPT = 20

// "Orden: Estado" ordenaba por el CÓDIGO interno, no por lo que se ve, y salía
// una secuencia sin sentido para nadie: Cancelado, Completado, Fallido, En
// cola, Subiendo, Preparando. Se ordena por el ciclo de vida de una subida, que
// además dice más que el alfabético: lo que está en marcha arriba y lo
// terminado abajo (auditoría de tablas).
const ORDEN_DE_ESTADO = ['staging', 'queued', 'preparing', 'running', 'completed', 'failed', 'cancelled']
const ordenDeEstado = (estado?: string | null): number => {
  const i = ORDEN_DE_ESTADO.indexOf(estado ?? '')
  return i === -1 ? ORDEN_DE_ESTADO.length : i    // lo desconocido, al final
}

function StartModal({ job, onClose, onDone }: { job: UploadJob; onClose: () => void; onDone: () => void }) {
  const [confirm, setConfirm] = useState('')
  const [loading, setLoading] = useState(false)
  const [message, setMessage] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const jobId = job.id!

  const handleDryRun = async () => {
    setLoading(true); setError(null); setMessage(null)
    try {
      const r = await startUploadJob(jobId, { dry_run: true, start: false, confirmation: null })
      setMessage(r.command_preview ? t('Comando previsto:\n{command}', { command: r.command_preview }) : r.message || t('Dry-run completado.'))
    } catch (e: unknown) { setError(e instanceof Error ? e.message : t('Error.')) }
    finally { setLoading(false) }
  }

  const handleStart = async () => {
    if (confirm !== CONFIRMATION_TOKEN) return
    setLoading(true); setError(null); setMessage(null)
    try {
      const r = await startUploadJob(jobId, { dry_run: false, start: true, confirmation: CONFIRMATION_TOKEN })
      setMessage(r.message || t('Uploadrr iniciado.'))
      onDone()
    } catch (e: unknown) { setError(e instanceof Error ? e.message : t('Error al iniciar.')) }
    finally { setLoading(false) }
  }

  return (
    <Modal titulo={<>{t('Iniciar Uploadrr: job {id}', { id: jobId })}</>} onClose={onClose} className="sub-modal-560">
      <div className="modal-body">
        <p className="sub-mb-8"><strong>{job.title || '—'}</strong></p>
        <div className="sub-aviso">
          <ul className="sub-aviso-lista">
            <li>{t('Esta acción puede publicar/subir contenido al tracker.')}</li>
            <li>{t('No se crearán peticiones automáticamente.')}</li>
            <li>{t('El nombre del archivo de la biblioteca no se cambia.')}</li>
          </ul>
        </div>
        <label className="sub-etiqueta">
          {tj('Escribe {token} para confirmar:', { token: <strong>{CONFIRMATION_TOKEN}</strong> })}
        </label>
        <input type="text" value={confirm} onChange={e => setConfirm(e.target.value)} placeholder={CONFIRMATION_TOKEN}
          className={`sub-confirmar${confirm === CONFIRMATION_TOKEN ? ' sub-confirmar-ok' : ''}`} />
        {message && <pre className="sub-resultado">{message}</pre>}
        {error && <p className="error-text sub-mt-8">{error}</p>}
      </div>
      <div className="detail-panel__actions sub-modal-acciones">
        <button className="btn btn-secondary" onClick={handleDryRun} disabled={loading}>{t('Dry-run')}</button>
        <button className="btn btn-primary" onClick={handleStart} disabled={confirm !== CONFIRMATION_TOKEN || loading}>{loading ? t('Iniciando…') : t('Iniciar subida')}</button>
        <button className="btn btn-secondary" onClick={onClose}>{t('Cerrar')}</button>
      </div>
    </Modal>
  )
}

// Una sola columna «Fecha»: cuándo terminó o, si no ha terminado, cuándo se creó, en relativo («hace 2 h») como en
// Peticiones; las dos fechas exactas van en el tooltip. Con Creado y Finalizado en dos columnas de fecha y hora la
// tabla se desbordaba a 1280 px y el título se quedaba en 70 px.
function FechaDeFila({ job }: { job: UploadJob }) {
  const exactas = [
    job.created_at ? t('Creada: {date}', { date: formatDateTimeSeconds(job.created_at) }) : null,
    job.finished_at ? t('Finalizada: {date}', { date: formatDateTimeSeconds(job.finished_at) }) : null,
  ].filter(Boolean).join(' · ')
  const { triggerProps, tooltipNode } = useTooltip(exactas || null)
  const valor = job.finished_at ?? job.created_at
  return (
    <td className="sub-nowrap sub-sec sub-fecha sub-meta" {...triggerProps}>
      {valor ? timeAgo(valor) : <span className="sub-muted">—</span>}
      {tooltipNode}
    </td>
  )
}

// El primer renglón de un error: la lista no es sitio para la pila entera (el motivo completo está en el detalle).
const primeraLinea = (texto: string) => texto.split('\n').find(l => l.trim())?.trim() ?? texto

// El estado de una subida y, debajo, lo que dice de ella: cómo va (barra y fase), cuánto tardó o por qué falló.
// `outsideFilter`: under a state filter, an upload that has since left it (a queued one that started, a running one that
// finished) stays where it was with its new state, and says why it is still listed.
function EstadoDeFila({ job, outsideFilter }: { job: UploadJob; outsideFilter?: boolean }) {
  const viva = job.status === 'preparing' || job.status === 'running'
  const pct = Math.max(0, Math.min(100, job.progress?.global_pct ?? 0))
  const phaseInfo = viva ? currentPhaseInfo(job) : null
  const fase = phaseInfo?.label ?? (viva ? phaseLabel(job.progress_phase, job) : null)
  const transcurrido = viva ? progressCounter(job) : null
  const clase = STATUS_CLASS[job.status] || 'badge req-unknown'
  const parpadea = job.status === 'preparing' || job.status === 'running'
  const motivo = job.status === 'failed' && job.error_message ? primeraLinea(job.error_message) : null
  // One line for the badge and what goes with it (the phase, the wait, how long it took); under it only the bar of a
  // live upload or a failure's reason, so a row stays two lines tall where it used to stack three or four.
  return (
    <div className="sub-estado">
      <div className="sub-state-line">
        <span className={parpadea ? `${clase} badge-blink` : clase}>{statusLabel(job.status)}</span>
        {job.status === 'staging' && <span className="sub-estado-pie">{t('Generando nomenclatura')}</span>}
        {job.status === 'queued' && <span className="sub-estado-pie">{queuedWaitText(job)}</span>}
        {viva && (
          <span className="sub-estado-pie">
            {fase}{phaseInfo?.counterText ? ` (${phaseInfo.counterText})` : ''}{transcurrido ? ` · ${transcurrido}` : ''}
          </span>
        )}
        {!viva && job.duration_seconds != null && (job.status === 'completed' || job.status === 'failed' || job.status === 'cancelled') && (
          <span className="sub-estado-pie">{job.status === 'completed' ? t('en {time}', { time: formatSecondsHM(job.duration_seconds) }) : t('tras {time}', { time: formatSecondsHM(job.duration_seconds) })}</span>
        )}
        {/* After the time: if the line runs out, the chip is what moves down, not «en 20m 36s». */}
        {job.status === 'completed' && job.estado_en_tracker && (
          <ChipEnTracker estado={job.estado_en_tracker} tracker={job.tracker_nombre || 'eMuwarez'} />
        )}
        {outsideFilter && <span className="sub-estado-pie sub-outside-filter">{t('ya no coincide con el filtro')}</span>}
      </div>
      {viva && (
        <div className="sub-barra" role="progressbar" aria-label={job.title ? t('Progreso de «{title}»', { title: job.title }) : t('Progreso global de la subida')} aria-valuemin={0} aria-valuemax={100} aria-valuenow={pct}>
          {/* Valor calculado: la fracción de la subida que va hecha. */}
          <div className="sub-barra-relleno" style={{ transform: `scaleX(${pct / 100})` }} />
        </div>
      )}
      {motivo && <span className="sub-estado-error" title={job.error_message ?? undefined}>{motivo}</span>}
    </div>
  )
}

// A row button. Only the row's main action (Reintentar, Cancelar or Subir también) shows its name beside the icon;
// the others (Borrar, Rellenar) are icons with their name in aria-label and the tooltip, so each row carries at most one
// word. On a phone card every action is an icon.
function AccionDeFila({ etiqueta, visibleLabel, tono, clase, onClick, children }: {
  etiqueta: string; visibleLabel?: string; tono?: 'peligro'; clase?: string; onClick: () => void; children: React.ReactNode
}) {
  const { triggerProps, tooltipNode } = useTooltip(etiqueta !== visibleLabel ? etiqueta : null)
  return (
    <button type="button" className={`sub-accion${visibleLabel ? ' sub-action-labelled' : ''}${tono ? ` sub-accion-${tono}` : ''}${clase ? ` ${clase}` : ''}`} aria-label={etiqueta} onClick={onClick} {...triggerProps}>
      {children}
      {visibleLabel && <span className="sub-action-label">{visibleLabel}</span>}
      {tooltipNode}
    </button>
  )
}

// Whether an upload's state is one the state filter shows («Subiendo» also covers 'preparing', as the server does).
function matchesStatus(status: string, filter: string): boolean {
  return filter === 'running' ? status === 'running' || status === 'preparing' : status === filter
}

// The whole row opens what it stands for (an upload's detail, or a series' uploads), as in Biblioteca. Not when the
// click lands on something of its own (a link, a button, a chip, the actions cell, a dialog opened from the row) or
// ends a text selection. Ctrl/Cmd+click opens the detail in another tab, like the title link.
function rowClickKind(e: React.MouseEvent<HTMLTableRowElement>): 'same-tab' | 'new-tab' | null {
  if (e.defaultPrevented || e.button !== 0) return null
  // A dialog opened from the row is portaled out of it, but React still bubbles its clicks (its backdrop too) here.
  if (!e.currentTarget.contains(e.target as Node)) return null
  if ((e.target as HTMLElement).closest('a, button, input, label, select, textarea, [role="button"], [role="dialog"], td.col-actions')) return null
  const sel = window.getSelection?.()
  if (sel && !sel.isCollapsed && sel.anchorNode && e.currentTarget.contains(sel.anchorNode)) return null
  if (e.shiftKey || e.altKey) return null
  return e.metaKey || e.ctrlKey ? 'new-tab' : 'same-tab'
}

// One table row — used both for the latest attempt in a retry chain (normal
// row) and for its older attempts (indented/muted, revealed by expanding the
// chip of retries next to the title). `intentosAnteriores` is only passed on the latest-attempt row.
//
// Va memorizada: con el progreso real llegando cada medio segundo, solo tiene que repintarse la fila cuya subida
// cambió. Para que el memo sirva, todas las props son valores o funciones con identidad estable (nada de objetos o
// flechas hechos en cada pintado del padre): por eso el chip de reintentos son dos valores y `onOpen` recibe el id.
const JobRow = memo(function JobRow({ job, instances, seeding, onOpen, indent, outsideFilter, enGrupo, deSerie, otrosTrackers, trackersAbiertos, otroFallido, onToggleTrackers, intentosAnteriores, desplegada, onToggleCadena, onCancel, onRetry, onDelete, onFiltrarLote, subirTambienId, onSubirTambien }: {
  job: UploadJob
  seeding: SeedingEstado
  instances: InstanceSafeResponse[]
  onOpen: (jobId: number) => void
  indent?: boolean
  // Kept in place under a state filter it no longer matches (see EstadoDeFila).
  outsideFilter?: boolean
  // El mismo elemento subido a varios trackers: la primera fila lleva el título; las otras, solo su tracker.
  enGrupo?: 'primera' | 'otra'
  // Bajo la fila desplegada de su serie.
  deSerie?: boolean
  // En la primera: los otros trackers («N.O.B.S · eMuwarez»), si se ven sus filas y si alguna no terminó bien.
  otrosTrackers?: string
  trackersAbiertos?: boolean
  otroFallido?: boolean
  onToggleTrackers?: (elementoId: number, abiertos: boolean) => void
  // Cuántos intentos anteriores tiene la cadena y si están desplegados (solo en la fila del último intento).
  intentosAnteriores?: number
  desplegada?: boolean
  onToggleCadena?: (jobId: number) => void
  onCancel: (jobId: number) => void
  onDelete: (job: UploadJob) => void
  onRetry: (job: UploadJob) => void
  // Pulsar el chip «Lote · N»: ver solo las subidas de ese lote.
  onFiltrarLote?: (loteId: string) => void
  // La subida del elemento que se puede subir también a otro tracker (puede ser otra fila del grupo).
  subirTambienId?: number
  onSubirTambien?: (jobId: number, rowId?: number) => void
}) {
  const canCancel = CANCELLABLE_STATUSES.has(job.status)
  const canDelete = DELETABLE_STATUSES.has(job.status)
  // Un intento anterior de una cadena ya se reintentó: el servidor solo acepta reintentar el último.
  // Nor one whose torrent is already on the tracker: it is resent to qBittorrent instead.
  const canRetry = !indent && RETRYABLE_STATUSES.has(job.status) && !job.torrent_subido
  const deepLink = buildDeepLink(job, instances)
  const { triggerProps: emuTip, tooltipNode: emuTooltip } = useTooltip(job.result_url ? t('Ver en {tracker}', { tracker: job.tracker_nombre || 'eMuwarez' }) : null)
  const { triggerProps: originTip, tooltipNode: originTooltip } = useTooltip(deepLink ? t('Abrir en {name}', { name: job.instance_name ?? job.instance_type ?? '' }) : null)
  const hayCadena = !!intentosAnteriores && !!onToggleCadena
  const retryToggleTip = useTooltip(hayCadena ? (desplegada ? t('Ocultar intentos anteriores') : t('Ver intentos anteriores')) : null)
  const abrir = () => onOpen(job.id!)
  // El chip del lote: solo si el lote tiene más de un elemento (uno que se quedó en uno no agrupa nada), y no en los
  // intentos anteriores, que van debajo de la fila que ya lo lleva.
  const loteId = !indent && job.lote_id && (job.lote_total ?? 0) > 1 ? job.lote_id : null
  const loteTip = useTooltip(loteId ? t('Ver solo las subidas de este lote') : null)
  const otra = enGrupo === 'otra'
  // With the names: the chip cuts them off when they don't fit.
  const trackersTip = useTooltip(otrosTrackers ? `${trackersAbiertos ? t('Ocultar las subidas a los otros trackers') : t('Ver las subidas a los otros trackers')}: ${otrosTrackers}` : null)
  const onRowClick = (e: React.MouseEvent<HTMLTableRowElement>) => {
    const kind = rowClickKind(e)
    if (kind === 'new-tab') window.open(`/uploads/${job.id}`, '_blank', 'noopener')
    else if (kind) abrir()
  }
  return (
    // Two lines in the title cell: the title and year, then what the upload is (type, origin) and its chips. Below
    // 760 px the row is a card (subidas.css): title and its action, the state, then that second line and the date.
    <tr className={`clickable ${indent ? 'sub-tarjeta sub-fila-antigua' : otra ? 'sub-tarjeta sub-fila-tracker' : 'sub-tarjeta'}${deSerie ? ' sub-de-serie' : ''}`} onClick={onRowClick}>
      <td className="sub-celda-titulo">
        {/* With its poster (not another tracker's row): the title on top and its chips below it, beside the poster. */}
        <div className={`sub-titulo-fila${indent ? ' sub-titulo-fila-antigua' : otra ? ' sub-titulo-fila-tracker' : ''}${otra ? '' : ' sub-titulo-fila-dos'}`}>
          {!otra && <div className="poster-thumb sub-poster">
            {job.poster_url ? (
              <img
                src={posterUrl(job.poster_url, 'w92')}
                alt=""
                loading="lazy"
                decoding="async"
                className="sub-poster-img"
                onError={e => { (e.currentTarget as HTMLImageElement).style.display = 'none' }}
              />
            ) : (
              <span className="sub-poster-icono">
                <IconoTipo serie={job.media_type === 'series' || job.media_type === 'episode'} />
              </span>
            )}
          </div>}
          <div className="sub-titulo-texto">
            {indent && <span className="sub-muted sub-no-encoge">↳</span>}
            <HoverTitle as="span" className={otra ? 'lib-title-link sub-titulo sub-tracker-chip' : 'lib-title-link sub-titulo'}
              href={`/uploads/${job.id}`} onClick={abrir} tip={t('Ver progreso / detalle')}
              aria-label={otra ? t('{title} en {tracker}', { title: job.title ?? '', tracker: job.tracker_nombre ?? '' }) : undefined}>
              {otra ? <LogoTracker tracker={job.tracker} nombre={job.tracker_nombre ?? ''} size={14} conNombre /> : job.title || '—'}
            </HoverTitle>
            {!otra && job.year ? <span className="sub-muted sub-t11 sub-no-encoge sub-anio">({job.year})</span> : null}
          </div>
          {/* Under the title: what it is and where it came from, then its chips. On the phone card, the last line. */}
          <div className="sub-chips">
            {!otra && (job.media_type || job.instance_type) && (
              <span className="sub-provenance">
                {job.media_type && <span className="sub-type">{UPLOAD_TYPE_LABEL[job.media_type] ?? job.media_type}</span>}
                {job.instance_type && (deepLink
                  ? <a className="sub-origin" href={deepLink} target="_blank" rel="noreferrer" onClick={e => e.stopPropagation()} {...originTip}>
                      <ServiceLabel type={job.instance_type} label={job.instance_name ?? job.instance_type} size={13} />{originTooltip}
                    </a>
                  : <span className="sub-origin"><ServiceLabel type={job.instance_type} label={job.instance_name ?? job.instance_type} size={13} /></span>)}
              </span>
            )}
            {/* En la primera de un grupo, su tracker abre su detalle, como el de las otras filas. */}
            {enGrupo === 'primera' ? (
              <HoverTitle as="span" className="lib-title-link sub-tracker-chip" href={`/uploads/${job.id}`} onClick={abrir}
                tip={t('Ver progreso / detalle')} aria-label={t('{title} en {tracker}', { title: job.title ?? '', tracker: job.tracker_nombre ?? '' })}>
                <LogoTracker tracker={job.tracker} nombre={job.tracker_nombre ?? ''} size={14} conNombre />
              </HoverTitle>
            ) : !otra && <ChipTracker tracker={job.tracker} nombre={job.tracker_nombre} />}
            {otrosTrackers && onToggleTrackers && (
              <button
                type="button"
                className={`sub-reintentos-chip sub-toggle-trackers${otroFallido ? ' sub-toggle-trackers-fallido' : ''}`}
                aria-expanded={!!trackersAbiertos}
                onClick={() => onToggleTrackers(job.library_item_id!, !!trackersAbiertos)}
                {...trackersTip.triggerProps}
              >
                + <span className="sub-otros-trackers">{otrosTrackers}</span>
                <IconoDesplegar abierto={!!trackersAbiertos} size={10} />
                {trackersTip.tooltipNode}
              </button>
            )}
            {loteId && onFiltrarLote && (
              <button
                type="button"
                className="sub-lote-chip"
                onClick={e => { e.stopPropagation(); onFiltrarLote(loteId) }}
                {...loteTip.triggerProps}
              >
                {t('Lote · {n}', { n: job.lote_total ?? 0 })}
                {loteTip.tooltipNode}
              </button>
            )}
            {hayCadena && (
              <button
                type="button"
                className="sub-reintentos-chip sub-toggle-reintentos"
                aria-expanded={desplegada}
                aria-label={intentosAnteriores === 1 ? t('1 intento anterior') : t('{n} intentos anteriores', { n: intentosAnteriores })}
                onClick={() => onToggleCadena(job.id!)}
                {...retryToggleTip.triggerProps}
              >
                <RetryButtonIcon /> {job.retry_count ?? intentosAnteriores}
                <IconoDesplegar abierto={!!desplegada} size={10} />
                {retryToggleTip.tooltipNode}
              </button>
            )}
            {!hayCadena && !indent && (job.retry_count ?? 0) > 0 && (
              <span className="sub-reintentos-chip" title={t('Intentos anteriores')}>
                <RetryButtonIcon /> {job.retry_count}
              </span>
            )}
            {!indent && faltaTrailer(job) && <ChipSinTrailer job={job} onAbrir={abrir} />}
            {job.result_url && (
              <a className="hover-link sub-enlace-emu" href={job.result_url} target="_blank" rel="noreferrer" onClick={e => e.stopPropagation()}
                aria-label={t('Ver en {tracker}', { tracker: job.tracker_nombre || 'eMuwarez' })} {...emuTip}>
                <ExternalLinkButtonIcon />
                {emuTooltip}
              </a>
            )}
          </div>
        </div>
      </td>
      <td className="col-prioridad-baja sub-nowrap">
        <GruposDeRelease grupos={job.release_groups ?? []} junto />
      </td>
      <td className="col-prioridad-baja sub-nowrap sub-celda-peticion">
        <PeticionDeSubida job={job} inTable />
      </td>
      <td className="sub-celda-estado">
        <EstadoDeFila job={job} outsideFilter={outsideFilter} />
      </td>
      <td className="sub-nowrap sub-sec sub-col-seeding"><SeedingCelda job={job} seeding={seeding} /></td>
      <FechaDeFila job={job} />
      <td className="col-actions">
        <div className="sub-acciones-fila">
          <RellenarPeticion job={job} compacto />
          {subirTambienId != null && onSubirTambien && (
            <AccionDeFila etiqueta={t('Subir también a otro tracker')} visibleLabel={canRetry || canCancel ? undefined : t('Subir también')}
              onClick={() => onSubirTambien(subirTambienId, job.id)}><IconoSubida size={14} /></AccionDeFila>
          )}
          {canRetry && (
            <AccionDeFila etiqueta={t('Reintentar')} visibleLabel={t('Reintentar')} onClick={() => onRetry(job)}><RetryButtonIcon /></AccionDeFila>
          )}
          {canCancel && (
            <AccionDeFila etiqueta={t('Cancelar')} visibleLabel={t('Cancelar')} tono="peligro" onClick={() => onCancel(job.id!)}><CancelButtonIcon /></AccionDeFila>
          )}
          {canDelete && (
            <AccionDeFila
              etiqueta={(job.retry_count ?? 0) > 0 ? t('Borrar, con todos sus intentos') : t('Borrar')}
              tono="peligro"
              clase="sub-accion-borrar"
              onClick={() => onDelete(job)}
            ><DeleteButtonIcon /></AccionDeFila>
          )}
        </div>
      </td>
    </tr>
  )
})

// The row of a series with several uploads, folded: shaped like an upload's row (poster, title, a second line with the
// count that unfolds it) and its states where an upload's state goes. The whole row unfolds it; the count chip is the
// button the keyboard reaches, named after the series too («Juego de tronos 2 subidas», not a bare «2 subidas»).
function FilaSerie({ bloque, abierta, onToggle }: { bloque: BloqueSerie; abierta: boolean; onToggle: (id: number) => void }) {
  const primera = bloque.elementos[0][0]
  const estados = estadosDeSerie(bloque).sort((a, b) => ordenDeEstado(a[0]) - ordenDeEstado(b[0]))
  const titleId = useId()
  const countId = useId()
  const onRowClick = (e: React.MouseEvent<HTMLTableRowElement>) => {
    if (rowClickKind(e)) onToggle(bloque.serieId)
  }
  return (
    <tr className="clickable sub-tarjeta sub-fila-serie" onClick={onRowClick}>
      <td className="sub-celda-titulo">
        <div className="sub-titulo-fila sub-titulo-fila-dos">
          <span className="poster-thumb sub-poster">
            {primera.poster_url
              ? <img src={posterUrl(primera.poster_url, 'w92')} alt="" loading="lazy" decoding="async" className="sub-poster-img" />
              : <span className="sub-poster-icono"><IconoTipo serie /></span>}
          </span>
          <div className="sub-titulo-texto">
            <span className="sub-titulo" id={titleId}>{bloque.titulo}</span>
          </div>
          <div className="sub-chips">
            <button type="button" className="sub-reintentos-chip sub-serie-boton" aria-expanded={abierta} aria-labelledby={`${titleId} ${countId}`}
              onClick={() => onToggle(bloque.serieId)}>
              <span id={countId}>{contarSubidas(bloque.elementos.flat().length)}</span>
              <IconoDesplegar abierto={abierta} size={10} />
            </button>
          </div>
        </div>
      </td>
      <td className="col-prioridad-baja" />
      <td className="col-prioridad-baja" />
      <td className="sub-celda-estado">
        <span className="sub-serie-estados">
          {estados.map(([estado, n]) => (
            <span key={estado} className={STATUS_CLASS[estado] || 'badge req-unknown'}>{n} · {statusLabel(estado)}</span>
          ))}
        </span>
      </td>
      <td className="sub-col-seeding" />
      <td />
      <td className="col-actions" />
    </tr>
  )
}

// The state filter, out of the column head and into the bar: one row of chips that is a single Tab stop (the arrow keys
// move and choose, as in a radio group). The chosen one carries a tick as well as the tint, so it doesn't rest on colour
// alone (high contrast included). «Todos» clears it. The server filters, as it did from the column head.
function StateChips({ value, onChange }: { value: string; onChange: (value: string) => void }) {
  const refs = useRef<(HTMLButtonElement | null)[]>([])
  const options = STATUS_OPTIONS.map(s => ({ value: s, label: s ? statusLabel(s) : t('Todos') }))
  const current = Math.max(0, options.findIndex(o => o.value === value))
  const onKeyDown = (e: React.KeyboardEvent<HTMLButtonElement>, i: number) => {
    const last = options.length - 1
    const next = e.key === 'ArrowRight' || e.key === 'ArrowDown' ? (i === last ? 0 : i + 1)
      : e.key === 'ArrowLeft' || e.key === 'ArrowUp' ? (i === 0 ? last : i - 1)
      : e.key === 'Home' ? 0 : e.key === 'End' ? last : null
    if (next == null) return
    e.preventDefault()
    onChange(options[next].value)
    refs.current[next]?.focus()
  }
  return (
    <div className="sub-state-chips" role="radiogroup" aria-label={t('Estado')}>
      {options.map((o, i) => (
        <button key={o.value || 'all'} ref={el => { refs.current[i] = el }} type="button" role="radio"
          aria-checked={i === current} tabIndex={i === current ? 0 : -1} className="sub-state-chip"
          onClick={() => onChange(o.value)} onKeyDown={e => onKeyDown(e, i)}>
          {i === current && <IconCheck size={12} />}
          {o.label}
        </button>
      ))}
    </div>
  )
}

// What needs an eye, in one line above the list: how many are uploading, queued and failed among the loaded ones (within
// the search and Tipo, so a part never promises rows its click won't show). Each is counted the way its filter will list
// them (a chain shows its last attempt in that state), so «5 fallidas» opens five rows. Each part sets the state filter;
// the rows stay where they are.
type StateCounts = { running: number; queued: number; failed: number }
const STATE_GROUP: Record<string, keyof StateCounts> = { running: 'running', preparing: 'running', queued: 'queued', failed: 'failed' }
function countStates(jobs: UploadJob[]): StateCounts {
  const counts = { running: 0, queued: 0, failed: 0 }
  const retriedIn = (group: keyof StateCounts) =>
    new Set(jobs.filter(j => STATE_GROUP[j.status] === group && j.retry_of_job_id != null).map(j => j.retry_of_job_id!))
  for (const group of Object.keys(counts) as (keyof StateCounts)[]) {
    const retried = retriedIn(group)
    counts[group] = jobs.filter(j => STATE_GROUP[j.status] === group && !retried.has(j.id!)).length
  }
  return counts
}

function StateSummary({ counts, active, onPick }: { counts: StateCounts; active: string; onPick: (status: string) => void }) {
  const parts = [
    counts.running > 0 && { status: 'running', label: t('{n} subiendo', { n: counts.running }) },
    counts.queued > 0 && { status: 'queued', label: t('{n} en cola', { n: counts.queued }) },
    counts.failed > 0 && { status: 'failed', label: counts.failed === 1 ? t('1 fallida') : t('{n} fallidas', { n: counts.failed }) },
  ].filter((p): p is { status: string; label: string } => !!p)
  if (!parts.length) return null
  return (
    // Joined by commas, not middle dots; the part whose filter is on is pressed (bold, no underline) and a second press
    // clears it, as «Todos» would.
    <span className="sub-state-summary">
      {parts.map((p, i) => (
        <Fragment key={p.status}>
          {i > 0 && ', '}
          <button type="button" aria-pressed={active === p.status} className={`sub-state-summary-part sub-state-summary-${p.status}`}
            onClick={() => onPick(active === p.status ? '' : p.status)}>{p.label}</button>
        </Fragment>
      ))}
    </span>
  )
}

// The state and type filters ride in the URL (?status=failed&type=movie), so a reload or Back keeps them.
const URL_STATUS = 'status'
const URL_TYPE = 'type'
function filterFromUrl(key: string, allowed: string[]): string {
  if (!esDeLaSeccion(window.location.pathname, 'uploads')) return ''
  const v = new URLSearchParams(window.location.search).get(key) ?? ''
  return allowed.includes(v) ? v : ''
}
const TYPE_OPTIONS = ['', 'movie', 'series', 'season', 'episode']
// The search (lower-cased) and Tipo look only at what is loaded: the rows and the summary use the same test.
const matchesSearchAndType = (j: UploadJob, q: string, type: string) =>
  (!q || (j.title || '').toLowerCase().includes(q)) && (!type || j.media_type === type)

const CROSSPOST_QUERY = 'crosspost'
const CROSSPOST_HISTORY = 'uploadsCrosspostFromList'
// The views over the list: «Subir también a otros trackers» (from a row, with its upload) or «Subidas hechas fuera».
interface Crosspost { inicial?: number; external?: boolean }
function crosspostFromUrl(): Crosspost | null {
  if (!esDeLaSeccion(window.location.pathname, 'uploads') || getDetailIdFromPath('uploads') != null) return null
  const mode = new URLSearchParams(window.location.search).get(CROSSPOST_QUERY)
  if (mode === 'all') return {}
  if (mode === 'external') return { external: true }
  return mode && /^[1-9]\d*$/.test(mode) && Number.isSafeInteger(Number(mode)) ? { inicial: Number(mode) } : null
}

export function UploadsPage({ onNavigate }: { onNavigate?: (page: string) => void } = {}) {
  const [jobs, setJobs] = useState<UploadJob[]>([])
  // Only needed to build the Origen deep link (same as Biblioteca's own column).
  const instances = useInstancias()
  // El seeding de qBittorrent: se lee al entrar y con «Actualizar» del detalle, sin reloj.
  const seeding = useSeeding()
  // Volver aquí no vuelve a enseñar "Cargando…" ni reinicia los filtros: la
  // sección no se desmonta al cambiar de pestaña, se queda montada y oculta
  // (ver AppShell). Esto solo corre la PRIMERA vez que se entra.
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [statusFilter, setStatusFilter] = useState(() => filterFromUrl(URL_STATUS, STATUS_OPTIONS))
  const [search, setSearch] = useState('')
  const [sortBy, setSortBy] = useState('created_desc')
  const [typeFilter, setTypeFilter] = useState(() => filterFromUrl(URL_TYPE, TYPE_OPTIONS))
  // Solo las subidas de un lote (el chip «Lote · N»): lo filtra el servidor, que devuelve el último intento de cada
  // elemento.
  const [loteFiltro, setLoteFiltro] = useState<string | null>(null)
  // El aviso «Sin trailer»: cuántas esperan que se les ponga a mano (de todas, no solo las cargadas) y si la lista
  // enseña solo esas (lo filtra el servidor).
  const [sinTrailer, setSinTrailer] = useState(0)
  const [soloSinTrailer, setSoloSinTrailer] = useState(false)
  // El resumen de ese lote (contadores y qué se puede hacer): se pide con la lista, en el mismo load().
  const [loteResumen, setLoteResumen] = useState<LoteResumen | null>(null)
  // El lote que el servidor ya no conoce (404): se borraron todas sus subidas, por ejemplo con «Borrar lote».
  const [loteSinSubidas, setLoteSinSubidas] = useState<string | null>(null)
  const [selectedJobId, setSelectedJobId] = useState<number | null>(null)
  const [subirTambien, setSubirTambien] = useState<Crosspost | null>(crosspostFromUrl)
  const returnCrosspostFocus = useRef(subirTambien != null)
  // How far down the list was when the view opened, and the row it was opened from, if any.
  const crosspostFrom = useRef<{ rowId?: number; external?: boolean; top: number }>({ top: 0, external: subirTambien?.external })
  const crosspostButton = useRef<HTMLButtonElement>(null)
  const externalButton = useRef<HTMLButtonElement>(null)
  const scrollRef = useRef<HTMLDivElement>(null)  // the list's scroll box
  const afterCrosspostClose = useRef<(() => void) | null>(null)
  const resetCrosspost = useCallback(() => {
    const url = new URL(window.location.href)
    if (esDeLaSeccion(url.pathname, 'uploads') && url.searchParams.has(CROSSPOST_QUERY)) {
      url.searchParams.delete(CROSSPOST_QUERY)
      const state = { ...window.history.state }
      delete state[CROSSPOST_HISTORY]
      window.history.replaceState(state, '', url)
    }
    afterCrosspostClose.current = null
    setSubirTambien(null)
  }, [])
  const closeCrosspost = (after?: () => void) => {
    if (crosspostFromUrl() && window.history.state?.[CROSSPOST_HISTORY]) {
      if (afterCrosspostClose.current) return
      afterCrosspostClose.current = after ?? (() => {})
      window.history.back()
    } else {
      resetCrosspost()
      after?.()
    }
  }
  // «Subidas hechas fuera»: its report is read each time the view opens, never with the list.
  const external = useExternalUploads()
  const { refresh: refreshExternal } = external
  const externalOpen = !!subirTambien?.external
  useEffect(() => { if (externalOpen) refreshExternal() }, [externalOpen, refreshExternal])
  const readAgain = useRef(() => {})
  readAgain.current = () => { if (externalOpen) refreshExternal() }
  // The background check that reading starts moved some season between tabs. Only on the event: no polling.
  useRefrescoPorAvisos(['subidas-externas'], () => readAgain.current(), { cadaSinCanal: 60_000, activo: false })
  // Opened from a link, that check may end before the channel first connects, which the hook doesn't take as a comeback.
  useEffect(() => observarCanal((alive, first) => { if (alive && first) readAgain.current() }), [])
  // Only offered with another tracker's key, or with uploads left on one that is paused or has no key now: whoever only
  // uses eMuwarez sees nothing new.
  const [hayOtrosTrackers, setHayOtrosTrackers] = useState(false)
  // Si la sección se ve: la sección sigue montada al ir a Configuración, así que se pregunta otra vez al volver (una
  // clave puesta allí entretanto enseña el botón sin recargar la página).
  const subidasALaVista = useSeccionVisible()
  useEffect(() => {
    if (!subidasALaVista) return
    let vigente = true
    fetchTrackersParaSubir()
      .then(lista => lista.some(x => x.id !== 'emu') || (lista.length > 0 && uploadsForOtherTrackers()))
      .then(hay => { if (vigente) setHayOtrosTrackers(hay) })
      .catch(() => {})
    return () => { vigente = false }
  }, [subidasALaVista])
  // Las subidas que llevan el botón de la fila: se vuelve a preguntar cuando aparece, desaparece o se completa alguna
  // subida (encolar, borrar, terminar), que es lo que cambia la lista, no en cada paso de una en marcha.
  const crosspostVersion = useMemo(() => jobs.map(j => `${j.id}:${j.status === 'completed'}`).join(','), [jobs])
  const candidates = useAlsoUploadCandidates(subidasALaVista && (hayOtrosTrackers || subirTambien != null), crosspostVersion)
  const { data: crosspostData, refreshIfIdle } = candidates
  const paraSubirTambien = useMemo(() => new Set(crosspostData?.subidas.map(s => s.job_id)), [crosspostData])
  const openCrosspost = useCallback((view: Crosspost, rowId?: number) => {
    const url = new URL(window.location.href)
    url.pathname = '/uploads'
    url.searchParams.set(CROSSPOST_QUERY, view.external ? 'external' : view.inicial != null ? String(view.inicial) : 'all')
    window.history.pushState({ ...window.history.state, [CROSSPOST_HISTORY]: true }, '', url)
    returnCrosspostFocus.current = true
    crosspostFrom.current = { rowId, external: view.external, top: scrollRef.current?.scrollTop ?? 0 }
    setSubirTambien(view)
  }, [])
  const abrirSubirTambien = useCallback((jobId?: number, rowId?: number) => {
    openCrosspost(jobId != null ? { inicial: jobId } : {}, rowId)
    refreshIfIdle()
  }, [openCrosspost, refreshIfIdle])
  const openExternal = () => openCrosspost({ external: true })
  useEffect(() => {
    const onPop = () => {
      const mode = crosspostFromUrl()
      setSubirTambien(mode)
      if (mode) {
        returnCrosspostFocus.current = true
        crosspostFrom.current = { ...crosspostFrom.current, external: mode.external }
        if (!mode.external) refreshIfIdle()
      } else {
        const after = afterCrosspostClose.current
        afterCrosspostClose.current = null
        // Let the list restore its URL filters before replacing them with the batch selection.
        if (after) queueMicrotask(after)
      }
    }
    window.addEventListener('popstate', onPop)
    return () => window.removeEventListener('popstate', onPop)
  }, [refreshIfIdle])
  // Cuántas se piden (las más recientes), cuántas hay en total con el filtro de estado, y si ya llegó la primera
  // respuesta (hasta entonces «no está en la lista» no quiere decir nada).
  const [limite, setLimite] = useState(PAGINA)
  // The state filter the loaded list was asked with (the result count is announced once the list matches the filter).
  const [jobsStatus, setJobsStatus] = useState('')
  // The list as loaded without a state filter (same batch, trailer filter and limit), for the summary: under a state
  // filter, including a page opened on ?status=…, one unfiltered request fills it when it doesn't match those yet.
  const [baseJobs, setBaseJobs] = useState<UploadJob[] | null>(null)
  const baseKeyRef = useRef<string | null>(null)
  // Under a state filter, the uploads that left it since it was chosen: they stay in place with their new state until
  // the filter changes, so a row (and the focus on it, or the button under the pointer) never moves away underneath.
  const [keptIds, setKeptIds] = useState<ReadonlySet<number>>(new Set())
  const listKeyRef = useRef<string | null>(null)
  const [total, setTotal] = useState<number | null>(null)
  const [cargado, setCargado] = useState(false)
  // Por qué no se pudo reintentar: se enseña en el detalle y, si se pulsó en la lista, sobre la tabla.
  const [retryError, setRetryError] = useState<string | null>(null)
  // Si cancelar falla se dice sobre la tabla o en el detalle: antes se tragaba el error y el botón parecía no hacer nada.
  const [cancelError, setCancelError] = useState<string | null>(null)

  // Keeps /uploads/:id in sync with whichever job's detail page is open.
  // Con identidad fija (solo toca setters y la URL): las filas memorizadas la reciben como prop.
  // The row a detail was opened from, to give it the focus back when the list returns.
  const returnFocusId = useRef<number | null>(null)
  const openUpload = useCallback((id: number) => {
    returnFocusId.current = id
    setSubirTambien(null)
    pushDetailPath('uploads', id)
    setRetryError(null)
    setCancelError(null)
    setSelectedJobId(id)
  }, [])
  function closeUpload() {
    closeDetailPath('uploads')
    setRetryError(null)
    setCancelError(null)
    setSelectedJobId(null)
  }
  const [startJob, setStartJob] = useState<UploadJob | null>(null)
  const [deleteJob, setDeleteJob] = useState<UploadJob | null>(null)
  // Retry chains: which terminal (latest-attempt) job ids currently have
  // their older attempts expanded below them.
  const [expandedChains, setExpandedChains] = useState<Set<number>>(new Set())
  // Plegado elegido a mano de las subidas a otros trackers, por elemento de la biblioteca.
  const [trackersElegidos, setTrackersElegidos] = useState<Map<number, boolean>>(new Map())
  // Las series desplegadas: plegadas por defecto, como en Biblioteca.
  const [seriesAbiertas, setSeriesAbiertas] = useState<Set<number>>(new Set())
  const toggleSerie = useCallback((id: number) => {
    setSeriesAbiertas(prev => {
      const next = new Set(prev)
      if (next.has(id)) next.delete(id); else next.add(id)
      return next
    })
  }, [])
  const toggleTrackers = useCallback((elementoId: number, abiertos: boolean) => {
    setTrackersElegidos(prev => new Map(prev).set(elementoId, !abiertos))
  }, [])

  // Guards against out-of-order responses: the 2.5s background poll (below)
  // and an explicit load() (e.g. right after deleting a job) can both be
  // in-flight at once, and network timing doesn't guarantee the one that
  // started first also RESOLVES first. Without this, a slower poll that
  // started before a delete can resolve after it and overwrite `jobs` with
  // stale pre-delete data — the deleted job "comes back" until the next
  // refresh. Only ever apply the response from the most recently ISSUED call.
  const loadSeqRef = useRef(0)
  // The newest visible (non-silent) read: only it ends the spinner or shows the error, since a silent refresh that
  // overtakes it never set them. `appliedSeqRef` is the newest read whose list reached the screen.
  const visibleSeqRef = useRef(0)
  const appliedSeqRef = useRef(0)
  // The rows on screen, for what a load or the progress refresh compares against without depending on them.
  const jobsRef = useRef(jobs)
  jobsRef.current = jobs
  // Cargas completas sin acabar: mientras haya una, la de progreso no se lanza (llegaría antes y la completa, con
  // datos de antes, haría ir la barra hacia atrás).
  const cargasEnVuelo = useRef(0)
  const load = useCallback(async (opts?: { silent?: boolean }) => {
    if (!opts?.silent) { setLoading(true); setError(null) }
    const seq = ++loadSeqRef.current
    if (!opts?.silent) visibleSeqRef.current = seq
    cargasEnVuelo.current++
    // Set once the list is on screen and only the rows that left the filter are still being re-read.
    let released = false
    try {
      // The "Subiendo" filter option (value 'running') must also catch
      // 'preparing' jobs — they display identically as "Subiendo" now (see
      // STATUS_LABEL) — so the server filters on both, before paginating and counting.
      const filtros = {
        status: statusFilter === 'running' ? 'running,preparing' : statusFilter || undefined,
        hide_preparatory: true,
        lote_id: loteFiltro ?? undefined,
        sin_trailer: soloSinTrailer || undefined,
      }
      // Si falla solo el recuento, la lista se enseña igual y el total queda sin conocer.
      // El resumen del lote: un 404 (ya no queda ninguna) lo quita; otro fallo deja el que había.
      const baseKey = `${loteFiltro ?? ''}|${soloSinTrailer}|${limite}`
      const listKey = `${statusFilter}|${baseKey}`
      // Under a state filter the summary («2 subiendo, 3 fallidas») counts every state, so it is read again with each
      // full reload: an upload outside the filter changes it too. Asked first, so the list's own request is the last.
      // It doesn't hold the list back: it is applied on its own once it answers.
      const basePromise = statusFilter
        ? getUploads({ ...filtros, status: undefined, limit: limite }).catch(() => null)
        : null
      const [data, cuantas, resumen, faltan] = await Promise.all([
        getUploads({ ...filtros, limit: limite }),
        countUploads(filtros).catch(() => null),
        loteFiltro
          ? getLote(loteFiltro).catch(e => (e instanceof ApiClientError && e.status === 404 ? null : undefined))
          : Promise.resolve(null),
        // Si falla, el aviso se queda como estaba.
        contarSinTrailer().catch(() => null),
      ])
      // Same filter as the rows on screen: the ones it no longer returns are asked for one by one (a few at most) and
      // kept with their new state when it no longer matches the filter; one that is gone (deleted), or that still
      // matches (pushed out of the loaded window by newer ones), goes. The list is applied first, with those rows as
      // they were, and the re-read ones follow, so a slow one doesn't hold the list (or the live progress) back.
      const left = statusFilter && listKeyRef.current === listKey
        ? jobsRef.current.filter(j => j.id != null && !data.some(d => d.id === j.id)).slice(0, MAX_KEPT)
        : []
      if (seq !== loadSeqRef.current) return
      // Las subidas que no cambiaron conservan su objeto: sus filas no se repintan.
      setJobs(prev => conservarIguales(prev, left.length ? [...data, ...left] : data))
      setKeptIds(prev => {
        const still = new Set(left.filter(j => prev.has(j.id!)).map(j => j.id!))
        return still.size || prev.size ? still : prev
      })
      listKeyRef.current = listKey
      if (!statusFilter) {
        setBaseJobs(data)
        baseKeyRef.current = baseKey
      } else {
        // What the filtered list says of an upload the summary knows (its new state) reaches the summary at once; the
        // unfiltered read replaces it when it answers (the list's request went after it, so its rows win).
        setBaseJobs(prev => (prev ? fundirPorId(prev, data) : prev))
        void basePromise?.then(base => {
          if (!base || seq !== loadSeqRef.current) return
          setBaseJobs(fundirPorId(base, data))
          baseKeyRef.current = baseKey
        })
      }
      setJobsStatus(statusFilter)
      setTotal(cuantas)
      if (faltan != null) setSinTrailer(faltan)
      if (resumen !== undefined) {
        setLoteResumen(resumen)
        setLoteSinSubidas(resumen === null ? loteFiltro : null)
      }
      setCargado(true)
      setError(null)
      appliedSeqRef.current = seq
      if (!left.length) return
      cargasEnVuelo.current--
      released = true
      if (!opts?.silent && seq === visibleSeqRef.current) setLoading(false)
      // A read that failed (not a 404) keeps the row as it was: only a confirmed answer takes it away.
      const fresh = await Promise.all(left.map(j => getUploadJob(j.id!).then(
        r => (r ? { job: r, unread: false } : null),
        e => (e instanceof ApiClientError && e.status === 404 ? null : { job: j, unread: true }),
      )))
      if (seq !== loadSeqRef.current) return
      const kept = new Map(fresh
        .filter((f): f is { job: UploadJob; unread: boolean } => f != null && f.job.id != null
          && (f.unread || !matchesStatus(f.job.status, statusFilter)))
        .map(f => [f.job.id!, f.job]))
      const leftIds = new Set(left.map(j => j.id!))
      setJobs(prev => prev.filter(j => !leftIds.has(j.id!) || kept.has(j.id!)).map(j => kept.get(j.id!) ?? j))
      setKeptIds(prev => (kept.size || prev.size ? new Set(kept.keys()) : prev))
      if (kept.size) setBaseJobs(prev => (prev ? fundirPorId(prev, [...kept.values()]) : prev))
    } catch {
      // Only the newest visible read speaks, and only while no newer read has put its list on screen: an older one that
      // fails must not lay its error over the fresh list, but a silent refresh that overtook it and failed as well
      // must not swallow it either. That silent refresh speaks too when it is the newest read and the visible one's
      // list never reached the screen (it was thrown away for this newer read): nobody else is left to say so.
      const speaks = opts?.silent ? seq === loadSeqRef.current : seq === visibleSeqRef.current
      if (speaks && appliedSeqRef.current < visibleSeqRef.current) setError(t('Error al cargar los trabajos de subida.'))
    }
    finally {
      if (!released) {
        cargasEnVuelo.current--
        // An older read that ends (or gave way) leaves the spinner to the newer one still on its way.
        if (!opts?.silent && seq === visibleSeqRef.current) setLoading(false)
      }
    }
  }, [statusFilter, limite, loteFiltro, soloSinTrailer])
  const crosspostSend = useAlsoUploadSend(candidates, () => load({ silent: true }))
  // (read again only with the view open: closed, the next opening reads it)
  const externalSend = useExternalSend(() => { if (externalOpen) refreshExternal() }, () => load({ silent: true }))

  // El aviso de progreso solo cambia cuánto llevan las vivas: se piden ellas (unos 1,5 kB cada una) y se funden en la
  // lista que hay, en vez de la lista entera y su recuento dos veces por segundo. Qué subidas hay lo trae la recarga
  // completa de `subida-estado`. Sin ninguna viva en la tabla no se pide nada.
  const cargarProgreso = useCallback(async () => {
    if (cargasEnVuelo.current || !jobsRef.current.some(j => ACTIVE_JOB_STATUSES.has(j.status))) return
    const seq = loadSeqRef.current
    try {
      const vivas = await getUploads({
        status: [...ACTIVE_JOB_STATUSES].join(','), hide_preparatory: true, lote_id: loteFiltro ?? undefined, limit: 500,
      })
      // Una carga completa lanzada mientras tanto manda.
      if (seq === loadSeqRef.current) setJobs(prev => fundirPorId(prev, vivas))
    } catch { /* el siguiente aviso lo vuelve a intentar */ }
  }, [loteFiltro])

  useEffect(() => { load() }, [load])

  // Opened from the dashboard "Actividad de subida" (clicking a title): pick
  // up the stashed job id once the list has loaded and show its detail page.
  //
  // Depende de `cargado` y de `seVe`: la sección ya no se levanta de cero en
  // cada visita, así que sin eso solo se recogía el salto si los datos
  // llegaban justo después (ver context/SeccionVisible). Se abre aunque no esté
  // en la lista (una antigua): la ficha la pide por su id.
  //
  // También el lote recién encolado desde «Subir por lotes» (Biblioteca): la tabla, filtrada por él.
  useEffect(() => {
    if (!subidasALaVista || !cargado) return
    let lote: string | null = null
    try { lote = sessionStorage.getItem(CLAVE_ABRIR_LOTE) } catch { /* ignore */ }
    if (lote) {
      try { sessionStorage.removeItem(CLAVE_ABRIR_LOTE) } catch { /* ignore */ }
      if (PATRON_LOTE_ID.test(lote)) verLote(lote)
    }
    let pending: string | null = null
    try { pending = sessionStorage.getItem('emuwarez_open_upload') } catch { /* ignore */ }
    if (!pending) return
    try { sessionStorage.removeItem('emuwarez_open_upload') } catch { /* ignore */ }
    openUpload(Number(pending))
    // eslint-disable-next-line react-hooks/exhaustive-deps -- se recoge al llegar los datos o volver a la sección; verLote solo fija estado
  }, [cargado, subidasALaVista])

  // La sección sigue montada al cambiar de pestaña: el seeding se vuelve a leer cada vez que se ve (el servidor lo
  // guarda 60 s, así que no es una consulta más a qBittorrent).
  const recargarSeeding = seeding.cargar
  useEffect(() => {
    if (subidasALaVista) recargarSeeding()
  }, [subidasALaVista, recargarSeeding])

  function quitarFiltros() {
    setSearch('')
    setStatusFilter(''); setTypeFilter('')
    setLoteFiltro(null)
    setSoloSinTrailer(false)
  }
  const filtrando = !!(search || statusFilter || typeFilter || loteFiltro || soloSinTrailer)
  // Viendo solo las que no tienen tráiler, cuando ya no queda ninguna se vuelve a la lista entera.
  useEffect(() => {
    if (soloSinTrailer && cargado && sinTrailer === 0) setSoloSinTrailer(false)
  }, [soloSinTrailer, cargado, sinTrailer])
  // Cuántos elementos tiene el lote filtrado: lo dice cualquiera de sus filas (antes de recargar, la del chip pulsado).
  const loteTotal = loteFiltro ? jobs.find(j => j.lote_id === loteFiltro)?.lote_total ?? null : null
  // Solo el del lote que se mira: al cambiar de lote, el anterior no vale hasta que llegue el nuevo.
  const resumenDelLote = loteResumen?.lote_id === loteFiltro ? loteResumen : null
  // El lote filtrado ya no tiene ninguna subida: la tabla vacía no es «sin resultados» sino «lote vacío».
  const loteVacio = loteFiltro !== null && loteSinSubidas === loteFiltro
  // «Ver el lote» desde el detalle de una de sus subidas: de vuelta a la tabla, con el lote entero (sin otros filtros).
  const showBatch = (loteId: string) => {
    closeUpload()
    setSearch(''); setStatusFilter(''); setTypeFilter(''); setSoloSinTrailer(false)
    setLoteFiltro(loteId)
  }
  const verLote = (loteId: string) => closeCrosspost(() => showBatch(loteId))
  // El mismo salto que CLAVE_ABRIR_LOTE, pero con Subidas ya montada: la campana, al pulsar el aviso de un lote.
  // The bell pushes its own history entry right after: going back from the cross-posting view here would undo it.
  const openBatchRef = useRef(showBatch)
  openBatchRef.current = (loteId: string) => { resetCrosspost(); showBatch(loteId) }
  useEffect(() => {
    const onAbrirLote = (e: Event) => {
      const lote = (e as CustomEvent<string>).detail
      if (typeof lote !== 'string' || !PATRON_LOTE_ID.test(lote)) return
      try { sessionStorage.removeItem(CLAVE_ABRIR_LOTE) } catch { /* ignore */ }
      openBatchRef.current(lote)
    }
    window.addEventListener(EVENTO_ABRIR_LOTE, onAbrirLote)
    return () => window.removeEventListener(EVENTO_ABRIR_LOTE, onAbrirLote)
  }, [])
  // Las que faltan por cargar (sin total conocido, si la lista llena el límite pedido). La búsqueda por título y el
  // filtro de tipo miran solo las cargadas.
  // Rows kept after they left the state filter aren't part of what the filter loaded or counts.
  const loadedCount = jobs.length - keptIds.size
  const hayMas = hayMasPorCargar(total, loadedCount, limite, MAX_LIMITE)
  const cargarMas = () => setLimite(l => Math.min(l + PAGINA, MAX_LIMITE))
  // Al salir, de vuelta a la tabla sin filtros y con el orden por defecto.
  useAlSalir(() => {
    resetCrosspost()
    returnCrosspostFocus.current = false  // the focus is in the other section
    closeUpload()
    quitarFiltros()
    setSortBy('created_desc')
  })

  // Deep link: /uploads/:id — resolve straight from the URL. selectedJob's
  // own `jobs.find(...)` gracefully returns undefined until `jobs` finishes
  // loading, so this doesn't need to wait on it like the sessionStorage
  // hand-off above does. On mount this only OPENS (never force-closes on a
  // bare /uploads) — the sessionStorage/CustomEvent hand-offs above land on a
  // bare /uploads path themselves and may resolve the same tick, so
  // unconditionally clearing here on mount would win the race and wipe out
  // whatever they just opened. Closing on a bare path is left to real
  // back/forward navigation (popstate), which happens well after mount.
  useEffect(() => {
    const id = getDetailIdFromPath('uploads')
    if (id != null) setSelectedJobId(id)

    // Back, Forward and the bell (/uploads/<id>): an error shown for another upload doesn't come along.
    const onPopState = () => {
      setRetryError(null)
      setCancelError(null)
      const id = getDetailIdFromPath('uploads')
      if (id != null) returnFocusId.current = id  // its row gets the focus back when the list returns
      setSelectedJobId(id)
    }
    window.addEventListener('popstate', onPopState)
    return () => window.removeEventListener('popstate', onPopState)
  }, [])

  // Mientras haya algún trabajo vivo (staging/queued/preparing/running), la
  // tabla se mantiene al día. Ahora lo hace el aviso del servidor, y el sondeo
  // de 2,5 s queda de red de seguridad para cuando el canal está caído.
  const hasLiveJob = jobs.some(j => j.status === 'running' || j.status === 'preparing' || j.status === 'queued' || j.status === 'staging')
  // La cadencia depende de si hay algo en marcha, pero el sondeo NO se apaga
  // del todo: es la red de seguridad de la que dependía enterarse de una
  // subida nueva cuando el aviso se perdía, y apagarla dejaba la tabla clavada
  // hasta recargar la página. Mirando y sin nada vivo, preguntar una vez cada
  // 30 s no se nota.
  useRefrescoPorAvisos(AVISOS_SUBIDA, () => load({ silent: true }),
    { cadaSinCanal: hasLiveJob ? 2500 : 30_000, soloVisible: AVISOS_SUBIDA_PROGRESO, recargarProgreso: cargarProgreso })

  // Cancelar mientras se preparan ficheros no interrumpe nada a media faena,
  // así que se avisa antes: lo que pasa de verdad no es obvio desde el botón.
  // A queued or running upload asks first too: under «En cola» the list is a column of Cancelar buttons, and one click
  // shouldn't stop an upload that is halfway through.
  const [cancelTarget, setConfirmCancel] = useState<UploadJob | null>(null)
  // The dialog follows the live row: a queued upload that starts while it is open says what cancelling does now.
  const confirmCancel = cancelTarget ? (jobs.find(j => j.id === cancelTarget.id) ?? cancelTarget) : null
  const handleCancel = async (jobId: number) => {
    const job = jobs.find(j => j.id === jobId) ?? (selectedJob?.id === jobId ? selectedJob : undefined)
    if (job && CONFIRM_CANCEL_STATUSES.has(job.status)) { setConfirmCancel(job); return }
    await doCancel(jobId)
  }
  // Solo se enseña el fallo de la acción más reciente: cada reintento o cancelación toma un número y un fallo que
  // llega tarde de una acción anterior se descarta.
  const ultimaAccion = useRef(0)
  const doCancel = async (jobId: number) => {
    setConfirmCancel(null)
    const mia = ++ultimaAccion.current
    setCancelError(null)
    setRetryError(null)
    const titulo = jobs.find(j => j.id === jobId)?.title
    try {
      await cancelUploadJob(jobId)
    } catch (e: unknown) {
      if (mia !== ultimaAccion.current) return
      const motivo = e instanceof Error ? e.message : t('error desconocido')
      setCancelError(titulo ? t('No se pudo cancelar «{title}»: {reason}', { title: titulo, reason: motivo }) : t('No se pudo cancelar la subida: {reason}', { reason: motivo }))
      return
    }
    await load()
  }

  // Sin confirmación: reintentar solo crea un trabajo nuevo en cola (el mismo camino que
  // «Subir a eMuwarez») y no toca el original, fallido o cancelado. Salta a la ficha del
  // trabajo nuevo para ver su progreso en el momento. Los errores se enseñan, no se tragan:
  // un fallo silencioso aquí parecía un botón que no hacía nada.
  // La excepción: una que se cortó mientras se enviaba al tracker puede estar ya en él, y se pregunta antes.
  const [confirmRetry, setConfirmRetry] = useState<{ job: UploadJob; desdeElPrincipio: boolean; subirIgualmente: boolean } | null>(null)
  const handleRetryQueued = async (job: UploadJob, desdeElPrincipio = false, subirIgualmente = false, confirmada = false) => {
    if (job.resultado_incierto && !confirmada) { setConfirmRetry({ job, desdeElPrincipio, subirIgualmente }); return }
    setConfirmRetry(null)
    const mia = ++ultimaAccion.current
    setRetryError(null)
    setCancelError(null)
    try {
      const r = await retryUploadJobQueued(job.id!, desdeElPrincipio, subirIgualmente, confirmada)
      await load()
      // Si mientras tanto se pulsó otra acción, abrir esta ficha taparía lo que pasó con aquella.
      if (r.job?.id != null && mia === ultimaAccion.current) openUpload(r.job.id)
    } catch (e: unknown) {
      if (mia !== ultimaAccion.current) return
      setRetryError(e instanceof Error ? e.message : t('No se pudo reintentar la subida.'))
    }
  }

  // Cancelar y reintentar leen `jobs` y `load`, que cambian a cada recarga: a las filas memorizadas les llega una
  // función con identidad fija que llama a la versión del último pintado.
  const handleCancelRef = useRef(handleCancel)
  handleCancelRef.current = handleCancel
  const alCancelar = useCallback((jobId: number) => handleCancelRef.current(jobId), [])
  const handleRetryRef = useRef(handleRetryQueued)
  handleRetryRef.current = handleRetryQueued
  const alReintentar = useCallback((job: UploadJob) => handleRetryRef.current(job), [])

  // Same sessionStorage handoff RequestsPage uses to open a specific
  // library item's detail page in Biblioteca.
  const goToLibraryItem = (id: number) => {
    try { sessionStorage.setItem('emuwarez_open_library_item', String(id)) } catch { /* ignore */ }
    onNavigate?.('library')
  }

  // Retry chains: a job created via "Reintentar" points back at the job it
  // retried (retry_of_job_id), and the original is never touched — so a
  // retried item would otherwise show up twice (or more) as unrelated-
  // looking rows. Only the LATEST attempt in each chain (the one nothing
  // else retries) shows as a normal row; its older attempts are reachable
  // by expanding the Reintentos cell instead of cluttering the main list.
  const jobById = useMemo(() => new Map(jobs.map(j => [j.id!, j])), [jobs])
  const hasNewerRetry = useMemo(() => {
    const s = new Set<number>()
    for (const j of jobs) if (j.retry_of_job_id != null) s.add(j.retry_of_job_id)
    return s
  }, [jobs])
  const ancestorsOf = (job: UploadJob): UploadJob[] => {
    const chain: UploadJob[] = []
    let cur = job.retry_of_job_id != null ? jobById.get(job.retry_of_job_id) : undefined
    while (cur) {
      chain.push(cur)
      cur = cur.retry_of_job_id != null ? jobById.get(cur.retry_of_job_id) : undefined
    }
    return chain // most recent ancestor first, original last
  }
  const toggleChain = useCallback((jobId: number) => {
    setExpandedChains(prev => {
      const next = new Set(prev)
      if (next.has(jobId)) next.delete(jobId); else next.add(jobId)
      return next
    })
  }, [])

  // Client-side filter + sort over the loaded jobs (status stays server-side).
  const grupos = useMemo(() => {
    const q = search.trim().toLowerCase()
    const out = jobs.filter(j => {
      if (HIDDEN_STATES.has(j.status)) return false
      if (hasNewerRetry.has(j.id!)) return false // shown nested under its retry instead
      return matchesSearchAndType(j, q, typeFilter)
    })
    const dt = (s?: string | null) => (s ? new Date(s).getTime() : 0)
    const comparar = (a: UploadJob, b: UploadJob) => {
      switch (sortBy) {
        case 'created_asc': return dt(a.created_at) - dt(b.created_at)
        case 'title': return (a.title || '').localeCompare(b.title || '')
        case 'status': return ordenDeEstado(a.status) - ordenDeEstado(b.status)
        case 'duration_desc': return (b.duration_seconds ?? -1) - (a.duration_seconds ?? -1)
        default: return dt(b.created_at) - dt(a.created_at) // created_desc
      }
    }
    // Hay una cadena por elemento y tracker: las puntas del mismo elemento son sus subidas a cada tracker y van juntas;
    // el grupo va donde va la primera en el orden elegido. Dos del mismo tracker (un filtro de estado deja ver un
    // intento anterior como punta) no se juntan.
    const porElemento = new Map<number, UploadJob[]>()
    for (const j of out.sort(comparar)) {
      const grupo = j.library_item_id != null ? porElemento.get(j.library_item_id) : undefined
      if (grupo && !grupo.some(o => o.tracker === j.tracker)) grupo.push(j)
      else porElemento.set(grupo || j.library_item_id == null ? -j.id! : j.library_item_id, [j])
    }
    // Dentro del grupo, arriba la subida de la que salen las demás: la que empezó antes. Los ids van en el orden en que
    // se crean, y de un reintento se sabe el id del anterior aunque no esté cargado (el filtro por lote solo trae puntas).
    const inicio = (j: UploadJob) => {
      let id = j.id!
      for (let c: UploadJob | undefined = j; c?.retry_of_job_id != null; c = jobById.get(c.retry_of_job_id)) {
        id = Math.min(id, c.retry_of_job_id)
      }
      return id
    }
    return [...porElemento.values()].map(g => (g.length > 1 ? [...g].sort((a, b) => inicio(a) - inicio(b)) : g))
  }, [jobs, jobById, search, sortBy, typeFilter, hasNewerRetry])
  const subidasVisibles = grupos.reduce((n, g) => n + g.length, 0)

  // The summary counts the list as loaded without a state filter (so picking «3 fallidas» doesn't make «2 subiendo»
  // vanish from the line), within the search and Tipo like the rows.
  const summaryCounts = useMemo(() => {
    if (!baseJobs) return null
    const q = search.trim().toLowerCase()
    return countStates(baseJobs.filter(j => !HIDDEN_STATES.has(j.status) && matchesSearchAndType(j, q, typeFilter)))
  }, [baseJobs, search, typeFilter])

  // The result count, said once to a screen reader after the filters change (and the server answered a new state
  // filter), not on every live update.
  const filterKey = `${statusFilter}|${typeFilter}|${search.trim()}`
  const announcedKey = useRef(filterKey)
  const [announcement, setAnnouncement] = useState('')
  useEffect(() => {
    if (!cargado || jobsStatus !== statusFilter || announcedKey.current === filterKey) return
    announcedKey.current = filterKey
    setAnnouncement(subidasVisibles === 0 ? t('Sin resultados') : contarSubidas(subidasVisibles))
  }, [cargado, jobsStatus, statusFilter, filterKey, subidasVisibles])

  // Back/Forward to the list with filters in its URL: they come back (leaving the section had cleared them).
  useEffect(() => {
    const onPop = () => {
      if (!esDeLaSeccion(window.location.pathname, 'uploads') || getDetailIdFromPath('uploads') != null) return
      setStatusFilter(filterFromUrl(URL_STATUS, STATUS_OPTIONS))
      setTypeFilter(filterFromUrl(URL_TYPE, TYPE_OPTIONS))
    }
    window.addEventListener('popstate', onPop)
    return () => window.removeEventListener('popstate', onPop)
  }, [])

  // The state and type filters in the URL, replaced (no history entry per click). Only while the list is the page.
  useEffect(() => {
    if (selectedJobId != null || !subidasALaVista || !esDeLaSeccion(window.location.pathname, 'uploads')) return
    if (getDetailIdFromPath('uploads') != null) return
    const params = new URLSearchParams(window.location.search)
    for (const [key, value] of [[URL_STATUS, statusFilter], [URL_TYPE, typeFilter]] as const) {
      if (value) params.set(key, value); else params.delete(key)
    }
    const query = params.toString()
    const url = `${window.location.pathname}${query ? `?${query}` : ''}`
    if (url !== window.location.pathname + window.location.search) window.history.replaceState(window.history.state, '', url)
  }, [statusFilter, typeFilter, selectedJobId, subidasALaVista])

  // Back from a detail («Volver a Subidas» or the browser's Back), the keyboard lands on the row it opened (its title
  // link), not at the top of the page; if that row is gone (deleted, filtered out, inside a folded series), on the table.
  const focusRow = useCallback((id: number) => {
    const link = scrollRef.current?.querySelector<HTMLElement>(`a.sub-titulo[href="/uploads/${id}"]`)
    if (link) {
      link.focus({ preventScroll: true })
      link.scrollIntoView?.({ block: 'nearest' })
    } else {
      scrollRef.current?.focus({ preventScroll: true })
    }
  }, [])
  useEffect(() => {
    const id = returnFocusId.current
    if (selectedJobId != null || id == null) return
    returnFocusId.current = null
    const frame = requestAnimationFrame(() => focusRow(id))
    return () => cancelAnimationFrame(frame)
  }, [selectedJobId, focusRow])
  // Back from «Subir también a otros trackers»: where it was opened from. What it queued has been seen there, unless it
  // is still being sent (AlsoUploadNotice).
  const clearCrosspostSend = crosspostSend.clear
  const clearExternalSend = externalSend.clear
  useEffect(() => {
    if (subirTambien) return
    // Only the one just closed: the other's outcome may not have been seen yet.
    if (crosspostFrom.current.external) clearExternalSend()
    else clearCrosspostSend()
    if (!returnCrosspostFocus.current) return
    returnCrosspostFocus.current = false
    const { rowId, external: fromExternal, top } = crosspostFrom.current
    if (scrollRef.current) scrollRef.current.scrollTop = top
    if (rowId == null) { ((fromExternal ? externalButton : crosspostButton).current ?? scrollRef.current)?.focus({ preventScroll: true }); return }
    const frame = requestAnimationFrame(() => focusRow(rowId))
    return () => cancelAnimationFrame(frame)
  }, [subirTambien, clearCrosspostSend, clearExternalSend, focusRow])

  // La de la lista o, si es más antigua que las cargadas (enlace /uploads/123, notificación, Panel), la pedida por su id.
  const [jobSuelto, setJobSuelto] = useState<UploadJob | null>(null)
  const enLista = selectedJobId != null ? jobs.find(j => j.id === selectedJobId) : undefined
  // Depende de si está en la lista, no de la lista entera: cada recarga la sustituye y cancelaría la petición en vuelo.
  const seleccionadaEnLista = enLista != null
  useEffect(() => {
    if (selectedJobId == null || !cargado) return
    if (seleccionadaEnLista) { setJobSuelto(null); return }
    let alive = true
    getUploadJob(selectedJobId)
      .then(j => { if (alive) setJobSuelto(j) })
      .catch(e => {
        // Ya no existe (la borraron): fuera de una ficha vacía.
        if (alive && e instanceof ApiClientError && e.status === 404) closeUpload()
      })
    return () => { alive = false }
  }, [selectedJobId, cargado, seleccionadaEnLista])
  const selectedJob = enLista ?? (jobSuelto?.id === selectedJobId ? jobSuelto : undefined)
  const recargarSuelta = () => {
    if (jobSuelto && selectedJobId === jobSuelto.id) {
      getUploadJob(jobSuelto.id!).then(j => setJobSuelto(actual => (actual?.id === j.id ? j : actual))).catch(() => {})
    }
  }
  // «Ya lo he añadido» (o deshacerlo) o «Reenviar a qBittorrent» en el detalle: la lista y el aviso de arriba, al día;
  // y la ficha suelta (una subida que no está entre las cargadas), pedida otra vez.
  const recargarSubida = () => {
    load({ silent: true })
    recargarSuelta()
    setVezSubirTambien(n => n + 1)
  }
  // Los avisos solo recargan la lista: la ficha suelta se pide otra vez cuando cambia (un reenvío que termina).
  useRefrescoPorAvisos(AVISOS_SUBIDA, recargarSuelta, {
    cadaSinCanal: 2500, activo: jobSuelto?.reenvio_qbit_estado === 'en_curso', filtro: aviso => aviso.job_id === jobSuelto?.id,
  })

  // The list row (above) never carries display_title — only the single-job
  // GET computes the canonical "Serie (Año)"-style title, to avoid a
  // parent-walk query per list row — so fetch it once per selection and
  // merge just that field into the (still live-polled) list-derived job,
  // instead of replacing it outright and losing further progress updates.
  // Lo mismo con `subir_tambien_a` (los trackers a los que se puede subir también) y sus avisos: solo los trae el
  // GET de una.
  // Also the dead-screenshot counts of the weekly check (`capturas_caidas`, `capturas_total`).
  // Se vuelve a pedir cuando la subida se completa (solo entonces lo trae), tras encolar una copia y cuando la
  // comprobación de capturas cambia las de esta subida (`capturas-comprobadas`).
  const [selectedTitle, setSelectedTitle] = useState<{
    id: number; display_title: string | null
    subir_tambien_a: UploadJob['subir_tambien_a']; subir_tambien_avisos: UploadJob['subir_tambien_avisos']
    capturas_caidas: UploadJob['capturas_caidas']; capturas_total: UploadJob['capturas_total']
  } | null>(null)
  const [vezSubirTambien, setVezSubirTambien] = useState(0)
  const completadaLaElegida = selectedJob?.status === 'completed'
  useEffect(() => {
    if (selectedJobId == null) { setSelectedTitle(null); return }
    let alive = true
    getUploadJob(selectedJobId).then(j => {
      if (alive) {
        setSelectedTitle({
          id: selectedJobId, display_title: j.display_title ?? null,
          subir_tambien_a: j.subir_tambien_a, subir_tambien_avisos: j.subir_tambien_avisos,
          capturas_caidas: j.capturas_caidas, capturas_total: j.capturas_total,
        })
      }
    }).catch(() => {})
    return () => { alive = false }
  }, [selectedJobId, completadaLaElegida, vezSubirTambien])
  // Only on the event (and when the event channel comes back, since what it missed isn't replayed): no polling.
  useRefrescoPorAvisos(['capturas-comprobadas'], () => setVezSubirTambien(n => n + 1), {
    cadaSinCanal: 60_000, activo: false,
    filtro: aviso => selectedJobId != null && Array.isArray(aviso.job_ids) && aviso.job_ids.includes(selectedJobId),
  })
  const selectedJobWithTitle = selectedJob && selectedTitle && selectedTitle.id === selectedJob.id
    ? {
      ...selectedJob, display_title: selectedTitle.display_title,
      subir_tambien_a: selectedTitle.subir_tambien_a, subir_tambien_avisos: selectedTitle.subir_tambien_avisos,
      capturas_caidas: selectedTitle.capturas_caidas, capturas_total: selectedTitle.capturas_total,
    }
    : selectedJob

  // La fila del último intento de una cadena y, si está desplegada, sus intentos anteriores.
  const pintarCadena = (job: UploadJob, enGrupo?: 'primera' | 'otra', loteArriba?: string | null, otras?: UploadJob[], trackersAbiertos?: boolean, deSerie?: boolean) => {
    const ancestors = ancestorsOf(job)
    const expanded = expandedChains.has(job.id!)
    return [
      <JobRow
        key={job.id}
        job={job}
        instances={instances}
        seeding={seeding}
        onOpen={openUpload}
        outsideFilter={keptIds.has(job.id!)}
        enGrupo={enGrupo}
        deSerie={deSerie}
        otrosTrackers={otras?.map(o => o.tracker_nombre).join(' · ')}
        trackersAbiertos={trackersAbiertos}
        otroFallido={otras?.some(o => RETRYABLE_STATUSES.has(o.status))}
        onToggleTrackers={otras ? toggleTrackers : undefined}
        intentosAnteriores={ancestors.length > 0 ? ancestors.length : undefined}
        desplegada={expanded}
        onToggleCadena={toggleChain}
        onCancel={alCancelar}
        onDelete={setDeleteJob}
        onRetry={alReintentar}
        // En la fila que se ve del elemento, aunque la que vale de origen sea otra del grupo.
        subirTambienId={enGrupo === 'otra' || !hayOtrosTrackers ? undefined : [job, ...(otras ?? [])].find(j => j.id != null && paraSubirTambien.has(j.id))?.id}
        onSubirTambien={abrirSubirTambien}
        // Con la lista ya filtrada por ese lote, el banner lo dice: la chapa en cada fila sobra.
        // Y debajo de otra del mismo lote, también.
        onFiltrarLote={job.lote_id === loteFiltro || (enGrupo === 'otra' && job.lote_id === loteArriba) ? undefined : setLoteFiltro}
      />,
      ...(expanded ? ancestors.map(a => (
        <JobRow key={a.id} job={a} instances={instances} seeding={seeding} indent deSerie={deSerie} onOpen={openUpload} onCancel={alCancelar} onRetry={alReintentar} onDelete={setDeleteJob} />
      )) : []),
    ]
  }
  // Un elemento: la cadena de cada tracker, una debajo de otra; las de los otros trackers, si el grupo está abierto.
  const pintarGrupo = (grupo: UploadJob[], deSerie = false) => {
    const [primera, ...otras] = grupo
    if (!otras.length) return pintarCadena(primera, undefined, undefined, undefined, undefined, deSerie)
    const abiertos = trackersElegidos.get(primera.library_item_id!) ?? otras.some(o => o.status !== 'completed')
    return [
      ...pintarCadena(primera, 'primera', null, otras, abiertos, deSerie),
      ...(abiertos ? otras.flatMap(o => pintarCadena(o, 'otra', primera.lote_id, undefined, undefined, deSerie)) : []),
    ]
  }
  // La fila de una serie, o las de un elemento (suelto o de una serie desplegada).
  const pintarFila = (f: FilaDeLista) => ('serie' in f
    ? [<FilaSerie key={`serie-${f.serie.serieId}`} bloque={f.serie} abierta={f.abierta} onToggle={toggleSerie} />]
    : pintarGrupo(f.grupo, f.deSerie))
  const filas = useMemo(() => filasDeLista(agruparPorSerie(grupos), seriesAbiertas), [grupos, seriesAbiertas])
  const theadRef = useRef<HTMLTableSectionElement>(null)

  const modals = (
    <>
      {confirmCancel && confirmCancel.status !== 'preparing' && (
        <Modal titulo={confirmCancel.status === 'queued' ? t('Cancelar una subida en cola') : t('Cancelar una subida en curso')}
          onClose={() => setConfirmCancel(null)} className="sub-modal-520">
          <div className="modal-body">
            <p className="sub-t13">
              {confirmCancel.status === 'queued'
                ? tj('{title} sale de la cola sin subirse.', { title: <strong>«{confirmCancel.title || t('Subida #{id}', { id: confirmCancel.id ?? '' })}»</strong> })
                : tj('{title} se está subiendo: Uploadrr se para al momento. Si ya estaba enviando el torrent a {tracker}, antes se espera su respuesta.',
                  { title: <strong>«{confirmCancel.title || t('Subida #{id}', { id: confirmCancel.id ?? '' })}»</strong>, tracker: confirmCancel.tracker_nombre || 'eMuwarez' })}
            </p>
            <p className="sub-muted sub-t13">{tj('Podrás {retry} después.', { retry: <strong>{t('reintentarla')}</strong> })}</p>
            <div className="sub-modal-pie">
              <button className="btn btn-secondary" type="button" onClick={() => setConfirmCancel(null)}>
                {t('Dejarla seguir')}
              </button>
              <button className="btn btn-primary" type="button" onClick={() => doCancel(confirmCancel.id!)}>
                {t('Cancelar la subida')}
              </button>
            </div>
          </div>
        </Modal>
      )}
      {confirmCancel?.status === 'preparing' && (
        <Modal titulo={t('Cancelar una subida que se está preparando')} onClose={() => setConfirmCancel(null)} className="sub-modal-520">
          <div className="modal-body">
            <p className="sub-t13">
              {tj('{title} está preparando ficheros: puede estar renombrando o reordenando pistas. Eso no se puede interrumpir a mitad sin dejar un archivo a medias.',
                { title: <strong>«{confirmCancel.title || t('Subida #{id}', { id: confirmCancel.id ?? '' })}»</strong> })}
            </p>
            <p className="sub-t13">
              {tj('Se marcará como {cancelled} y se detendrá al terminar el paso en curso, no al instante. Si el proceso ya no existe (por ejemplo, porque se paró la aplicación), queda cancelada directamente.',
                { cancelled: <strong>{t('cancelada')}</strong> })}
            </p>
            <p className="sub-muted sub-t13">
              {tj('En ambos casos podrás {retry} después. Revisa el archivo antes de hacerlo, por si quedó algo a medio renombrar.',
                { retry: <strong>{t('reintentarla')}</strong> })}
            </p>
            <div className="sub-modal-pie">
              <button className="btn btn-secondary" type="button" onClick={() => setConfirmCancel(null)}>
                {t('Dejarla seguir')}
              </button>
              <button className="btn btn-primary" type="button" onClick={() => doCancel(confirmCancel.id!)}>
                {t('Cancelar la subida')}
              </button>
            </div>
          </div>
        </Modal>
      )}
      {confirmRetry && (
        <ConfirmarIncierta titulo={confirmRetry.job.title} tracker={confirmRetry.job.tracker_nombre ?? 'eMuwarez'}
          verbo="reintentar" onNo={() => setConfirmRetry(null)}
          onSi={() => handleRetryQueued(confirmRetry.job, confirmRetry.desdeElPrincipio, confirmRetry.subirIgualmente, true)} />
      )}
      {startJob && <StartModal job={startJob} onClose={() => setStartJob(null)} onDone={() => { setStartJob(null); load() }} />}
      {deleteJob && (
        <DeleteUploadModal
          job={deleteJob}
          onClose={() => setDeleteJob(null)}
          onDeleted={() => { setDeleteJob(null); closeUpload(); load() }}
        />
      )}
    </>
  )

  // Dedicated detail page — shown in place of the list when a job is
  // selected, instead of the old JobProgressPanel modal.
  if (selectedJobWithTitle) {
    return (
      <div className="sub-pagina">
        <UploadJobDetailPage
          job={selectedJobWithTitle}
          onBack={closeUpload}
          onStart={j => setStartJob(j)}
          onRetry={(j, desdeElPrincipio, subirIgualmente) => handleRetryQueued(j, desdeElPrincipio, subirIgualmente)}
          onCancel={id => handleCancel(id)}
          onDelete={j => setDeleteJob(j)}
          onOpenLibraryItem={goToLibraryItem}
          onVerLote={verLote}
          onTrailerCambiado={recargarSubida}
          onReenviado={recargarSubida}
          seeding={seeding}
          retryError={retryError ?? cancelError}
        />
        {modals}
      </div>
    )
  }

  if (subirTambien) {
    return (
      <div data-tour="uploads-content" className="sub-pagina">
        {subirTambien.external ? (
          <ExternalUploadsView data={external} send={externalSend} onClose={() => closeCrosspost()} onVerLote={verLote} />
        ) : (
          <SubirTambienView key={subirTambien.inicial ?? 'all'} inicial={subirTambien.inicial}
            candidates={candidates} send={crosspostSend} onClose={() => closeCrosspost()} onVerLote={verLote} />
        )}
      </div>
    )
  }

  return (
    <div data-tour="uploads-content" className="sub-pagina">
      {modals}

      <div className="page-header sub-no-encoge">
        <div>
          <h1 className="page-title">{t('Subidas')}</h1>
          {/* The count, and beside it what needs an eye («2 subiendo, 3 en cola, 4 fallidas»). */}
          <div className="sub-header-meta">
            <div className="page-subtitle">
              {contarSubidas(subidasVisibles)}{grupos.length < subidasVisibles ? (grupos.length === 1 ? t(' de {n} elemento', { n: grupos.length }) : t(' de {n} elementos', { n: grupos.length })) : ''}{total != null && loadedCount < total ? t(' · {n} de {total} cargadas', { n: loadedCount, total }) : ''}
            </div>
            {summaryCounts && <StateSummary counts={summaryCounts} active={statusFilter} onPick={setStatusFilter} />}
          </div>
          {/* How many a filter change leaves, for a screen reader (the count above changes silently). */}
          <div className="solo-lector" role="status">{announcement}</div>
        </div>
        <div className="sub-fila">
          {hasLiveJob && <span className="sub-en-vivo"><span aria-hidden="true">●</span> {t('actualizando en vivo')}</span>}
          {hayOtrosTrackers && (
            <button type="button" ref={crosspostButton} className={paraSubirTambien.size ? 'btn btn-primary' : 'btn btn-secondary'} onClick={() => abrirSubirTambien()}>
              {t('Subir también a otros trackers')}
              {paraSubirTambien.size > 0 && (
                <span className="st-contador" aria-label={t('{n} pendientes', { n: paraSubirTambien.size })}>{paraSubirTambien.size}</span>
              )}
            </button>
          )}
          {hayOtrosTrackers && (
            <button type="button" ref={externalButton} className="btn btn-secondary" onClick={openExternal}>
              {t('Subidas hechas fuera')}
            </button>
          )}
        </div>
      </div>
      <AlsoUploadNotice title={t('Subidas hechas fuera')} send={externalSend} onOpen={openExternal} onVerLote={verLote} />
      <AlsoUploadNotice title={t('Subir también a otros trackers')} send={crosspostSend} onOpen={() => abrirSubirTambien()} onVerLote={verLote} />
      {/* With nothing uploaded yet there is nothing to search or filter: the empty state stands alone. The bar is there
          while the first list loads, so it doesn't push everything down when it arrives. */}
      {(jobs.length > 0 || filtrando || (!cargado && !error)) && (
      <div className="filters-bar sub-no-encoge sub-toolbar">
        <input
          className="form-input sub-buscar"
          type="search"
          aria-label={t('Buscar subidas por título')}
          autoComplete="off"
          placeholder={t('Buscar título…')}
          value={search}
          onChange={e => setSearch(e.target.value)}
        />
        <select className="form-input form-select sub-orden" aria-label={t('Ordenar subidas')} value={sortBy} onChange={e => setSortBy(e.target.value)}>
          <option value="created_desc">{t('Orden: Reciente primero')}</option>
          <option value="created_asc">{t('Orden: Antiguo primero')}</option>
          <option value="title">{t('Orden: Título (A-Z)')}</option>
          <option value="status">{t('Orden: Estado')}</option>
          <option value="duration_desc">{t('Orden: Duración')}</option>
        </select>
        {/* Type and state side by side, on a phone too: the type drawn like Orden, saying its value («Tipo: Película»),
            the state as chips (the daily question is «what failed?», one click). */}
        <select className={`form-input form-select sub-orden sub-type-select${typeFilter ? ' sub-type-select-on' : ''}`}
          aria-label={t('Tipo')} value={typeFilter} onChange={e => setTypeFilter(e.target.value)}>
          {TYPE_OPTIONS.map(v => (
            <option key={v || 'all'} value={v}>{t('Tipo: {type}', { type: v ? UPLOAD_TYPE_LABEL[v] ?? v : t('Todos') })}</option>
          ))}
        </select>
        <StateChips value={statusFilter} onChange={setStatusFilter} />
      </div>
      )}

      {!error && <BannerSinTrailer total={sinTrailer} filtrando={soloSinTrailer} onFiltrar={setSoloSinTrailer} />}

      {/* Con la lista sin cargar, las acciones del lote no tienen sobre qué actuar. */}
      {loteFiltro && !error && (
        <BannerLote
          key={loteFiltro}
          loteId={loteFiltro}
          resumen={resumenDelLote}
          totalConocido={loteTotal}
          sinSubidas={loteVacio}
          onQuitar={() => setLoteFiltro(null)}
          onHecho={() => load()}
        />
      )}

      {/* Ver RequestsPage: solo bloquea si no hay nada que enseñar todavía. */}
      {loading && jobs.length === 0 && !filtrando ? <LoadingState label={t('Cargando Subidas…')} /> : error ? <ErrorState message={error} onRetry={load}
        extra={loteFiltro ? <button className="btn btn-secondary btn-sm" onClick={() => setLoteFiltro(null)}>{t('Quitar filtro del lote')}</button> : undefined} /> : jobs.length === 0 && !filtrando ? (
        <EmptyState
          icon={<IconoSubida />}
          title={t('Sin subidas')}
          body={t('Sube algo desde Biblioteca o desde una petición lista.')}
          action={onNavigate && <button className="btn btn-primary btn-sm" onClick={() => onNavigate('library')}>{t('Ir a Biblioteca')}</button>}
        />
      ) : (
        <div className="activity-section sub-seccion">
          {(retryError || cancelError) && (
            <div className="sub-error-accion" role="alert">
              <span>{retryError ?? cancelError}</span>
              <button type="button" className="btn btn-ghost btn-sm" onClick={() => { setRetryError(null); setCancelError(null) }}>{t('Cerrar')}</button>
            </div>
          )}
          <div className="sub-scroll" ref={scrollRef} tabIndex={-1}>
            <table className="data-table">
              <thead ref={theadRef}>
                <tr>
                  <th className="sub-th-titulo">{t('Título')}</th>
                  <th className="col-prioridad-baja sub-th-grupo">{t('Grupo')}</th>
                  <th className="col-prioridad-baja sub-th-peticion">{t('Petición')}</th>
                  <th className="sub-th-estado">{t('Estado')}</th>
                  <th className="sub-col-seeding">Seeding</th>
                  <th className="sub-th-fecha">{t('Fecha')}</th>
                  <th className="col-actions sub-th-acciones">{t('Acciones')}</th>
                </tr>
              </thead>
              {grupos.length === 0 && loteVacio && (
                <FilaVacia
                  columnas={COLUMNAS}
                  icon={<IconoSubida />}
                  title={t('Este lote ya no tiene subidas')}
                  body={t('Se borraron todas las que lo formaban.')}
                  action={<button className="btn btn-primary btn-sm" onClick={() => setLoteFiltro(null)}>{t('Quitar filtro del lote')}</button>}
                />
              )}
              {grupos.length === 0 && filtrando && !loteVacio && (
                <FilaVacia
                  columnas={COLUMNAS}
                  icon={<IconoSubida />}
                  title={t('Sin resultados')}
                  body={hayMas
                    ? t('No hay subidas cargadas que coincidan con los filtros. Quedan más sin cargar.')
                    : t('No hay subidas que coincidan con los filtros.')}
                  action={
                    <div className="sub-vacio-acciones">
                      <button className="btn btn-primary btn-sm" onClick={quitarFiltros}>{t('Quitar filtros')}</button>
                      {hayMas && <button className="btn btn-secondary btn-sm" onClick={cargarMas}>{t('Cargar más')}</button>}
                    </div>
                  }
                />
              )}
              {/* Pasadas las UMBRAL_VIRTUAL subidas solo se pintan las que se ven: cada elemento es la fila del último
                  intento de cada tracker con sus intentos anteriores desplegados, en su propio <tbody>. */}
              {filas.length > UMBRAL_VIRTUAL ? (
                <FilasVirtuales
                  items={filas}
                  clave={claveDeFila}
                  alturaEstimada={ALTO_FILA}
                  columnas={COLUMNAS}
                  contenedor={scrollRef}
                  cabecera={theadRef}
                  pintar={pintarFila}
                />
              ) : (
                <tbody>{filas.flatMap(pintarFila)}</tbody>
              )}
            </table>
          </div>
          {hayMas && (
            <div className="sub-mas">
              <span className="sub-muted sub-t12">
                {total != null ? t('{n} de {total} subidas cargadas', { n: loadedCount, total }) : t('{n} subidas cargadas', { n: loadedCount })}
              </span>
              <button type="button" className="btn btn-secondary btn-sm" onClick={cargarMas}>{t('Cargar más')}</button>
            </div>
          )}
        </div>
      )}
    </div>
  )
}
