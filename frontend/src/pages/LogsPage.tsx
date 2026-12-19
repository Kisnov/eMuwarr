import { memo, useState, useEffect, useCallback, useMemo, useRef } from 'react'
import { getLogs, getNivelDeRegistro, ponerDebug, type LogEntry } from '../api/logs'
import { EmptyState } from '../components/EmptyState'
import { useSeccionVisible } from '../context/SeccionVisible'
import { IconoDocumento } from '../components/Iconos'
import {
  clavesDeLineas, reutilizarLineas, sumarLineasNuevas, textoDeLinea, trocearPorBusqueda, diaDeLinea, horaDeLinea,
} from '../utils/logs'
import { locale, t } from '../i18n'
import { copiarTexto } from '../utils/portapapeles'

// The minimum level, as one segmented control: what is asked when looking at the log is «what went wrong», so warnings
// and errors are one click away. DEBUG and CRITICAL need no option of their own: «Todo» shows DEBUG lines when they are
// recorded, and «Errores» includes CRITICAL.
const LEVEL_OPTIONS: { value: string; label: string; title: string }[] = [
  { value: '', label: t('Todo'), title: t('Todas las líneas, también las de DEBUG') },
  { value: 'INFO', label: t('Sin DEBUG'), title: t('INFO, avisos y errores') },
  { value: 'WARNING', label: t('Avisos y errores'), title: t('WARNING, ERROR y CRITICAL') },
  { value: 'ERROR', label: t('Errores'), title: t('ERROR y CRITICAL') },
]
// The app's own loggers all start with this: the column shows the rest, the tooltip the whole name.
const APP_LOGGER_PREFIX = 'emuwarez.'
const NIVEL_CLASE: Record<string, string> = {
  DEBUG: 'debug', INFO: 'info', WARNING: 'warning', ERROR: 'error', CRITICAL: 'critical',
}
// From this container width the opened line goes to a side panel instead of expanding inside the list.
const PANEL_MIN_WIDTH_PX = 1500
// Summary rows: each one applies that minimum level (CRITICAL counts with ERROR, as «Errores» includes it).
const SUMMARY_LEVELS: { name: string; filter: string }[] = [
  { name: 'ERROR', filter: 'ERROR' }, { name: 'WARNING', filter: 'WARNING' },
  { name: 'INFO', filter: 'INFO' }, { name: 'DEBUG', filter: '' },
]
const SUMMARY_ERROR_COUNT = 5
const PANEL_ID = 'lg-panel'
const isError = (nivel: string) => nivel === 'ERROR' || nivel === 'CRITICAL'
function shortOrigin(logger: string): string {
  return logger.startsWith(APP_LOGGER_PREFIX) ? logger.slice(APP_LOGGER_PREFIX.length) : logger
}
// Cuánto dura el «Copiado» antes de volver a «Copiar».
const AVISO_COPIADO_MS = 1800
// Cuántas líneas se piden y se guardan.
const LIMITE_LINEAS = 1000

