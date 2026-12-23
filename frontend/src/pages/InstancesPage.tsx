import {
  useState, useEffect, useCallback, useId, useRef, type Dispatch, type KeyboardEvent, type ReactNode, type SetStateAction,
} from 'react'
import { getInstances, addInstance, updateInstance, testInstance, syncInstance, deleteInstance } from '../api/instances'
import type { AcceptedRemovals } from '../api/instances'
import { getDashboardSummary } from '../api/dashboard'
import { getScheduledTasks, type ScheduledTask } from '../api/scheduledTasks'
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
  instanceHealth, itemCountLabel, lastSyncLabel, syncCountsLabel, validarInstancia as validar, type CaidaDeInstancia,
  type ErroresDeCampo, type InstanceHealth,
} from '../utils/instancias'
import { etiquetaIntervalo, tonoDeEstado } from '../utils/tareas'
import { useRefrescoPorAvisos } from '../hooks/useRefrescoPorAvisos'
import { useCoincide } from '../hooks/useCoincide'
import { useSeccionVisible } from '../context/SeccionVisible'
import { IconoAviso, IconoDesplegar, IconoEnchufe } from '../components/Iconos'
import { Campo, ResultadoPrueba, enfocarPrimerError } from './ajustes/Campo'
import { t } from '../i18n'
import { IntakeRules } from '../components/IntakeRules'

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

// Lo que se enseña bajo una instancia tras probarla o sincronizarla. `at`: when a test from here ended (it counts
// towards the instance's health until the list is read again).
// `at`: when a test from this page ended (browser clock); `serverBefore`: the server's last test time when it started.
interface Resultado { tono: 'ok' | 'error' | 'aviso' | 'neutro'; texto: string; at?: number; serverBefore?: string | null }

function setBusy(setter: Dispatch<SetStateAction<ReadonlySet<number>>>, id: number, on: boolean) {
  setter(s => {
    const next = new Set(s)
    if (on) next.add(id)
    else next.delete(id)
    return next
  })
}

// How a sync ended, from its instance as listed after it. Without a run the server restarted meanwhile: it
// forgets them.
function syncOutcome(inst: InstanceSafeResponse | undefined): Resultado {
  const run = inst?.sync_run
  const res = run?.result
  if (!inst || !res) return { tono: 'error', texto: run?.error || t('El servidor se reinició antes de que terminara.') }
  const counts = syncCountsLabel(res.imported, res.missing)
  // Part of it couldn't be read: the server's message says what (a warning, as the health pill will say). Otherwise a
  // folder's message also says how many are left to identify in TMDb.
  if (res.errors.length > 0) return { tono: 'aviso', texto: res.message || t('Sincronizada con errores: {counts}', { counts }) }
  if (inst.type === 'carpeta') return { tono: 'ok', texto: res.message || t('Escaneada: {counts}', { counts }) }
  return { tono: 'ok', texto: t('Sincronizada: {counts}', { counts }) }
}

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

// The button that removes what a sync held back: titles for Radarr/Sonarr, videos for a manual folder.
function removeHeldLabel(type: string, n: number) {
  return type === 'carpeta' ? t('Quitar {n} vídeos', { n }) : t('Quitar {n} títulos', { n })
}

// Radarr/Sonarr stopped listing most of its titles, or a manual folder can't see some of its videos, and the sync kept
// them: removing them asks first, with the count.
function ConfirmRemoveHeld({ instance, held, onCancel, onConfirm }: {
  instance: InstanceSafeResponse; held: number; onCancel: () => void; onConfirm: () => void
}) {
  const folder = instance.type === 'carpeta'
  return (
    <Modal titulo={<>{folder
      ? t('Quitar {n} vídeos de «{name}»', { n: held, name: instance.name })
      : t('Quitar {n} títulos de «{name}»', { n: held, name: instance.name })}</>} onClose={onCancel} className="inst-modal-borrar">
      <div className="modal-body">
        <p className="inst-modal-texto">
          {folder
            ? t('Se vuelve a escanear la carpeta y los vídeos que sigan sin verse salen de la biblioteca, con su ficha de TMDb. Las subidas se quedan en el historial y tus archivos no se tocan.')
            : t('Se vuelve a sincronizar y los títulos que ya no liste salen de la biblioteca, con sus cruces con peticiones. Las subidas se quedan en el historial y tus archivos no se tocan.')}
        </p>
        <div className="inst-modal-acciones">
          <button className="btn btn-secondary" type="button" onClick={onCancel} autoFocus>{t('Cancelar')}</button>
          <button className="btn btn-danger" type="button" onClick={onConfirm}>{removeHeldLabel(instance.type, held)}</button>
        </div>
      </div>
    </Modal>
  )
}

