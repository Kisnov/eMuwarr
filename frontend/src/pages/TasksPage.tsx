import { useState, useEffect, useCallback, useId, useSyncExternalStore } from 'react'
import {
  getScheduledTasks, updateScheduledTaskSchedule, updateScheduledTaskOptions, runScheduledTaskNow, getScheduledTaskLogs,
  type ScheduledTask, type TaskOption, type TaskRunLogEntry,
} from '../api/scheduledTasks'
import { LoadingState } from '../components/LoadingState'
import { ErrorState } from '../components/ErrorState'
import { EmptyState } from '../components/EmptyState'
import { formatDate } from '../utils/format'
import { useRefrescoPorAvisos } from '../hooks/useRefrescoPorAvisos'
import { IconoAviso, IconoDesplegar } from '../components/Iconos'
import { Modal } from '../components/Modal'
import { t, tj } from '../i18n'
import {
  tonoDeEstado, etiquetaDeEstado, cuentaAtras, duracion, etiquetaIntervalo, type TonoTarea,
} from '../utils/tareas'

const INTERVAL_OPTIONS_MINUTES = [15, 30, 45, 60, 90, 120, 180, 360, 720, 1440, 10080]
const HORA_POR_DEFECTO = '04:00'
// Cuánto se ve el «✓ Guardado» de un cambio que se guarda solo.
const MS_CONFIRMACION = 3000

