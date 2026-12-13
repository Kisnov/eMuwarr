import { useId } from 'react'
import type { UploadJob } from '../../types/api'
import { DESVANECER_MS } from '../../utils/despedidaSubidas'
import { timeAgo } from '../../utils/format'
import {
  STATUS_CLASS, ACTIVE_JOB_STATUSES, statusLabel, phaseLabel, currentPhaseInfo,
  progressCounter, queuedWaitText, formatSecondsHM, useTicker,
} from '../../utils/uploadStatus'
import { ChipTracker } from '../ChipTracker'
import { EmptyState } from '../EmptyState'
import { IconoSubida } from '../Iconos'
import { HoverTitle } from '../Tooltip'
import { Carril } from './Carril'
import { Cartel } from './Cartel'
import { t } from '../../i18n'

// Una fila de «En curso» o de «Recientes»: entera es un enlace al
// detalle de la subida en Subidas. Lleva su propio reloj para que el tiempo corra sin repintar el Panel entero cada segundo.
function FilaSubida({ job, yendose = false, onOpen, row }: {
  job: UploadJob; yendose?: boolean; onOpen: (jobId: number) => void
  // Its `data-row` (see useWholeRows); a row inside a list item takes it from the item.
  row?: string
}) {
  useTicker(ACTIVE_JOB_STATUSES.has(job.status))
  const isPreparingOrRunning = job.status === 'preparing' || job.status === 'running'
  const phaseInfo = isPreparingOrRunning ? currentPhaseInfo(job) : null
  const phaseLabelText = phaseInfo?.label ?? (isPreparingOrRunning ? phaseLabel(job.progress_phase, job) : null)
  // Total time since the job started (not just this sub-phase) — the
  // number that actually answers "how long has this been going".
  const totalElapsedText = isPreparingOrRunning ? progressCounter(job) : null
  const terminada = !ACTIVE_JOB_STATUSES.has(job.status)
  // El global que ya calcula el backend (uploadrr_progress.PHASES
  // pondera cada fase); se acota por si llega algo raro.
  const motivo = job.error_message?.split('\n')[0].trim()
  const globalPct = Math.min(100, Math.max(0, Math.round(job.progress?.global_pct ?? 0)))
  return (
    // Terminada, se queda quieta ESPERA_MS y luego se va poco a
    // poco. Las que se despiden van al final de la lista, así
    // que al desaparecer no mueven de sitio a las de arriba.
    // En línea solo la duración, que es una constante del código.
    <HoverTitle className={`upload-row${yendose ? ' panel-fila-saliendo' : ''}`} tip={t('Ver detalle de la subida')} href={`/uploads/${job.id}`} onClick={() => onOpen(job.id!)}
      style={{ transition: `opacity ${DESVANECER_MS}ms ease-out` }} data-row={row} data-key={row && `${job.id}:${job.status}`}>
      <Cartel url={job.poster_url} serie={job.media_type === 'series' || job.media_type === 'episode'} />
      <div className="panel-fila-texto">
        <div className="panel-fila-titulo">
          <span className="upload-row-title">{job.title ?? t('Subida #{id}', { id: job.id ?? '' })}</span>
          {(totalElapsedText || terminada) && (
            <span className="panel-fila-tiempo">
              {totalElapsedText ?? timeAgo(job.finished_at ?? job.updated_at)}
            </span>
          )}
        </div>
        <div className="panel-fila-estado">
          <div className="panel-fila-badges">
            <ChipTracker tracker={job.tracker} nombre={job.tracker_nombre} />
            <span className={`${STATUS_CLASS[job.status] || 'badge req-unknown'}${isPreparingOrRunning ? ' badge-blink' : ''}`}>{statusLabel(job.status)}</span>
            {job.status === 'queued' && (
              <span className="panel-fila-nota">{queuedWaitText(job)}</span>
            )}
            {isPreparingOrRunning && (
              <span className="panel-fila-fase">
                <span className="panel-fila-fase-texto">{phaseLabelText}</span>
                {phaseInfo?.counterText && <span className="panel-fila-contador">{phaseInfo.counterText}</span>}
                <span className="spinner panel-spinner-10" />
              </span>
            )}
            {terminada && job.duration_seconds != null && (
              <span className="panel-fila-duracion">{t('en {time}', { time: formatSecondsHM(job.duration_seconds) })}</span>
            )}
          </div>
          {/* Una fallida dice por qué en su propia fila (la primera línea del motivo), sin abrir el detalle. */}
          {job.status === 'failed' && motivo && <div className="panel-fila-motivo" title={motivo}>{motivo}</div>}
          {/* Progreso global, en la misma barra fina que usa el resto
              del Panel, con su porcentaje al lado. Solo mientras trabaja: en
              cola no hay nada que medir todavía, y terminada la barra no dice
              nada que el estado no diga ya. */}
          {isPreparingOrRunning && (
            <div className="panel-fila-progreso">
              <div className="progress-bar panel-fila-barra">
                {/* En línea: el avance es un valor calculado. */}
                <div className="progress-fill" style={{ transform: `scaleX(${globalPct / 100})` }} />
              </div>
              <span className="panel-fila-pct">{globalPct}%</span>
            </div>
          )}
        </div>
      </div>
    </HoverTitle>
  )
}