// Narrower than this the list and the panel don't fit side by side: the panel opens under its row (as in Tareas).
const STACKED_QUERY = '(max-width: 900px)'
// The scheduled tasks behind what this page shows: the health check (the «No responde» pill) and the library sync.
const WATCH_TASK = 'vigilar-instancias'
const SYNC_TASK = 'sync-library'
// From this many instances the list flows into two columns on a very wide screen (see .inst-list--long), and the
// automatic checks go under the panel at any width beside the list, so the panel column stays short beside it.
const LONG_LIST = 8
// From this page width (CSS px, as the container queries count it) the checks go under the panel whatever the list's
// length: at 1920 px with five instances the two columns then end together instead of the list running far below.
const CHECKS_UNDER_PANEL_WIDTH = 1500

// The page's width in unscaled CSS px (`offsetWidth`: the UI scale's zoom doesn't change it, as for the container
// queries), followed as it changes. 0 without layout (jsdom).
function useWidth(): [(el: HTMLElement | null) => void, number] {
  const [el, setEl] = useState<HTMLElement | null>(null)
  const [width, setWidth] = useState(0)
  useEffect(() => {
    if (!el) return
    const measure = () => setWidth(el.offsetWidth)
    measure()
    if (typeof ResizeObserver === 'undefined') return
    const observer = new ResizeObserver(measure)
    observer.observe(el)
    return () => observer.disconnect()
  }, [el])
  return [setEl, width]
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

const isFailing = (health: InstanceHealth | undefined) => health?.tono === 'error'

function HealthPill({ health }: { health: InstanceHealth }) {
  return (
    <span className={`inst-estado inst-estado--${health.tono}`}>
      <span className="inst-estado__punto" aria-hidden />
      {health.etiqueta}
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

// What a test or a sync run from here said: in the panel beside the list, on the row otherwise (the open row under a
// narrow screen, or a row tested and then left). Always mounted where it is said, so a new result is announced.
function Results({ test, syncResult }: { test?: Resultado; syncResult?: Resultado }) {
  return (
    <div className="inst-resultados" role="status">
      {test && <span className={`inst-resultado inst-resultado--${test.tono}`}>{test.texto}</span>}
      {syncResult && <span className={`inst-resultado inst-resultado--${syncResult.tono}`}>{syncResult.texto}</span>}
    </div>
  )
}

// How many titles it brings to the library; «—» from a server that doesn't say.
function countText(inst: InstanceSafeResponse) {
  return typeof inst.item_count === 'number' ? itemCountLabel(inst.type, inst.item_count) : '—'
}

// One instance in the list: kind, name, flags and health; under them its address and what it brings to the library;
// a failing one adds why, and what a test or sync from here said. The whole row chooses it through one button laid
// over it (the row holds a list of data, which a button can't). Beside the list its panel shows on the right
// (aria-current); on a narrow screen it opens under the row (aria-expanded), and the panel then says the reason whole.
// The rows are one Tab stop: the arrow keys move along the list.
function InstanceRow({ inst, health, test, syncResult, selected, stacked, active, editing, panelId, onSelect, onFocusRow, children }: {
  inst: InstanceSafeResponse; health: InstanceHealth; test?: Resultado; syncResult?: Resultado; selected: boolean
  stacked: boolean; active: boolean; editing: boolean; panelId: string; onSelect: () => void; onFocusRow: () => void
  children?: ReactNode
}) {
  const base = useId()
  const isFolder = inst.type === 'carpeta'
  const reason = health.detalle && !(stacked && selected) ? health.detalle : null
  // Beside the list, the open instance's results show in its panel only.
  const ownResults = stacked || !selected
  return (
    <li className={`inst-tarjeta inst-row${selected ? ' inst-row--selected' : ''}${health.tono === 'error' ? ' inst-row--error' : ''}`}
      data-instance-row={inst.id}>
      {/* A click on the address or the reason (which take the pointer, for their full text on hover) chooses it too. */}
      <div className="inst-row__main"
        onClick={e => { if (!(e.target as HTMLElement).closest('.inst-row__select')) onSelect() }}>
        <button type="button" className="inst-row__select" data-instance={inst.id} tabIndex={active ? 0 : -1}
          aria-labelledby={`${base}-name`}
          aria-describedby={`${base}-state ${base}-data${reason ? ` ${base}-reason` : ''}`}
          aria-current={!stacked && selected ? 'true' : undefined}
          aria-expanded={stacked ? selected : undefined}
          aria-controls={selected ? panelId : undefined}
          onClick={onSelect} onFocus={onFocusRow} />
        <span className="inst-row__icon"><ServiceIcon type={inst.type as InstanceKind} size={22} /></span>
        <div className="instance-card-meta inst-row__body">
          <div className="inst-nombre">
            <span className="inst-titulo" id={`${base}-name`}>{inst.name}</span>
            <Badges inst={inst} />
            <span className="inst-row__state" id={`${base}-state`}><HealthPill health={health} /></span>
            {editing && <span className="inst-row__editing">{t('Editando')}</span>}
          </div>
          <dl className="inst-datos" id={`${base}-data`}>
            <div className="inst-datos__url">
              <dt className="solo-lector">{isFolder ? t('Ruta de la carpeta') : 'URL'}</dt>
              <dd className="instance-card-url" title={inst.url}>{inst.url}</dd>
            </div>
            <div className="inst-datos__count">
              <dt className="solo-lector">{t('En la biblioteca')}</dt>
              <dd>{countText(inst)}</dd>
            </div>
          </dl>
          {reason && (
            <p className={`inst-row__reason inst-row__reason--${health.tono}`} id={`${base}-reason`}
              title={`${reason.titulo}: ${reason.valor}`}>
              <span className="inst-row__reason-label">{reason.titulo}</span> {reason.valor}
            </p>
          )}
          {ownResults && <Results test={test} syncResult={syncResult} />}
        </div>
        {stacked && <span className="inst-row__chevron" aria-hidden><IconoDesplegar abierto={selected} size={14} /></span>}
      </div>
      {children}
    </li>
  )
}

// How the instance has been doing: what the watch saw (only when that is what makes it fail), its last library sync
// with what it brought or why it failed, and its last test. A reason is coloured only while the health pill is red or
// amber: an older failure that something newer superseded (a green pill) stays plain.
function StatusLines({ inst, health, syncing, onRemoveHeld }: {
  inst: InstanceSafeResponse; health: InstanceHealth; syncing: boolean; onRemoveHeld: () => void
}) {
  const tone = (source: InstanceHealth['source'], own: 'error' | 'aviso' = 'error') =>
    health.tono !== 'error' && health.tono !== 'aviso' ? ''
      : ` inst-status__reason--${health.source === source ? health.tono : own}`
  const sync = inst.last_sync
  const test = inst.last_test_status
  const testReason = test && test !== 'ok' ? test.replace(/^error:\s*/i, '') || t('error desconocido') : null
  return (
    <dl className="inst-status">
      {health.source === 'watch' && health.detalle && (
        <div>
          <dt>{health.detalle.titulo}</dt>
          <dd><span className={`inst-status__reason${tone('watch')}`}>{health.detalle.valor}</span></dd>
        </div>
      )}
      <div>
        <dt>{lastSyncLabel(inst.type)}</dt>
        <dd>
          {!sync ? t('Sin datos aún') : (
            <>
              <span>{timeAgo(sync.at)}</span>
              {/* A failed walk's counts stop where it was cut, so they are shown only for a whole or partial read. */}
              {(!sync.error || sync.partial) && <span> · {syncCountsLabel(sync.imported, sync.missing)}</span>}
              {sync.error && <span className={`inst-status__reason${tone('sync', sync.partial ? 'aviso' : 'error')}`}>{sync.error}</span>}
              {(sync.held ?? 0) > 0 && (
                <span className="inst-status__action">
                  <BusyButton busy={syncing} onPress={onRemoveHeld}>{removeHeldLabel(inst.type, sync.held ?? 0)}</BusyButton>
                </span>
              )}
            </>
          )}
        </dd>
      </div>
      <div>
        <dt>{t('Última prueba')}</dt>
        <dd>
          {!test ? t('Sin probar') : (
            <>
              <span>{timeAgo(inst.last_test_at)}</span>
              {testReason === null
                ? <span> · {t('Correcta')}</span>
                : <span className={`inst-status__reason${tone('test')}`}>{testReason}</span>}
            </>
          )}
        </dd>
      </div>
    </dl>
  )
}

// Probar and Sincronizar keep keyboard focus while they run: busy says aria-disabled (a disabled button would drop the
// focus to the page) and a second press does nothing (as Tareas' «Ejecutar ahora»).
function BusyButton({ busy, onPress, syncOf, children }: {
  busy: boolean; onPress: () => void; syncOf?: number; children: ReactNode
}) {
  return (
    <button type="button" className="btn btn-secondary btn-sm" aria-disabled={busy || undefined} data-sync={syncOf}
      onClick={() => { if (!busy) onPress() }}>
      {children}
    </button>
  )
}

// The open instance: name, flags, health and its actions; what a test or sync from here said; how it has been doing;
// its connection, what it brings to the library and its dates; and «Eliminar» right under them. Under its row (narrow
// screens) the row is the header. While it is being edited, the edit form takes its place.
function InstancePanel({
  inst, health, test, syncResult, stacked, panelId, testing, syncing, editLocked,
  onTest, onSync, onRemoveHeld, onEdit, onDelete, onFocusInside, editForm,
}: {
  inst: InstanceSafeResponse; health: InstanceHealth; test?: Resultado; syncResult?: Resultado; stacked: boolean
  panelId: string; testing: boolean; syncing: boolean; editLocked: boolean
  onTest: () => void; onSync: () => void; onRemoveHeld: () => void; onEdit: () => void; onDelete: () => void
  onFocusInside: () => void
  editForm: ReactNode
}) {
  const nameId = useId()
  const isFolder = inst.type === 'carpeta'
  const className = stacked ? 'inst-panel inst-panel--under-row' : 'inst-panel placeholder-card'

  if (editForm) {
    return (
      <section id={panelId} className={`${className} inst-panel--editing`} onFocus={onFocusInside}>
        {editForm}
      </section>
    )
  }

  const actions = (
    <>
      <BusyButton busy={testing} onPress={onTest}>
        {testing
          ? (isFolder ? t('Comprobando…') : t('Probando…'))
          : (isFolder ? t('Comprobar carpeta') : t('Probar conexión'))}
      </BusyButton>
      <BusyButton busy={syncing} onPress={onSync} syncOf={inst.id}>
        {syncing
          ? (isFolder ? t('Escaneando…') : t('Sincronizando…'))
          : (isFolder ? t('Escanear') : t('Sincronizar'))}
      </BusyButton>
      <button type="button" className="btn btn-secondary btn-sm" onClick={onEdit} disabled={editLocked}
        aria-label={t('Editar {name}', { name: inst.name })} data-editar={inst.id}>
        {t('Editar')}
      </button>
    </>
  )

  const facts = isFolder ? 4 : 5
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
            <HealthPill health={health} />
            <div className="inst-panel__actions">{actions}</div>
          </div>
          <Results test={test} syncResult={syncResult} />
        </header>
      )}

      <StatusLines inst={inst} health={health} syncing={syncing} onRemoveHeld={onRemoveHeld} />

      <dl className={`inst-facts inst-facts--${facts}`}>
        <div className="inst-facts__address">
          <dt>{isFolder ? t('Ruta de la carpeta') : 'URL'}</dt>
          <dd className="inst-facts__mono" translate="no">{inst.url}</dd>
        </div>
        {!isFolder && <div><dt>API key</dt><dd className="inst-facts__mono">{inst.api_key_masked}</dd></div>}
        <div><dt>{t('En la biblioteca')}</dt><dd>{countText(inst)}</dd></div>
        <div><dt>{t('Añadida')}</dt><dd>{formatDate(inst.created_at)}</dd></div>
        <div><dt>{t('Modificada')}</dt><dd>{formatDate(inst.updated_at)}</dd></div>
      </dl>

      {isFolder && <IntakeRules instanceId={inst.id} />}

      {/* The one thing here that can't be undone, right under the facts, quiet, and it asks first. Its name is its
          text: the panel around it is named by the instance. */}
      <div className="inst-panel__footer">
        <button type="button" className="btn btn-sm inst-delete" onClick={onDelete}>
          {t('Eliminar instancia')}
        </button>
      </div>
    </section>
  )
}

