import { useState, useEffect, useCallback, useMemo, useRef, useTransition } from 'react'
import {
  getLibrary, TOP_LEVEL_PARENT_FILTER, getLibraryFilterOptions, getLibraryItem, identificarSugeridas, type LibraryFilterOptions,
} from '../api/library'
import { Tooltip } from '../components/Tooltip'
import { getLocalStatusInfo, getRequestStatusName } from '../utils/status'
import { useSync } from '../context/SyncContext'
import { EmuSyncButton } from '../components/EmuSyncButton'
import { useInstancias } from '../hooks/useInstancias'
import type { LibraryItemResponse, LibraryListResponse } from '../types/api'
import { ErrorState } from '../components/ErrorState'
import { EmptyState, FilaVacia } from '../components/EmptyState'
import { abrirAsistente, useAlEncolarSubida } from '../utils/asistenteSesion'
import { RequestFormModal } from '../components/RequestFormModal'
import { IdentificarTmdbModal } from '../components/IdentificarTmdbModal'
import { LibraryTreeRow, LIBRARY_COLUMNS, type LibraryActionKind } from '../components/LibraryTreeRow'
import { PosterCard } from '../components/PosterCard'
import { LibraryDetailPage } from '../components/LibraryDetailPage'
import { IdeasView } from '../components/IdeasView'
import { HeaderFilter } from '../components/HeaderFilter'
import { HeaderSort, SortButton } from '../components/HeaderSort'
import { shortFilterSummary } from '../utils/filtroColumna'
import { FilasVirtuales, RejillaVirtual } from '../components/FilasVirtuales'
import { getDetailIdFromPath, pushDetailPath, closeDetailPath, esDeLaSeccion } from '../utils/detailUrl'
import { hayAlgunFiltro, necesitaTodosLosNiveles } from '../utils/filtrosBiblioteca'
import { hayMasQueCargar, textoDeResultados, unirPagina } from '../utils/paginacionBiblioteca'
import { CASTELLANO_OPCIONES, type EstadoCastellano } from '../utils/castellano'
import { useTardanza } from '../hooks/useTardanza'
import { useCoincide } from '../hooks/useCoincide'
import { useAlEntrar, useAlSalir } from '../context/SeccionVisible'
import { IconoLibros } from '../components/Iconos'
import { formatNumero } from '../utils/format'
import { VistasGuardadas } from '../components/VistasGuardadas'
import { SelectorDeVista, type ModoDeVista } from '../components/SelectorDeVista'
import { BarraLote } from '../components/lote/BarraLote'
import { SubidaPorLotesModal } from '../components/lote/SubidaPorLotesModal'
import { useSeleccionLote } from '../hooks/useSeleccionLote'
import { type EntradaLote } from '../utils/lote'
import { useDestinos } from '../components/asistente/useDestinos'
import { t } from '../i18n'
import {
  cargarVistas, hayAlgoQueGuardar, mismosFiltros, withFilters, conVista, persistirVistas, sinVista, ORDEN_POR_DEFECTO, type FiltrosDeVista, type VistaGuardada,
} from '../utils/vistasBiblioteca'

// Una sola lista vacía: volver a ponerla no cuenta como cambio y no recarga la biblioteca.
const NINGUNO: string[] = []
const LOAD_LIMIT = 20000  // show everything in one container (no pagination); backend caps here

// Spanish display label for each real item_type value the Tipo filter offers
// (only values that actually occur — see filterOptions.types).
const TYPE_LABELS: Record<string, string> = {
  movie: t('Película'), series: t('Serie'), season: t('Temporada'), episode: t('Episodio'),
}
// Lo que precede al nombre de cada instancia en el filtro Origen.
const ORIGEN_LABELS: Record<string, string> = { radarr: 'Radarr', sonarr: 'Sonarr', carpeta: t('Carpeta') }

const VIEW_MODE_STORAGE_KEY = 'emuwarez_uploadrr_library_view'
// The narrowest a poster card gets: below it the panel's badges no longer fit side by side. On a phone two columns
// matter more than that, so they go narrower there (the badges then cut with an ellipsis).
const POSTER_MIN_WIDTH = 168
const POSTER_MIN_WIDTH_PHONE = 140
const PHONE = '(max-width: 600px)'
// The list's width (content box) at which the Tamaño column folds into Calidad: the `@container bib-lista
// (max-width: 880px)` rule of biblioteca.css. Read here only to move the size sort's `aria-sort` to the header that
// shows it.
const FOLDED_LIST_PX = 880

type ViewMode = ModoDeVista

function loadViewMode(): ViewMode {
  const stored = localStorage.getItem(VIEW_MODE_STORAGE_KEY)
  // The two poster sizes are one view now: a stored «big posters» opens as posters.
  return stored === 'list' ? 'list' : 'grid'
}

// First N cards are above the fold on virtually any viewport at this tile
// size — eager + high fetch priority so they're already loaded by the time
// the grid paints, instead of visibly popping in as the browser's own
// lazy-load IntersectionObserver catches up. Everything past that stays
// "loading=lazy" as before (deferred until scrolled near).
const GRID_PRIORITY_COUNT = 30
// List rows are much shorter than poster tiles, so more of them fit above
// the fold — same rationale, higher count.
const LIST_PRIORITY_COUNT = 40
// Lo que mide una fila de la lista antes de pintarla (FilasVirtuales la
// corrige con la primera que mide de verdad).
const LIST_ROW_HEIGHT = 57
const LIST_COLUMNS = LIBRARY_COLUMNS
const claveDeItem = (it: LibraryItemResponse) => it.id

// Ancho de cada barra, variado a propósito (no todas iguales) para que la
// fila lea como texto esperando a llegar y no como un bloque gris plano.
const SkeletonBar = ({ width }: { width: number | string }) => (
  // El ancho es un valor calculado por fila: se queda en línea.
  <span className="skeleton-bar" style={{ width }} />
)

// Mientras carga la primera página de Biblioteca (3.6): solo pasa una vez
// por sesión (ver el comentario de `data`/`loading` más abajo — volver a la
// pestaña reutiliza lo último cargado), pero con 51k elementos tarda de
// sobra para que un spinner suelto se sienta como que la app no ha hecho
// nada. La forma de las filas/tarjetas es la real, para que no haya salto
// cuando lleguen los datos de verdad.
function LibraryTableSkeleton({ rows = 14 }: { rows?: number }) {
  return (
    <>
      {Array.from({ length: rows }, (_, i) => (
        <tr key={i} aria-hidden="true">
          <td>
            <div className="bib-esq-titulo">
              <div className="poster-thumb skeleton-bar bib-esq-poster" />
              <div className="bib-esq-lineas">
                <SkeletonBar width={120 + (i % 3) * 40} />
                <SkeletonBar width={90 + (i % 2) * 30} />
              </div>
            </div>
          </td>
          {/* The grouped columns hold two lines, the size one, the actions none. */}
          {Array.from({ length: LIST_COLUMNS - 1 }, (_, c) => (
            <td key={c}>
              {c < LIST_COLUMNS - 2 && (
                <div className="bib-esq-lineas">
                  <SkeletonBar width={56 + ((i + c) % 3) * 16} />
                  {c < LIST_COLUMNS - 3 && <SkeletonBar width={36 + ((i + c) % 2) * 14} />}
                </div>
              )}
            </td>
          ))}
        </tr>
      ))}
    </>
  )
}

function LibraryGridSkeleton() {
  return (
    <div className="bib-esq-rejilla">
      {Array.from({ length: 16 }, (_, i) => (
        <div key={i} aria-hidden="true" className="bib-esq-tarjeta">
          <div className="skeleton-bar bib-esq-tarjeta-img" />
          <div className="bib-esq-tarjeta-info">
            <SkeletonBar width="85%" />
            <SkeletonBar width={60 + (i % 3) * 14} />
            <SkeletonBar width={50 + ((i + 1) % 3) * 14} />
          </div>
        </div>
      ))}
    </div>
  )
}

type LibraryTab = 'contenido' | 'ideas'
const IDEAS_PATH = '/library/ideas'
// A detail opened from Ideas keeps the tab in its history entry, so a reload or Forward on /library/<id> comes back to
// Ideas, and closing the detail returns there.
const IDEAS_STATE = { libraryTab: 'ideas' }
const tabFromPath = (): LibraryTab => {
  if (window.location.pathname.replace(/\/+$/, '') === IDEAS_PATH) return 'ideas'
  const state = window.history.state as { libraryTab?: unknown } | null
  return getDetailIdFromPath('library') != null && state?.libraryTab === 'ideas' ? 'ideas' : 'contenido'
}