// Adónde ir a arreglar lo que hace fallar cada tarea (task_key del backend, services/scheduler.py). Sin entrada, la
// tarea solo enseña su error.
const DONDE_SE_ARREGLA: Record<string, { pagina: string; texto: string }> = {
  'sync-emu-requests': { pagina: 'settings', texto: t('Revisar eMuwarez en Configuración') },
  'leer-cuenta-emu': { pagina: 'settings', texto: t('Revisar eMuwarez en Configuración') },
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

function TaskCard({ task, onChanged, onNavigate }: { task: ScheduledTask; onChanged: () => void; onNavigate?: (page: string) => void }) {
  const base = useId()
  const [interval, setIntervalValue] = useState(task.interval_minutes)
  const [horaFija, setHoraFija] = useState(task.run_at !== null)
  const [hora, setHora] = useState(task.run_at ?? HORA_POR_DEFECTO)
  const [saving, setSaving] = useState(false)
  const [running, setRunning] = useState(false)
  // `at`: when it was said, so a later run of the task (scheduled, or from elsewhere) takes the row back.
  const [msg, setMsgState] = useState<{ ok: boolean; text: string; at: number } | null>(null)
  const setMsg = (m: { ok: boolean; text: string } | null) => setMsgState(m && { ...m, at: Date.now() })
  const [horarioGuardado, avisarHorario, ocultarHorario] = useConfirmacion()
  const [logsOpen, setLogsOpen] = useState(false)
  // A task that failed starts open, and opens when a refresh brings a new failure; closing it is up to the user.
  const falla = task.enabled && task.last_status === 'failed'
  const [abierta, setAbierta] = useState(falla)
  const [fallaVista, setFallaVista] = useState(falla)
  if (falla !== fallaVista) {
    setFallaVista(falla)
    if (falla) setAbierta(true)
  }

  useEffect(() => { setIntervalValue(task.interval_minutes) }, [task.interval_minutes])
  useEffect(() => {
    setHoraFija(task.run_at !== null)
    if (task.run_at !== null) setHora(task.run_at)
  }, [task.run_at])

  async function guardarHorario(horario: { interval_minutes: number } | { run_at: string }) {
    setSaving(true)
    setMsg(null)
    ocultarHorario()
    try {
      await updateScheduledTaskSchedule(task.task_key, horario)
      avisarHorario()
      onChanged()
    } catch (e: unknown) {
      // El servidor no aceptó el cambio: lo mostrado vuelve a lo guardado.
      setIntervalValue(task.interval_minutes)
      setHoraFija(task.run_at !== null)
      setHora(task.run_at ?? HORA_POR_DEFECTO)
      setMsg({ ok: false, text: e instanceof Error && e.message ? e.message : t('Error al guardar el horario') })
    } finally {
      setSaving(false)
    }
  }

  function handleIntervalChange(minutes: number) {
    setIntervalValue(minutes)
    guardarHorario({ interval_minutes: minutes })
  }

  function handleModoChange(aHoraFija: boolean) {
    setHoraFija(aHoraFija)
    guardarHorario(aHoraFija ? { run_at: hora } : { interval_minutes: interval })
  }

  // Se guarda al salir del campo, no a cada cambio: dos PUT seguidos podían llegar en orden inverso.
  function handleHoraBlur() {
    if (hora && hora !== task.run_at) guardarHorario({ run_at: hora })
  }

  async function handleRunNow() {
    setRunning(true)
    setMsg(null)
    try {
      const r = await runScheduledTaskNow(task.task_key)
      setMsg({ ok: r.status !== 'failed', text: r.summary })
      onChanged()
    } catch (e: unknown) {
      setMsg({ ok: false, text: e instanceof Error && e.message ? e.message : t('Error al ejecutar la tarea') })
    } finally {
      setRunning(false)
    }
  }

  // El intervalo que tiene la tarea sale siempre, aunque no esté en la lista (los 5 min de «Vigilar instancias»).
  const options = [...new Set([...INTERVAL_OPTIONS_MINUTES, task.interval_minutes])]
    .filter(m => m >= task.min_interval_minutes).sort((a, b) => a - b)
  const tono = task.enabled ? tonoDeEstado(task.last_status) : 'neutro'
  const idTitulo = `${base}-titulo`
  const idCuerpo = `${base}-cuerpo`
  const arreglo = task.enabled && task.last_status === 'failed' ? DONDE_SE_ARREGLA[task.task_key] : undefined
  // The row's second line: a run started here, else what the last run said, else what the task does.
  const ultimaEjecucion = task.last_run_at ? Date.parse(task.last_run_at) : NaN
  const msgVigente = msg && !(ultimaEjecucion > msg.at) ? msg : null
  const fallida = msgVigente ? !msgVigente.ok : falla
  const linea = msgVigente?.text || task.last_summary || task.description
  const cuando = task.run_at !== null
    ? t('Cada día a las {hora}', { hora: task.run_at })
    : t('Cada {intervalo}', { intervalo: etiquetaIntervalo(task.interval_minutes) })

  return (
    <li className={`tareas-tarjeta tareas-tarjeta--${tono}`}>
      {logsOpen && <LogsModal taskKey={task.task_key} taskName={task.name} onClose={() => setLogsOpen(false)} />}
      {/* The result of «Ejecutar ahora» shows in the row's second line; this says it, open or closed. */}
      <span className="solo-lector" role={msg && !msg.ok ? 'alert' : 'status'}>{msg?.text ?? ''}</span>
      {/* One row per task: its state, name and last result, when it runs and when it runs next. The row opens the
          rest (description, schedule, options, logs); a task that failed starts open, since it needs a look. */}
      <div className="tareas-fila">
        <h2 className="tareas-fila__titulo">
          <button type="button" className="tareas-fila__abrir" aria-expanded={abierta} aria-controls={idCuerpo}
            onClick={() => setAbierta(a => !a)}>
            <EstadoTarea estado={task.last_status} desactivada={!task.enabled} />
            <span className="tareas-fila__texto">
              <span className="tareas-fila__nombre" id={idTitulo}>{task.name}</span>
              {/* Cut to one line while closed; whole once open, where nothing repeats it. */}
              <span className={`tareas-fila__linea${fallida ? ' tareas-fila__linea--error' : ''}`}>
                {fallida && <IconoAviso size={12} />}{linea}
              </span>
            </span>
            <span className="tareas-fila__dato tareas-fila__dato--cuando">{task.enabled ? cuando : t('Desactivada')}</span>
            <span className="tareas-fila__dato">
              {task.enabled && <>{t('Próxima')} <CuentaAtras objetivo={task.next_run_at} /></>}
            </span>
            <IconoDesplegar abierto={abierta} size={14} />
          </button>
        </h2>
        {task.manual_allowed && (
          <button className="btn btn-secondary btn-sm tareas-fila__ejecutar" onClick={handleRunNow} disabled={running}>
            {running ? t('Ejecutando…') : t('Ejecutar ahora')}
          </button>
        )}
      </div>

      <section className="tareas-cuerpo" id={idCuerpo} aria-labelledby={idTitulo} hidden={!abierta}>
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

        {arreglo && onNavigate && (
          // Un enlace de verdad (se abre en otra pestaña con el botón central), que dentro de la app navega sin recargar.
          <a className="tareas-arreglo hover-link" href={`/${arreglo.pagina}`}
            onClick={e => { if (e.button === 0 && !e.metaKey && !e.ctrlKey && !e.shiftKey) { e.preventDefault(); onNavigate(arreglo.pagina) } }}>
            {arreglo.texto} →
          </a>
        )}

        <div className="tareas-rejilla-160">
          <div className="form-group tareas-sin-margen">
            <label className="form-label" htmlFor={`${base}-modo`}>{t('Cuándo')}</label>
            <select
              id={`${base}-modo`}
              className="form-input form-select"
              value={horaFija ? 'hora' : 'intervalo'}
              onChange={e => handleModoChange(e.target.value === 'hora')}
              disabled={saving}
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
                disabled={saving}
              >
                {options.map(m => (
                  <option key={m} value={m}>{etiquetaIntervalo(m)}</option>
                ))}
              </select>
              <span className="form-hint">{t('Mínimo: {interval}', { interval: etiquetaIntervalo(task.min_interval_minutes) })}</span>
            </div>
          )}
        </div>

        {task.opciones.length > 0 && (
          <div className="tareas-rejilla-200">
            {task.opciones.map(o => (
              <OpcionDeTarea key={o.clave} taskKey={task.task_key} opcion={o} onChanged={onChanged} />
            ))}
          </div>
        )}

        <div className="tareas-acciones">
          {!task.manual_allowed && (
            <span className="tareas-sin-manual">
              {tj('Sin refresco manual (para no saturar el servicio). Próxima automática: {time}', { time: <CuentaAtras objetivo={task.next_run_at} /> })}
            </span>
          )}
          <button className="btn btn-secondary btn-sm" onClick={() => setLogsOpen(true)}>{t('Ver logs')}</button>
          <span className="tareas-guardado" role="status">{horarioGuardado ? t('✓ Horario guardado') : ''}</span>
        </div>
      </section>
    </li>
  )
}