// The two scheduled tasks behind this page: the health check that sets «No responde» and the library sync that fills
// each instance's last sync. How often they run and what they said last, with the way to Tareas.
function AutomaticChecks({ tasks, onNavigate }: { tasks: ScheduledTask[]; onNavigate?: (page: string) => void }) {
  const titleId = useId()
  if (tasks.length === 0) return null
  return (
    <section className="placeholder-card inst-auto inst-view__checks" aria-labelledby={titleId}>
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
              {/* One line, cut with an ellipsis: the full text is its tooltip. */}
              <span className={`inst-auto__line${failed ? ' inst-auto__line--error' : ''}`} title={task.last_summary || task.description}>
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
  const [syncResults, setSyncResults] = useState<Record<number, Resultado>>({})
  // The instances with a test or a sync out from here; the refs guard against a second press before the state lands.
  const [testingIds, setTestingIds] = useState<ReadonlySet<number>>(() => new Set())
  const [syncingIds, setSyncingIds] = useState<ReadonlySet<number>>(() => new Set())
  const testsInFlight = useRef(new Set<number>())
  const syncsInFlight = useRef(new Set<number>())
  // The syncs of one instance the server goes on with, started here or found running (after coming back to the page),
  // each with the last read of the list asked for before it: only a later one can say how it ended.
  const followedSyncs = useRef(new Map<number, number>())
  const addTestBusy = useRef(false)
  const editTestBusy = useRef(false)
  // An add or a save out: its buttons say aria-disabled (focus stays on them) and these refs stop a second press.
  const addBusy = useRef(false)
  const saveBusy = useRef(false)
  const [aEliminar, setAEliminar] = useState<InstanceSafeResponse | null>(null)
  // The instance whose held titles are about to be removed, with the count the user is shown (and accepts) and which
  // ones it is, kept as they were when the dialog opened: the list can change behind it.
  const [removing, setRemoving] = useState<{ inst: InstanceSafeResponse } & AcceptedRemovals | null>(null)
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
  // The two scheduled tasks behind the page, and when the watch's view (`caidas`) was read.
  const [autoTasks, setAutoTasks] = useState<ScheduledTask[]>([])
  const [watchAt, setWatchAt] = useState<number | undefined>(undefined)
  // Said politely: which instance «N con error» opened (focus stays on the pill), or which one was deleted.
  const [announcement, setAnnouncement] = useState('')
  const base = useId()
  const panelId = `${base}-panel`
  const [pageRef, pageWidth] = useWidth()

  // Each read's number, and the newest one applied: a read that lands after a newer one was applied is dropped, and a
  // read that fails takes nothing back (an older one still pending may still apply).
  const loadSeq = useRef(0)
  const loadApplied = useRef(0)
  const healthSeq = useRef(0)
  const healthApplied = useRef(0)
  const tasksSeq = useRef(0)
  const tasksApplied = useRef(0)
  const settleSyncs = useCallback((list: InstanceSafeResponse[], seq: number) => {
    for (const [id, since] of [...followedSyncs.current]) {
      const inst = list.find(i => i.id === id)
      if (seq <= since || inst?.sync_run?.running) continue
      followedSyncs.current.delete(id)
      syncsInFlight.current.delete(id)
      setBusy(setSyncingIds, id, false)
      setSyncResults(p => ({ ...p, [id]: syncOutcome(inst) }))
    }
    for (const inst of list) {
      // One asked for here is followed from its own answer on (handleSync): a read before it may show an older run.
      if (!inst.sync_run?.running || syncsInFlight.current.has(inst.id) || followedSyncs.current.has(inst.id)) continue
      followedSyncs.current.set(inst.id, seq)
    }
  }, [])
  // Con `silencioso` no se vuelve a la pantalla de carga: solo se refrescan los datos (y la salud de cada instancia).
  const load = useCallback(async (silencioso = false): Promise<InstanceSafeResponse[] | null> => {
    const seq = ++loadSeq.current
    if (!silencioso) { setLoading(true); setError(null) }
    try {
      const list = await getInstances()
      // An older read that lands after a newer one doesn't take the list back (and its caller gets nothing).
      if (seq < loadApplied.current) return null
      loadApplied.current = seq
      setInstances(list)
      settleSyncs(list, seq)
      setError(null)
      setLoading(false)
      return list
    } catch {
      // Una recarga en segundo plano que falla deja la lista que ya había, sin tapar las tarjetas con un error. A first
      // read that fails says so unless a later one already brought the list.
      if (!silencioso && loadApplied.current < seq) {
        setError(t('Error al cargar las instancias'))
        setLoading(false)
      }
      return null
    }
  }, [settleSyncs])

  // Qué instancias no respondieron en la última mirada de la vigilancia. Sin vigilancia no se afirma nada (lista vacía).
  const cargarSalud = useCallback(async () => {
    const seq = ++healthSeq.current
    try {
      const caidasLeidas = (await getDashboardSummary()).instancias_caidas ?? []
      if (seq < healthApplied.current) return
      healthApplied.current = seq
      setCaidas(caidasLeidas)
      setWatchAt(Date.now())
    } catch { /* sin dato de salud: la tarjeta enseña solo lo que ya sabía */ }
  }, [])

  // The two tasks behind the page. Not needed to manage an instance: a read that fails leaves what was there.
  const loadAutomatic = useCallback(async () => {
    const seq = ++tasksSeq.current
    try {
      const tasks = await getScheduledTasks()
      if (seq < tasksApplied.current) return
      tasksApplied.current = seq
      setAutoTasks([WATCH_TASK, SYNC_TASK].map(k => tasks.find(x => x.task_key === k)).filter((x): x is ScheduledTask => !!x))
    } catch { /* keeps what it had */ }
  }, [])

  useEffect(() => { load() }, [load])
  // La vigilancia corre cada pocos minutos y avisa al terminar; entre avisos, una red de seguridad lenta. A sync started
  // anywhere else (another tab, the Panel) leaves its note too: `sync-terminada` brings it here.
  useRefrescoPorAvisos(['tarea-terminada', 'sync-terminada'], () => {
    void cargarSalud(); void load(true); void loadAutomatic()
  }, {
    cadaSinCanal: 60_000,
    cadaConCanal: 300_000,
  })
  useEffect(() => { void cargarSalud(); void loadAutomatic() }, [cargarSalud, loadAutomatic])

  // One health per instance, from the newest of the watch, its last sync and its last test (this page's own included).
  const healthById = new Map(instances.map(i => {
    const own = testResults[i.id]
    // Once the list brings the server's record of that test, it counts by the server's clock instead.
    const recorded = own?.serverBefore !== undefined && (i.last_test_at ?? null) !== own.serverBefore
    const pageTest = own?.at !== undefined && !recorded ? { ok: own.tono !== 'error', at: own.at, text: own.texto } : undefined
    return [i.id, instanceHealth(i, caidas, { watchAt, pageTest })] as const
  }))
  const healthOf = (inst: InstanceSafeResponse) => healthById.get(inst.id) ?? instanceHealth(inst, caidas, { watchAt })
  const failing = instances.filter(i => isFailing(healthById.get(i.id)))
  const selected = instances.find(i => i.id === picked) ?? failing[0] ?? instances[0]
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

  // The same text twice still changes the region (a trailing no-break space), so it is said again.
  function announce(text: string) {
    setAnnouncement(o => (o === text ? `${text}\u00a0` : text))
  }

  // «N con error» opens the next failing instance. Beside the panel focus stays on the pill and the page says which it
  // opened; on a narrow screen the panel opens under its row, far from the pill, so focus goes to that row (whose name
  // says which).
  function openNextFailing() {
    if (failing.length === 0) return
    const at = instances.findIndex(i => i.id === openId)
    const next = failing.find(i => instances.indexOf(i) > at) ?? failing[0]
    open(next.id)
    if (!stacked) announce(t('Abierta: {name}', { name: next.name }))
    requestAnimationFrame(() => {
      document.querySelector(`[data-instance-row="${next.id}"]`)?.scrollIntoView?.({ block: 'nearest' })
      if (stacked) document.querySelector<HTMLElement>(`[data-instance="${next.id}"]`)?.focus()
    })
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
      const row = typeof creada === 'number' ? document.querySelector<HTMLElement>(`[data-instance="${creada}"]`) : null
      const fallback = botonAnadir.current ?? document.querySelector<HTMLElement>('[data-add-instance]')
      ;(row ?? (origen?.isConnected ? origen : fallback))?.focus()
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
    if (addBusy.current) return
    setAddError(null)
    const errores = validar(form, true)
    setAddErrores(errores)
    if (Object.keys(errores).length > 0) { enfocarPrimerError('#inst-nueva'); return }
    addBusy.current = true
    setAdding(true)
    const before = new Set(instances.map(i => i.id))
    const newName = form.name.trim()
    try {
      await addInstance({
        type: form.type, name: form.name.trim(), url: form.url.trim(), api_key: altaCarpeta ? '' : form.api_key.trim(),
        is_4k: !altaCarpeta && form.is_4k,
        is_anime: !altaCarpeta && form.is_anime,
      })
      setForm(defaultForm())
      // A read started meanwhile wins over this one: then read once more, so the list on screen has the new instance.
      const list = (await load(true)) ?? (await load(true))
      // The new instance opens in the panel, and its row takes the focus: names are unique, so another tab's addition
      // can't be taken for it.
      const added = list?.find(i => !before.has(i.id) && i.name === newName)
      if (added) open(added.id)
      cerrarAlta(added?.id ?? null)
      void cargarSalud()
    } catch (err) {
      setAddError(err instanceof ApiClientError ? err.message : t('Error al añadir instancia'))
    } finally {
      addBusy.current = false
      setAdding(false)
    }
  }

  async function handleAddTest() {
    if (addTestBusy.current) return
    if (!form.url.trim() || !form.api_key.trim()) {
      setAddTestResult({ ok: false, service: form.type, status: 'not_configured', message: t('Introduce URL y API key antes de probar') })
      return
    }
    addTestBusy.current = true
    setAddTesting(true)
    setAddTestResult(null)
    try {
      const r = await testArrConnection({ kind: form.type, base_url: form.url.trim(), api_key: form.api_key.trim() })
      setAddTestResult(r)
    } catch {
      setAddTestResult({ ok: false, service: form.type, status: 'connection_error', message: t('Error al contactar con el servidor') })
    } finally {
      addTestBusy.current = false
      setAddTesting(false)
    }
  }

  async function handleTest(inst: InstanceSafeResponse) {
    if (testsInFlight.current.has(inst.id)) return
    testsInFlight.current.add(inst.id)
    pin(inst.id)
    setBusy(setTestingIds, inst.id, true)
    setTestResults(p => ({ ...p, [inst.id]: { tono: 'neutro', texto: t('Probando…') } }))
    const serverBefore = inst.last_test_at ?? null
    try {
      const res = await testInstance(inst.id)
      const extra = res.username ? ` (${res.username})` : ''
      const carpeta = inst.type === 'carpeta'
      const at = Date.now()
      setTestResults(p => ({
        ...p,
        [inst.id]: res.ok && carpeta && res.warning
          ? { tono: 'aviso', texto: `${res.message || t('Se puede leer')}. ${res.warning}.`, at, serverBefore }
          : res.ok
          ? { tono: 'ok', texto: carpeta ? res.message || t('Se puede leer') : t('Responde: v{version}{extra}', { version: res.version ?? '?', extra }), at, serverBefore }
          : { tono: 'error', texto: carpeta ? res.error ?? t('No se puede leer') : t('No responde: {error}', { error: res.error ?? t('error desconocido') }), at, serverBefore },
      }))
      void load(true)
    } catch {
      // The server couldn't be asked: that says nothing about the instance, so it doesn't count towards its health.
      setTestResults(p => ({ ...p, [inst.id]: { tono: 'error', texto: t('No se pudo contactar con el servidor') } }))
    } finally {
      testsInFlight.current.delete(inst.id)
      setBusy(setTestingIds, inst.id, false)
    }
  }

  async function handleSync(inst: InstanceSafeResponse, accepted?: AcceptedRemovals) {
    const id = inst.id
    const carpeta = inst.type === 'carpeta'
    if (syncsInFlight.current.has(id)) return
    syncsInFlight.current.add(id)
    followedSyncs.current.delete(id)
    pin(id)
    setBusy(setSyncingIds, id, true)
    setSyncResults(p => ({ ...p, [id]: { tono: 'neutro', texto: carpeta ? t('Escaneando…') : t('Sincronizando…') } }))
    try {
      // It goes on in the server and may take minutes: `load` says how it ended, now or on `sync-terminada`.
      await syncInstance(id, accepted)
      followedSyncs.current.set(id, loadSeq.current)
    } catch (e: unknown) {
      setSyncResults(p => ({ ...p, [id]: { tono: 'error', texto: e instanceof Error && e.message ? e.message : t('Error de sincronización') } }))
      syncsInFlight.current.delete(id)
      setBusy(setSyncingIds, id, false)
    }
    // Its title count and last sync come with the list.
    void load(true)
  }

  // Returns the failure reason for the dialog to show; after a delete, focus goes to the row opened instead (or the add button).
  function removeHeld() {
    if (!removing) return
    const { inst, held, heldSet } = removing
    setRemoving(null)
    void handleSync(inst, { held, heldSet })
    // The button that asked goes away once they are removed: the focus goes to «Sincronizar», which says it runs.
    requestAnimationFrame(() => document.querySelector<HTMLElement>(`[data-sync="${inst.id}"]`)?.focus())
  }

  async function eliminar(inst: InstanceSafeResponse): Promise<string | null> {
    try {
      await deleteInstance(inst.id)
      setAEliminar(null)
      if (picked === inst.id) setPicked(null)
      announce(t('Eliminada: {name}', { name: inst.name }))
      await load(true)
      void cargarSalud()
      requestAnimationFrame(() => {
        (document.querySelector<HTMLElement>('.inst-row__select[tabindex="0"]')
          ?? document.querySelector<HTMLElement>('[data-add-instance]'))?.focus()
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
    if (!editForm || saveBusy.current) return
    setEditError(null)
    const errores = validar({ ...editForm, type: inst.type }, false)
    setEditErrores(errores)
    if (Object.keys(errores).length > 0) { enfocarPrimerError('.inst-edicion'); return }
    saveBusy.current = true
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
      // Another instance may have been opened meanwhile: the failed edit's panel comes back so its error is seen.
      open(inst.id)
    } finally {
      saveBusy.current = false
      setEditSaving(false)
    }
  }

  async function handleEditTest(inst: InstanceSafeResponse) {
    if (!editForm || editTestBusy.current) return
    editTestBusy.current = true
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
      editTestBusy.current = false
      setEditTesting(false)
    }
  }

  // Escape closes an open add or edit form, as its «Cancelar» would.
  function onAddKeyDown(e: KeyboardEvent<HTMLDivElement>) {
    if (e.key === 'Escape' && !adding) { e.stopPropagation(); cerrarAlta() }
  }
  function onEditKeyDown(e: KeyboardEvent<HTMLDivElement>) {
    if (e.key === 'Escape' && !editSaving) { e.stopPropagation(); cancelEdit() }
  }

  const addFormNode = showAdd && (
    <div className="card inst-nueva" id="inst-nueva" onKeyDown={onAddKeyDown}>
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
          {/* aria-disabled, not disabled, while it adds: focus stays here, and here when it fails (the alert above says why). */}
          <button type="submit" className="btn btn-primary btn-sm" aria-disabled={adding || undefined}>
            {adding ? (altaCarpeta ? t('Comprobando carpeta…') : t('Probando conexión…')) : t('Añadir')}
          </button>
          {/* Una carpeta se comprueba al añadirla: no hay prueba de una ruta sin guardar. */}
          {!altaCarpeta && (
            <button type="button" className="btn btn-secondary btn-sm" onClick={handleAddTest} aria-disabled={addTesting || undefined}>
              {addTesting ? t('Probando…') : t('Probar conexión')}
            </button>
          )}
          <button type="button" className="btn btn-secondary btn-sm" aria-disabled={adding || undefined}
            onClick={() => { if (!addBusy.current) cerrarAlta() }}>{t('Cancelar')}</button>
          <ResultadoPrueba resultado={addTestResult} />
        </div>
      </form>
    </div>
  )

  const editFormFor = (inst: InstanceSafeResponse) => {
    if (editingId !== inst.id || !editForm) return null
    const esCarpeta = inst.type === 'carpeta'
    return (
      <div className="inst-edicion" id={`inst-edicion-${inst.id}`} onKeyDown={onEditKeyDown}>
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
          {/* aria-disabled while it saves, so focus stays here (and here when it fails), and Escape still closes the form. */}
          <button type="button" className="btn btn-primary btn-sm" onClick={() => handleUpdate(inst)} aria-disabled={editSaving || undefined}>
            {editSaving ? t('Guardando…') : t('Guardar cambios')}
          </button>
          {/* La ruta se comprueba al guardar, y luego con «Comprobar carpeta» en el panel. */}
          {!esCarpeta && (
            <button type="button" className="btn btn-secondary btn-sm" onClick={() => handleEditTest(inst)} aria-disabled={editTesting || undefined}>
              {editTesting ? t('Probando…') : t('Probar conexión')}
            </button>
          )}
          <button type="button" className="btn btn-secondary btn-sm" aria-disabled={editSaving || undefined}
            onClick={() => { if (!saveBusy.current) cancelEdit() }}>{t('Cancelar')}</button>
          <ResultadoPrueba resultado={editTestResult} />
        </div>
      </div>
    )
  }

  const panelFor = (inst: InstanceSafeResponse) => (
    <InstancePanel key={inst.id} inst={inst} health={healthOf(inst)} test={testResults[inst.id]}
      syncResult={syncResults[inst.id]} stacked={stacked} panelId={panelId} testing={testingIds.has(inst.id)}
      syncing={syncingIds.has(inst.id) || !!inst.sync_run?.running} editLocked={editingId !== null && editingId !== inst.id}
      onTest={() => handleTest(inst)} onSync={() => handleSync(inst)}
      onRemoveHeld={() => setRemoving({ inst, held: inst.last_sync?.held ?? 0, heldSet: inst.last_sync?.held_set ?? null })}
      onEdit={() => startEdit(inst)} onDelete={() => setAEliminar(inst)} onFocusInside={() => pin(inst.id)} editForm={editFormFor(inst)} />
  )

  const besideList = !stacked && instances.length > 0
  const empty = !loading && !error && instances.length === 0
  // Beside the list, the panel's column stays in view as the page scrolls; under it go the automatic checks on a wide
  // page or beside a long list, else they go under the list.
  const checksUnderPanel = besideList && (pageWidth >= CHECKS_UNDER_PANEL_WIDTH || instances.length >= LONG_LIST)
  const checks = <AutomaticChecks tasks={autoTasks} onNavigate={onNavigate} />

  return (
    <div data-tour="instances-content" className="inst-pagina" ref={pageRef}>
      <div className="page-header">
        <div>
          <h1 className="page-title">{t('Instancias')}</h1>
          <div className="page-subtitle">{t('Gestiona tus instancias Radarr y Sonarr y tus carpetas manuales')}</div>
        </div>
        <div className="inst-cabecera-acciones">
          <p className="inst-resumen" role="status">
            {failing.length > 0 && (
              <button type="button" className="inst-estado inst-estado--error inst-resumen__next"
                title={t('Abre la siguiente instancia con error')} onClick={openNextFailing}>
                <span className="inst-estado__punto" aria-hidden />
                {failing.length === 1 ? t('1 con error') : t('{n} con error', { n: failing.length })}
              </button>
            )}
          </p>
          <span className="solo-lector" role="status">{announcement}</span>
          {/* Siempre dice lo mismo: con el formulario abierto se desactiva, y «Cancelar» está junto a «Añadir». Con una
              edición abierta, también: el principal de la vista es entonces «Guardar cambios». While the empty state
              shows, its own button is the one action. */}
          {!empty && (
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
          )}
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
          action={
            <button className="btn btn-primary btn-sm" data-add-instance aria-expanded={showAdd} aria-controls="inst-nueva"
              onClick={abrirAlta} disabled={showAdd}>
              {t('+ Añadir instancia')}
            </button>
          }
        />
      ) : (
        // In the DOM: the list, the open instance's panel, then the automatic checks (under the list, or in the panel's
        // column under it).
        <div className={`inst-view${stacked ? ' inst-view--stacked' : ''}${checksUnderPanel ? ' inst-view--checks-under-panel' : ''}`}>
          <div className="inst-view__list">
            <ul className={`inst-lista placeholder-card inst-list${instances.length >= LONG_LIST ? ' inst-list--long' : ''}`} aria-label={t('Instancias')}
              aria-describedby={`${base}-keys`} onKeyDown={onListKeyDown}>
              {instances.map(inst => (
                <InstanceRow key={inst.id} inst={inst} health={healthOf(inst)} test={testResults[inst.id]}
                  syncResult={syncResults[inst.id]} selected={inst.id === openId} stacked={stacked} active={inst.id === activeId}
                  editing={editingId === inst.id && inst.id !== openId} panelId={panelId}
                  onSelect={() => choose(inst.id)} onFocusRow={() => setFocusedId(inst.id)}>
                  {stacked && inst.id === openId && panelFor(inst)}
                </InstanceRow>
              ))}
            </ul>
            <span id={`${base}-keys`} hidden>
              {stacked ? t('Las flechas arriba y abajo recorren las instancias.') : t('Las flechas arriba y abajo recorren las instancias y abren la que eligen.')}
            </span>
          </div>
          {besideList && (
            <div className="inst-view__main">
              {addFormNode}
              {selected && panelFor(selected)}
              {checksUnderPanel && checks}
            </div>
          )}
          {!checksUnderPanel && checks}
        </div>
      )}

      {aEliminar && (
        <ConfirmarEliminar instancia={aEliminar} onCancelar={() => setAEliminar(null)} onConfirmar={() => eliminar(aEliminar)} />
      )}
      {removing && (
        <ConfirmRemoveHeld instance={removing.inst} held={removing.held} onCancel={() => setRemoving(null)} onConfirm={removeHeld} />
      )}
    </div>
  )
}