export function LibraryPage({ onNavigate }: { onNavigate?: (page: string) => void } = {}) {
  // Volver a Biblioteca no vuelve a enseñar "Cargando…": se parte de lo último
  // que se cargó SIN FILTROS y se refresca por detrás. Los filtros sí se
  // reinician, y por eso solo se guarda la vista sin filtrar: reutilizar un
  // resultado filtrado bajo unos filtros vacíos parecería que faltan cosas.
  const [data, setData] = useState<LibraryListResponse | null>(null)
  const [loading, setLoading] = useState(true)
  // Applying a column filter fetches every level (up to LOAD_LIMIT)
  // and re-renders a large list — a synchronous commit that briefly froze the
  // UI after `loading` had already flipped back to false. Committing the data
  // inside a transition keeps `isPending`
  // true through that heavy render so we can keep showing "Cargando…".
  const [isPending, startTransition] = useTransition()
  const [error, setError] = useState<string | null>(null)
  const [selected, setSelected] = useState<LibraryItemResponse | null>(null)
  // Two tabs: the content itself and «Ideas» (/library/ideas), what of it you could upload or ask for though nobody
  // requested it. The address says which one: Back and Forward, a reload and the Panel's link land on it.
  const [tab, setTab] = useState<LibraryTab>(tabFromPath)
  const tabRef = useRef(tab)
  tabRef.current = tab
  // Detail reads and refreshes belong to the current navigation intent.
  const detalleIntento = useRef(0)
  const invalidarDetalle = useCallback(() => { detalleIntento.current++ }, [])
  const entregaNotificacion = useRef<{ id: number } | null>(null)
  const chooseTab = (next: LibraryTab) => {
    const path = next === 'ideas' ? IDEAS_PATH : '/library'
    if (window.location.pathname !== path) {
      invalidarDetalle()
      window.history.pushState({}, '', path)
    }
    setTab(next)
  }

  // Keeps /library/:id in sync with whichever item's detail page is open —
  // works uniformly for a movie, series, season, or episode row, since they
  // all share the same library_items.id regardless of item_type.
  // Pide la ficha entera: una respuesta más vieja que la última aplicada se tira.
  const pedidaFicha = useRef(0)
  const aplicadaFicha = useRef(0)
  const pedirFicha = useCallback((id: number) => {
    const intento = detalleIntento.current
    const pedida = ++pedidaFicha.current
    getLibraryItem(id).then(full => {
      if (intento !== detalleIntento.current || pedida <= aplicadaFicha.current) return
      aplicadaFicha.current = pedida
      setSelected(prev => (prev && prev.id === id ? full : prev))
    }).catch(() => {})
  }, [])
  // Whether an item has been opened from inside the app (a row, a link, Back/Forward): only then its page moves the
  // focus to its title on opening. The one read from the address as the app starts leaves the focus alone.
  const [abiertaDesdeLaApp, setAbiertaDesdeLaApp] = useState(false)
  const mostrarDetalle = useCallback((item: LibraryItemResponse, desdeIdeas: boolean) => {
    setAbiertaDesdeLaApp(true)
    pushDetailPath('library', item.id)
    if (desdeIdeas) window.history.replaceState(IDEAS_STATE, '', window.location.pathname)
    setSelected(item)
  }, [])
  // Where the list was when an item's page took its place: which item and how far down its scroller (the table's or
  // the posters'). Closing the page («Volver a la biblioteca» or Back) puts the list there again and the focus on that
  // item. Only from the list: an item opened from another item's page goes back to the one the list was left on.
  const volverA = useRef<{ id: number; scrollTop: number } | null>(null)
  const openDetail = useCallback((item: LibraryItemResponse) => {
    const lista = listaRef.current ?? rejillaRef.current
    if (lista) volverA.current = { id: item.id, scrollTop: lista.scrollTop }
    invalidarDetalle()
    mostrarDetalle(item, tabRef.current === 'ideas')
    // A row clicked straight from the list/grid never carries display_title
    // (only the single-item GET computes the canonical "Serie (Año)"-style
    // title, to avoid a parent-walk query per list row) — refresh once so
    // the dedicated page ends up with the full title instead of the raw one.
    pedirFicha(item.id)
  }, [invalidarDetalle, mostrarDetalle, pedirFicha])
  const closeDetail = useCallback(() => {
    invalidarDetalle()
    closeDetailPath('library')
    // A detail opened from Ideas goes back to Ideas.
    if (tabRef.current === 'ideas' && window.location.pathname === '/library') window.history.replaceState({}, '', IDEAS_PATH)
    setSelected(null)
  }, [invalidarDetalle])
  const leerDetalle = useCallback((id: number, via: 'ruta' | 'enlace' | 'ideas') => {
    const intento = ++detalleIntento.current
    const ruta = window.location.pathname
    // Until the new route finishes loading, the old item's actions must not be usable under its address.
    if (via === 'ruta') setSelected(prev => prev?.id === id ? prev : null)
    getLibraryItem(id).then(item => {
      if (intento !== detalleIntento.current || window.location.pathname !== ruta) return
      // This is already the full item. A route read never pushes a history entry.
      if (via === 'ruta') setSelected(item)
      else mostrarDetalle(item, via === 'ideas')
    }).catch(() => { /* ignore */ })
  }, [mostrarDetalle])
  const openDetailById = useCallback((id: number) => leerDetalle(id, 'ideas'), [leerDetalle])
  // La petición de la ficha, en su ficha de Peticiones: por el mismo camino que
  // la campana y el Panel (Peticiones lo recoge al entrar, useAlEntrar).
  const openRequest = useCallback((requestId: number) => {
    try { sessionStorage.setItem('emuwarez_open_request', String(requestId)) } catch { /* ignore */ }
    onNavigate?.('requests')
  }, [onNavigate])
  const [requestItem, setRequestItem] = useState<LibraryItemResponse | null>(null)
  // Carpeta manual: la fila cuya ficha de TMDb se está confirmando.
  const [identificarItem, setIdentificarItem] = useState<LibraryItemResponse | null>(null)
  const [viewMode, setViewMode] = useState<ViewMode>(loadViewMode)
  const phone = useCoincide(PHONE)

  // «Subir por lotes»: el botón «Seleccionar» pone las casillas (en películas, series y temporadas; no en capítulos);
  // lo marcado sobrevive a cambiar de filtro, de vista y a aplicar una vista guardada, y se limpia al salir de
  // Biblioteca o al encolar el lote. Una serie marcada se cambia por sus temporadas en el modal.
  const [modoSeleccion, setModoSeleccion] = useState(false)
  const { seleccion, total: totalSeleccion, lleno: loteLleno, alternar: alternarLote, limpiar: limpiarLote } = useSeleccionLote()
  // Con más de un tracker con clave, lo que no tiene castellano también se marca: el lote dice quién lo admite.
  const variosTrackers = useDestinos().trackersParaSubir.length > 1
  // Lo que se abrió en el modal: una copia, que salir de Biblioteca limpia la selección.
  const [loteAbierto, setLoteAbierto] = useState<EntradaLote[] | null>(null)
  const alternarModoSeleccion = () => {
    if (modoSeleccion) limpiarLote()
    setModoSeleccion(m => !m)
  }

  // 'upload' abre el asistente unificado para cualquier fila (película, serie,
  // temporada o capítulo): pregunta qué temporada/capítulo (o la temporada
  // entera) y resuelve el pack en el servidor. 'request' abre la petición.
  // Stable reference (empty deps: only calls setState setters, which React
  // itself guarantees are stable) — LibraryTreeRow is memoized, and a new
  // function identity on every render here would defeat that memoization
  // for every row's onAction prop.
  // Lo encolado desde el asistente cambia el estado de sus filas.
  useAlEncolarSubida(() => { load() })

  const handleTreeAction = useCallback((kind: LibraryActionKind, item: LibraryItemResponse) => {
    if (kind === 'request') { setRequestItem(item); return }
    if (kind === 'identificar') { setIdentificarItem(item); return }
    // 'upload' abre el asistente. Él decide qué preguntar según el tipo: una
    // serie elige temporadas, una temporada elige entre pack y capítulos
    // sueltos, y una película o un capítulo entran directos.
    abrirAsistente({ item, origen: 'library' })
  }, [])

  useEffect(() => { localStorage.setItem(VIEW_MODE_STORAGE_KEY, viewMode) }, [viewMode])

  const instances = useInstancias()

  // Excel-style column filters: every option list below reflects values that
  // actually occur somewhere in the library (all levels — a value that only
  // exists in a mixed series' episodes wouldn't appear in the top-level list
  // otherwise), never an invented fixed list (e.g. LocalStatus has ~10
  // possible values; only offer the ones some item actually has).
  const [filterOptions, setFilterOptions] = useState<LibraryFilterOptions | null>(null)
  const providerOptions = filterOptions?.providers ?? []
  const qualityOptions = filterOptions?.qualities ?? []
  const sourceOptions = filterOptions?.sources ?? []
  const groupOptions = filterOptions?.release_groups ?? []

  // Diagnostic actions — relocated here from the removed standalone
  // Library + eMuwarez syncs are global (shared with the Dashboard/Peticiones
  // and the progress banner), so a running sync stays visible and its button
  // stays disabled on every tab.
  const { libSyncing, startLibrarySync, lastInvalidatedAt, isAnySyncing } = useSync()
  // Una sincronización puede traer valores nuevos (un grupo, un proveedor): se vuelven a pedir.
  useEffect(() => {
    let alive = true
    getLibraryFilterOptions().then(o => { if (alive) setFilterOptions(o) }).catch(() => {})
    return () => { alive = false }
  }, [lastInvalidatedAt])

  // Filters
  const [search, setSearch] = useState('')
  // The input itself stays bound to `search` for instant feedback while
  // typing; `load()` only reacts to `debouncedSearch` — with up to
  // LOAD_LIMIT (20000) rows fetched and re-rendered per search, firing that
  // on every keystroke made typing visibly stutter (worst right after the
  // initial load, when the browser is still busiest).
  const [debouncedSearch, setDebouncedSearch] = useState('')
  useEffect(() => {
    const timer = setTimeout(() => setDebouncedSearch(search), 350)
    return () => clearTimeout(timer)
  }, [search])
  const [filterType, setFilterType] = useState<string[]>(NINGUNO)
  const [filterStatus, setFilterStatus] = useState<string[]>(NINGUNO)
  const [filterInstanceId, setFilterInstanceId] = useState<string[]>(NINGUNO)
  const [filterRequest, setFilterRequest] = useState<string[]>(NINGUNO)
  // Las columnas admiten varios valores: lista vacía = sin filtro.
  const [searchProvider, setSearchProvider] = useState<string[]>(NINGUNO)
  const [searchQuality, setSearchQuality] = useState<string[]>(NINGUNO)
  const [searchSource, setSearchSource] = useState<string[]>(NINGUNO)
  const [searchGroup, setSearchGroup] = useState<string[]>(NINGUNO)
  const [filterEmu, setFilterEmu] = useState<string[]>(NINGUNO)
  const [filterAporte, setFilterAporte] = useState('')
  const [filterSpanish, setFilterSpanish] = useState<string[]>(NINGUNO)
  const [filterCatalanAudio, setFilterCatalanAudio] = useState(false)
  // Solo lo de las carpetas manuales que falta identificar (películas y series: la raíz, así que no aplana).
  const [porIdentificar, setPorIdentificar] = useState(false)
  const [sortBy, setSortBy] = useState(ORDEN_POR_DEFECTO)
  const [offset, setOffset] = useState(0)
  const [vistas, setVistas] = useState<VistaGuardada[]>(cargarVistas)
  // The view last applied or saved: changing its filters offers saving over it.
  const [baseViewId, setBaseViewId] = useState<string | null>(null)
  // A saved view's filters sit folded behind one «N filtros de «view»» chip until opened: applying a view used to
  // spread every filter across the line. Applying a view (or clearing the filters) folds them again; editing them
  // while open keeps them open, even if they come to match another view.
  const [viewFiltersOpen, setViewFiltersOpen] = useState(false)

  // Con cualquier filtro puesto se pide la biblioteca en plano. Ver
  // utils/filtrosBiblioteca: recortar a la raíz mientras filtras dejaba la
  // tabla vacía para valores que el propio desplegable ofrecía.
  const filtros = {
    search: debouncedSearch, filterType, filterStatus, filterInstanceId,
    filterRequest, filterSpanish, searchProvider, searchQuality, searchSource, searchGroup,
    filterEmu, filterAporte, filterCatalanAudio,
  }
  const flatFilter = necesitaTodosLosNiveles(filtros)
  const filtrando = hayAlgunFiltro(filtros) || porIdentificar

  // Lo que guarda una vista: la búsqueda tal como está escrita, los filtros y el orden.
  const filtrosDeAhora: FiltrosDeVista = {
    search, type: filterType, status: filterStatus, instanceId: filterInstanceId, request: filterRequest,
    provider: searchProvider, quality: searchQuality, source: searchSource, group: searchGroup,
    emu: filterEmu, aporte: filterAporte, spanish: filterSpanish, catalanAudio: filterCatalanAudio, sort: sortBy,
  }
  function aplicarVista({ id, filtros: f }: VistaGuardada) {
    setBaseViewId(id)
    setViewFiltersOpen(false)
    setSearch(f.search); setDebouncedSearch(f.search)
    setFilterType(f.type); setFilterStatus(f.status); setFilterInstanceId(f.instanceId); setFilterRequest(f.request)
    setSearchProvider(f.provider); setSearchQuality(f.quality); setSearchSource(f.source); setSearchGroup(f.group)
    setFilterEmu(f.emu); setFilterAporte(f.aporte); setFilterSpanish(f.spanish)
    setFilterCatalanAudio(f.catalanAudio); setSortBy(f.sort)
    setPorIdentificar(false)
    setOffset(0)
  }
  function guardarVista(nombre: string) {
    const id = Date.now().toString(36)
    const sig = conVista(vistas, nombre, filtrosDeAhora, id)
    setVistas(sig)
    persistirVistas(sig)
    setBaseViewId(id)
  }
  function overwriteView(vista: VistaGuardada) {
    const sig = withFilters(vistas, vista.id, filtrosDeAhora)
    setVistas(sig)
    persistirVistas(sig)
  }
  function quitarVista(vista: VistaGuardada) {
    const sig = sinVista(vistas, vista.id)
    setVistas(sig)
    persistirVistas(sig)
  }

  // Todos los filtros van al servidor. Proveedor, Resolución, Source, Grupo,
  // eMuwarez y Aportes se filtraban aquí sobre lo cargado, que con más de
  // LOAD_LIMIT filas no era la biblioteca entera; el servidor ya devuelve el
  // nivel más alto que cumple (la serie, o solo sus temporadas que cumplen).
  // Solo cuenta la última petición: una vieja más lenta no pisa la nueva.
  const ultimaCarga = useRef(0)
  // Un aviso de "recarga" que llegó con una carga en marcha: se atiende al acabar.
  const recargaPendiente = useRef(false)
  const cargando = useRef(false)
  const consulta = useCallback((desde: number) => getLibrary({
    search: debouncedSearch || undefined,
    type: filterType,
    status: filterStatus,
    instance_id: filterInstanceId.map(Number),
    request_status: filterRequest,
    spanish: filterSpanish as EstadoCastellano[],
    catalan_audio: filterCatalanAudio || undefined,
    provider: searchProvider,
    resolution: searchQuality,
    source: searchSource,
    release_group: searchGroup,
    emu: filterEmu,
    aporte: filterAporte || undefined,
    por_identificar: porIdentificar || undefined,
    sort: sortBy,
    parent_id: flatFilter ? undefined : TOP_LEVEL_PARENT_FILTER,
    limit: LOAD_LIMIT,
    offset: desde,
  }), [debouncedSearch, filterType, filterStatus, filterInstanceId, filterRequest, flatFilter, filterSpanish, filterCatalanAudio,
    searchProvider, searchQuality, searchSource, searchGroup, filterEmu, filterAporte, porIdentificar, sortBy])
  const [cargandoMas, setCargandoMas] = useState(false)
  const [fallaMas, setFallaMas] = useState(false)
  // Con `silencioso`, una recarga en segundo plano que falla deja la lista que ya había.
  const load = useCallback(async (silencioso = false) => {
    const esta = ++ultimaCarga.current
    recargaPendiente.current = false
    cargando.current = true
    setLoading(true)
    if (!silencioso) setError(null)
    setFallaMas(false)
    // Una tanda de "Cargar más" en marcha ya no vale: su respuesta se tira y el botón no espera por ella.
    setCargandoMas(false)
    try {
      const result = await consulta(offset)
      if (esta === ultimaCarga.current) { setError(null); startTransition(() => setData(result)) }
    } catch {
      if (esta === ultimaCarga.current && !silencioso) setError(t('Error al cargar la biblioteca'))
    } finally {
      if (esta === ultimaCarga.current) {
        cargando.current = false
        setLoading(false)
        if (recargaPendiente.current) load(true)
      }
    }
  }, [consulta, offset])
  // Lo que acaba tras un await (confirmar fichas) recarga con los filtros de ese momento, no con los de cuando empezó.
  const loadRef = useRef(load)
  loadRef.current = load

  useEffect(() => { load() }, [load])

  // La siguiente tanda cuando hay más filas que las 20.000 que se piden de una vez. Si mientras llega se
  // recarga o cambia un filtro (`ultimaCarga` avanza), su respuesta ya no vale y se tira.
  const cargarMas = useCallback(async () => {
    // Con la primera página de otro filtro en camino, el desplazamiento saldría de los resultados viejos.
    if (cargando.current) return
    const carga = ultimaCarga.current
    setCargandoMas(true)
    setFallaMas(false)
    try {
      const result = await consulta((data?.items.length ?? 0) + offset)
      if (carga === ultimaCarga.current) {
        const antes = data?.items ?? []
        const unidas = unirPagina(antes, result.items)
        // Si el orden cambió (una sincronización) la tanda puede traer solo filas ya mostradas: sin crecer,
        // "Cargar más" pediría lo mismo para siempre. Se rehace la primera página.
        if (result.items.length > 0 && unidas.length === antes.length) load()
        else startTransition(() => setData(prev => prev && { ...result, items: unirPagina(prev.items, result.items) }))
      }
    } catch {
      if (carga === ultimaCarga.current) setFallaMas(true)
    } finally {
      // Solo la tanda vigente apaga el indicador: una vieja no pisa el de una carga nueva.
      if (carga === ultimaCarga.current) setCargandoMas(false)
    }
  }, [consulta, data, offset, load])

  // "Ver en Biblioteca" desde una petición, desde una subida, desde el Panel o
  // desde la campana: el id viene apuntado en sessionStorage y se recoge aquí.
  //
  // Al ENTRAR y no al montar. Antes era un efecto de montaje y bastaba, porque
  // la sección se levantaba de cero cada vez que entrabas; ahora se monta una
  // sola vez —y encima al arrancar la aplicación, cuando todavía no hay nada
  // apuntado—, así que no volvía a mirar nunca: la aplicación cambiaba a
  // Biblioteca y te dejaba donde lo hubieras dejado, sin abrir nada.
  useAlEntrar(() => {
    setTab(tabFromPath())
    let pending: string | null = null
    try { pending = sessionStorage.getItem('emuwarez_open_library_item') } catch { /* ignore */ }
    if (!pending || entregaNotificacion.current) return
    if (getDetailIdFromPath('library') != null) {
      try { sessionStorage.removeItem('emuwarez_open_library_item') } catch { /* ignore */ }
      return
    }
    const intento = detalleIntento.current
    const ruta = window.location.pathname
    // StrictMode can run the entry effect, clean up, and run it again. The active
    // setup must be the one to consume the stored hand-off and start its read.
    queueMicrotask(() => {
      if (intento !== detalleIntento.current || window.location.pathname !== ruta) return
      try {
        if (sessionStorage.getItem('emuwarez_open_library_item') !== pending) return
        sessionStorage.removeItem('emuwarez_open_library_item')
      } catch { /* ignore */ }
      leerDetalle(Number(pending), tabFromPath() === 'ideas' ? 'ideas' : 'enlace')
    })
  })

  // After a chip's ✕ (or «Quitar filtros») the button is gone: focus goes to the chip that took its place, else the one
  // before it, else the search box, instead of falling to the page's top. `null`: nothing pending.
  const searchRef = useRef<HTMLInputElement>(null)
  const chipsRef = useRef<HTMLUListElement>(null)
  const focusAfterRemove = useRef<number | null>(null)
  useEffect(() => {
    const pendiente = focusAfterRemove.current
    if (pendiente === null) return
    focusAfterRemove.current = null
    const removeButtons = [...(chipsRef.current?.querySelectorAll<HTMLButtonElement>('.bib-chip-quitar') ?? [])]
    ;(removeButtons[Math.min(pendiente, removeButtons.length - 1)] ?? searchRef.current)?.focus()
  })

  function quitarFiltros() {
    setSearch(''); setDebouncedSearch('')
    setFilterType(NINGUNO); setFilterStatus(NINGUNO); setFilterInstanceId(NINGUNO); setFilterRequest(NINGUNO)
    setSearchProvider(NINGUNO); setSearchQuality(NINGUNO); setSearchSource(NINGUNO); setSearchGroup(NINGUNO)
    setFilterEmu(NINGUNO); setFilterAporte(''); setFilterSpanish(NINGUNO)
    setFilterCatalanAudio(false); setPorIdentificar(false)
    setBaseViewId(null)
    setViewFiltersOpen(false)
    setOffset(0)
  }

  // Al SALIR, la sección vuelve a su estado de partida: la tabla, sin filtros
  // y con el orden por defecto. Si no, volver te dejaba en la ficha que
  // abriste hace media hora o con un filtro que ya no recuerdas haber puesto.
  //
  // Al salir y NO al entrar: reiniciando al entrar se borraría justo el
  // contenido al que te acaban de mandar (el useAlEntrar de arriba).
  useAlSalir(() => {
    invalidarDetalle()
    // Leaving the section is no return to the list: nothing to put back.
    volverA.current = null
    fichaAbierta.current = null
    volverPendiente.current = null
    setSelected(null)
    setTab('contenido')
    closeDetailPath('library')
    quitarFiltros()
    setSortBy(ORDEN_POR_DEFECTO)
    limpiarLote()
    setModoSeleccion(false)
  })

  // Deep link: /library/:id (bookmark, reload, or a link shared elsewhere) —
  // resolve the id straight from the URL, same as the sessionStorage hand-off
  // above. On mount this only OPENS (never force-closes on a bare /library) —
  // the sessionStorage/CustomEvent hand-offs above land on a bare /library
  // path themselves and may resolve on the very same tick, so unconditionally
  // closing here on mount would win the race and wipe out whatever they just
  // opened. Closing on a bare path is left entirely to real back/forward
  // navigation (popstate never fires from our own pushDetailPath/
  // closeDetailPath calls, only from the user actually using the browser's
  // back/forward buttons), which happens well after mount.
  useEffect(() => {
    const id = getDetailIdFromPath('library')
    if (id != null) leerDetalle(id, 'ruta')

    const onPopState = (event: PopStateEvent) => {
      setAbiertaDesdeLaApp(true)
      if (esDeLaSeccion(window.location.pathname, 'library')) setTab(tabFromPath())
      const popId = getDetailIdFromPath('library')
      const enlace = entregaNotificacion.current
      entregaNotificacion.current = null
      if (popId != null) { leerDetalle(popId, 'ruta'); return }
      invalidarDetalle()
      setSelected(null)
      // The bell sends its event before pushing /library, then dispatches popstate synchronously.
      // Consume it at the destination, whether this mounted section was visible or not.
      if (enlace && !event.isTrusted && window.location.pathname === '/library') {
        try { sessionStorage.removeItem('emuwarez_open_library_item') } catch { /* ignore */ }
        leerDetalle(enlace.id, 'enlace')
      }
    }
    window.addEventListener('popstate', onPopState)
    return () => {
      invalidarDetalle()
      window.removeEventListener('popstate', onPopState)
    }
  }, [invalidarDetalle, leerDetalle])

  // Opened from the "Nuevo contenido único" notification: pre-apply the
  // Aportes = Aporta filter so the list lands already showing exactly what
  // that notification was about, instead of the unfiltered list.
  useEffect(() => {
    let pending: string | null = null
    try { pending = sessionStorage.getItem('emuwarez_library_filter_aporte') } catch { /* ignore */ }
    if (!pending) return
    try { sessionStorage.removeItem('emuwarez_library_filter_aporte') } catch { /* ignore */ }
    setFilterAporte(pending)
    setOffset(0)
  }, [])

  // The bell also sends live events for a section that is already mounted. Kept in
  // sync with the stored fallbacks that cover a section that hasn't mounted yet.
  useEffect(() => {
    const onOpenItem = (e: Event) => {
      const id = (e as CustomEvent<number>).detail
      if (id == null) return
      const entrega = { id }
      entregaNotificacion.current = entrega
      // This hand-off only belongs to the bell's synchronous popstate, never a later navigation.
      queueMicrotask(() => { if (entregaNotificacion.current === entrega) entregaNotificacion.current = null })
    }
    const onFilterAporte = (e: Event) => {
      const value = (e as CustomEvent<string>).detail
      if (!value) return
      try { sessionStorage.removeItem('emuwarez_library_filter_aporte') } catch { /* ignore */ }
      setFilterAporte(value)
      setOffset(0)
    }
    window.addEventListener('emuwarez:open-library-item', onOpenItem)
    window.addEventListener('emuwarez:library-filter-aporte', onFilterAporte)
    return () => {
      window.removeEventListener('emuwarez:open-library-item', onOpenItem)
      window.removeEventListener('emuwarez:library-filter-aporte', onFilterAporte)
    }
  }, [])

  // Refresh the list whenever any global sync finishes (library or eMuwarez).
  // Deliberately NOT depending on `load`: it's a useCallback keyed on every
  // filter, so including it made each filter change fire this reload on top of
  // the one the [load] effect above already does — two full fetches back to
  // back, which is what made the table flash "cargando" twice in a row. Same
  // shape RequestsPage uses.
  // Recarga en cuanto algo cambia si esta sección se ve; si está oculta, SeccionVisible
  // no le pasa la marca hasta que se vuelva a ver (recargar Biblioteca cada vez que
  // volvías a la pestaña del navegador pedía 20.000 filas para nada).
  // Con una carga en marcha no se relanza: volver a la pestaña del navegador
  // la tiraba y empezaba otra, y con un filtro lento no acababa nunca. Se
  // apunta y se repide una vez al acabar, por si fue una sincronización.
  useEffect(() => {
    if (!lastInvalidatedAt) return
    if (cargando.current) recargaPendiente.current = true
    else load(true)
    // La ficha abierta también, para que enseñe lo que cambió la sincronización.
    if (selected) pedirFicha(selected.id)
    // eslint-disable-next-line react-hooks/exhaustive-deps -- `load` cambia con cada filtro y recargaría dos veces (ver arriba)
  }, [lastInvalidatedAt])

  // Cuántas fichas de carpetas manuales faltan por identificar: solo con alguna carpeta, y se repide como la lista.
  const hayCarpeta = !!filterOptions?.instances?.some(i => i.type === 'carpeta')
  const [totalPorIdentificar, setTotalPorIdentificar] = useState(0)
  const contarPorIdentificar = useCallback(() => {
    getLibrary({ por_identificar: true, parent_id: TOP_LEVEL_PARENT_FILTER, limit: 1 })
      .then(r => setTotalPorIdentificar(r.total)).catch(() => {})
  }, [])
  useEffect(() => { if (hayCarpeta) contarPorIdentificar() }, [hayCarpeta, lastInvalidatedAt, contarPorIdentificar])

  // Lo que respondió el servidor al confirmar fichas; se va solo.
  const [aviso, setAviso] = useState<{ texto: string; error: boolean } | null>(null)
  useEffect(() => {
    if (!aviso) return
    const timer = setTimeout(() => setAviso(null), 6000)
    return () => clearTimeout(timer)
  }, [aviso])
  const [confirmandoSugeridas, setConfirmandoSugeridas] = useState(false)
  async function confirmarSugeridas() {
    setConfirmandoSugeridas(true)
    setAviso(null)
    try {
      // Con una sola carpeta elegida en Origen, solo las suyas.
      const r = await identificarSugeridas(filterInstanceId.length === 1 ? Number(filterInstanceId[0]) : undefined)
      setAviso({ texto: r.message, error: !r.ok })
      loadRef.current()
      contarPorIdentificar()
    } catch (e) {
      setAviso({ texto: e instanceof Error && e.message ? e.message : t('No se pudieron confirmar las sugeridas'), error: true })
    } finally {
      setConfirmandoSugeridas(false)
    }
  }
  function alIdentificar(mensaje: string) {
    setIdentificarItem(null)
    setAviso({ texto: mensaje, error: false })
    loadRef.current()
    contarPorIdentificar()
    // En la ficha, el título, el póster y los botones cambian con la ficha confirmada.
    if (selected) pedirFicha(selected.id)
  }

  // Enter aplica la búsqueda ya, sin esperar al retardo. El cambio de `debouncedSearch` es lo que recarga: llamar
  // a load() aquí lo hacía con la búsqueda de antes y luego otra vez con la nueva.
  function applyFilters() {
    setOffset(0)
    setDebouncedSearch(search)
  }

  const items = data?.items ?? []
  const archivos = data?.archivos ?? 0
  const hayMas = hayMasQueCargar(items.length, data?.total ?? 0)
  const resumenResultados = textoDeResultados(items.length, data?.total ?? 0, filtrando)
  // Lo marcado que el filtro de ahora no enseña. Solo se cuenta con la selección puesta: son hasta 20.000 filas.
  // Una temporada marcada desde su serie desplegada se ve si se ve su serie.
  const idsALaVista = useMemo(
    () => (modoSeleccion ? new Set((data?.items ?? []).map(i => i.id)) : null), [modoSeleccion, data])
  const ocultasPorFiltro = idsALaVista
    ? [...seleccion.values()]
        .filter(e => !idsALaVista.has(e.id) && !(e.parent_id != null && idsALaVista.has(e.parent_id))).length
    : 0
  const onToggleLote = modoSeleccion ? alternarLote : undefined
  // Las temporadas marcadas de cada serie, para sus filas hijas en la lista: un texto por serie («12,15»), que el
  // memo de la fila compara por valor.
  const temporadasMarcadas = useMemo(() => {
    const porSerie = new Map<number, number[]>()
    for (const marcado of seleccion.values()) {
      if (marcado.item_type !== 'season' || marcado.parent_id == null) continue
      porSerie.set(marcado.parent_id, [...(porSerie.get(marcado.parent_id) ?? []), marcado.id])
    }
    return new Map([...porSerie].map(([serie, ids]) => [serie, ids.join(',')]))
  }, [seleccion])

  // An item's page that closes («Volver a la biblioteca», Back) gives the list back as it was left: the same scroll and
  // the focus on the item it was opened from, or on the one that closed when it was opened elsewhere (its address, the
  // bell). The place waits, pending, until the list has its rows: an item opened by its address can close before the
  // list's first read has answered. The list is virtualized: its rows for the restored position paint after the scroll
  // event, a few frames; an item that is not in the list (filtered out, not loaded) leaves the focus on the page's title.
  const fichaAbierta = useRef<number | null>(null)
  const volverPendiente = useRef<{ id: number; scrollTop: number | null } | null>(null)
  const tituloPaginaRef = useRef<HTMLHeadingElement>(null)
  const listaEsperando = (loading || isPending) && !items.length
  useEffect(() => {
    if (selected) { fichaAbierta.current = selected.id; volverPendiente.current = null; return }
    // Still under an item's address: another item is loading in its place (Back/Forward between items), not a close.
    // The list place and the item it was left on wait for the real close.
    if (getDetailIdFromPath('library') != null) return
    const cerrada = fichaAbierta.current
    if (cerrada != null) {
      fichaAbierta.current = null
      const lugar = volverA.current
      volverA.current = null
      volverPendiente.current = { id: lugar?.id ?? cerrada, scrollTop: lugar?.scrollTop ?? null }
    }
    const pendiente = volverPendiente.current
    if (!pendiente) return
    // Ideas has no list to go back to (it keeps its own place).
    if (tab !== 'contenido') { volverPendiente.current = null; return }
    if (listaEsperando) return
    volverPendiente.current = null
    const lista = listaRef.current ?? rejillaRef.current
    if (lista && pendiente.scrollTop != null) lista.scrollTop = pendiente.scrollTop
    // Only while the focus is nowhere (it was on the page that closed): a field focused meanwhile keeps it.
    const libre = () => !document.activeElement || document.activeElement === document.body
    let frames = 0
    let marco = 0
    let hecho = false
    const enfocar = () => {
      const destino = lista?.querySelector(`[data-library-id="${pendiente.id}"]`)
        ?.querySelector<HTMLElement>('.lib-title-link, .bib-tarjeta-abrir')
      if (!destino && lista && ++frames < 6) { marco = requestAnimationFrame(enfocar); return }
      hecho = true
      if (libre()) (destino ?? tituloPaginaRef.current)?.focus({ preventScroll: true })
    }
    enfocar()
    // A new render before the rows painted (a refresh that answered meanwhile): the next run tries again.
    return () => {
      if (hecho) return
      cancelAnimationFrame(marco)
      volverPendiente.current ??= pendiente
    }
  }, [selected, tab, listaEsperando, items])

  // La tabla solo se apaga si la espera se nota. Filtrar u ordenar tarda unos
  // milisegundos, y apagarla en cuanto sale la petición se veía como un
  // parpadeo: molestaba más que la propia espera y daba sensación de lentitud
  // justo cuando va rápido. Con una biblioteca enorme sí tarda, y entonces el
  // apagado aparece y dice que el clic ha hecho algo.
  const tarda = useTardanza((loading || isPending) && !!data)
  const refrescando = tarda ? ' bib-refrescando' : ''

  // La lista solo pinta lo que se ve (FilasVirtuales). Las series desplegadas
  // se pintan siempre, para no perder lo que tienen abierto al salir de vista.
  const listaRef = useRef<HTMLDivElement>(null)
  // Los pósters, igual: solo las filas de tarjetas que se ven (RejillaVirtual).
  const rejillaRef = useRef<HTMLDivElement>(null)
  const cabeceraRef = useRef<HTMLTableSectionElement>(null)
  // The list block itself (the CSS container): whether it is narrow enough to have folded the Tamaño column.
  const [listBlockRef, setBloqueLista] = useState<HTMLDivElement | null>(null)
  const [listFolded, setListaPlegada] = useState(false)
  useEffect(() => {
    if (!listBlockRef || typeof ResizeObserver === 'undefined') return
    const ro = new ResizeObserver(([e]) => setListaPlegada(e.contentRect.width <= FOLDED_LIST_PX))
    ro.observe(listBlockRef)
    return () => ro.disconnect()
  }, [listBlockRef])
  const [desplegadas, setDesplegadas] = useState<ReadonlySet<number>>(() => new Set())
  const alDesplegar = useCallback((id: number, abierta: boolean) => {
    setDesplegadas(prev => {
      if (prev.has(id) === abierta) return prev
      const sig = new Set(prev)
      if (abierta) sig.add(id); else sig.delete(id)
      return sig
    })
  }, [])
  const pintarFila = useCallback((item: LibraryItemResponse, i: number) => (
    <LibraryTreeRow
      item={item}
      depth={0}
      instances={instances}
      onSelect={openDetail}
      onAction={handleTreeAction}
      onReload={load}
      priority={i < LIST_PRIORITY_COUNT}
      onExpandedChange={alDesplegar}
      seleccionado={seleccion.has(item.id)}
      loteLleno={loteLleno}
      onAlternar={onToggleLote}
      variosTrackers={variosTrackers}
      temporadasMarcadas={temporadasMarcadas.get(item.id) ?? ''}
    />
  ), [instances, openDetail, handleTreeAction, load, alDesplegar, seleccion, loteLleno, onToggleLote, variosTrackers, temporadasMarcadas])

  // Modals/overlays, shared by the list view and the detail page so an action
  // triggered from the detail page (Subir/Petición) shows its window without
  // having to go back to the library first.
  const modals = (
    <>
      {requestItem && (
        <RequestFormModal item={requestItem} onClose={() => setRequestItem(null)} />
      )}
      {identificarItem && (
        <IdentificarTmdbModal item={identificarItem} onClose={() => setIdentificarItem(null)} onDone={alIdentificar} />
      )}
      {loteAbierto && (
        <SubidaPorLotesModal
          entradas={loteAbierto}
          onClose={() => setLoteAbierto(null)}
          onDone={() => { limpiarLote(); setModoSeleccion(false); load() }}
          onNavigate={onNavigate}
        />
      )}
    </>
  )

  // Dedicated detail page (Radarr/Sonarr-style) — shown in place of the list
  // when an item is selected, instead of a modal/card.
  // Ideas stays mounted, hidden, under a detail opened from it (same key in both returns): coming back finds the same
  // kind, search, rows shown and ticks.
  const ideas = tab === 'ideas' && <IdeasView onNavigate={onNavigate} onOpenDetail={openDetailById} />
  if (selected) {
    return (
      <div className="bib-pagina">
        {ideas && <div key="ideas" hidden>{ideas}</div>}
        <LibraryDetailPage
          item={selected}
          instances={instances}
          onBack={closeDetail}
          onSelect={openDetail}
          onAction={handleTreeAction}
          onOpenRequest={onNavigate ? openRequest : undefined}
          focusOnOpen={abiertaDesdeLaApp}
        />
        {modals}
      </div>
    )
  }

  // Every column filter, once: the list's header and the line of active filters (both views) read from here, so the
  // two can't name a value differently. Resolución, Source, Grupo and Proveedor can also hide a value.
  const resettingOffset = (set: (v: string[]) => void) => (v: string[]) => { set(v); setOffset(0) }
  const filterColumns: Record<string, { label: string; value: string[]; onChange: (v: string[]) => void; options: { value: string; label: string }[]; ocultable?: boolean }> = {
    tipo: { label: t('Tipo'), value: filterType, onChange: resettingOffset(setFilterType), options: [
      { value: '', label: t('Todos') }, ...(filterOptions?.types ?? []).map(tipo => ({ value: tipo, label: TYPE_LABELS[tipo] ?? tipo })),
    ] },
    resolucion: { label: t('Resolución'), value: searchQuality, onChange: resettingOffset(setSearchQuality), ocultable: true, options: [
      { value: '', label: t('Todas') }, ...qualityOptions.map(q => ({ value: q, label: q })),
    ] },
    source: { label: t('Source'), value: searchSource, onChange: resettingOffset(setSearchSource), ocultable: true, options: [
      { value: '', label: t('Todos') }, ...sourceOptions.map(s => ({ value: s, label: s })),
    ] },
    grupo: { label: t('Grupo'), value: searchGroup, onChange: resettingOffset(setSearchGroup), ocultable: true, options: [
      { value: '', label: t('Todos') }, ...groupOptions.map(g => ({ value: g, label: g })),
    ] },
    proveedor: { label: t('Proveedor'), value: searchProvider, onChange: resettingOffset(setSearchProvider), ocultable: true, options: [
      { value: '', label: t('Todos') }, ...providerOptions.map(p => ({ value: p, label: p })),
    ] },
    estado: { label: t('Estado'), value: filterStatus, onChange: resettingOffset(setFilterStatus), options: [
      { value: '', label: t('Todos') },
      // Through the same label map the badges use, or the filter
      // would offer "Error de importación" for a column showing
      // "Importación".
      ...(filterOptions?.statuses ?? []).map(s => ({ value: s, label: getLocalStatusInfo(s).label })),
    ] },
    origen: { label: t('Origen'), value: filterInstanceId, onChange: resettingOffset(setFilterInstanceId), options: [
      { value: '', label: t('Todos') },
      ...(filterOptions?.instances ?? []).map(inst => ({ value: String(inst.id), label: `${ORIGEN_LABELS[inst.type] ?? inst.type}: ${inst.name.length > 15 ? inst.name.slice(0, 15) + '…' : inst.name}` })),
    ] },
    espanol: { label: t('Español'), value: filterSpanish, onChange: resettingOffset(setFilterSpanish), options: [
      { value: '', label: t('Todos') },
      // Las etiquetas salen de la misma tabla que pinta la celda
      // (utils/castellano), para que el desplegable no pueda
      // ofrecer un nombre que la columna no usa.
      ...(filterOptions?.spanish_states ?? []).map(s => ({
        value: s,
        label: CASTELLANO_OPCIONES.find(o => o.value === s)?.label ?? s,
      })),
    ] },
    emu: { label: 'eMuwarez', value: filterEmu, onChange: resettingOffset(setFilterEmu), options: [
      { value: '', label: t('Todos') }, ...(filterOptions?.emu_states ?? []).map(s => ({ value: s, label: s === 'present' ? t('Sí') : t('No') })),
    ] },
    peticion: { label: t('Petición'), value: filterRequest, onChange: resettingOffset(setFilterRequest), options: [
      { value: '', label: t('Todas') }, ...(filterOptions?.request_statuses ?? []).map(s => ({ value: s, label: getRequestStatusName(s) })),
    ] },
  }
  const filtro = (id: keyof typeof filterColumns) => {
    const c = filterColumns[id]
    return <HeaderFilter label={c.label} value={c.value} onChange={c.onChange} options={c.options} ocultable={c.ocultable} />
  }

  // What is filtering right now, in words, each with its own way out: the list's header only lights the column, and
  // the posters had no sign at all of a filter set in the list (or of «Aportes», set from a notification). Only what
  // the page already holds: no request of its own.
  const catalanAudioLabel = t('Audio etiquetado en catalán')
  const changeCatalanAudio = (active: boolean) => { setFilterCatalanAudio(active); setOffset(0) }
  const activeFilters: { id: string; name: string; value: string; full?: string; remove: () => void }[] = [
    ...Object.entries(filterColumns).filter(([, c]) => c.value.length > 0).map(([id, c]) => {
      const { text, full } = shortFilterSummary(c.value, c.options)
      return { id, name: c.label, value: text, full, remove: () => c.onChange(NINGUNO) }
    }),
    ...(filterCatalanAudio ? [{
      id: 'catalanAudio', name: catalanAudioLabel, value: t('Sí'), remove: () => changeCatalanAudio(false),
    }] : []),
    ...(filterAporte ? [{
      id: 'aporte', name: t('Aportes'), value: filterAporte === 'yes' ? t('Aportas') : t('No aportas'),
      remove: () => { setFilterAporte(''); setOffset(0) },
    }] : []),
    ...(porIdentificar ? [{
      id: 'ident', name: t('Carpeta manual'), value: t('Por identificar'), remove: () => { setPorIdentificar(false); setOffset(0) },
    }] : []),
  ]

  // Se calcula una vez y se usa en dos sitios (la tabla real y su esqueleto
  // de carga, más abajo) para que no haya dos copias de las columnas que
  // acaben diciendo cosas distintas.
  const sizeSort = { desc: 'size_desc', asc: 'size_asc', sortBy, onSort: (v: string) => { setSortBy(v); setOffset(0) } }
  // A folded list sorts by size from Calidad's header: that header, the one showing, says so.
  const sizeSortInQuality = listFolded && (sortBy === 'size_desc' || sortBy === 'size_asc')
    ? (sortBy === 'size_desc' ? 'descending' : 'ascending') : undefined
  // Each grouped header is named by its column («Calidad»), not by the list of filter buttons it holds, which a screen
  // reader would repeat on every cell.
  const tableHeadRow = (
    <tr>
      {/* Every grouped column holds two lines, and its header mirrors them: the filters of the top line over the
          filters of the bottom one (Calidad: Resolución and Source over Grupo and Proveedor). */}
      <th className="bib-col-titulo" aria-label={t('Título')}>
        <div className="bib-cab-doble">
          <span className="bib-cab-linea"><span className="bib-cab-nombre">{t('Título')}</span></span>
          {/* The type sits under the title (it is no column): its filter keeps the column's name. */}
          <span className="bib-cab-linea">{filtro('tipo')}</span>
        </div>
      </th>
      <th className="bib-col-doble bib-col-quality" aria-label={t('Calidad')} aria-sort={sizeSortInQuality}>
        <div className="bib-cab-doble">
          <span className="bib-cab-linea">{filtro('resolucion')}{filtro('source')}</span>
          <span className="bib-cab-linea">
            {filtro('grupo')}{filtro('proveedor')}
            {/* A narrow window has no Tamaño column: the size goes on this line of the cells, and its sort here. */}
            <SortButton label={t('Tamaño')} nombre={t('Ordenar por tamaño')} {...sizeSort} className="bib-orden-en-calidad" />
          </span>
        </div>
      </th>
      <th className="bib-col-doble" aria-label={t('Estado')}>
        <div className="bib-cab-doble">
          <span className="bib-cab-linea">{filtro('estado')}</span>
          <span className="bib-cab-linea">{filtro('origen')}</span>
        </div>
      </th>
      <th className="bib-col-doble" aria-label="eMuwarez">
        <div className="bib-cab-doble">
          <span className="bib-cab-linea">{filtro('espanol')}{filtro('emu')}</span>
          <span className="bib-cab-linea">{filtro('peticion')}</span>
        </div>
      </th>
      <HeaderSort label={t('Tamaño')} {...sizeSort} />
      {/* Its own id: on a phone the middle columns go, and each row's actions cell names this header (`headers`)
          instead of whichever one ends up above it. */}
      <th className="col-actions" id="bib-cab-acciones">
        <span className="bib-cab-linea"><span className="bib-cab-nombre">{t('Acciones')}</span></span>
      </th>
    </tr>
  )

  // «Quitar filtros» goes away with the filters: the focus goes to the search box (-1: no chip left to take it).
  const clearFiltersAndSearch = () => { focusAfterRemove.current = -1; quitarFiltros() }
  const sinResultados = {
    title: t('Sin resultados'),
    body: t('Nada de la biblioteca cumple estos filtros.'),
    action: <button className="btn btn-primary btn-sm" onClick={clearFiltersAndSearch}>{t('Quitar filtros')}</button>,
  }

  // The saved view the filters match exactly, if any (the one applied first, when two hold the same filters); once a
  // filter changes they unfold on their own. «Por identificar» is no view filter: with it on, nothing folds.
  const isViewMatch = (v: VistaGuardada) => mismosFiltros(v.filtros, filtrosDeAhora)
  const matchingView = activeFilters.length > 1 && !porIdentificar
    ? vistas.find(v => v.id === baseViewId && isViewMatch(v)) ?? vistas.find(isViewMatch)
    : undefined
  const filtersFolded = !!matchingView && !viewFiltersOpen

  const showFilterLine = activeFilters.length > 0 || vistas.length > 0 || hayAlgoQueGuardar(filtrosDeAhora)
    || !!(data && resumenResultados) || (!!data && hayMas) || fallaMas

  return (
    <div data-tour="library-content" className="bib-pagina">
      <div className="page-header">
        <div>
          <h1 className="page-title" ref={tituloPaginaRef} tabIndex={-1}>{t('Biblioteca')}</h1>
          <div className="page-subtitle">
            {/* Cuenta ARCHIVOS (películas + capítulos que tienes), no filas de la
                tabla: enseñando las filas, una serie con 90 capítulos contaba 1.
                Por eso no cambia al filtrar — la pregunta es "cuánto tengo". */}
            {/* Mientras carga no se sabe cuántos hay: "Sin elementos" mentía. */}
            {archivos > 0
              ? archivos === 1 ? t('1 archivo sincronizado') : t('{n} archivos sincronizados', { n: formatNumero(archivos) })
              : loading && !data ? t('Contando archivos…') : t('Sin elementos')}
          </div>
        </div>
        <div className="bib-acciones">
          <Tooltip content={t('Consulta tus instancias de Radarr/Sonarr y actualiza la biblioteca local (títulos, rutas, estado en disco y nomenclatura).')}>
            <button
              className={`btn btn-sm ${libSyncing ? 'btn-primary' : 'btn-secondary'}`}
              onClick={startLibrarySync}
              disabled={isAnySyncing}
            >
              {libSyncing
                ? <><span className="spinner bib-spinner" /> {t('Sincronizando…')}</>
                : t('↻ Sincronizar biblioteca')}
            </button>
          </Tooltip>
          <EmuSyncButton />
        </div>
      </div>

      <div className="segmented segmented-text bib-pestanas" role="group" aria-label={t('Qué ver de la biblioteca')}>
        <button type="button" className="segmented-option" aria-pressed={tab === 'contenido'} onClick={() => chooseTab('contenido')}>
          {t('Contenido')}
        </button>
        <button type="button" className="segmented-option" aria-pressed={tab === 'ideas'} onClick={() => chooseTab('ideas')}
          title={t('Lo que podrías subir o pedir aunque nadie lo haya pedido')}>
          {t('Ideas')}
        </button>
      </div>

      {ideas ? <div key="ideas">{ideas}</div> : <>
      {/* Search by title + filters + view modes, all on one line */}
      <div className="filters-bar">
        <input
          type="search"
          name="buscar"
          autoComplete="off"
          ref={searchRef}
          aria-label={t('Buscar título')}
          className="form-input bib-buscar"
          placeholder={t('Buscar título…')}
          value={search}
          onChange={e => { setSearch(e.target.value); if (!e.target.value) { setOffset(0) } }}
          onKeyDown={e => e.key === 'Enter' && applyFilters()}
        />
        <select className="form-input form-select bib-orden" aria-label={t('Orden')} value={sortBy} onChange={e => { setSortBy(e.target.value); setOffset(0) }}>
          <option value="title_asc">{t('Orden: Título (A-Z)')}</option>
          <option value="title_desc">{t('Orden: Título (Z-A)')}</option>
          <option value="updated_desc">{t('Orden: RR (Reciente)')}</option>
          <option value="year_desc">{t('Orden: Año (Nuevo)')}</option>
          <option value="year_asc">{t('Orden: Año (Antiguo)')}</option>
          <option value="size_desc">{t('Orden: Tamaño (Más)')}</option>
          <option value="size_asc">{t('Orden: Tamaño (Menos)')}</option>
        </select>
        <Tooltip content={t('Marca películas, series o temporadas para subirlas de una vez')}>
          <button
            type="button"
            className={`btn btn-secondary btn-sm${modoSeleccion ? ' lote-boton-activo' : ''}`}
            onClick={alternarModoSeleccion}
            aria-pressed={modoSeleccion}
          >
            {t('Seleccionar')}
          </button>
        </Tooltip>
        <button
          type="button"
          className={`btn btn-secondary btn-sm${filterCatalanAudio ? ' lote-boton-activo' : ''}`}
          onClick={() => changeCatalanAudio(!filterCatalanAudio)}
          aria-pressed={filterCatalanAudio}
        >
          {catalanAudioLabel}
        </button>
        {hayCarpeta && (totalPorIdentificar > 0 || porIdentificar) && (
          <Tooltip content={t('Lo de tus carpetas manuales que falta confirmar en TMDb: hasta entonces no se puede subir')}>
            <button
              type="button"
              className={`btn btn-secondary btn-sm${porIdentificar ? ' lote-boton-activo' : ''}`}
              onClick={() => { setPorIdentificar(v => !v); setOffset(0) }}
              aria-pressed={porIdentificar}
            >
              {t('Por identificar')} <span className="badge status-pending">{formatNumero(totalPorIdentificar)}</span>
            </button>
          </Tooltip>
        )}
        {porIdentificar && items.some(i => i.sugerencia_tmdb && i.sugerencia_tmdb.origen !== 'ia') && (
          <Tooltip content={t('Acepta la ficha que el escaneo encontró en TMDb en cada una que la tenga; las demás siguen por identificar')}>
            <button type="button" className="btn btn-primary btn-sm" onClick={confirmarSugeridas} disabled={confirmandoSugeridas}>
              {confirmandoSugeridas ? t('Confirmando…') : t('Confirmar las sugeridas')}
            </button>
          </Tooltip>
        )}
        {aviso && <span role="status" className={aviso.error ? 'error-text' : 'text-muted'}>{aviso.texto}</span>}
        {/* La tabla apagada sola no decía que estuviera cargando. */}
        {tarda && (
          <span role="status" className="bib-cargando">
            <span className="spinner bib-spinner" /> {t('Cargando…')}
          </span>
        )}
        <SelectorDeVista modo={viewMode} onCambiar={setViewMode} />
      </div>

      {/* The filters line, the same in both views: each column filter that is on, with its value and its own ✕
          («Quitar filtros» once there are several), the saved views beside them, and how many rows that leaves.
          Gone when there is none of it. */}
      {/* The count's live region stays mounted (a region created already holding its text is often not read): a
          screen reader hears the new count after a filter, a search or a chip's ✕. The visible copy is in the line. */}
      <span className="solo-lector" role="status">{data && resumenResultados}</span>
      {showFilterLine && (
        <div className="bib-filtros-activos">
          {matchingView && (
            <button type="button" className={`bib-chip bib-chip-plegado${filtersFolded ? '' : ' abierto'}`} aria-expanded={!filtersFolded}
              aria-controls={filtersFolded ? undefined : 'bib-chips'} title={activeFilters.map(f => `${f.name}: ${f.full ?? f.value}`).join('\n')}
              onClick={() => setViewFiltersOpen(filtersFolded)}>
              <span className="bib-chip-texto">{t('{n} filtros de «{name}»', { n: activeFilters.length, name: matchingView.nombre })}</span>
              <svg aria-hidden="true" className="bib-chip-flecha" width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round"><path d="m6 9 6 6 6-6" /></svg>
            </button>
          )}
          {activeFilters.length > 0 && !filtersFolded && (
            <ul ref={chipsRef} id="bib-chips" className="bib-chips" aria-label={t('Filtros puestos')}>
              {activeFilters.map((f, i) => (
                <li key={f.id} className="bib-chip">
                  <span className="bib-chip-texto" title={`${f.name}: ${f.full ?? f.value}`}>{f.name}: <strong>{f.value}</strong></span>
                  <button type="button" className="bib-chip-quitar" onClick={() => { focusAfterRemove.current = i; f.remove() }}
                    aria-label={t('Quitar el filtro {name}', { name: f.name })} title={t('Quitar el filtro {name}', { name: f.name })}>
                    <svg aria-hidden="true" width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round"><path d="M6 6l12 12M18 6 6 18" /></svg>
                  </button>
                </li>
              ))}
            </ul>
          )}
          {activeFilters.length > 1 && (
            <button type="button" className="btn btn-secondary btn-sm" onClick={clearFiltersAndSearch}>{t('Quitar filtros')}</button>
          )}
          <VistasGuardadas vistas={vistas} actual={filtrosDeAhora} onAplicar={aplicarVista} base={baseViewId} onGuardar={guardarVista} onOverwrite={overwriteView} onQuitar={quitarVista} />
          <span className="bib-filtros-fin">
            <span className="text-muted" aria-hidden="true">{data && resumenResultados}</span>
            {data && hayMas && (
              <button className="btn btn-secondary btn-sm" onClick={cargarMas} disabled={cargandoMas || loading || isPending}>
                {cargandoMas ? t('Cargando…') : t('Cargar más')}
              </button>
            )}
            {fallaMas && <span className="text-muted">{t('No se pudieron cargar más filas')}</span>}
          </span>
        </div>
      )}

      {(loading || isPending) && !items.length ? (
        viewMode === 'list' ? (
          <div className="activity-section bib-bloque-lista">
            <div className="bib-scroll">
              <table className="data-table bib-tabla">
                <thead>{tableHeadRow}</thead>
                <tbody><LibraryTableSkeleton /></tbody>
              </table>
            </div>
          </div>
        ) : (
          <div className="activity-section bib-bloque-rejilla">
            <LibraryGridSkeleton />
          </div>
        )
      ) : error ? (
        <ErrorState message={error} onRetry={() => load()} />
      ) : items.length === 0 && !filtrando ? (
        <EmptyState
          icon={<IconoLibros />}
          title={t('Biblioteca vacía')}
          body={t('Añade instancias Radarr/Sonarr o una carpeta manual en la sección Instancias y sincroniza para ver el contenido aquí.')}
        />
      ) : items.length === 0 && viewMode !== 'list' ? (
        // Inside the panel, as the list's empty row: no state floats on the bare page.
        <div className="activity-section bib-bloque-rejilla bib-rejilla-vacia">
          <EmptyState icon={<IconoLibros />} {...sinResultados} />
        </div>
      ) : viewMode !== 'list' ? (
        <div ref={rejillaRef} className={`activity-section bib-bloque-rejilla${refrescando}`}>
          <RejillaVirtual
            items={items}
            clave={claveDeItem}
            minimo={phone ? POSTER_MIN_WIDTH_PHONE : POSTER_MIN_WIDTH}
            hueco={16}
            contenedor={rejillaRef}
            pintar={(item, i) => (
              <PosterCard
                item={item} onSelect={openDetail} onAction={handleTreeAction} priority={i < GRID_PRIORITY_COUNT}
                seleccionado={seleccion.has(item.id)} loteLleno={loteLleno} onToggle={onToggleLote}
                onIdentificar={setIdentificarItem}
                variosTrackers={variosTrackers}
              />
            )}
          />
        </div>
      ) : (
        <div ref={setBloqueLista} className={`activity-section bib-bloque-lista${refrescando}`}>
          <div ref={listaRef} className="bib-scroll">
            <table className="data-table bib-tabla">
              <thead ref={cabeceraRef}>{tableHeadRow}</thead>
              {items.length === 0 ? (
                <FilaVacia columnas={LIST_COLUMNS} icon={<IconoLibros />} {...sinResultados} />
              ) : (
                <FilasVirtuales
                  items={items}
                  clave={claveDeItem}
                  alturaEstimada={LIST_ROW_HEIGHT}
                  columnas={LIST_COLUMNS}
                  contenedor={listaRef}
                  cabecera={cabeceraRef}
                  fijas={desplegadas}
                  pintar={pintarFila}
                />
              )}
            </table>
          </div>
        </div>
      )}

      {modoSeleccion && (
        <BarraLote
          total={totalSeleccion}
          ocultas={ocultasPorFiltro}
          onSubir={() => setLoteAbierto([...seleccion.values()].map(item => ({ item })))}
          onLimpiar={limpiarLote}
        />
      )}
      </>}

      {modals}
    </div>
  )
}