// «1 subiendo · 2 en cola»; sin nada vivo (solo filas que se despiden), sin nota.
export function notaEnCurso(filas: { job: UploadJob }[]): string | undefined {
  const vivas = filas.filter(f => ACTIVE_JOB_STATUSES.has(f.job.status))
  const enCola = vivas.filter(f => f.job.status === 'queued').length
  const subiendo = vivas.length - enCola
  return [subiendo && t('{n} subiendo', { n: subiendo }), enCola && t('{n} en cola', { n: enCola })].filter(Boolean).join(' · ') || undefined
}

// Cuántas filas vivas enseña «En curso» como mucho: una tanda de diez capítulos llenaba el carril de filas en cola.
export const MAX_FILAS_VIVAS = 6

// Las filas que se pintan: las vivas hasta el tope (vienen ya ordenadas, las que trabajan antes que las que esperan,
// y estas por su puesto en la cola) y todas las que se despiden, que no cuentan para el tope. Más las vivas que no
// caben, para la línea «+N en cola».
export function recortarEnCurso<T extends { job: UploadJob; yendose: boolean }>(filas: T[]): { visibles: T[]; ocultas: T[] } {
  const viva = (f: T) => !f.yendose && ACTIVE_JOB_STATUSES.has(f.job.status)
  const vivas = filas.filter(viva)
  const ocultas = vivas.slice(MAX_FILAS_VIVAS)
  if (!ocultas.length) return { visibles: filas, ocultas }
  const fuera = new Set(ocultas)
  return { visibles: filas.filter(f => !fuera.has(f)), ocultas }
}

// «+4 en cola», o «+4 más» si entre las que no caben hay alguna trabajando (sin límite de subidas en paralelo).
// `estados`: the status of each live upload left out, past the cap or because its row didn't fit.
function textoOcultas(estados: string[]): string {
  const todasEnCola = estados.every(e => e === 'queued')
  return todasEnCola ? t('+{n} en cola', { n: estados.length }) : t('+{n} más', { n: estados.length })
}

// A live row's `data-row` carries its status, so the footer can count the ones that didn't fit.
const LIVE_ROW = 'viva:'

// «En curso»: las subidas vivas con su fase y su progreso y las que acaban de terminar, hasta que se van; debajo,
// «Recientes»: las últimas terminadas (también las fallidas, que además salen en «Necesita atención»).
export function CarrilEnCurso({ filas, recientes, onOpen, onVerTodas, alto = null }: {
  filas: { job: UploadJob; yendose: boolean }[]
  recientes: UploadJob[]
  onOpen: (jobId: number) => void
  onVerTodas: () => void
  // How tall the lane may be (see Carril).
  alto?: number | null
}) {
  const idRecientes = useId()
  const { visibles, ocultas } = recortarEnCurso(filas)
  return (
    // The count note is a status region: an upload that starts, ends or fails is announced, not every percent tick.
    <Carril titulo={t('En curso')} nota={notaEnCurso(filas)} liveNote tour="dashboard-running" alto={alto} minRows={3} pie={clipped => {
      // The uploads left out: live ones past the cap, and every row that didn't fit (a recent or departing one counts
      // as «más», not «en cola»).
      const fuera = [
        ...ocultas.map(f => f.job.status),
        ...clipped.filter(c => c !== 'heading').map(c => (c.startsWith(LIVE_ROW) ? c.slice(LIVE_ROW.length) : 'done')),
      ]
      const enlace = <HoverTitle as="span" className="hover-link" href="/uploads" onClick={onVerTodas} tip={t('Abrir Subidas')}>{t('Ver todas las subidas')}</HoverTitle>
      // With «+N en cola» the link to Subidas goes on that line: it isn't repeated. One element either way, so a refit
      // that changes the count keeps the focused link.
      return (
        <div className={fuera.length > 0 ? 'panel-en-curso-mas' : 'panel-pie'} data-foot>
          {fuera.length > 0 && <>{textoOcultas(fuera)}{' · '}</>}{enlace}
        </div>
      )
    }}>
      {filas.length === 0 && recientes.length === 0 && (
        <EmptyState
          icon={<IconoSubida />}
          title={t('Sin subidas en curso')}
          body={t('Sube algo de «Listo para subir» o desde Biblioteca y lo verás aquí con su progreso.')}
        />
      )}
      {filas.length === 0 && recientes.length > 0 && <p className="panel-sin-curso">{t('Sin subidas en curso')}</p>}
      {visibles.map(({ job, yendose }) => (
        <FilaSubida key={job.id} job={job} yendose={yendose} onOpen={onOpen}
          row={!yendose && ACTIVE_JOB_STATUSES.has(job.status) ? LIVE_ROW + job.status : 'fila'} />
      ))}
      {recientes.length > 0 && (
        <>
          <h3 className="upload-panel-group panel-recientes-titulo" id={idRecientes} data-row="heading">{t('Recientes')}</h3>
          <ul className="panel-lista" aria-labelledby={idRecientes}>
            {recientes.map(job => <li key={job.id} data-row="fila" data-key={job.id}><FilaSubida job={job} onOpen={onOpen} /></li>)}
          </ul>
        </>
      )}
    </Carril>
  )
}
