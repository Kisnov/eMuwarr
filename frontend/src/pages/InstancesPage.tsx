import { useState, useEffect, useCallback, useId, useRef, type KeyboardEvent, type ReactNode } from 'react'
import { getInstances, addInstance, updateInstance, testInstance, syncInstance, deleteInstance } from '../api/instances'
import { getDashboardSummary } from '../api/dashboard'
import { getLibrary } from '../api/library'
import { getScheduledTasks, getScheduledTaskLogs, type ScheduledTask, type TaskRunLogEntry } from '../api/scheduledTasks'
import { testArrConnection, type IntegrationTestResult } from '../api/integrationTests'
import type { InstanceSafeResponse, TipoDeInstancia } from '../types/api'
import { ServiceIcon } from '../components/ServiceIcon'
import { LoadingState } from '../components/LoadingState'
import { ErrorState } from '../components/ErrorState'
import { EmptyState } from '../components/EmptyState'
import { Modal } from '../components/Modal'
import { ApiClientError } from '../api/client'
import { formatDate, timeAgo } from '../utils/format'
import {
  estadoDeInstancia, syncsOfInstance, validarInstancia as validar, type CaidaDeInstancia, type ErroresDeCampo,
  type EstadoDeInstancia, type SyncOfInstance,
} from '../utils/instancias'
import { etiquetaDeEstado, etiquetaIntervalo, tonoDeEstado } from '../utils/tareas'
import { useRefrescoPorAvisos } from '../hooks/useRefrescoPorAvisos'
import { useCoincide } from '../hooks/useCoincide'
import { useSeccionVisible } from '../context/SeccionVisible'
import { IconoAviso, IconoDesplegar, IconoEnchufe } from '../components/Iconos'
import { Campo, ResultadoPrueba, enfocarPrimerError } from './ajustes/Campo'
import { t } from '../i18n'

type InstanceKind = TipoDeInstancia

interface AddForm {
  type: InstanceKind
  name: string
  url: string
  api_key: string
  is_4k: boolean
  is_anime: boolean
}

function defaultForm(): AddForm {
  return { type: 'radarr', name: '', url: '', api_key: '', is_4k: false, is_anime: false }
}

interface EditForm {
  name: string
  url: string
  api_key: string
  is_4k: boolean
  is_anime: boolean
  enabled: boolean
}

function editFormFrom(inst: InstanceSafeResponse): EditForm {
  return { name: inst.name, url: inst.url, api_key: '', is_4k: inst.is_4k, is_anime: inst.is_anime, enabled: inst.enabled }
}

// Lo que se enseña bajo una instancia tras probarla o sincronizarla.
interface Resultado { tono: 'ok' | 'error' | 'aviso' | 'neutro'; texto: string }

const NOTA_RUTA = t('En el mismo disco que la carpeta de subidas (enlaces duros) y dentro de las rutas permitidas de Configuración.')

// Pregunta antes de borrar: es lo único de esta pantalla que no se deshace.
function ConfirmarEliminar({ instancia, onCancelar, onConfirmar }: {
  instancia: InstanceSafeResponse
  onCancelar: () => void
  onConfirmar: () => Promise<string | null>
}) {
  const [borrando, setBorrando] = useState(false)
  const [error, setError] = useState<string | null>(null)
  async function confirmar() {
    setBorrando(true)
    setError(null)
    const fallo = await onConfirmar()
    if (fallo) { setError(fallo); setBorrando(false) }
  }
  return (
    <Modal titulo={<>{t('Eliminar «{name}»', { name: instancia.name })}</>} onClose={() => { if (!borrando) onCancelar() }} className="inst-modal-borrar">
      <div className="modal-body">
        <p className="inst-modal-texto">
          {t('Su contenido sincronizado se quitará de la biblioteca. Las subidas se quedan en el historial.')}
        </p>
        {error && <p className="inst-modal-error" role="alert">{error}</p>}
        <div className="inst-modal-acciones">
          <button className="btn btn-secondary" type="button" onClick={onCancelar} disabled={borrando} autoFocus>{t('Cancelar')}</button>
          <button className="btn btn-danger" type="button" onClick={confirmar} disabled={borrando}>
            {borrando ? t('Eliminando…') : t('Eliminar instancia')}
          </button>
        </div>
      </div>
    </Modal>
  )
}

// Narrower than this the list and the panel don't fit side by side: the panel opens under its row (as in Tareas).
const STACKED_QUERY = '(max-width: 900px)'
// The library sync runs read once for every panel's «Últimas sincronizaciones»: beside the list a panel shows up to
// SYNCS_BESIDE, under its row SYNCS_STACKED.
const SYNC_RUNS_FETCHED = 12
const SYNCS_BESIDE = 8
const SYNCS_STACKED = 5
// The scheduled tasks behind what this page shows: the health check (the «No responde» pill) and the library sync.
const WATCH_TASK = 'vigilar-instancias'
const SYNC_TASK = 'sync-library'

function kindLabel(type: string) {
  return type === 'radarr' ? 'Radarr' : type === 'sonarr' ? 'Sonarr' : t('Carpeta manual')
}

// The open instance lives in the address (/instances/<id>), so a reload or a bookmark opens it again.
function instanceFromPath(): number | null {
  const [, page, id] = window.location.pathname.split('/')
  if (page !== 'instances' || !id) return null
  const n = Number(id)
  return Number.isInteger(n) && n > 0 ? n : null
}

function setInstancePath(id: number | null) {
  const path = id !== null ? `/instances/${id}` : '/instances'
  if (window.location.pathname !== path) window.history.replaceState(window.history.state, '', path)
}

const isDown = (inst: InstanceSafeResponse, caidas: CaidaDeInstancia[]) =>
  inst.enabled && estadoDeInstancia(inst, caidas).tono === 'error'

function HealthPill({ estado }: { estado: EstadoDeInstancia }) {
  return (
    <span className={`inst-estado inst-estado--${estado.tono}`}>
      <span className="inst-estado__punto" aria-hidden />
      {estado.etiqueta}
    </span>
  )
}