// Una línea del registro. Memoizada: con mil líneas, repintarlas todas cada 3 segundos para dejarlas igual era lo que
// más costaba de esta pantalla. Con la línea abierta el mensaje se parte en varias líneas; cerrada, se recorta.
// Solo una línea (`enfocable`) está en el orden del tabulador: con mil líneas y su botón de copiar eran dos mil paradas
// antes de salir de la lista. Dentro, las flechas mueven el foco y la tecla C copia la línea.
const Linea = memo(function Linea({ linea, id, abierta, selected, withPanel, enfocable, busqueda, onAlternar, onCopiar, onEnfocar }: {
  linea: LogEntry
  id: string
  abierta: boolean
  /** Wide layout: this line is the one shown in the side panel (the row itself stays on one line). */
  selected: boolean
  /** The side panel exists (wide layout): rows point at it. */
  withPanel: boolean
  enfocable: boolean
  busqueda: string
  onAlternar: (id: string) => void
  onCopiar: (linea: LogEntry) => void
  onEnfocar: (id: string) => void
}) {
  const nivel = NIVEL_CLASE[linea.level] ?? 'otro'
  return (
    <div className={`lg-linea lg-linea--${nivel}${abierta ? ' lg-linea--abierta' : ''}${selected ? ' lg-linea--seleccionada' : ''}`}>
      <button
        type="button"
        className="lg-linea__cuerpo"
        data-linea={id}
        tabIndex={enfocable ? 0 : -1}
        aria-expanded={abierta || selected}
        aria-controls={withPanel ? PANEL_ID : undefined}
        aria-keyshortcuts="C"
        onClick={() => onAlternar(id)}
        onFocus={() => onEnfocar(id)}
        title={abierta || selected ? t('Recoger la línea') : t('Ver la línea entera')}
      >
        <span className="lg-hora" title={linea.time}>{horaDeLinea(linea)}</span>
        <span className="lg-nivel">{linea.level}</span>
        <span className="lg-origen" title={linea.logger}>
          {shortOrigin(linea.logger)}
        </span>
        <span className="lg-mensaje">
          {trocearPorBusqueda(linea.message, busqueda).map((x, i) =>
            x.coincide ? <mark key={i} className="lg-coincidencia">{x.texto}</mark> : x.texto)}
        </span>
      </button>
      <button type="button" className="lg-copiar" tabIndex={-1} onClick={() => onCopiar(linea)} aria-label={t('Copiar la línea de las {time}', { time: horaDeLinea(linea) })} title={t('Copiar la línea')}>
        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" aria-hidden>
          <rect x="9" y="9" width="11" height="11" rx="2" /><path d="M5 15V6a2 2 0 0 1 2-2h9" />
        </svg>
      </button>
    </div>
  )
})

