import {
  useState, useEffect, useLayoutEffect, useCallback, useId, useMemo, useRef, useSyncExternalStore,
  type KeyboardEvent, type ReactNode, type RefObject,
} from 'react'
import {
  getScheduledTasks, updateScheduledTaskSchedule, updateScheduledTaskOptions, runScheduledTaskNow, getScheduledTaskLogs,
  type ScheduledTask, type TaskOption, type TaskRunLogEntry,
} from '../api/scheduledTasks'
import { LoadingState } from '../components/LoadingState'
import { ErrorState } from '../components/ErrorState'
import { EmptyState } from '../components/EmptyState'
import { formatDate } from '../utils/format'
import { useRefrescoPorAvisos } from '../hooks/useRefrescoPorAvisos'
import { useCoincide } from '../hooks/useCoincide'
import { useSeccionVisible } from '../context/SeccionVisible'
import { IconoAviso, IconoDesplegar, IconPlay } from '../components/Iconos'
import { Modal } from '../components/Modal'
import { t, tj } from '../i18n'
import {
  tonoDeEstado, etiquetaDeEstado, cuentaAtras, duracion, etiquetaIntervalo, type TonoTarea,
} from '../utils/tareas'

const INTERVAL_OPTIONS_MINUTES = [15, 30, 45, 60, 90, 120, 180, 360, 720, 1440, 10080, 43200]
const HORA_POR_DEFECTO = '04:00'
// Cuánto se ve el «✓ Guardado» de un cambio que se guarda solo.
const MS_CONFIRMACION = 3000

// Adónde ir a arreglar lo que hace fallar cada tarea (task_key del backend, services/scheduler.py). Sin entrada, la
// tarea solo enseña su error.
const DONDE_SE_ARREGLA: Record<string, { pagina: string; texto: string }> = {
  'sync-emu-requests': { pagina: 'settings', texto: t('Revisar tus trackers en Configuración') },
  'leer-cuenta-emu': { pagina: 'settings', texto: t('Revisar tus trackers en Configuración') },
  'sync-library': { pagina: 'instances', texto: t('Revisar las instancias') },
  'vigilar-instancias': { pagina: 'instances', texto: t('Revisar las instancias') },
}

// true unos segundos tras llamar a `avisar()`: la confirmación de algo que se ha guardado sin pulsar «Guardar».
function useConfirmacion() {
  const [visible, setVisible] = useState(false)
  useEffect(() => {
    if (!visible) return
    const id = window.setTimeout(() => setVisible(false), MS_CONFIRMACION)
    return () => window.clearTimeout(id)
  }, [visible])
  return [visible, () => setVisible(true), () => setVisible(false)] as const
}

// Un solo reloj para todas las cuentas atrás de la pantalla: cada segundo repinta solo ellas, no las tarjetas.
const suscriptores = new Set<() => void>()
let ahoraCompartido = Date.now()
let temporizador: number | undefined

function suscribirReloj(aviso: () => void) {
  suscriptores.add(aviso)
  if (suscriptores.size === 1) {
    ahoraCompartido = Date.now()
    temporizador = window.setInterval(() => {
      ahoraCompartido = Date.now()
      suscriptores.forEach(f => f())
    }, 1000)
  }
  return () => {
    suscriptores.delete(aviso)
    if (suscriptores.size === 0) window.clearInterval(temporizador)
  }
}

function CuentaAtras({ objetivo }: { objetivo: string | null }) {
  const ahora = useSyncExternalStore(suscribirReloj, () => ahoraCompartido)
  return <time dateTime={objetivo ?? undefined}>{cuentaAtras(objetivo, ahora)}</time>
}

// El estado de una ejecución: punto, texto y color por tono; el texto lleva el significado, no solo el color.
function EstadoTarea({ estado, desactivada = false }: { estado: string | null; desactivada?: boolean }) {
  const tono: TonoTarea = desactivada ? 'neutro' : tonoDeEstado(estado)
  return (
    <span className={`tareas-estado tareas-estado--${tono}`}>
      <span className="tareas-estado__punto" aria-hidden />
      {desactivada ? t('Desactivada') : etiquetaDeEstado(estado)}
    </span>
  )
}