function Badges({ inst }: { inst: InstanceSafeResponse }) {
  return (
    <>
      {inst.is_4k && <span className="badge status-queued inst-etiqueta">4K</span>}
      {inst.is_anime && <span className="badge status-uploading inst-etiqueta">Anime</span>}
    </>
  )
}

// What a test or a sync run from here said, on the row and in the panel.
function Results({ prueba, sync, live = false }: { prueba?: Resultado; sync?: Resultado; live?: boolean }) {
  return (
    <div className="inst-resultados" role={live ? 'status' : undefined}>
      {prueba && <span className={`inst-resultado inst-resultado--${prueba.tono}`}>{prueba.texto}</span>}
      {sync && <span className={`inst-resultado inst-resultado--${sync.tono}`}>{sync.texto}</span>}
    </div>
  )
}

// One instance in the list: kind, name and flags, its address and how it is, and what a test or sync from here said.
// The whole row chooses it through one button laid over it (the row holds a list of data, which a button can't).
// Beside the list its panel shows on the right (aria-current); on a narrow screen it opens under the row
// (aria-expanded). The rows are one Tab stop: the arrow keys move along the list.
function InstanceRow({ inst, estado, prueba, sync, selected, stacked, active, editing, panelId, onSelect, onFocusRow, children }: {
  inst: InstanceSafeResponse; estado: EstadoDeInstancia; prueba?: Resultado; sync?: Resultado; selected: boolean
  stacked: boolean; active: boolean; editing: boolean; panelId: string; onSelect: () => void; onFocusRow: () => void
  children?: ReactNode
}) {
  const base = useId()
  const esCarpeta = inst.type === 'carpeta'
  const detalle = estado.detalle
  return (
    <li className={`inst-tarjeta inst-row${selected ? ' inst-row--selected' : ''}`} data-instance-row={inst.id}>
      <div className="inst-row__main">
        <button type="button" className="inst-row__select" data-instance={inst.id} tabIndex={active ? 0 : -1}
          aria-labelledby={`${base}-name`} aria-describedby={`${base}-state ${base}-data`}
          aria-current={!stacked && selected ? 'true' : undefined}
          aria-expanded={stacked ? selected : undefined}
          aria-controls={selected ? panelId : undefined}
          onClick={onSelect} onFocus={onFocusRow} />
        <span className="inst-row__icon"><ServiceIcon type={inst.type as InstanceKind} size={22} /></span>
        <div className="instance-card-meta inst-row__body">
          <div className="inst-nombre">
            <span className="inst-titulo" id={`${base}-name`}>{inst.name}</span>
            <Badges inst={inst} />
            {editing && <span className="inst-row__editing">{t('Editando')}</span>}
          </div>
          <dl className="inst-datos" id={`${base}-data`}>
            <div className="inst-datos__url">
              <dt className="solo-lector">{esCarpeta ? t('Ruta de la carpeta') : 'URL'}</dt>
              <dd className="instance-card-url" title={inst.url}>{inst.url}</dd>
            </div>
            {detalle && (
              <div className={`inst-datos__detalle${estado.tono === 'error' ? ' inst-datos__detalle--error' : ''}`}>
                <dt>{detalle.titulo}</dt><dd>{detalle.valor}</dd>
              </div>
            )}
          </dl>
          <Results prueba={prueba} sync={sync} live />
        </div>
        <span className="inst-row__state" id={`${base}-state`}><HealthPill estado={estado} /></span>
        {stacked && <span className="inst-row__chevron" aria-hidden><IconoDesplegar abierto={selected} size={14} /></span>}
      </div>
      {children}
    </li>
  )
}

// The library sync runs that read this instance: how many items it brought and how many are missing, or its error.
function SyncHistory({ syncs, error, limit }: { syncs: SyncOfInstance[] | null; error: string | null; limit: number }) {
  const titleId = useId()
  const shown = syncs?.slice(0, limit) ?? null
  return (
    <section className="inst-syncs" aria-labelledby={titleId}>
      <h3 className="inst-panel__subtitle" id={titleId}>{t('Últimas sincronizaciones automáticas')}</h3>
      {error && !shown ? (
        <p className="tareas-logs-aviso tareas-error-linea"><IconoAviso />{error}</p>
      ) : shown === null ? (
        <p className="tareas-logs-aviso">{t('Cargando…')}</p>
      ) : shown.length === 0 ? (
        <p className="tareas-logs-aviso">{t('Ninguna sincronización automática ha leído esta instancia todavía.')}</p>
      ) : (
        <ol className="inst-syncs__list">
          {shown.map(s => (
            <li key={s.id} className="inst-syncs__item">
              {s.ok
                ? <span className="task-runs__ok"><span className="tareas-estado__punto" aria-hidden />{etiquetaDeEstado('completed')}</span>
                : <span className="tareas-estado tareas-estado--error"><span className="tareas-estado__punto" aria-hidden />{etiquetaDeEstado('failed')}</span>}
              <span className="inst-syncs__date">{formatDate(s.at)}</span>
              {s.ok ? (
                <>
                  <span className="inst-syncs__count">{t('{n} importados', { n: s.imported ?? 0 })}</span>
                  <span className="inst-syncs__count inst-syncs__count--muted">{t('{n} faltantes', { n: s.missing ?? 0 })}</span>
                </>
              ) : <span className="inst-syncs__error">{s.error}</span>}
            </li>
          ))}
        </ol>
      )}
    </section>
  )
}