export function LogsPage() {
  const [items, setItems] = useState<LogEntry[]>([])
  // Las líneas que se ven ahora mismo, para que una lectura se sume a ellas sin depender del momento del repintado.
  const itemsRef = useRef<LogEntry[]>(items)
  itemsRef.current = items
  const listaRef = useRef<HTMLDivElement>(null)
  // Si el foco estaba en una línea de la lista justo antes de aplicar un refresco (lo mira `load`).
  const focoEnLista = useRef(false)
  const [level, setLevel] = useState('')
  const [search, setSearch] = useState('')
  // Lo buscado que ya se pidió al servidor: es lo que se resalta, para no repintar las líneas con cada tecla.
  const [buscado, setBuscado] = useState('')
  const [auto, setAuto] = useState(true)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [abiertas, setAbiertas] = useState<ReadonlySet<string>>(new Set())
  const [todasAbiertas, setTodasAbiertas] = useState(false)
  const [copiado, setCopiado] = useState<string | null>(null)
  // Wide layout: the line shown in the side panel, and whether it came from the summary (then it is scrolled into view).
  const [selected, setSelected] = useState<string | null>(null)
  const [wide, setWide] = useState(false)
  const pageRef = useRef<HTMLDivElement>(null)
  // A line to scroll into view once it is open (from the summary or the narrow strip).
  const [jumpTo, setJumpTo] = useState<string | null>(null)
  // La línea que entra en el orden del tabulador (la última enfocada; al principio, la primera).
  const [activa, setActiva] = useState<string | null>(null)
  const searchRef = useRef(search)
  searchRef.current = search
  // Hay una carga sin acabar: el refresco automático no lanza otra encima (con búsqueda son 1000 líneas con LIKE).
  const enCurso = useRef(false)
  const avisoCopiado = useRef<number | null>(null)

  // Solo cuenta la última petición: cambiar el nivel con una en vuelo no deja las líneas del nivel anterior.
  const ultimaCarga = useRef(0)
  // Con qué filtros se leyó la lista que se ve y cuál es su línea más nueva: el refresco automático pide solo lo
  // posterior (`since`) con esos mismos filtros, no los que se estén tecleando.
  const lectura = useRef<{ level: string; search: string; desde: number } | null>(null)
  // `completa`: leer la lista entera con los filtros de ahora. Sin ella (refresco automático) se pide solo lo nuevo, y si
  // aún no hay una lectura de partida se hace completa.
  const load = useCallback(async (completa = true) => {
    const esta = ++ultimaCarga.current
    enCurso.current = true
    if (completa) lectura.current = null
    try {
      const previa = completa ? null : lectura.current
      const filtros = previa ?? { level, search: searchRef.current.trim() }
      const r = await getLogs({
        limit: LIMITE_LINEAS,
        level: filtros.level || undefined,
        search: filtros.search || undefined,
        since: previa?.desde,
      })
      if (esta !== ultimaCarga.current) return
      // Si no ha entrado nada, se deja la lista como está: no se repintan mil filas para nada. Si ha entrado algo, las
      // que ya estaban conservan su objeto y solo se pintan las nuevas.
      focoEnLista.current = !!listaRef.current?.contains(document.activeElement)
      // Un `truncated` es que han entrado más de las que caben: lo recibido es la lista entera, no un añadido.
      const soloNuevas = previa !== null && !r.truncated
      const sig = soloNuevas
        ? sumarLineasNuevas(itemsRef.current, r.items, LIMITE_LINEAS)
        : reutilizarLineas(itemsRef.current, r.items)
      const masNueva = sig[0]?.seq
      lectura.current = masNueva === undefined ? null : { ...filtros, desde: masNueva }
      setItems(sig)
      setError(null)
    } catch {
      if (esta === ultimaCarga.current) setError(t('No se pudieron cargar los logs'))
    } finally {
      if (esta === ultimaCarga.current) {
        enCurso.current = false
        setLoading(false)
      }
    }
  }, [level])

  useEffect(() => { load() }, [load])

  // Buscar al dejar de teclear, sin esperar al siguiente refresco ni a pulsar Intro.
  const primeraBusqueda = useRef(true)
  useEffect(() => {
    if (primeraBusqueda.current) { primeraBusqueda.current = false; return }
    const id = window.setTimeout(() => { setBuscado(search); void load() }, 350)
    return () => window.clearTimeout(id)
  }, [search, load])

  // Auto-refresh every 3s while enabled.
  // El auto-refresco viene encendido, y la sección se queda montada al cambiar
  // de pestaña: sin la condición de que se vea, montarla una vez dejaba una
  // petición cada 3 segundos para siempre, mirara nadie o no.
  const logsALaVista = useSeccionVisible()
  useEffect(() => {
    if (!auto || !logsALaVista) return
    const id = setInterval(() => { if (!enCurso.current) void load(false) }, 3000)
    return () => clearInterval(id)
  }, [auto, load, logsALaVista])

  // Side panel only when the page itself is wide enough (the sidebar and window size both count).
  useEffect(() => {
    const el = pageRef.current
    if (!el || typeof ResizeObserver === 'undefined') return
    const ro = new ResizeObserver(([e]) => setWide(e.contentRect.width >= PANEL_MIN_WIDTH_PX))
    ro.observe(el)
    return () => ro.disconnect()
  }, [])

  useEffect(() => () => { if (avisoCopiado.current) window.clearTimeout(avisoCopiado.current) }, [])

  const wideRef = useRef(wide)
  wideRef.current = wide
  const claves = useMemo(() => clavesDeLineas(items), [items])

  const alternar = useCallback((id: string) => {
    if (wideRef.current) { setSelected(prev => (prev === id ? null : id)); return }
    setAbiertas(prev => {
      const sig = new Set(prev)
      if (sig.has(id)) sig.delete(id)
      else sig.add(id)
      return sig
    })
  }, [])

  const rowOf = useCallback((id: string) =>
    [...(listaRef.current?.querySelectorAll<HTMLButtonElement>('.lg-linea__cuerpo') ?? [])].find(b => b.dataset.linea === id), [])

  // Opens that line (side panel or inline, by layout) and scrolls to it.
  const openLine = useCallback((id: string) => {
    if (wideRef.current) setSelected(id)
    else setAbiertas(prev => (prev.has(id) ? prev : new Set(prev).add(id)))
    setJumpTo(id)
  }, [])
  // The opened line sits at the top of the side panel: bring a scrolled panel back up to show it.
  const panelRef = useRef<HTMLElement>(null)
  useEffect(() => {
    if (selected !== null) panelRef.current?.scrollTo?.({ top: 0 })
  }, [selected])
  useEffect(() => {
    if (jumpTo === null) return
    rowOf(jumpTo)?.scrollIntoView?.({ block: 'nearest' })
    setJumpTo(null)
  }, [jumpTo, rowOf])

  // Closes the side panel and gives the focus back to the row that was open.
  const selectedRef = useRef(selected)
  selectedRef.current = selected
  const closeSelection = useCallback(() => {
    const prev = selectedRef.current
    setSelected(null)
    if (prev !== null) window.setTimeout(() => rowOf(prev)?.focus(), 0)
  }, [rowOf])

  const copiar = useCallback(async (texto: string, que: string) => {
    // On plain http (the usual LAN install) `navigator.clipboard` doesn't exist: the helper falls back to execCommand.
    const ok = await copiarTexto(texto)
    setCopiado(ok ? que : 'error')
    if (avisoCopiado.current) window.clearTimeout(avisoCopiado.current)
    // The «copy it by hand» notice stays until the next attempt; only «Copiado» goes back on its own.
    avisoCopiado.current = ok ? window.setTimeout(() => setCopiado(null), AVISO_COPIADO_MS) : null
  }, [])

  // Estable entre repintados para no invalidar el memo de las líneas.
  const copiarLinea = useCallback((l: LogEntry) => { void copiar(textoDeLinea(l), 'linea') }, [copiar])

  const enfocable = activa !== null && claves.includes(activa) ? activa : claves[0]

  // Si un refresco se lleva la línea que tenía el foco (deja de estar entre las más recientes), el foco cae al body:
  // vuelve a la lista, a la línea que ahora entra con Tab. Solo si el foco estaba en la lista al refrescar.
  useEffect(() => {
    if (activa === null || claves.includes(activa) || !focoEnLista.current) return
    focoEnLista.current = false
    if (document.activeElement && document.activeElement !== document.body) return
    listaRef.current?.querySelector<HTMLButtonElement>('.lg-linea__cuerpo[tabindex="0"]')?.focus()
  }, [activa, claves])

  // Flechas, Inicio y Fin entre las líneas; C copia la enfocada.
  function alTeclearLista(e: React.KeyboardEvent<HTMLDivElement>) {
    if (e.key === 'Escape' && wideRef.current && selected !== null) { e.preventDefault(); closeSelection(); return }
    const actual = (e.target as HTMLElement).closest<HTMLButtonElement>('.lg-linea__cuerpo')
    if (!actual || e.altKey || e.ctrlKey || e.metaKey) return
    if (e.key === 'c' || e.key === 'C') {
      const i = claves.indexOf(actual.dataset.linea ?? '')
      if (i >= 0) { e.preventDefault(); copiarLinea(items[i]) }
      return
    }
    const lineas = [...e.currentTarget.querySelectorAll<HTMLButtonElement>('.lg-linea__cuerpo')]
    const i = lineas.indexOf(actual)
    const destino = e.key === 'ArrowDown' ? i + 1 : e.key === 'ArrowUp' ? i - 1
      : e.key === 'Home' ? 0 : e.key === 'End' ? lineas.length - 1 : null
    if (destino === null || destino < 0 || destino >= lineas.length) return
    e.preventDefault()
    lineas[destino].focus()
    // With a line open in the panel, the panel follows the arrows.
    if (wideRef.current && selected !== null && lineas[destino].dataset.linea) setSelected(lineas[destino].dataset.linea)
  }

  // A line that a filter or a refresh took away closes the panel: it must not come back open by itself later.
  useEffect(() => {
    if (selected !== null && !claves.includes(selected)) setSelected(null)
  }, [selected, claves])
  const selectedIndex = wide && selected !== null ? claves.indexOf(selected) : -1
  const selectedLine = selectedIndex >= 0 ? items[selectedIndex] : null
  const summary = useMemo(() => {
    const levels: Record<string, number> = {}
    const errors: { id: string; linea: LogEntry }[] = []
    let warnings = 0
    let errorTotal = 0
    items.forEach((l, i) => {
      const n = isError(l.level) ? 'ERROR' : l.level
      levels[n] = (levels[n] ?? 0) + 1
      if (isError(l.level)) {
        errorTotal++
        if (errors.length < SUMMARY_ERROR_COUNT) errors.push({ id: claves[i], linea: l })
      } else if (l.level === 'WARNING') warnings++
    })
    return { levels, errors, warnings, errorTotal }
  }, [items, claves])
  const showStrip = !wide && !loading && (summary.errorTotal > 0 || summary.warnings > 0)

  const hayFiltros = level !== '' || search.trim() !== ''
  function quitarFiltros() { setLevel(''); setSearch(''); setBuscado('') }

  // Las líneas con una cabecera cuando cambia el día (la lista va de lo más nuevo a lo más viejo).
  const filas = useMemo(() => {
    const out: ({ tipo: 'dia'; dia: string } | { tipo: 'linea'; linea: LogEntry; id: string })[] = []
    let dia: string | null = null
    items.forEach((linea, i) => {
      const d = diaDeLinea(linea)
      if (d && d !== dia) { out.push({ tipo: 'dia', dia: d }); dia = d }
      out.push({ tipo: 'linea', linea, id: claves[i] })
    })
    return out
  }, [items, claves])

  return (
    <div data-tour="logs-content" className="lg-pagina" ref={pageRef}>
      <div className="page-header lg-cabecera">
        <div>
          <h1 className="page-title">Logs</h1>
          <div className="page-subtitle">{t('Todo lo que hace la aplicación (peticiones HTTP, sincronizaciones, subidas, errores…)')}</div>
        </div>
        <NivelDebug />
      </div>

      <div className="lg-barra" role="search">
        <div className="lg-buscar">
          <input
            type="search"
            className="form-input"
            placeholder={t('Buscar en los logs…')}
            aria-label={t('Buscar en los logs')}
            value={search}
            onChange={e => setSearch(e.target.value)}
            onKeyDown={e => { if (e.key === 'Enter') { setBuscado(search); void load() } }}
            autoComplete="off"
            spellCheck={false}
          />
        </div>
        <div className="segmented segmented-text lg-niveles" role="group" aria-label={t('Nivel mínimo')}>
          {LEVEL_OPTIONS.map(o => (
            <button key={o.value} type="button" className="segmented-option" aria-pressed={level === o.value}
              title={o.title} onClick={() => setLevel(o.value)}>
              {o.label}
            </button>
          ))}
        </div>
        <button className="btn btn-secondary btn-sm" onClick={() => void load()}>{t('Refrescar')}</button>
        <label className="checkbox-label lg-auto">
          <input type="checkbox" checked={auto} onChange={e => setAuto(e.target.checked)} /> {t('Auto (3s)')}
        </label>
        <label className="checkbox-label lg-auto">
          <input type="checkbox" checked={todasAbiertas} onChange={e => { setTodasAbiertas(e.target.checked); setAbiertas(new Set()) }} /> {t('Líneas enteras')}
        </label>
        <div className="lg-barra__fin">
          <span className="lg-contador" role="status">
            {copiado === 'linea' ? t('Línea copiada') : items.length === 1 ? t('1 línea') : t('{n} líneas', { n: items.length })}
          </span>
          <button
            className="btn btn-secondary btn-sm"
            onClick={() => copiar(items.map(textoDeLinea).join('\n'), 'todas')}
            disabled={items.length === 0}
          >
            {copiado === 'todas' ? t('Copiado') : t('Copiar todo')}
          </button>
        </div>
      </div>
      {copiado === 'error' && (
        <p className="lg-aviso-copia" role="alert">{t('No se pudo copiar: selecciona el texto y cópialo a mano.')}</p>
      )}

      {showStrip && (
        <div className="lg-tira" role="group" aria-label={t('Errores y avisos de las líneas cargadas')}>
          <button type="button" className="lg-tira__boton lg-tira__boton--error" aria-pressed={level === 'ERROR'}
            title={t('Solo desde este nivel')} onClick={() => setLevel('ERROR')}>
            {summary.errorTotal === 1 ? t('1 error') : t('{n} errores', { n: summary.errorTotal })}
          </button>
          <button type="button" className="lg-tira__boton lg-tira__boton--aviso" aria-pressed={level === 'WARNING'}
            title={t('Solo desde este nivel')} onClick={() => setLevel('WARNING')}>
            {summary.warnings === 1 ? t('1 aviso') : t('{n} avisos', { n: summary.warnings })}
          </button>
          {summary.errors[0] && (
            <button type="button" className="lg-tira__boton lg-tira__ultimo" onClick={() => openLine(summary.errors[0].id)}>
              {t('Último error a las {time}', { time: horaDeLinea(summary.errors[0].linea) })}
            </button>
          )}
        </div>
      )}

      <div className={`lg-cuerpo${wide && !loading && items.length > 0 ? ' lg-cuerpo--ancho' : ''}`}>
      <div className="activity-section lg-caja">
        {loading ? (
          <div className="lg-aviso">{t('Cargando…')}</div>
        ) : error && items.length === 0 ? (
          <div className="lg-aviso lg-aviso--error" role="alert">
            {error}{' '}
            <button className="btn btn-secondary btn-sm" onClick={() => { setLoading(true); void load() }}>{t('Reintentar')}</button>
          </div>
        ) : items.length === 0 ? (
          <EmptyState
            icon={<IconoDocumento />}
            title={hayFiltros ? t('Ninguna línea coincide') : t('Sin logs')}
            body={hayFiltros ? t('Prueba con otra búsqueda o con un nivel más bajo.') : t('Todavía no hay entradas en el registro.')}
            action={hayFiltros ? <button className="btn btn-secondary btn-sm" onClick={quitarFiltros}>{t('Quitar filtros')}</button> : undefined}
          />
        ) : (
          <div ref={listaRef} className="lg-lista" role="region" aria-label={t('Líneas del registro (flechas para moverse, C copia la línea)')} onKeyDown={alTeclearLista}>
            {error && <div className="lg-aviso lg-aviso--error" role="alert">{t('{error}: se enseña la última lectura.', { error })}</div>}
            {filas.map(f => f.tipo === 'dia'
              ? <div key={`dia-${f.dia}`} className="lg-dia">{f.dia}</div>
              : <Linea
                  key={f.id}
                  id={f.id}
                  linea={f.linea}
                  abierta={todasAbiertas || (!wide && abiertas.has(f.id))}
                  selected={wide && f.id === selected}
                  withPanel={wide}
                  enfocable={f.id === enfocable}
                  busqueda={buscado}
                  onAlternar={alternar}
                  onCopiar={copiarLinea}
                  onEnfocar={setActiva}
                />)}
          </div>
        )}
      </div>
      {wide && !loading && items.length > 0 && (
        <aside ref={panelRef} id={PANEL_ID} className="activity-section lg-panel" aria-label={t('Detalle del registro')}
          onKeyDown={e => { if (e.key === 'Escape' && selected !== null) { e.preventDefault(); closeSelection() } }}>
          <div className="lg-detalle-region" aria-live="polite">
            {selectedLine && (
              <LinePanel
                linea={selectedLine}
                busqueda={buscado}
                copiado={copiado === 'linea'}
                onCopiar={copiarLinea}
                onClose={closeSelection}
              />
            )}
          </div>
          <SummaryPanel
            summary={summary}
            total={items.length}
            level={level}
            lineOpen={selectedLine !== null}
            onLevel={setLevel}
            onOpen={openLine}
          />
        </aside>
      )}
      </div>
    </div>
  )
}