function LogsModal({ taskKey, taskName, onClose }: { taskKey: string; taskName: string; onClose: () => void }) {
  const [logs, setLogs] = useState<TaskRunLogEntry[]>([])
  const [sinHistorial, setSinHistorial] = useState(false)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const r = await getScheduledTaskLogs(taskKey, 30)
      setLogs(r.logs)
      setSinHistorial(!!r.sin_historial)
    } catch (e: unknown) {
      setError(e instanceof Error && e.message ? e.message : t('No se pudo leer el historial'))
    } finally { setLoading(false) }
  }, [taskKey])

  useEffect(() => { load() }, [load])

  return (
    <Modal titulo={<>{t('Logs: {name}', { name: taskName })}</>} onClose={onClose} className="tareas-modal-logs">
      <div className="modal-body tareas-logs-cuerpo">
        {sinHistorial && (
          <p className="tareas-logs-aviso">{t('Esta tarea corre tan a menudo que no guarda historial: aquí sale su última ejecución.')}</p>
        )}
        {loading && logs.length === 0 ? <p className="tareas-logs-aviso">{t('Cargando…')}</p> : error ? (
          <p className="tareas-logs-aviso tareas-error-linea" role="alert"><IconoAviso />{error}</p>
        ) : logs.length === 0 ? (
          <p className="tareas-logs-aviso">{t('Sin ejecuciones registradas todavía.')}</p>
        ) : (
          <table className="data-table">
            <thead>
              <tr><th>{t('Estado')}</th><th>{t('Iniciada')}</th><th>{t('Duración')}</th><th>{t('Resumen')}</th></tr>
            </thead>
            <tbody>
              {logs.map(log => (
                <tr key={log.id}>
                  <td><EstadoTarea estado={log.status} /></td>
                  <td className="tareas-log-fecha">{formatDate(log.started_at)}</td>
                  <td className="tareas-log-fecha">{duracion(log.started_at, log.finished_at)}</td>
                  <td className="tareas-log-resumen">
                    {log.status === 'failed' && log.summary
                      ? <span className="tareas-error-linea"><IconoAviso />{log.summary}</span>
                      : (log.summary ?? '—')}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
      <div className="detail-panel__actions tareas-logs-acciones">
        <button className="btn btn-secondary" onClick={load} disabled={loading}>{t('Actualizar')}</button>
        <button className="btn btn-secondary tareas-a-la-derecha" onClick={onClose}>{t('Cerrar')}</button>
      </div>
    </Modal>
  )
}

// Un ajuste numérico de la tarea (días que se conserva algo, copias que se guardan…). Se guarda al salir del campo.
function OpcionDeTarea({ taskKey, opcion, onChanged }: {
  taskKey: string; opcion: TaskOption; onChanged: () => void
}) {
  const id = useId()
  const [texto, setTexto] = useState(String(opcion.valor))
  const [error, setError] = useState<string | null>(null)
  const [guardado, avisarGuardado, ocultarGuardado] = useConfirmacion()
  useEffect(() => { setTexto(String(opcion.valor)) }, [opcion.valor])

  async function enviar(n: number) {
    setError(null)
    ocultarGuardado()
    try {
      await updateScheduledTaskOptions(taskKey, { [opcion.clave]: n })
      avisarGuardado()
      onChanged()
    } catch (e: unknown) {
      setTexto(String(opcion.valor))
      setError(e instanceof Error && e.message ? e.message : t('Error al guardar la opción'))
    }
  }

  async function guardar() {
    const n = Number(texto)
    if (texto === '' || n === opcion.valor) { setTexto(String(opcion.valor)); setError(null); return }
    if (!Number.isInteger(n) || n < opcion.minimo || n > opcion.maximo) {
      setTexto(String(opcion.valor))
      setError(t('Tiene que ser un número entero entre {min} y {max}.', { min: opcion.minimo, max: opcion.maximo }))
      return
    }
    await enviar(n)
  }

  if (opcion.minimo === 0 && opcion.maximo === 1) {
    return (
      <div className="form-group tareas-sin-margen tareas-ancho-total">
        <label className="checkbox-label tareas-check">
          <input type="checkbox" checked={opcion.valor === 1} onChange={e => enviar(e.target.checked ? 1 : 0)} /> {opcion.etiqueta}
        </label>
        {opcion.nota && <span className="form-hint">{opcion.nota}</span>}
        {error && <span className="form-error" role="alert">{error}</span>}
        <span className="tareas-guardado" role="status">{guardado ? t('✓ Guardado') : ''}</span>
      </div>
    )
  }

  return (
    <div className="form-group tareas-sin-margen">
      <label className="form-label" htmlFor={id}>{opcion.etiqueta}</label>
      <input
        id={id}
        className="form-input"
        type="number"
        inputMode="numeric"
        autoComplete="off"
        min={opcion.minimo}
        max={opcion.maximo}
        value={texto}
        onChange={e => setTexto(e.target.value)}
        onBlur={guardar}
        onKeyDown={e => { if (e.key === 'Enter') e.currentTarget.blur() }}
        aria-invalid={error ? true : undefined}
        aria-describedby={`${id}-ayuda`}
      />
      <span id={`${id}-ayuda`} className={error ? 'form-error' : 'form-hint'} role={error ? 'alert' : undefined}>
        {error ?? t('De {min} a {max}', { min: opcion.minimo, max: opcion.maximo })}
      </span>
      <span className="tareas-guardado" role="status">{guardado ? t('✓ Guardado') : ''}</span>
      {opcion.nota && <span className="form-hint">{opcion.nota}</span>}
    </div>
  )
}

// How many runs the panel reads; beside the list it shows as many as fit (`useRunsThatFit`), under its row (narrow
// screens) five.
// «Ver logs» opens the longer history.
const RUNS_FETCHED = 12
const RUNS_STACKED = 5
// The last runs are read once the selection rests this long, so arrowing down the list doesn't ask for every row.
const SETTLE_MS = 250
// Narrower than this the list and the panel don't fit side by side: the panel opens under its row instead.
const STACKED_QUERY = '(max-width: 900px)'

// The server forgets its runs when it restarts: one this page was waiting for is no longer there.
const lostRun = () => t('El servidor se reinició antes de que terminara.')

type RunResult = { ok: boolean; text: string; at: number }
type RunState = { running: boolean; result: RunResult | null }
type RecentRunsState = { logs: TaskRunLogEntry[] | null; noHistory: boolean; error: string | null }
// A task's last runs as read, with the stamp (its last run, its state and the cache generation) they were read for.
type CachedRuns = RecentRunsState & { stamp: string }

const NO_RUNS_YET: RecentRunsState = { logs: null, noHistory: false, error: null }

// What a task's row and panel say on their second line: a run started here (until a later run of the task replaces
// it), else what the last run said, else what the task does.
function taskLine(task: ScheduledTask, run: RunState | undefined) {
  const lastRun = task.last_run_at ? Date.parse(task.last_run_at) : NaN
  const result = run?.result && !(lastRun > run.result.at) ? run.result : null
  return {
    text: result?.text || task.last_summary || task.description,
    failed: result ? !result.ok : task.enabled && task.last_status === 'failed',
  }
}

function cadence(task: ScheduledTask) {
  return task.run_at !== null
    ? t('Cada día a las {hora}', { hora: task.run_at })
    : t('Cada {intervalo}', { intervalo: etiquetaIntervalo(task.interval_minutes) })
}

// A run that took no time at all (it stopped before starting, say) has no length worth showing.
function runLength(log: TaskRunLogEntry) {
  const length = duracion(log.started_at, log.finished_at)
  return log.started_at && log.finished_at && Date.parse(log.finished_at) - Date.parse(log.started_at) <= 0 ? '—' : length
}

// The open task lives in the address (/tasks/<task_key>), so a reload or a bookmark opens it again.
function taskFromPath(): string | null {
  const [, page, key] = window.location.pathname.split('/')
  if (page !== 'tasks' || !key) return null
  // A malformed address (a stray «%») opens the list rather than breaking the page.
  try { return decodeURIComponent(key) } catch { return null }
}

function setTaskPath(key: string | null) {
  const path = key ? `/tasks/${encodeURIComponent(key)}` : '/tasks'
  if (window.location.pathname !== path) window.history.replaceState(window.history.state, '', path)
}

// A task runs when it was started here or when the server says so (a scheduled run, or one started elsewhere).
function isRunning(task: ScheduledTask, run: RunState | undefined) {
  return !!run?.running || !!task.running || task.last_status === 'running'
}

const isFailed = (task: ScheduledTask) => task.enabled && task.last_status === 'failed'

// «Ejecutar ahora», in the panel and on each row. While the task runs it keeps keyboard focus: it says it is busy with
// aria-disabled (a disabled button would drop focus to the page) and a second press does nothing.
function RunButton({ task, run, onRun, compact = false, tabIndex }: {
  task: ScheduledTask; run: RunState | undefined; onRun: () => void; compact?: boolean; tabIndex?: number
}) {
  const running = isRunning(task, run)
  const press = () => { if (!running) onRun() }
  if (!compact) {
    return (
      <button type="button" className="btn btn-secondary btn-sm task-panel__run" aria-disabled={running || undefined}
        onClick={press}>
        {running ? t('Ejecutando…') : t('Ejecutar ahora')}
      </button>
    )
  }
  const label = running ? t('Ejecutando: {name}', { name: task.name }) : t('Ejecutar ahora: {name}', { name: task.name })
  return (
    <button type="button" className="btn btn-ghost btn-icon task-list__run" aria-label={label} title={label}
      aria-disabled={running || undefined} tabIndex={tabIndex} data-run={task.task_key} onClick={press}>
      {running ? <span className="spinner task-list__spinner" aria-hidden /> : <IconPlay size={14} />}
    </button>
  )
}

// One task in the list: its state, name and last result, how often it runs and when next, and its own «Ejecutar
// ahora». The row's button chooses it: beside the list its panel shows on the right (the row is aria-current), on a
// narrow screen the panel opens under the row (aria-expanded). The rows are one Tab stop (roving tabindex): only the
// active row and its run button take Tab, the arrow keys move along the list.
function TaskRow({ task, run, selected, stacked, active, panelId, nameId, onSelect, onFocusRow, onRun, children }: {
  task: ScheduledTask; run: RunState | undefined; selected: boolean; stacked: boolean; active: boolean
  panelId: string; nameId: string; onSelect: () => void; onFocusRow: () => void; onRun: () => void; children?: ReactNode
}) {
  const { text, failed } = taskLine(task, run)
  // Open under its row, the panel carries the button: the row doesn't repeat it.
  const runHere = task.manual_allowed && !(stacked && selected)
  // On a narrow screen the right edge holds one mark: the run button, or the chevron when the row has none.
  const chevron = stacked && !runHere
  const result = run?.result
  return (
    <li className={`task-list__item${selected ? ' task-list__item--selected' : ''}`} data-task-row={task.task_key}>
      {/* The result of «Ejecutar ahora» shows on the row's second line; these say it, whichever task is open. Two
          regions with fixed roles: a role added along with its text is not always announced. */}
      <span className="solo-lector" role="status">{result?.ok ? result.text : ''}</span>
      <span className="solo-lector" role="alert">{result && !result.ok ? result.text : ''}</span>
      <div className="task-list__row">
        <button type="button" className={`task-list__select${chevron ? ' task-list__select--chevron' : ''}`}
          data-task={task.task_key} tabIndex={active ? 0 : -1}
          aria-labelledby={nameId} aria-describedby={`${nameId}-state ${nameId}-line`}
          aria-current={!stacked && selected ? 'true' : undefined}
          aria-expanded={stacked ? selected : undefined}
          aria-controls={selected ? panelId : undefined}
          onClick={onSelect} onFocus={onFocusRow}>
          <span className="task-list__state" id={`${nameId}-state`}>
            <EstadoTarea estado={isRunning(task, run) ? 'running' : task.last_status} desactivada={!task.enabled} />
          </span>
          <span className="task-list__name" id={nameId}>{task.name}</span>
          <span className={`task-list__line${failed ? ' task-list__line--error' : ''}`} id={`${nameId}-line`}>
            {failed && <IconoAviso size={12} />}{text}
          </span>
          <span className="task-list__meta">
            {task.enabled ? (
              <>
                <span className="task-list__cadence">{cadence(task)}</span>
                <span className="task-list__next">{t('Próxima')} <CuentaAtras objetivo={task.next_run_at} /></span>
              </>
            ) : <span className="task-list__cadence">{t('Desactivada')}</span>}
          </span>
          {chevron && <span className="task-list__chevron"><IconoDesplegar abierto={selected} size={14} /></span>}
        </button>
        {runHere
          ? <RunButton task={task} run={run} onRun={onRun} compact tabIndex={active ? 0 : -1} />
          : !stacked && <span className="task-list__run-slot" aria-hidden />}
      </div>
      {children}
    </li>
  )
}

// What the last run noted line by line (each instance of a library sync, say); its ERROR lines in red.
function LastRunDetails({ details }: { details: string }) {
  const lines = details.split('\n').map(l => l.trim()).filter(Boolean)
  if (lines.length === 0) return null
  return (
    <div className="task-details">
      <h3 className="task-panel__subtitle">{t('Detalle de la última ejecución')}</h3>
      <ul className="task-details__lines">
        {lines.map((line, i) => (
          <li key={i} className={/^ERROR\b/.test(line) ? 'task-details__error' : undefined}>{line}</li>
        ))}
      </ul>
    </div>
  )
}

// Beside the list, how many runs the panel shows at the least: more on a taller screen (5 at 768 px, 7 at 1080,
// all the fetched ones from 1300), whatever the list of tasks beside it measures.
function minRunsFor(viewportHeight: number) {
  return viewportHeight >= 1300 ? RUNS_FETCHED : viewportHeight >= 1200 ? 8 : viewportHeight >= 1000 ? 7 : viewportHeight >= 850 ? 6 : 5
}

// Beside the list the panel shows its runs down to where the list of tasks ends (and, split, to where the settings
// beside them end), never fewer than `minRunsFor` the screen, and only whole runs. The ones past that are taken out
// of the layout (display: none), so they leave no empty strip, and the panel ends at its content: a task with one run
// is a short panel, not a box with room for ten.
function useRunsThatFit(ref: RefObject<HTMLOListElement | null>, active: boolean, rows: unknown) {
  useLayoutEffect(() => {
    const list = ref.current
    if (!active || !list) return
    const items = () => Array.from(list.children) as HTMLElement[]
    const measure = () => {
      const all = items()
      for (const row of all) row.classList.remove('task-runs__item--past')
      // No layout (tests, a hidden tab): show them all.
      if (list.getBoundingClientRect().height === 0) return
      const panel = list.closest<HTMLElement>('.task-panel')
      const view = list.closest<HTMLElement>('.task-view')
      const taskList = view?.querySelector<HTMLElement>('.task-list')
      const settings = panel?.querySelector<HTMLElement>('.task-panel__body--split > .task-panel__settings')
      let limit = -Infinity
      // The list of tasks is sticky: its height, from the top of the view, says where it ends at rest.
      if (view && taskList && panel) {
        limit = view.getBoundingClientRect().top + taskList.offsetHeight - parseFloat(getComputedStyle(panel).paddingBottom || '0')
      }
      if (settings && getComputedStyle(settings.parentElement!).display === 'grid') {
        limit = Math.max(limit, settings.getBoundingClientRect().bottom)
      }
      const least = minRunsFor(window.innerHeight)
      let shown = 0
      for (const [i, row] of all.entries()) {
        if (i >= least && row.getBoundingClientRect().bottom > limit + 1) break
        shown = i + 1
      }
      all.forEach((row, i) => row.classList.toggle('task-runs__item--past', i >= shown))
    }
    measure()
    window.addEventListener('resize', measure)
    if (typeof ResizeObserver === 'undefined') return () => window.removeEventListener('resize', measure)
    const observer = new ResizeObserver(measure)
    const view = list.closest('.task-view')
    for (const el of [list.closest('.task-panel'), view?.querySelector('.task-list'), list.closest('.task-panel')?.querySelector('.task-panel__settings')]) {
      if (el) observer.observe(el)
    }
    return () => { observer.disconnect(); window.removeEventListener('resize', measure) }
  }, [ref, active, rows])
}

// The last runs: state, start, length and what it said. A completed run is plain text; only Error, Omitido and the
// like carry the coloured pill, so the exceptions stand out.
function RecentRuns({ runs, besideList, onOpenLogs, onRetry }: {
  runs: RecentRunsState; besideList: boolean; onOpenLogs?: () => void; onRetry: () => void
}) {
  const idTitle = useId()
  const listRef = useRef<HTMLOListElement>(null)
  const { logs, noHistory, error } = runs
  // Memoised: a new array on every render would make `useRunsThatFit` measure again each time.
  const shown = useMemo(() => logs?.slice(0, besideList ? RUNS_FETCHED : RUNS_STACKED) ?? null, [logs, besideList])
  useRunsThatFit(listRef, besideList, shown)
  return (
    <section className="task-runs" aria-labelledby={idTitle}>
      <div className="task-runs__header">
        <h3 className="task-panel__subtitle" id={idTitle}>{t('Últimas ejecuciones')}</h3>
        {onOpenLogs && <button type="button" className="btn btn-secondary btn-sm" onClick={onOpenLogs}>{t('Ver logs')}</button>}
      </div>
      {noHistory && (
        <p className="tareas-logs-aviso">{t('Esta tarea corre tan a menudo que no guarda historial: aquí sale su última ejecución.')}</p>
      )}
      {/* A read that failed says so, also over the runs read before (they may be out of date), and can be retried. */}
      {error && (
        <p className="tareas-logs-aviso tareas-error-linea" role="alert">
          <IconoAviso />{shown ? t('No se pudo actualizar el historial: {error}', { error }) : error}{' '}
          <button type="button" className="btn btn-ghost btn-sm" onClick={onRetry}>{t('Reintentar')}</button>
        </p>
      )}
      {error && !shown ? null : shown === null ? (
        <p className="tareas-logs-aviso">{t('Cargando…')}</p>
      ) : shown.length === 0 ? (
        <p className="tareas-logs-aviso">{t('Sin ejecuciones registradas todavía.')}</p>
      ) : (
        <ol ref={listRef} className="task-runs__list">
          {shown.map(log => (
            <li key={log.id} className="task-runs__item">
              {tonoDeEstado(log.status) === 'ok'
                ? <span className="task-runs__ok"><span className="tareas-estado__punto" aria-hidden />{etiquetaDeEstado(log.status)}</span>
                : <EstadoTarea estado={log.status} />}
              <span className="task-runs__date">{formatDate(log.started_at)}</span>
              <span className="task-runs__length">{runLength(log)}</span>
              <span className={`task-runs__summary${log.status === 'failed' ? ' task-runs__summary--error' : ''}`}>
                {log.summary ?? '—'}
              </span>
            </li>
          ))}
        </ol>
      )}
    </section>
  )
}

// The open task: what it said last and its actions; a band with what it does, when it ran and runs next and when it
// runs (side by side on a wide panel); then its last runs, beside its other settings when it has any. Under its row
// (narrow screens) the row is the header.
function TaskPanel({
  task, run, runs, stacked, panelId, nameId, onRun, onChanged, onFocusInside, onRetryRuns, onNavigate,
  saving, setSaving, scheduleError, setScheduleError,
}: {
  task: ScheduledTask; run: RunState | undefined; runs: RecentRunsState; stacked: boolean; panelId: string
  nameId: string; onRun: () => void; onChanged: (saved?: ScheduledTask) => void; onFocusInside: () => void; onRetryRuns: () => void
  onNavigate?: (page: string) => void
  // A schedule save and its error belong to the task, not to this panel: opening another task (or crossing to the
  // narrow layout) remounts the panel, and a save still out must keep the next one waiting.
  saving: boolean; setSaving: (on: boolean) => void
  scheduleError: string | null; setScheduleError: (message: string | null) => void
}) {
  const base = useId()
  const [interval, setIntervalValue] = useState(task.interval_minutes)
  const [horaFija, setHoraFija] = useState(task.run_at !== null)
  const [hora, setHora] = useState(task.run_at ?? HORA_POR_DEFECTO)
  const [horarioGuardado, avisarHorario, ocultarHorario] = useConfirmacion()
  const [logsOpen, setLogsOpen] = useState(false)
  const lastDetails = runs.logs?.[0]?.details
  const hasSettings = !!lastDetails || task.opciones.length > 0

  useEffect(() => { setIntervalValue(task.interval_minutes) }, [task.interval_minutes])
  useEffect(() => {
    setHoraFija(task.run_at !== null)
    if (task.run_at !== null) setHora(task.run_at)
  }, [task.run_at])

  async function guardarHorario(horario: { interval_minutes: number } | { run_at: string }) {
    setSaving(true)
    setScheduleError(null)
    ocultarHorario()
    try {
      // The saved schedule goes into the page's list before the save lets go: a panel opened again meanwhile shows it,
      // not the one before, while the list is read again.
      const saved = await updateScheduledTaskSchedule(task.task_key, horario)
      avisarHorario()
      onChanged(saved)
    } catch (e: unknown) {
      // El servidor no aceptó el cambio: lo mostrado vuelve a lo guardado.
      setIntervalValue(task.interval_minutes)
      setHoraFija(task.run_at !== null)
      setHora(task.run_at ?? HORA_POR_DEFECTO)
      setScheduleError(e instanceof Error && e.message ? e.message : t('Error al guardar el horario'))
    } finally {
      setSaving(false)
    }
  }

  // While a save is out the selects ignore changes (aria-disabled, not disabled: a disabled control drops the focus).
  function handleIntervalChange(minutes: number) {
    if (saving) return
    setIntervalValue(minutes)
    guardarHorario({ interval_minutes: minutes })
  }

  function handleModoChange(aHoraFija: boolean) {
    if (saving) return
    setHoraFija(aHoraFija)
    guardarHorario(aHoraFija ? { run_at: hora } : { interval_minutes: interval })
  }

  // Se guarda al salir del campo, no a cada cambio: dos PUT seguidos podían llegar en orden inverso.
  function handleHoraBlur() {
    // Read-only while a save is out, so nothing new can wait here; a second PUT could land before the first.
    if (saving) return
    if (hora && hora !== task.run_at) guardarHorario({ run_at: hora })
  }

  // El intervalo que tiene la tarea sale siempre, aunque no esté en la lista (los 5 min de «Vigilar instancias»).
  const options = [...new Set([...INTERVAL_OPTIONS_MINUTES, task.interval_minutes])]
    .filter(m => m >= task.min_interval_minutes).sort((a, b) => a - b)
  const arreglo = task.enabled && task.last_status === 'failed' ? DONDE_SE_ARREGLA[task.task_key] : undefined
  const { text, failed } = taskLine(task, run)

  const runButton = task.manual_allowed && <RunButton task={task} run={run} onRun={onRun} />
  const logsButton = (
    <button type="button" className="btn btn-secondary btn-sm" onClick={() => setLogsOpen(true)}>{t('Ver logs')}</button>
  )
  const fixLink = arreglo && onNavigate && (
    // Un enlace de verdad (se abre en otra pestaña con el botón central), que dentro de la app navega sin recargar.
    <a className="tareas-arreglo hover-link" href={`/${arreglo.pagina}`}
      onClick={e => { if (e.button === 0 && !e.metaKey && !e.ctrlKey && !e.shiftKey) { e.preventDefault(); onNavigate(arreglo.pagina) } }}>
      {arreglo.texto} →
    </a>
  )

  return (
    // Focus inside the panel pins its task, so a failure that arrives meanwhile doesn't swap it under the user.
    <section id={panelId} aria-labelledby={nameId} onFocus={onFocusInside}
      className={stacked ? 'task-panel task-panel--under-row' : 'task-panel placeholder-card'}>
      {logsOpen && <LogsModal taskKey={task.task_key} taskName={task.name} onClose={() => setLogsOpen(false)} />}
      {stacked ? (
        <>
          {/* The row is the visible header; this keeps the open task in the headings outline. */}
          <h2 className="solo-lector">{task.name}</h2>
          {(runButton || fixLink) && <div className="task-panel__row-actions">{runButton}{fixLink}</div>}
        </>
      ) : (
        <header className="task-panel__header">
          <div className="task-panel__title-row">
            <EstadoTarea estado={isRunning(task, run) ? 'running' : task.last_status} desactivada={!task.enabled} />
            <h2 className="task-panel__name">{task.name}</h2>
            <div className="task-panel__actions">{runButton}{logsButton}</div>
          </div>
          <p className={`task-panel__line${failed ? ' task-panel__line--error' : ''}`}>
            {failed && <IconoAviso size={14} />}<span>{text}</span>
          </p>
          {fixLink}
        </header>
      )}

      <div className="task-panel__band">
        <p className="tareas-descripcion">{task.description}</p>
        <dl className="tareas-datos">
          <div>
            <dt>{t('Última ejecución')}</dt>
            <dd>{formatDate(task.last_run_at)}</dd>
          </div>
          <div>
            <dt>{t('Próxima ejecución')}</dt>
            <dd>{task.enabled ? <CuentaAtras objetivo={task.next_run_at} /> : t('Desactivada')}</dd>
          </div>
        </dl>
        <div className="task-panel__schedule">
          <div className="tareas-rejilla-160">
            <div className="form-group tareas-sin-margen">
              <label className="form-label" htmlFor={`${base}-modo`}>{t('Cuándo')}</label>
              <select
                id={`${base}-modo`}
                className="form-input form-select"
                value={horaFija ? 'hora' : 'intervalo'}
                onChange={e => handleModoChange(e.target.value === 'hora')}
                aria-disabled={saving || undefined}
              >
                <option value="intervalo">{t('Cada cierto tiempo')}</option>
                <option value="hora">{t('A una hora fija')}</option>
              </select>
            </div>

            {horaFija ? (
              <div className="form-group tareas-sin-margen">
                <label className="form-label" htmlFor={`${base}-hora`}>{t('Hora')}</label>
                <input
                  id={`${base}-hora`}
                  className="form-input"
                  type="time"
                  autoComplete="off"
                  value={hora}
                  onChange={e => setHora(e.target.value)}
                  onBlur={handleHoraBlur}
                  readOnly={saving}
                  aria-disabled={saving || undefined}
                />
                <span className="form-hint">{t('Cada día, hora de {timezone}', { timezone: task.timezone })}</span>
              </div>
            ) : (
              <div className="form-group tareas-sin-margen">
                <label className="form-label" htmlFor={`${base}-intervalo`}>{t('Intervalo')}</label>
                <select
                  id={`${base}-intervalo`}
                  className="form-input form-select"
                  value={interval}
                  onChange={e => handleIntervalChange(Number(e.target.value))}
                  aria-disabled={saving || undefined}
                >
                  {options.map(m => (
                    <option key={m} value={m}>{etiquetaIntervalo(m)}</option>
                  ))}
                </select>
                <span className="form-hint">{t('Mínimo: {interval}', { interval: etiquetaIntervalo(task.min_interval_minutes) })}</span>
              </div>
            )}
          </div>

          {scheduleError && <p className="tareas-error-linea" role="alert"><IconoAviso />{scheduleError}</p>}
          <span className="tareas-guardado" role="status">{horarioGuardado ? t('✓ Horario guardado') : ''}</span>

          {!task.manual_allowed && (
            <p className="tareas-sin-manual">
              {tj('Sin refresco manual (para no saturar el servicio). Próxima automática: {time}', { time: <CuentaAtras objetivo={task.next_run_at} /> })}
            </p>
          )}
        </div>
      </div>

      {/* The last runs, beside what else the task has to set (the last run's notes, its options) when it has any. */}
      <div className={`task-panel__body${hasSettings ? ' task-panel__body--split' : ''}`}>
        {hasSettings && (
          <div className="task-panel__settings">
            {lastDetails && <LastRunDetails details={lastDetails} />}
            {task.opciones.length > 0 && (
              <div className="tareas-rejilla-200">
                {task.opciones.map(o => (
                  <OpcionDeTarea key={o.clave} taskKey={task.task_key} opcion={o} onChanged={onChanged} />
                ))}
              </div>
            )}
          </div>
        )}
        <RecentRuns runs={runs} besideList={!stacked} onOpenLogs={stacked ? () => setLogsOpen(true) : undefined}
          onRetry={onRetryRuns} />
      </div>
    </section>
  )
}

// Cuántas tareas hay en cada estado que merezca una línea arriba: lo que falló y lo que corre ahora.
// «N con error» is also a button that opens the next task that failed; the line stays a status, so a new count is
// announced.
function ResumenTareas({ tasks, runs, onNextFailed }: {
  tasks: ScheduledTask[]; runs: Record<string, RunState>; onNextFailed: () => void
}) {
  const hintId = useId()
  const activas = tasks.filter(x => x.enabled)
  const falladas = activas.filter(isFailed).length
  // Running here or in the server, like the rows and the panel say.
  const enCurso = activas.filter(x => isRunning(x, runs[x.task_key])).length
  if (falladas === 0 && enCurso === 0) return null
  return (
    <p className="tareas-resumen-pagina" role="status">
      {enCurso > 0 && <span className="tareas-estado tareas-estado--curso"><span className="tareas-estado__punto" aria-hidden />{enCurso === 1 ? t('1 en curso') : t('{n} en curso', { n: enCurso })}</span>}
      {falladas > 0 && (
        <button type="button" className="tareas-estado tareas-estado--error task-summary__next-failed"
          aria-describedby={hintId} title={t('Abre la siguiente tarea con error')} onClick={onNextFailed}>
          <span className="tareas-estado__punto" aria-hidden />{falladas === 1 ? t('1 con error') : t('{n} con error', { n: falladas })}
          <span id={hintId} hidden>{t('Abre la siguiente tarea con error')}</span>
        </button>
      )}
    </p>
  )
}

export function TasksPage({ onNavigate }: { onNavigate?: (page: string) => void } = {}) {
  const [tasks, setTasks] = useState<ScheduledTask[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const stacked = useCoincide(STACKED_QUERY)
  // The task the user (or the address) chose; until then the first task that failed, else the first one.
  const [picked, setPicked] = useState<string | null>(taskFromPath)
  // Narrow screens only: the open row was closed again.
  const [closed, setClosed] = useState(false)
  // Narrow screens only: the row the arrow keys left focus on, which keeps the list's Tab stop.
  const [focusedKey, setFocusedKey] = useState<string | null>(null)
  // «Ejecutar ahora» per task, kept here so its result stays on the row when another task is opened.
  const [runs, setRuns] = useState<Record<string, RunState>>({})
  const startedRuns = useRef(new Set<string>())
  // The runs by hand the server goes on with, started here or found running (after coming back to the page), each with
  // the last read of the list asked for before it (only a later one can say how it ended) and the task's last run then.
  const followedRuns = useRef(new Map<string, { since: number; lastRunAt: string | null }>())
  // Each task's last runs as last read. A push event or a run moves the generation on, so they are read again.
  const [recentRuns, setRecentRuns] = useState<Record<string, CachedRuns>>({})
  const [runsGeneration, setRunsGeneration] = useState(0)
  const runsInFlight = useRef(new Set<string>())
  const latestRunsRead = useRef<Record<string, number>>({})
  const [settledKey, setSettledKey] = useState<string | null>(null)
  const [jumpTo, setJumpTo] = useState<{ key: string } | null>(null)
  // Which task «N con error» opened, said politely (focus stays on the pill beside the list).
  const [opened, setOpened] = useState('')
  // Per task: a schedule save that is out, and the last one's error (see TaskPanel).
  const [savingKeys, setSavingKeys] = useState<ReadonlySet<string>>(() => new Set())
  const [scheduleErrors, setScheduleErrors] = useState<Record<string, string | null>>({})
  const setSavingFor = useCallback((key: string, on: boolean) => setSavingKeys(s => {
    if (s.has(key) === on) return s
    const next = new Set(s)
    if (on) next.add(key)
    else next.delete(key)
    return next
  }), [])
  // The task on screen and whether it had failed then. Until the user picks one, the panel shows the first task that
  // failed; when that task recovers (a run from here, or a push event) the panel stays on it rather than jumping to
  // the next failure, which would take the result, and the focus on its button, elsewhere.
  const [shown, setShown] = useState<{ key: string; failed: boolean } | null>(null)
  const listRef = useRef<HTMLUListElement>(null)
  const base = useId()

  // Con `silencioso`, una recarga en segundo plano que falla deja las tarjetas que ya había.
  // Reads can overlap (a push event, a run, a save): only the newest one's answer is kept.
  const lastRead = useRef(0)
  // Until a list has arrived, a quiet read that fails is not quiet: there is nothing on screen to keep.
  const loadedOnce = useRef(false)
  const settleRuns = useCallback((list: ScheduledTask[], read: number) => {
    for (const [key, { since, lastRunAt }] of [...followedRuns.current]) {
      const task = list.find(x => x.task_key === key)
      const run = task?.manual_run
      if (read <= since || run?.running) continue
      followedRuns.current.delete(key)
      startedRuns.current.delete(key)
      // Dated by the server, like last_run_at: read late, it must not hide a later run.
      const at = Date.parse(run?.finished_at ?? '') || Date.now()
      let result: RunResult | null = run?.result
        ? { ok: run.result.status !== 'failed', text: run.result.summary, at }
        : { ok: false, text: run?.error || lostRun(), at }
      // Forgotten in a restart, but the task noted a run meanwhile: its own line says how that went.
      if (!run && task && task.last_run_at !== lastRunAt) result = null
      setRuns(r => ({ ...r, [key]: { running: false, result } }))
    }
    for (const x of list) {
      if (x.manual_run?.running && !followedRuns.current.has(x.task_key)) {
        followedRuns.current.set(x.task_key, { since: read, lastRunAt: x.last_run_at })
      }
    }
  }, [])
  const load = useCallback(async (silencioso = false) => {
    const read = ++lastRead.current
    if (!silencioso) setError(null)
    try {
      const list = await getScheduledTasks()
      if (read !== lastRead.current) return
      loadedOnce.current = true
      setTasks(list)
      settleRuns(list, read)
      setError(null)
    } catch {
      if (read === lastRead.current && (!silencioso || !loadedOnce.current)) setError(t('Error al cargar las tareas automáticas'))
    } finally {
      if (read === lastRead.current) setLoading(false)
    }
  }, [settleRuns])

  useEffect(() => { load() }, [load])

  // "Últimas tareas ejecutadas" se actualiza en cuanto termina una, en vez de
  // hasta 30 segundos después. El sondeo se espacia a dos minutos de red de
  // seguridad mientras el canal esté vivo.
  // A task that starts (here, on the clock or elsewhere) shows busy at once, and idle again when it ends or steps aside
  // for an upload; the full catalog walk (also started from Biblioteca) starts and ends with the sync's own events.
  useRefrescoPorAvisos(['tarea-terminada', 'tarea-empezada', 'tarea-aplazada', 'sync-empezada', 'sync-terminada'], () => {
    setRunsGeneration(g => g + 1)
    return load(true)
  }, {
    cadaSinCanal: 30_000,
    cadaConCanal: 120_000,
  })

  const recovered = picked === null && shown?.failed
    ? tasks.find(x => x.task_key === shown.key && !isFailed(x)) : undefined
  const selected = tasks.find(x => x.task_key === picked) ?? recovered ?? tasks.find(isFailed) ?? tasks[0]
  const selectedKey = selected?.task_key ?? null
  const selectedFailed = selected ? isFailed(selected) : false
  useEffect(() => {
    if (!selectedKey) return
    // A recovered task is pinned, so it stays open from then on.
    if (recovered) setPicked(p => p ?? recovered.task_key)
    setShown(s => (s?.key === selectedKey && s.failed === selectedFailed ? s : { key: selectedKey, failed: selectedFailed }))
  }, [selectedKey, selectedFailed, recovered])
  const openKey = stacked && closed ? null : selected?.task_key ?? null
  // A picked task the server no longer lists (an old bookmark) is dropped, so the first failure shows and pins as usual.
  const pickedGone = picked !== null && !loading && !error && !tasks.some(x => x.task_key === picked)
  useEffect(() => { if (pickedGone) setPicked(null) }, [pickedGone])
  // The address names the picked task, and is only written while Tareas is on screen: the page stays mounted, hidden,
  // under the other sections, where a push event can still pin a task.
  const visible = useSeccionVisible()
  // Back and Forward bring an address back: the task it names is the one to show, before the effect below writes
  // the address from the pick.
  useEffect(() => {
    const onPop = () => {
      if (window.location.pathname.split('/')[1] !== 'tasks') return
      setPicked(taskFromPath())
      setClosed(false)
    }
    window.addEventListener('popstate', onPop)
    return () => window.removeEventListener('popstate', onPop)
  }, [])
  const pathKey = stacked && closed ? null : picked
  useEffect(() => { if (visible) setTaskPath(pathKey) }, [visible, pathKey])
  // The list's one Tab stop: beside the panel, the open task; on a narrow screen, the row focus was left on.
  const activeKey = (stacked && tasks.some(x => x.task_key === focusedKey) ? focusedKey : null)
    ?? selected?.task_key ?? null

  // The open task's last runs are read once the selection has rested for SETTLE_MS (the first one at once), and only
  // when what was read for it is older than its last run or the last push event.
  const firstSettled = settledKey === null
  useEffect(() => {
    if (!openKey) return
    if (firstSettled) { setSettledKey(openKey); return }
    const id = window.setTimeout(() => setSettledKey(openKey), SETTLE_MS)
    return () => window.clearTimeout(id)
  }, [openKey, firstSettled])
  const readFor = tasks.find(x => x.task_key === (settledKey ?? openKey))
  const readKey = readFor?.task_key
  const readStamp = readFor ? `${readFor.last_run_at}|${readFor.last_status}|${runsGeneration}` : ''
  const cachedStamp = readKey ? recentRuns[readKey]?.stamp : undefined
  useEffect(() => {
    if (!readKey || cachedStamp === readStamp) return
    const ticket = `${readKey}|${readStamp}`
    if (runsInFlight.current.has(ticket)) return
    runsInFlight.current.add(ticket)
    // Only the newest read of a task is kept: an older one that answers late can't put older runs back.
    const seq = (latestRunsRead.current[readKey] ?? 0) + 1
    latestRunsRead.current[readKey] = seq
    const latest = () => latestRunsRead.current[readKey] === seq
    getScheduledTaskLogs(readKey, RUNS_FETCHED).then(
      r => {
        if (latest()) setRecentRuns(c => ({ ...c, [readKey]: { stamp: readStamp, logs: r.logs, noHistory: !!r.sin_historial, error: null } }))
      },
      (e: unknown) => {
        if (!latest()) return
        const message = e instanceof Error && e.message ? e.message : t('No se pudo leer el historial')
        setRecentRuns(c => ({ ...c, [readKey]: { ...(c[readKey] ?? NO_RUNS_YET), stamp: readStamp, error: message } }))
      },
    ).finally(() => runsInFlight.current.delete(ticket))
  }, [readKey, readStamp, cachedStamp])

  // «Reintentar» on the runs: forgets what was read for that task, so the effect above reads it again.
  function retryRuns(key: string) {
    setRecentRuns(c => (c[key] ? { ...c, [key]: { ...c[key], stamp: '' } } : c))
  }

  // «N con error» brings the row it opened into view. Beside the panel the list scrolls on its own when it is taller
  // than the screen, and focus stays on the pill. On a narrow screen the row holds the whole panel: its header goes to
  // the top (below the top bar, `scroll-margin-top`) and takes the focus, so the error is what shows.
  useEffect(() => {
    if (!jumpTo) return
    const rows = [...(listRef.current?.querySelectorAll<HTMLElement>('[data-task-row]') ?? [])]
    const row = rows.find(r => r.dataset.taskRow === jumpTo.key)
    if (!row) return
    if (stacked) {
      const header = row.querySelector<HTMLElement>('.task-list__select')
      header?.scrollIntoView?.({ block: 'start' })
      header?.focus({ preventScroll: true })
    } else {
      row.scrollIntoView?.({ block: 'nearest' })
    }
    // Handled once: a later switch between narrow and wide must not scroll to it or take the focus again.
    setJumpTo(null)
  }, [jumpTo, stacked])

  // Whatever the user does to the task on screen (runs one, changes its schedule) pins it to the panel.
  function pin(key: string | undefined) {
    if (!key || picked !== null) return
    setPicked(key)
  }

  function open(key: string) {
    setPicked(key)
    setClosed(false)
    setFocusedKey(key)
  }

  function choose(key: string) {
    if (stacked && key === openKey) {
      setClosed(true)
      return
    }
    open(key)
  }

  function openNextFailed() {
    const failed = tasks.filter(x => x.enabled && x.last_status === 'failed')
    if (failed.length === 0) return
    const at = tasks.findIndex(x => x.task_key === openKey)
    const next = failed.find(x => tasks.indexOf(x) > at) ?? failed[0]
    open(next.task_key)
    setJumpTo({ key: next.task_key })
    // The same task twice still changes the region (a trailing no-break space), so it is said again.
    const said = t('Abierta: {name}', { name: next.name })
    setOpened(o => (o === said ? `${said}\u00a0` : said))
  }

  // Up/Down/Home/End move along the list; beside the panel they also open the task they land on (like tabs with
  // automatic activation). Tab leaves the list from the active row.
  function onListKeyDown(e: KeyboardEvent<HTMLUListElement>) {
    if (!['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(e.key)) return
    const buttons = [...e.currentTarget.querySelectorAll<HTMLButtonElement>('.task-list__select')]
    const at = buttons.indexOf(e.target as HTMLButtonElement)
    if (at === -1) return
    e.preventDefault()
    const next = e.key === 'Home' ? 0 : e.key === 'End' ? buttons.length - 1
      : Math.min(buttons.length - 1, Math.max(0, at + (e.key === 'ArrowDown' ? 1 : -1)))
    const key = buttons[next].dataset.task
    if (key) {
      setFocusedKey(key)
      if (!stacked) open(key)
    }
    buttons[next].focus()
  }

  async function runNow(task: ScheduledTask) {
    const key = task.task_key
    if (startedRuns.current.has(key) || task.last_status === 'running') return
    pin(selected?.task_key)
    startedRuns.current.add(key)
    setRuns(r => ({ ...r, [key]: { running: true, result: null } }))
    try {
      // It goes on in the server and may take minutes: `load` says how it ended, now or on the event it publishes.
      await runScheduledTaskNow(key)
      followedRuns.current.set(key, { since: lastRead.current, lastRunAt: task.last_run_at })
    } catch (e: unknown) {
      const text = e instanceof Error && e.message ? e.message : t('Error al ejecutar la tarea')
      startedRuns.current.delete(key)
      setRuns(r => ({ ...r, [key]: { running: false, result: { ok: false, text, at: Date.now() } } }))
    }
    load(true)
  }

  const panelId = `${base}-panel`
  const nameId = (key: string) => `${base}-${key}-name`
  const panelFor = (task: ScheduledTask) => (
    <TaskPanel key={task.task_key} task={task} run={runs[task.task_key]} runs={recentRuns[task.task_key] ?? NO_RUNS_YET}
      stacked={stacked} panelId={panelId} nameId={nameId(task.task_key)} onRun={() => runNow(task)}
      onChanged={saved => {
        pin(task.task_key)
        if (saved?.task_key === task.task_key) setTasks(ts => ts.map(x => (x.task_key === saved.task_key ? { ...x, ...saved } : x)))
        load()
      }} onFocusInside={() => pin(task.task_key)}
      onRetryRuns={() => retryRuns(task.task_key)} onNavigate={onNavigate}
      saving={savingKeys.has(task.task_key)} setSaving={on => setSavingFor(task.task_key, on)}
      scheduleError={scheduleErrors[task.task_key] ?? null}
      setScheduleError={message => setScheduleErrors(e => ({ ...e, [task.task_key]: message }))} />
  )

  return (
    <div>
      {/* «N con error» sits beside the title, over the list it acts on, not at the far edge of a wide screen. */}
      <div className="page-header task-page-header">
        <div>
          <h1 className="page-title">{t('Tareas')}</h1>
          <div className="page-subtitle">{t('Tareas automáticas de sincronización')}</div>
        </div>
        {!loading && !error && <ResumenTareas tasks={tasks} runs={runs} onNextFailed={openNextFailed} />}
      </div>
      <span className="solo-lector" role="status">{opened}</span>

      {loading ? <LoadingState label={t('Cargando tareas…')} /> : error ? <ErrorState message={error} onRetry={() => load()} /> : (
        tasks.length === 0 ? (
          <EmptyState title={t('Sin tareas programadas')} body={t('Las tareas aparecen aquí cuando el servidor las registra al arrancar.')} />
        ) : (
          <div data-tour="tasks-content" className={`task-view${stacked ? ' task-view--stacked' : ''}`}>
            {/* A list of buttons, not a listbox: each row also holds its own «Ejecutar ahora». The open row says so
                with aria-current (aria-expanded on a narrow screen), and the hint names the arrow keys. */}
            <ul ref={listRef} className="tareas-lista placeholder-card task-list" aria-label={t('Tareas programadas')}
              aria-describedby={`${base}-keys`} onKeyDown={onListKeyDown}>
              {tasks.map(task => (
                <TaskRow key={task.task_key} task={task} run={runs[task.task_key]} stacked={stacked}
                  selected={task.task_key === openKey} active={task.task_key === activeKey} panelId={panelId}
                  nameId={nameId(task.task_key)} onSelect={() => choose(task.task_key)}
                  onFocusRow={() => setFocusedKey(task.task_key)} onRun={() => runNow(task)}>
                  {stacked && task.task_key === openKey && panelFor(task)}
                </TaskRow>
              ))}
            </ul>
            <span id={`${base}-keys`} hidden>
              {stacked ? t('Las flechas arriba y abajo recorren las tareas.') : t('Las flechas arriba y abajo recorren las tareas y abren la que eligen.')}
            </span>
            {!stacked && selected && panelFor(selected)}
          </div>
        )
      )}
    </div>
  )
}