// The open instance: name, flags, health and its actions; what a test or sync from here said; its connection, what it
// brings to the library and its dates; the library syncs that read it; and, apart at the bottom, «Eliminar». Under its
// row (narrow screens) the row is the header. While it is being edited, the edit form takes its place.
function InstancePanel({
  inst, estado, prueba, sync, stacked, panelId, testing, syncing, editLocked, libraryCount, syncs, syncsError, lastSeen,
  onTest, onSync, onEdit, onDelete, onFocusInside, editForm,
}: {
  inst: InstanceSafeResponse; estado: EstadoDeInstancia; prueba?: Resultado; sync?: Resultado; stacked: boolean
  panelId: string; testing: boolean; syncing: boolean; editLocked: boolean; libraryCount: number | null | undefined
  syncs: SyncOfInstance[] | null; syncsError: string | null; lastSeen: string | null
  onTest: () => void; onSync: () => void; onEdit: () => void; onDelete: () => void; onFocusInside: () => void
  editForm: ReactNode
}) {
  const nameId = useId()
  const esCarpeta = inst.type === 'carpeta'
  const detalle = estado.detalle
  const lastOk = syncs?.find(s => s.ok)?.at ?? lastSeen
  const className = stacked ? 'inst-panel inst-panel--under-row' : 'inst-panel placeholder-card'

  // While it is edited, the form takes the place of its header and facts; its syncs stay beside it.
  const history = <SyncHistory syncs={syncs} error={syncsError} limit={stacked ? SYNCS_STACKED : SYNCS_BESIDE} />
  if (editForm) {
    return (
      <section id={panelId} className={`${className} inst-panel--editing`} onFocus={onFocusInside}>
        <div className="inst-panel__body inst-panel__body--editing">
          {editForm}
          {history}
        </div>
      </section>
    )
  }

  const actions = (
    <>
      <button className="btn btn-secondary btn-sm" disabled={testing} onClick={onTest}>
        {testing
          ? (esCarpeta ? t('Comprobando…') : t('Probando…'))
          : (esCarpeta ? t('Comprobar carpeta') : t('Probar conexión'))}
      </button>
      <button className="btn btn-secondary btn-sm" disabled={syncing} onClick={onSync}>
        {syncing
          ? (esCarpeta ? t('Escaneando…') : t('Sincronizando…'))
          : (esCarpeta ? t('Escanear') : t('Sincronizar'))}
      </button>
      <button className="btn btn-secondary btn-sm" onClick={onEdit} disabled={editLocked}
        aria-label={t('Editar {name}', { name: inst.name })} data-editar={inst.id}>
        {t('Editar')}
      </button>
    </>
  )

  return (
    // Focus inside the panel pins its instance, so a health change meanwhile doesn't swap it under the user.
    <section id={panelId} aria-labelledby={nameId} className={className} onFocus={onFocusInside}>
      {stacked ? (
        <>
          {/* The row is the visible header; this keeps the open instance in the headings outline. */}
          <h2 className="solo-lector" id={nameId}>{inst.name}</h2>
          <div className="inst-panel__actions inst-panel__actions--under-row">{actions}</div>
        </>
      ) : (
        <header className="inst-panel__header">
          <div className="inst-panel__title-row">
            <ServiceIcon type={inst.type as InstanceKind} size={26} />
            <h2 className="inst-panel__name" id={nameId}>{inst.name}</h2>
            <Badges inst={inst} />
            <HealthPill estado={estado} />
            <div className="inst-panel__actions">{actions}</div>
          </div>
          {detalle && (
            <p className={`inst-panel__line${estado.tono === 'error' ? ' inst-panel__line--error' : ''}`}>
              {estado.tono === 'error' && <IconoAviso size={14} />}
              <span><span className="inst-panel__line-label">{detalle.titulo}</span> {detalle.valor}</span>
            </p>
          )}
          {(prueba || sync) && <Results prueba={prueba} sync={sync} />}
        </header>
      )}

      <div className="inst-panel__body">
        <div className="inst-facts-wrap">
        <dl className="inst-facts">
          <div className="inst-facts__address">
            <dt>{esCarpeta ? t('Ruta de la carpeta') : 'URL'}</dt>
            <dd className="inst-facts__mono" translate="no">{inst.url}</dd>
          </div>
          <div><dt>{t('Tipo')}</dt><dd>{kindLabel(inst.type)}</dd></div>
          {!esCarpeta && <div className="inst-facts__key"><dt>API key</dt><dd className="inst-facts__mono">{inst.api_key_masked}</dd></div>}
          <div>
            <dt>{t('En la biblioteca')}</dt>
            <dd>{libraryCount === undefined ? '…' : libraryCount === null ? '—' : t('{n} títulos', { n: libraryCount })}</dd>
          </div>
          <div><dt>{t('Última sincronización')}</dt><dd>{formatDate(lastOk)}</dd></div>
          <div><dt>{t('Última prueba')}</dt><dd>{formatDate(inst.last_test_at)}</dd></div>
          <div><dt>{t('Añadida')}</dt><dd>{formatDate(inst.created_at)}</dd></div>
          <div><dt>{t('Modificada')}</dt><dd>{formatDate(inst.updated_at)}</dd></div>
        </dl>
        </div>
        {history}
        {/* The one thing here that can't be undone sits apart, last (on a wide panel, at the foot of the facts), and
            asks first. */}
        <div className="inst-panel__footer">
          <button className="btn btn-danger btn-sm" onClick={onDelete} aria-label={t('Eliminar {name}', { name: inst.name })}>
            {t('Eliminar instancia')}
          </button>
        </div>
      </div>
    </section>
  )
}

// The two scheduled tasks behind this page: the health check that sets «No responde» and the library sync whose runs
// the panel lists. How often they run and what they said last, with the way to Tareas.
function AutomaticChecks({ tasks, onNavigate }: { tasks: ScheduledTask[]; onNavigate?: (page: string) => void }) {
  const titleId = useId()
  if (tasks.length === 0) return null
  return (
    <section className="placeholder-card inst-auto" aria-labelledby={titleId}>
      <div className="inst-auto__header">
        <h2 className="inst-auto__title" id={titleId}>{t('Comprobaciones automáticas')}</h2>
        {onNavigate && (
          <a className="hover-link inst-auto__link" href="/tasks"
            onClick={e => { if (e.button === 0 && !e.metaKey && !e.ctrlKey && !e.shiftKey) { e.preventDefault(); onNavigate('tasks') } }}>
            {t('Ver en Tareas')}
          </a>
        )}
      </div>
      <ul className="inst-auto__list">
        {tasks.map(task => {
          const failed = task.enabled && tonoDeEstado(task.last_status) === 'error'
          return (
            <li key={task.task_key} className="inst-auto__item">
              <span className="inst-auto__name">{task.name}</span>
              <span className="inst-auto__cadence">
                {!task.enabled ? t('Desactivada') : task.run_at !== null
                  ? t('Cada día a las {hora}', { hora: task.run_at })
                  : t('Cada {intervalo}', { intervalo: etiquetaIntervalo(task.interval_minutes) })}
              </span>
              <span className={`inst-auto__line${failed ? ' inst-auto__line--error' : ''}`}>
                {failed && <IconoAviso size={12} />}{task.last_summary || task.description}
              </span>
              <span className="inst-auto__when">{task.last_run_at ? timeAgo(task.last_run_at) : t('Sin ejecutar')}</span>
            </li>
          )
        })}
      </ul>
    </section>
  )
}