function LinePanel({ linea, busqueda, copiado, onCopiar, onClose }: {
  linea: LogEntry
  busqueda: string
  copiado: boolean
  onCopiar: (l: LogEntry) => void
  onClose: () => void
}) {
  const nivel = NIVEL_CLASE[linea.level] ?? 'otro'
  return (
    <div className="lg-detalle">
      <div className="lg-panel__cabecera">
        <h2 className="lg-panel__titulo">{t('Línea abierta')}</h2>
        <button type="button" className="btn btn-secondary btn-sm" onClick={onClose}>{t('Cerrar')}</button>
      </div>
      <span className={`lg-etiqueta lg-etiqueta--${nivel}`}>{linea.level}</span>
      <dl className="lg-datos">
        <div><dt>{t('Hora')}</dt><dd className="lg-datos__mono">{linea.time}</dd></div>
        <div><dt>{t('Origen')}</dt><dd className="lg-datos__mono">{linea.logger}</dd></div>
      </dl>
      <div className="lg-detalle__mensaje">
        {trocearPorBusqueda(linea.message, busqueda).map((x, i) =>
          x.coincide ? <mark key={i} className="lg-coincidencia">{x.texto}</mark> : x.texto)}
      </div>
      <button type="button" className="btn btn-secondary btn-sm lg-detalle__copiar" onClick={() => onCopiar(linea)}>
        {copiado ? t('Línea copiada') : t('Copiar la línea')}
      </button>
    </div>
  )
}