// Cuántas tareas hay en cada estado que merezca una línea arriba: lo que falló y lo que corre ahora.
function ResumenTareas({ tasks }: { tasks: ScheduledTask[] }) {
  const activas = tasks.filter(x => x.enabled)
  const falladas = activas.filter(x => x.last_status === 'failed').length
  const enCurso = activas.filter(x => x.last_status === 'running').length
  if (falladas === 0 && enCurso === 0) return null
  return (
    <p className="tareas-resumen-pagina" role="status">
      {enCurso > 0 && <span className="tareas-estado tareas-estado--curso"><span className="tareas-estado__punto" aria-hidden />{enCurso === 1 ? t('1 en curso') : t('{n} en curso', { n: enCurso })}</span>}
      {falladas > 0 && <span className="tareas-estado tareas-estado--error"><span className="tareas-estado__punto" aria-hidden />{falladas === 1 ? t('1 con error') : t('{n} con error', { n: falladas })}</span>}
    </p>
  )
}

export function TasksPage({ onNavigate }: { onNavigate?: (page: string) => void } = {}) {
  const [tasks, setTasks] = useState<ScheduledTask[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  // Con `silencioso`, una recarga en segundo plano que falla deja las tarjetas que ya había.
  const load = useCallback(async (silencioso = false) => {
    if (!silencioso) setError(null)
    try {
      setTasks(await getScheduledTasks())
      setError(null)
    } catch {
      if (!silencioso) setError(t('Error al cargar las tareas automáticas'))
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => { load() }, [load])

  // "Últimas tareas ejecutadas" se actualiza en cuanto termina una, en vez de
  // hasta 30 segundos después. El sondeo se espacia a dos minutos de red de
  // seguridad mientras el canal esté vivo.
  useRefrescoPorAvisos(['tarea-terminada'], () => load(true), {
    cadaSinCanal: 30_000,
    cadaConCanal: 120_000,
  })

  return (
    <div>
      <div className="page-header">
        <div>
          <h1 className="page-title">{t('Tareas')}</h1>
          <div className="page-subtitle">{t('Tareas automáticas de sincronización')}</div>
        </div>
        {!loading && !error && <ResumenTareas tasks={tasks} />}
      </div>

      {loading ? <LoadingState label={t('Cargando tareas…')} /> : error ? <ErrorState message={error} onRetry={() => load()} /> : (
        tasks.length === 0 ? (
          <EmptyState title={t('Sin tareas programadas')} body={t('Las tareas aparecen aquí cuando el servidor las registra al arrancar.')} />
        ) : <ul data-tour="tasks-content" className="tareas-lista placeholder-card">
          {tasks.map(task => (
            <TaskCard key={task.task_key} task={task} onChanged={load} onNavigate={onNavigate} />
          ))}
        </ul>
      )}
    </div>
  )
}