export function InstancesPage({ onNavigate }: { onNavigate?: (page: string) => void } = {}) {
  const [instances, setInstances] = useState<InstanceSafeResponse[]>([])
  const [caidas, setCaidas] = useState<CaidaDeInstancia[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [showAdd, setShowAdd] = useState(false)
  const [form, setForm] = useState<AddForm>(defaultForm())
  const [addError, setAddError] = useState<string | null>(null)
  const [addErrores, setAddErrores] = useState<ErroresDeCampo>({})
  const [adding, setAdding] = useState(false)
  const [addTestResult, setAddTestResult] = useState<IntegrationTestResult | null>(null)
  const [addTesting, setAddTesting] = useState(false)
  const [testResults, setTestResults] = useState<Record<number, Resultado>>({})
  const [testingId, setTestingId] = useState<number | null>(null)
  const [syncingId, setSyncingId] = useState<number | null>(null)
  const [syncResults, setSyncResults] = useState<Record<number, Resultado>>({})
  const [aEliminar, setAEliminar] = useState<InstanceSafeResponse | null>(null)
  const botonAnadir = useRef<HTMLButtonElement>(null)
  // El botón que abrió el alta (el de la cabecera o el del estado vacío): «Cancelar» devuelve ahí el foco.
  const origenAlta = useRef<HTMLElement | null>(null)

  // Phase 11B — edit instance
  const [editingId, setEditingId] = useState<number | null>(null)
  const [editForm, setEditForm] = useState<EditForm | null>(null)
  const [editSaving, setEditSaving] = useState(false)
  const [editError, setEditError] = useState<string | null>(null)
  const [editErrores, setEditErrores] = useState<ErroresDeCampo>({})
  const [editTestResult, setEditTestResult] = useState<IntegrationTestResult | null>(null)
  const [editTesting, setEditTesting] = useState(false)

  // List + panel (as in Tareas). The instance the user (or the address) chose; until then the first one that doesn't
  // respond, else the first one.
  const stacked = useCoincide(STACKED_QUERY)
  const [picked, setPicked] = useState<number | null>(instanceFromPath)
  // Narrow screens only: the open row was closed again.
  const [closed, setClosed] = useState(false)
  // Narrow screens only: the row the arrow keys left focus on, which keeps the list's Tab stop.
  const [focusedId, setFocusedId] = useState<number | null>(null)
  // What each panel shows besides the instance itself: how many titles it brings to the library (read when it opens)
  // and the library sync runs that read it, with the two scheduled tasks behind the page.
  const [libraryCounts, setLibraryCounts] = useState<Record<number, { n: number | null; gen: number }>>({})
  const [dataGen, setDataGen] = useState(0)
  const [syncRuns, setSyncRuns] = useState<TaskRunLogEntry[] | null>(null)
  const [syncRunsError, setSyncRunsError] = useState<string | null>(null)
  const [autoTasks, setAutoTasks] = useState<ScheduledTask[]>([])
  const base = useId()
  const panelId = `${base}-panel`

  // Con `silencioso` no se vuelve a la pantalla de carga: solo se refrescan los datos (y la salud de cada instancia).
  const load = useCallback(async (silencioso = false): Promise<InstanceSafeResponse[] | null> => {
    if (!silencioso) { setLoading(true); setError(null) }
    try {
      const list = await getInstances()
      setInstances(list)
      setError(null)
      return list
    } catch {
      // Una recarga en segundo plano que falla deja la lista que ya había, sin tapar las tarjetas con un error.
      if (!silencioso) setError(t('Error al cargar las instancias'))
      return null
    } finally {
      setLoading(false)
    }
  }, [])

  // Qué instancias no respondieron en la última mirada de la vigilancia. Sin vigilancia no se afirma nada (lista vacía).
  const cargarSalud = useCallback(async () => {
    try {
      setCaidas((await getDashboardSummary()).instancias_caidas ?? [])
    } catch { /* sin dato de salud: la tarjeta enseña solo lo que ya sabía */ }
  }, [])

  // The library sync's last runs and the two tasks behind the page. Neither is needed to manage an instance: a read
  // that fails leaves what was there (and the history says so when it has nothing to show).
  const loadAutomatic = useCallback(async () => {
    const [runs, tasks] = await Promise.allSettled([getScheduledTaskLogs(SYNC_TASK, SYNC_RUNS_FETCHED), getScheduledTasks()])
    if (runs.status === 'fulfilled') { setSyncRuns(runs.value.logs); setSyncRunsError(null) }
    else setSyncRunsError(runs.reason instanceof Error && runs.reason.message ? runs.reason.message : t('No se pudo leer el historial'))
    if (tasks.status === 'fulfilled') {
      setAutoTasks([WATCH_TASK, SYNC_TASK].map(k => tasks.value.find(x => x.task_key === k)).filter((x): x is ScheduledTask => !!x))
    }
  }, [])

  useEffect(() => { load() }, [load])
  // La vigilancia corre cada pocos minutos y avisa al terminar; entre avisos, una red de seguridad lenta.
  useRefrescoPorAvisos(['tarea-terminada'], () => {
    void cargarSalud(); void load(true); void loadAutomatic(); setDataGen(g => g + 1)
  }, {
    cadaSinCanal: 60_000,
    cadaConCanal: 300_000,
  })
  useEffect(() => { void cargarSalud(); void loadAutomatic() }, [cargarSalud, loadAutomatic])

  const selected = instances.find(i => i.id === picked) ?? instances.find(i => isDown(i, caidas)) ?? instances[0]
  const openId = stacked && closed ? null : selected?.id ?? null
  // A picked instance the server no longer lists (deleted, an old bookmark) is dropped: the first failure shows.
  const pickedGone = picked !== null && !loading && !error && !instances.some(i => i.id === picked)
  useEffect(() => { if (pickedGone) setPicked(null) }, [pickedGone])
  // The address names the picked instance, and is only written while Instancias is on screen (the page stays mounted,
  // hidden, under the other sections).
  const visible = useSeccionVisible()
  useEffect(() => {
    const onPop = () => {
      if (window.location.pathname.split('/')[1] !== 'instances') return
      setPicked(instanceFromPath())
      setClosed(false)
    }
    window.addEventListener('popstate', onPop)
    return () => window.removeEventListener('popstate', onPop)
  }, [])
  const pathId = stacked && closed ? null : picked
  useEffect(() => { if (visible) setInstancePath(pathId) }, [visible, pathId])
  // The list's one Tab stop: beside the panel, the open instance; on a narrow screen, the row focus was left on.
  const activeId = (stacked && instances.some(i => i.id === focusedId) ? focusedId : null) ?? selected?.id ?? null

  // How many titles the open instance brings to the library, read again after a push event or a sync from here.
  const cachedCount = openId !== null ? libraryCounts[openId] : undefined
  useEffect(() => {
    if (openId === null || cachedCount?.gen === dataGen) return
    let live = true
    const gen = dataGen
    getLibrary({ instance_id: openId, limit: 1 }).then(
      r => { if (live) setLibraryCounts(c => ({ ...c, [openId]: { n: r.total, gen } })) },
      () => { if (live) setLibraryCounts(c => ({ ...c, [openId]: { n: null, gen } })) },
    )
    return () => { live = false }
  }, [openId, dataGen, cachedCount?.gen])

  // Whatever the user does to the instance on screen pins it to the panel.
  function pin(id: number | undefined) {
    if (id === undefined || picked !== null) return
    setPicked(id)
  }

  function open(id: number) {
    setPicked(id)
    setClosed(false)
    setFocusedId(id)
  }

  function choose(id: number) {
    if (stacked && id === openId) { setClosed(true); return }
    open(id)
  }

  // Up/Down/Home/End move along the list; beside the panel they also open the instance they land on.
  function onListKeyDown(e: KeyboardEvent<HTMLUListElement>) {
    if (!['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(e.key)) return
    const buttons = [...e.currentTarget.querySelectorAll<HTMLButtonElement>('.inst-row__select')]
    const at = buttons.indexOf(e.target as HTMLButtonElement)
    if (at === -1) return
    e.preventDefault()
    const next = e.key === 'Home' ? 0 : e.key === 'End' ? buttons.length - 1
      : Math.min(buttons.length - 1, Math.max(0, at + (e.key === 'ArrowDown' ? 1 : -1)))
    const id = Number(buttons[next].dataset.instance)
    setFocusedId(id)
    if (!stacked) open(id)
    buttons[next].focus()
  }

  // «N sin responder» opens the next instance that doesn't respond; focus stays on the pill.
  function openNextDown() {
    const down = instances.filter(i => isDown(i, caidas))
    if (down.length === 0) return
    const at = instances.findIndex(i => i.id === openId)
    const next = down.find(i => instances.indexOf(i) > at) ?? down[0]
    open(next.id)
    requestAnimationFrame(() => document.querySelector(`[data-instance-row="${next.id}"]`)?.scrollIntoView?.({ block: 'nearest' }))
  }

  // Tras pintar: el foco entra al primer campo del formulario que se abre, o vuelve al botón que lo abrió al cerrarlo.
  function enfocar(selector: string) {
    requestAnimationFrame(() => document.querySelector<HTMLElement>(selector)?.focus())
  }

  function abrirAlta(e?: React.MouseEvent<HTMLElement>) {
    origenAlta.current = e?.currentTarget ?? null
    setShowAdd(true)
    enfocar('#inst-nueva select, #inst-nueva input')
  }

  // Al cancelar, el foco vuelve al botón que lo abrió si sigue ahí; tras crear, a la fila de la nueva (o, sin ella, al de
  // la cabecera).
  function cerrarAlta(creada: number | null | false = false) {
    setShowAdd(false)
    setAddError(null)
    setAddErrores({})
    setAddTestResult(null)
    const origen = creada === false ? origenAlta.current : null
    origenAlta.current = null
    requestAnimationFrame(() => {
      const fila = typeof creada === 'number' ? document.querySelector<HTMLElement>(`[data-instance="${creada}"]`) : null
      ;(fila ?? (origen?.isConnected ? origen : botonAnadir.current))?.focus()
    })
  }

  // La ruta de una carpeta no vale como URL de Radarr/Sonarr ni al revés: al cruzar ese lado se vacía.
  function cambiarTipo(type: InstanceKind) {
    setForm(p => ({ ...p, type, url: (type === 'carpeta') === (p.type === 'carpeta') ? p.url : '' }))
    setAddErrores({})
    setAddTestResult(null)
  }
  const altaCarpeta = form.type === 'carpeta'

  async function handleAdd(e: React.FormEvent) {
    e.preventDefault()
    setAddError(null)
    const errores = validar(form, true)
    setAddErrores(errores)
    if (Object.keys(errores).length > 0) { enfocarPrimerError('#inst-nueva'); return }
    setAdding(true)
    const before = new Set(instances.map(i => i.id))
    try {
      await addInstance({
        type: form.type, name: form.name.trim(), url: form.url.trim(), api_key: altaCarpeta ? '' : form.api_key.trim(),
        is_4k: !altaCarpeta && form.is_4k,
        is_anime: !altaCarpeta && form.is_anime,
      })
      setForm(defaultForm())
      const list = await load(true)
      // The new instance opens in the panel, and its row takes the focus.
      const added = list?.find(i => !before.has(i.id))
      if (added) open(added.id)
      cerrarAlta(added?.id ?? null)
      void cargarSalud()
    } catch (err) {
      setAddError(err instanceof ApiClientError ? err.message : t('Error al añadir instancia'))
    } finally {
      setAdding(false)
    }
  }

  async function handleAddTest() {
    if (!form.url.trim() || !form.api_key.trim()) {
      setAddTestResult({ ok: false, service: form.type, status: 'not_configured', message: t('Introduce URL y API key antes de probar') })
      return
    }
    setAddTesting(true)
    setAddTestResult(null)
    try {
      const r = await testArrConnection({ kind: form.type, base_url: form.url.trim(), api_key: form.api_key.trim() })
      setAddTestResult(r)
    } catch {
      setAddTestResult({ ok: false, service: form.type, status: 'connection_error', message: t('Error al contactar con el servidor') })
    } finally {
      setAddTesting(false)
    }
  }

  async function handleTest(inst: InstanceSafeResponse) {
    pin(inst.id)
    setTestingId(inst.id)
    setTestResults(p => ({ ...p, [inst.id]: { tono: 'neutro', texto: t('Probando…') } }))
    try {
      const res = await testInstance(inst.id)
      const extra = res.username ? ` (${res.username})` : ''
      const carpeta = inst.type === 'carpeta'
      setTestResults(p => ({
        ...p,
        [inst.id]: res.ok && carpeta && res.warning
          ? { tono: 'aviso', texto: `${res.message || t('Se puede leer')}. ${res.warning}.` }
          : res.ok
          ? { tono: 'ok', texto: carpeta ? res.message || t('Se puede leer') : t('Responde: v{version}{extra}', { version: res.version ?? '?', extra }) }
          : { tono: 'error', texto: carpeta ? res.error ?? t('No se puede leer') : t('No responde: {error}', { error: res.error ?? t('error desconocido') }) },
      }))
      void load(true)
    } catch {
      setTestResults(p => ({ ...p, [inst.id]: { tono: 'error', texto: t('No se pudo contactar con el servidor') } }))
    } finally {
      setTestingId(null)
    }
  }

  async function handleSync(inst: InstanceSafeResponse) {
    const id = inst.id
    const carpeta = inst.type === 'carpeta'
    pin(id)
    setSyncingId(id)
    setSyncResults(p => ({ ...p, [id]: { tono: 'neutro', texto: carpeta ? t('Escaneando…') : t('Sincronizando…') } }))
    try {
      const res = await syncInstance(id)
      // El servidor dice también cuántas quedan por identificar en TMDb.
      const texto = carpeta
        ? res.message || t('Escaneada: {n} elementos', { n: res.imported })
        : t('Sincronizada: {n} elementos, {missing} faltantes', { n: res.imported, missing: res.missing })
      setSyncResults(p => ({ ...p, [id]: { tono: 'ok', texto } }))
      setDataGen(g => g + 1)
    } catch (e: unknown) {
      setSyncResults(p => ({ ...p, [id]: { tono: 'error', texto: e instanceof Error && e.message ? e.message : t('Error de sincronización') } }))
    } finally {
      setSyncingId(null)
    }
  }

  // Devuelve el motivo si falla, para que el diálogo lo enseñe y se quede abierto. Tras borrarla, el foco va a la fila
  // que se abre en su lugar (o, sin instancias, al botón de añadir).
  async function eliminar(inst: InstanceSafeResponse): Promise<string | null> {
    try {
      await deleteInstance(inst.id)
      setAEliminar(null)
      if (picked === inst.id) setPicked(null)
      await load(true)
      void cargarSalud()
      requestAnimationFrame(() => {
        (document.querySelector<HTMLElement>('.inst-row__select[tabindex="0"]') ?? botonAnadir.current)?.focus()
      })
      return null
    } catch (e: unknown) {
      return e instanceof Error && e.message ? e.message : t('No se pudo eliminar la instancia')
    }
  }

  function startEdit(inst: InstanceSafeResponse) {
    pin(inst.id)
    setEditingId(inst.id)
    setEditForm(editFormFrom(inst))
    setEditError(null)
    setEditErrores({})
    setEditTestResult(null)
    // El botón «Editar» desaparece con el panel: sin esto el foco caía en el body.
    enfocar(`#inst-edicion-${inst.id} input`)
  }

  function cancelEdit() {
    // Al cerrar la edición (cancelar o guardar), el foco vuelve a su «Editar».
    if (editingId !== null) enfocar(`[data-editar="${editingId}"]`)
    setEditingId(null)
    setEditForm(null)
    setEditError(null)
    setEditErrores({})
    setEditTestResult(null)
  }

  async function handleUpdate(inst: InstanceSafeResponse) {
    if (!editForm) return
    setEditError(null)
    const errores = validar({ ...editForm, type: inst.type }, false)
    setEditErrores(errores)
    if (Object.keys(errores).length > 0) { enfocarPrimerError('.inst-edicion'); return }
    setEditSaving(true)
    try {
      const saved = await updateInstance(inst.id, {
        name: editForm.name.trim(),
        url: editForm.url.trim(),
        api_key: editForm.api_key.trim() || undefined,
        enabled: editForm.enabled,
        is_4k: editForm.is_4k,
        is_anime: editForm.is_anime,
      })
      cancelEdit()
      // Guardado, pero con un aviso (la instancia no respondía): se enseña en su fila y su panel, donde van los resultados.
      setTestResults(p => {
        const siguiente = { ...p }
        if (saved.warning) siguiente[inst.id] = { tono: 'aviso', texto: saved.warning }
        else delete siguiente[inst.id]
        return siguiente
      })
      await load(true)
      void cargarSalud()
    } catch (err) {
      setEditError(err instanceof ApiClientError ? err.message : t('Error al guardar los cambios'))
    } finally {
      setEditSaving(false)
    }
  }

  async function handleEditTest(inst: InstanceSafeResponse) {
    if (!editForm) return
    setEditTesting(true)
    setEditTestResult(null)
    try {
      const url = editForm.url.trim()
      const key = editForm.api_key.trim()
      // If the key was left blank (keep current), fall back to testing the saved instance.
      const r = key
        ? await testArrConnection({ kind: inst.type as 'radarr' | 'sonarr', base_url: url, api_key: key })
        : await testInstance(inst.id).then(r2 => ({ ok: r2.ok, service: inst.type, status: r2.ok ? 'connected' : 'connection_error', message: r2.error ?? 'OK', details: { version: r2.version, username: r2.username } } as IntegrationTestResult))
      setEditTestResult(r)
    } catch {
      setEditTestResult({ ok: false, service: inst.type, status: 'connection_error', message: t('Error al contactar con el servidor') })
    } finally {
      setEditTesting(false)
    }
  }

  const sinResponder = instances.filter(i => isDown(i, caidas)).length

  const addFormNode = showAdd && (
    <div className="card inst-nueva" id="inst-nueva">
      <h2 className="inst-nueva-titulo">{t('Nueva instancia')}</h2>
      <form onSubmit={handleAdd} noValidate>
        <div className="inst-rejilla-200">
          <Campo etiqueta={t('Tipo')}>
            {c => (
              <select {...c} className="form-input form-select" value={form.type} onChange={e => cambiarTipo(e.target.value as InstanceKind)}>
                <option value="radarr">Radarr</option>
                <option value="sonarr">Sonarr</option>
                <option value="carpeta">{t('Carpeta manual')}</option>
              </select>
            )}
          </Campo>
          <Campo etiqueta={t('Nombre')} nota={t('máx. 15')} error={addErrores.name}>
            {c => <input {...c} className="form-input" placeholder={form.type === 'sonarr' ? t('Sonarr principal') : altaCarpeta ? t('Manual') : t('Radarr principal')} value={form.name} onChange={e => setForm(p => ({ ...p, name: e.target.value }))} maxLength={15} autoComplete="off" />}
          </Campo>
          {altaCarpeta ? (
            <Campo etiqueta={t('Ruta de la carpeta')} error={addErrores.url} ayuda={NOTA_RUTA}>
              {c => <input {...c} className="form-input inst-ruta" placeholder="/data/torrents/manual" value={form.url} onChange={e => setForm(p => ({ ...p, url: e.target.value }))} autoComplete="off" spellCheck={false} translate="no" />}
            </Campo>
          ) : (
            <>
              <Campo etiqueta="URL" error={addErrores.url}>
                {c => <input {...c} className="form-input" inputMode="url" placeholder={form.type === 'sonarr' ? 'http://192.168.1.100:8989' : 'http://192.168.1.100:7878'} value={form.url} onChange={e => setForm(p => ({ ...p, url: e.target.value }))} autoComplete="off" spellCheck={false} />}
              </Campo>
              <Campo etiqueta="API key" error={addErrores.api_key}>
                {c => <input {...c} className="form-input" type="password" placeholder="API key" value={form.api_key} onChange={e => setForm(p => ({ ...p, api_key: e.target.value }))} autoComplete="new-password" />}
              </Campo>
            </>
          )}
        </div>
        {!altaCarpeta && (
          <div className="inst-checks">
            <label className="checkbox-label"><input type="checkbox" checked={form.is_4k} onChange={e => setForm(p => ({ ...p, is_4k: e.target.checked }))} /> 4K</label>
            <label className="checkbox-label"><input type="checkbox" checked={form.is_anime} onChange={e => setForm(p => ({ ...p, is_anime: e.target.checked }))} /> Anime</label>
          </div>
        )}
        {addError && <div className="alert alert-error inst-error" role="alert">{addError}</div>}
        <div className="inst-botones">
          <button type="submit" className="btn btn-primary btn-sm" disabled={adding}>
            {adding ? (altaCarpeta ? t('Comprobando carpeta…') : t('Probando conexión…')) : t('Añadir')}
          </button>
          {/* Una carpeta se comprueba al añadirla: no hay prueba de una ruta sin guardar. */}
          {!altaCarpeta && (
            <button type="button" className="btn btn-secondary btn-sm" onClick={handleAddTest} disabled={addTesting}>
              {addTesting ? t('Probando…') : t('Probar conexión')}
            </button>
          )}
          <button type="button" className="btn btn-secondary btn-sm" onClick={() => cerrarAlta()} disabled={adding}>{t('Cancelar')}</button>
          <ResultadoPrueba resultado={addTestResult} />
        </div>
      </form>
    </div>
  )

  const editFormFor = (inst: InstanceSafeResponse) => {
    if (editingId !== inst.id || !editForm) return null
    const esCarpeta = inst.type === 'carpeta'
    return (
      <div className="inst-edicion" id={`inst-edicion-${inst.id}`}>
        {/* Qué instancia se edita: los campos solos no lo decían. */}
        <h2 className="inst-titulo inst-titulo-edicion">
          <ServiceIcon type={inst.type as InstanceKind} size={20} />
          {t('Editar «{name}»', { name: inst.name })}
        </h2>
        <div className="inst-rejilla-180">
          <Campo etiqueta={t('Nombre')} nota={t('máx. 15')} error={editErrores.name}>
            {c => <input {...c} className="form-input" value={editForm.name} onChange={e => setEditForm(p => p && ({ ...p, name: e.target.value }))} maxLength={15} autoComplete="off" />}
          </Campo>
          {esCarpeta ? (
            <Campo etiqueta={t('Ruta de la carpeta')} error={editErrores.url} ayuda={NOTA_RUTA}>
              {c => <input {...c} className="form-input inst-ruta" value={editForm.url} onChange={e => setEditForm(p => p && ({ ...p, url: e.target.value }))} autoComplete="off" spellCheck={false} translate="no" />}
            </Campo>
          ) : (
            <>
              <Campo etiqueta="URL" error={editErrores.url}>
                {c => <input {...c} className="form-input" inputMode="url" value={editForm.url} onChange={e => setEditForm(p => p && ({ ...p, url: e.target.value }))} autoComplete="off" spellCheck={false} />}
              </Campo>
              <Campo etiqueta="API key" nota={t('vacío = mantener')}>
                {c => <input {...c} type="password" className="form-input" placeholder={inst.api_key_masked} value={editForm.api_key} onChange={e => setEditForm(p => p && ({ ...p, api_key: e.target.value }))} autoComplete="new-password" />}
              </Campo>
            </>
          )}
        </div>
        <div className="inst-checks inst-checks-edicion">
          {!esCarpeta && (
            <>
              <label className="checkbox-label"><input type="checkbox" checked={editForm.is_4k} onChange={e => setEditForm(p => p && ({ ...p, is_4k: e.target.checked }))} /> 4K</label>
              <label className="checkbox-label"><input type="checkbox" checked={editForm.is_anime} onChange={e => setEditForm(p => p && ({ ...p, is_anime: e.target.checked }))} /> Anime</label>
            </>
          )}
          <label className="checkbox-label"><input type="checkbox" checked={editForm.enabled} onChange={e => setEditForm(p => p && ({ ...p, enabled: e.target.checked }))} /> {t('Activada')}</label>
        </div>
        {editError && <div className="alert alert-error inst-error inst-error-edicion" role="alert">{editError}</div>}
        <div className="inst-botones">
          <button className="btn btn-primary btn-sm" onClick={() => handleUpdate(inst)} disabled={editSaving}>
            {editSaving ? t('Guardando…') : t('Guardar cambios')}
          </button>
          {/* La ruta se comprueba al guardar, y luego con «Comprobar carpeta» en el panel. */}
          {!esCarpeta && (
            <button className="btn btn-secondary btn-sm" onClick={() => handleEditTest(inst)} disabled={editTesting}>
              {editTesting ? t('Probando…') : t('Probar conexión')}
            </button>
          )}
          <button className="btn btn-secondary btn-sm" onClick={cancelEdit}>{t('Cancelar')}</button>
          <ResultadoPrueba resultado={editTestResult} />
        </div>
      </div>
    )
  }

  const panelFor = (inst: InstanceSafeResponse) => (
    <InstancePanel key={inst.id} inst={inst} estado={estadoDeInstancia(inst, caidas)} prueba={testResults[inst.id]}
      sync={syncResults[inst.id]} stacked={stacked} panelId={panelId} testing={testingId === inst.id}
      syncing={syncingId === inst.id} editLocked={editingId !== null && editingId !== inst.id}
      libraryCount={libraryCounts[inst.id]?.n} syncs={syncRuns ? syncsOfInstance(inst, syncRuns) : null}
      syncsError={syncRunsError} lastSeen={caidas.find(c => c.id === inst.id)?.ultima_sincronizacion ?? null}
      onTest={() => handleTest(inst)} onSync={() => handleSync(inst)} onEdit={() => startEdit(inst)}
      onDelete={() => setAEliminar(inst)} onFocusInside={() => pin(inst.id)} editForm={editFormFor(inst)} />
  )

  const besideList = !stacked && instances.length > 0

  return (
    <div data-tour="instances-content" className="inst-pagina">
      {/* «+ Añadir» and «N sin responder» sit beside the title, over the list they act on, not at the far edge. */}
      <div className="page-header inst-page-header">
        <div>
          <h1 className="page-title">{t('Instancias')}</h1>
          <div className="page-subtitle">{t('Gestiona tus instancias Radarr y Sonarr y tus carpetas manuales')}</div>
        </div>
        <div className="inst-cabecera-acciones">
          {/* Siempre dice lo mismo: con el formulario abierto se desactiva, y «Cancelar» está junto a «Añadir». Con una
              edición abierta, también: el principal de la vista es entonces «Guardar cambios». */}
          <button
            ref={botonAnadir}
            className="btn btn-primary btn-sm"
            aria-expanded={showAdd}
            aria-controls="inst-nueva"
            onClick={abrirAlta}
            disabled={showAdd || editingId !== null}
          >
            {t('+ Añadir instancia')}
          </button>
          <p className="inst-resumen" role="status">
            {sinResponder > 0 && (
              <button type="button" className="inst-estado inst-estado--error inst-resumen__next"
                title={t('Abre la siguiente instancia sin responder')} onClick={openNextDown}>
                <span className="inst-estado__punto" aria-hidden />
                {sinResponder === 1 ? t('1 sin responder') : t('{n} sin responder', { n: sinResponder })}
              </button>
            )}
          </p>
        </div>
      </div>

      {!besideList && addFormNode}

      {loading ? (
        <LoadingState label={t('Cargando instancias…')} />
      ) : error ? (
        <ErrorState message={error} onRetry={() => load()} />
      ) : instances.length === 0 ? (
        <EmptyState
          icon={<IconoEnchufe />}
          title={t('Sin instancias configuradas')}
          body={t('Añade una instancia Radarr o Sonarr, o una carpeta manual, para empezar.')}
          action={<button className="btn btn-primary btn-sm" onClick={abrirAlta}>{t('+ Añadir instancia')}</button>}
        />
      ) : (
        <div className={`inst-view${stacked ? ' inst-view--stacked' : ''}`}>
          <div className="inst-view__side">
            <ul className="inst-lista placeholder-card inst-list" aria-label={t('Instancias')}
              aria-describedby={`${base}-keys`} onKeyDown={onListKeyDown}>
              {instances.map(inst => (
                <InstanceRow key={inst.id} inst={inst} estado={estadoDeInstancia(inst, caidas)} prueba={testResults[inst.id]}
                  sync={syncResults[inst.id]} selected={inst.id === openId} stacked={stacked} active={inst.id === activeId}
                  editing={editingId === inst.id && inst.id !== openId} panelId={panelId}
                  onSelect={() => choose(inst.id)} onFocusRow={() => setFocusedId(inst.id)}>
                  {stacked && inst.id === openId && panelFor(inst)}
                </InstanceRow>
              ))}
            </ul>
            <span id={`${base}-keys`} hidden>
              {stacked ? t('Las flechas arriba y abajo recorren las instancias.') : t('Las flechas arriba y abajo recorren las instancias y abren la que eligen.')}
            </span>
            <AutomaticChecks tasks={autoTasks} onNavigate={onNavigate} />
          </div>
          {besideList && (
            <div className="inst-view__main">
              {addFormNode}
              {selected && panelFor(selected)}
            </div>
          )}
        </div>
      )}

      {aEliminar && (
        <ConfirmarEliminar instancia={aEliminar} onCancelar={() => setAEliminar(null)} onConfirmar={() => eliminar(aEliminar)} />
      )}
    </div>
  )
}
