import { memo, useState, useEffect, useCallback, useMemo, useRef } from 'react'
import { getLogs, getNivelDeRegistro, ponerDebug, type LogEntry } from '../api/logs'
import { EmptyState } from '../components/EmptyState'
import { useSeccionVisible } from '../context/SeccionVisible'
import { IconoDocumento } from '../components/Iconos'
import {
  clavesDeLineas, reutilizarLineas, sumarLineasNuevas, textoDeLinea, trocearPorBusqueda, diaDeLinea, horaDeLinea,
} from '../utils/logs'
import { locale, t } from '../i18n'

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
// Cuánto dura el «Copiado» antes de volver a «Copiar».
const AVISO_COPIADO_MS = 1800
// Cuántas líneas se piden y se guardan.
const LIMITE_LINEAS = 1000

// Una línea del registro. Memoizada: con mil líneas, repintarlas todas cada 3 segundos para dejarlas igual era lo que
// más costaba de esta pantalla. Con la línea abierta el mensaje se parte en varias líneas; cerrada, se recorta.
// Solo una línea (`enfocable`) está en el orden del tabulador: con mil líneas y su botón de copiar eran dos mil paradas
// antes de salir de la lista. Dentro, las flechas mueven el foco y la tecla C copia la línea.
const Linea = memo(function Linea({ linea, id, abierta, enfocable, busqueda, onAlternar, onCopiar, onEnfocar }: {
  linea: LogEntry
  id: string
  abierta: boolean
  enfocable: boolean
  busqueda: string
  onAlternar: (id: string) => void
  onCopiar: (linea: LogEntry) => void
  onEnfocar: (id: string) => void
}) {
  const nivel = NIVEL_CLASE[linea.level] ?? 'otro'
  return (
    <div className={`lg-linea lg-linea--${nivel}${abierta ? ' lg-linea--abierta' : ''}`}>
      <button
        type="button"
        className="lg-linea__cuerpo"
        data-linea={id}
        tabIndex={enfocable ? 0 : -1}
        aria-expanded={abierta}
        aria-keyshortcuts="C"
        onClick={() => onAlternar(id)}
        onFocus={() => onEnfocar(id)}
        title={abierta ? t('Recoger la línea') : t('Ver la línea entera')}
      >
        <span className="lg-hora" title={linea.time}>{horaDeLinea(linea)}</span>
        <span className="lg-nivel">{linea.level}</span>
        <span className="lg-origen" title={linea.logger}>
          {linea.logger.startsWith(APP_LOGGER_PREFIX) ? linea.logger.slice(APP_LOGGER_PREFIX.length) : linea.logger}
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

  useEffect(() => () => { if (avisoCopiado.current) window.clearTimeout(avisoCopiado.current) }, [])

  const claves = useMemo(() => clavesDeLineas(items), [items])

  const alternar = useCallback((id: string) => {
    setAbiertas(prev => {
      const sig = new Set(prev)
      if (sig.has(id)) sig.delete(id)
      else sig.add(id)
      return sig
    })
  }, [])

  const copiarTexto = useCallback(async (texto: string, que: string) => {
    try {
      await navigator.clipboard.writeText(texto)
      setCopiado(que)
    } catch {
      // El portapapeles solo existe en https o en localhost.
      setCopiado('error')
    }
    if (avisoCopiado.current) window.clearTimeout(avisoCopiado.current)
    avisoCopiado.current = window.setTimeout(() => setCopiado(null), AVISO_COPIADO_MS)
  }, [])

  // Estable entre repintados para no invalidar el memo de las líneas.
  const copiarLinea = useCallback((l: LogEntry) => { void copiarTexto(textoDeLinea(l), 'linea') }, [copiarTexto])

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
  }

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
    <div data-tour="logs-content" className="lg-pagina">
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
            onClick={() => copiarTexto(items.map(textoDeLinea).join('\n'), 'todas')}
            disabled={items.length === 0}
          >
            {copiado === 'todas' ? t('Copiado') : t('Copiar todo')}
          </button>
        </div>
      </div>
      {copiado === 'error' && (
        <p className="lg-aviso-copia" role="alert">{t('No se pudo copiar: selecciona el texto y cópialo a mano.')}</p>
      )}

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
                  abierta={todasAbiertas || abiertas.has(f.id)}
                  enfocable={f.id === enfocable}
                  busqueda={buscado}
                  onAlternar={alternar}
                  onCopiar={copiarLinea}
                  onEnfocar={setActiva}
                />)}
          </div>
        )}
      </div>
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