function SummaryPanel({ summary, total, level, lineOpen, onLevel, onOpen }: {
  summary: { levels: Record<string, number>; errors: { id: string; linea: LogEntry }[] }
  total: number
  level: string
  lineOpen: boolean
  onLevel: (level: string) => void
  onOpen: (id: string) => void
}) {
  return (
    <div className="lg-resumen">
      <h2 className="lg-panel__titulo">{t('Resumen de las líneas cargadas')}</h2>
      <div className="lg-niveles-resumen" role="group" aria-label={t('Resumen por nivel')}>
        {SUMMARY_LEVELS.map(({ name, filter }) => {
          const count = summary.levels[name] ?? 0
          return (
            <button key={name} type="button" className="lg-niveles-resumen__fila" aria-pressed={level === filter}
              title={t('Solo desde este nivel')} onClick={() => onLevel(filter)}>
              <span className={`lg-niveles-resumen__nombre lg-texto--${NIVEL_CLASE[name]}`}>{name}</span>
              <span className="lg-niveles-resumen__cuenta">{count}</span>
              <span className="lg-barra-prop" aria-hidden>
                <span className={`lg-punto--${NIVEL_CLASE[name]}`} style={{ width: count === 0 ? 0 : `${Math.max(3, (count / total) * 100)}%` }} />
              </span>
            </button>
          )
        })}
      </div>

      <h3 className="lg-panel__subtitulo">{t('Últimos errores')}</h3>
      {summary.errors.length === 0 ? (
        <p className="lg-panel__vacio">{t('Sin errores en las líneas cargadas.')}</p>
      ) : (
        <ul className="lg-errores">
          {summary.errors.map(e => (
            <li key={e.id}>
              <button type="button" className="lg-errores__boton" onClick={() => onOpen(e.id)}>
                <span className="lg-errores__meta">{horaDeLinea(e.linea)} · {shortOrigin(e.linea.logger)}</span>
                <span className="lg-errores__texto">{e.linea.message}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
      {!lineOpen && <p className="lg-panel__pista">{t('Abre una línea para verla entera aquí.')}</p>}
    </div>
  )
}

// DEBUG desde la web durante una hora, para reproducir un fallo; se relee al volver a Logs y cuando vence.
function NivelDebug() {
  const [hasta, setHasta] = useState<string | null | undefined>(undefined)
  const [error, setError] = useState<string | null>(null)
  const visible = useSeccionVisible()
  const leer = useCallback(() => { getNivelDeRegistro().then(n => setHasta(n.debug_hasta), () => setHasta(null)) }, [])
  useEffect(() => { if (visible) leer() }, [visible, leer])
  useEffect(() => {
    if (!hasta) return
    const id = setTimeout(leer, Math.max(0, new Date(hasta).getTime() - Date.now()) + 1000)
    return () => clearTimeout(id)
  }, [hasta, leer])

  async function cambiar(debug: boolean) {
    setError(null)
    try {
      setHasta((await ponerDebug(debug)).debug_hasta)
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : String(e))
    }
  }

  if (hasta === undefined) return null
  return (
    <div className="lg-debug">
      {hasta ? (
        <>
          <span className="lg-debug__estado" role="status">
            {t('DEBUG hasta las {time}', { time: new Date(hasta).toLocaleTimeString(locale(), { hour: '2-digit', minute: '2-digit' }) })}
          </span>
          <button className="btn btn-secondary btn-sm" type="button" onClick={() => cambiar(false)}>{t('Volver a INFO')}</button>
        </>
      ) : (
        <button className="btn btn-secondary btn-sm" type="button" onClick={() => cambiar(true)}
                title={t('Durante una hora el registro guarda también el detalle (DEBUG); después vuelve solo a INFO')}>
          {t('DEBUG durante 1 h')}
        </button>
      )}
      {error && <span className="lg-debug__error" role="alert">{error}</span>}
    </div>
  )
}
