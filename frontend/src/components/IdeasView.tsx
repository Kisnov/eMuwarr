import { Suspense, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { getDashboardRecommendations, type DashboardRecommendationItem } from '../api/dashboard'
import { getLibraryItem } from '../api/library'
import type { LibraryItemResponse } from '../types/api'
import { EmptyState } from './EmptyState'
import { ErrorState } from './ErrorState'
import { IconoEstrella } from './Iconos'
import { LoadingState } from './LoadingState'
import { RequestFormModal } from './RequestFormModal'
import { FilaRecomendacion, type RowSelection } from './hoy/FilaRecomendacion'
import { BarraLote } from './lote/BarraLote'
import { useSync } from '../context/SyncContext'
import { useAlSalir, useAvisoALaVista } from '../context/SeccionVisible'
import { useSeleccionLote } from '../hooks/useSeleccionLote'
import { abrirAsistente, useAlEncolarSubida } from '../utils/asistenteSesion'
import { repartirRecomendaciones } from '../utils/hoy'
import { lazyConReintento } from '../utils/lazyConReintento'
import { MAX_ELEMENTOS_LOTE, claveDelPanel, lostRowsMessage, prepareRecommendationBatch, type EntradaLote } from '../utils/lote'
import { t } from '../i18n'

const SubidaPorLotesModal = lazyConReintento(() => import('./lote/SubidaPorLotesModal').then(m => ({ default: m.SubidaPorLotesModal })))

type Kind = 'unicos' | 'mejoras' | 'faltantes'
type Filter = 'todo' | Kind

// How many rows each kind shows before «Ver N más»: the whole list can run to hundreds.
const PAGE_ROWS = 40

// `short`: the filter's label, which has to fit a phone's width with the other three.
const KINDS: { kind: Kind; title: string; short: string; help: string }[] = [
  { kind: 'unicos', title: t('Contenido único'), short: t('Únicos'), help: t('No está en eMuwarez y tu copia se puede subir.') },
  { kind: 'mejoras', title: t('Mejoras posibles'), short: t('Mejoras'), help: t('Ya está en eMuwarez, pero tu copia aporta algo: más resolución, mejor source o códec, o castellano.') },
  { kind: 'faltantes', title: t('Faltantes'), short: t('Faltantes'), help: t('Episodios o temporadas que te faltan y podrías pedir a eMuwarez.') },
]

// For the search: case and accents don't count («Hablame» finds «Háblame»).
const fold = (s: string) => s.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase()

/**
 * Biblioteca's «Ideas» tab (/library/ideas): what in your library you could upload or ask for though nobody has
 * requested it. It used to fold under the Panel's «Listo para subir», where half a screen was too little for it; here
 * each kind has room, a count, a search and the same «Seleccionar» → «Subir seleccionadas» as the Panel.
 */
export function IdeasView({ onNavigate, onOpenDetail }: {
  onNavigate?: (page: string) => void
  // The row's title: its detail, in Biblioteca.
  onOpenDetail: (id: number) => void
}) {
  const [items, setItems] = useState<DashboardRecommendationItem[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [filter, setFilter] = useState<Filter>('todo')
  const [search, setSearch] = useState('')
  const [shown, setShown] = useState<Record<Kind, number>>({ unicos: PAGE_ROWS, mejoras: PAGE_ROWS, faltantes: PAGE_ROWS })
  const [actionError, setActionError] = useState<string | null>(null)
  const [requestItem, setRequestItem] = useState<LibraryItemResponse | null>(null)
  const [selecting, setSelecting] = useState(false)
  const [batch, setBatch] = useState<EntradaLote[] | null>(null)
  const {
    total, lleno, alternar, limpiar, tiene, vigente,
  } = useSeleccionLote<DashboardRecommendationItem, string>(MAX_ELEMENTOS_LOTE, claveDelPanel)
  // While an item is being fetched to open the wizard, the form or a batch: a second click does nothing.
  const opening = useRef(false)
  // Each exit from the section bumps it: a batch still waiting for its items doesn't open when you come back.
  const exits = useRef(0)
  useAlSalir(() => {
    exits.current++
    limpiar()
    setSelecting(false)
    setBatch(null)
  })

  const load = useCallback(async () => {
    try {
      // Every row (0 = no limit): the Panel's list stops at its recent-activity limit, requests first.
      const { items: rows } = await getDashboardRecommendations(0)
      setItems(rows)
      setError(null)
    } catch (e) {
      setError(e instanceof Error ? e.message : t('No se pudieron cargar las ideas'))
    }
  }, [])
  useEffect(() => { void load() }, [load])
  useAlEncolarSubida(() => { void load() })
  // A sync that ends (or coming back to the tab) and a task that ends (catalog, requests) change what is an idea.
  const { lastInvalidatedAt } = useSync()
  useEffect(() => { if (lastInvalidatedAt) void load() }, [lastInvalidatedAt, load])
  // Every row, so a hidden section waits until it is seen again (see useAvisoALaVista).
  useAvisoALaVista('tarea-terminada', () => { void load() })

  const split = useMemo(() => repartirRecomendaciones(items ?? []), [items])
  const byKind = useMemo(() => {
    const q = fold(search.trim())
    const keep = (rows: DashboardRecommendationItem[]) => (q ? rows.filter(r => fold(r.content_name).includes(q)) : rows)
    return { unicos: keep(split.unicos), mejoras: keep(split.mejoras), faltantes: keep(split.faltantes) }
  }, [split, search])
  const counts = { unicos: split.unicos.length, mejoras: split.mejoras.length, faltantes: split.faltantes.length }
  const all = counts.unicos + counts.mejoras + counts.faltantes
  // A kind left empty by a reload shows everything again, instead of a list that can't come back.
  const current: Filter = filter !== 'todo' && counts[filter] === 0 ? 'todo' : filter
  const visibleKinds = KINDS.filter(k => (current === 'todo' || current === k.kind) && byKind[k.kind].length > 0)

  const openItem = async (item: DashboardRecommendationItem, how: 'subir' | 'pedir') => {
    if (opening.current) return
    opening.current = true
    setActionError(null)
    const exitsBefore = exits.current
    try {
      const libItem = await getLibraryItem(item.id)
      // Left the section while it loaded: nothing opens over whatever you went to.
      if (exits.current !== exitsBefore) return
      if (how === 'pedir') setRequestItem(libItem)
      else abrirAsistente({ item: libItem, origen: 'library' })
    } catch {
      setActionError(t('No se pudo abrir ese contenido: puede que ya no esté en la biblioteca tras la última sincronización.'))
    } finally {
      opening.current = false
    }
  }
  const openDetail = (item: DashboardRecommendationItem) => onOpenDetail(item.id)
  const uploadTicked = async () => {
    if (opening.current) return
    opening.current = true
    setActionError(null)
    try {
      const exitsBefore = exits.current
      const ready = await prepareRecommendationBatch(vigente, getLibraryItem, () => exits.current === exitsBefore)
      if (!ready) return
      if (ready.lost.length > 0) setActionError(lostRowsMessage(ready.lost))
      if (ready.entries.length > 0) setBatch(ready.entries)
    } finally {
      opening.current = false
    }
  }
  const rowSelection: RowSelection = { activa: selecting, tiene, alternar, lleno }
  const toggleSelecting = () => {
    if (selecting) limpiar()
    setSelecting(s => !s)
  }

  const selectButton = counts.unicos + counts.mejoras > 0 && (
    <button type="button" className={`btn btn-secondary btn-sm ideas-seleccionar${selecting ? ' lote-boton-activo' : ''}`}
      aria-pressed={selecting} onClick={toggleSelecting} title={t('Marca varias para subirlas de una vez')}>
      {t('Seleccionar')}
    </button>
  )

  if (items === null) {
    return (
      <div className="ideas-pagina">
        {error ? <ErrorState title={t('No se pudo cargar')} message={error} onRetry={() => void load()} /> : <LoadingState />}
      </div>
    )
  }

  return (
    <>
      {requestItem && <RequestFormModal item={requestItem} onClose={() => setRequestItem(null)} />}
      {batch && (
        <Suspense fallback={null}>
          <SubidaPorLotesModal
            entradas={batch}
            onClose={() => setBatch(null)}
            onDone={() => { limpiar(); setSelecting(false); void load() }}
            onNavigate={onNavigate}
          />
        </Suspense>
      )}
      <div className="ideas-pagina">
        {error && (
          <div className="panel-aviso-carga" role="status">
            <span>{error}</span>
            <button type="button" className="btn btn-secondary btn-sm" onClick={() => void load()}>{t('Reintentar')}</button>
          </div>
        )}
        {actionError && <div className="panel-error-accion" role="alert">{actionError}</div>}

        {all === 0 ? (
          <EmptyState
            icon={<IconoEstrella />}
            title={t('Ninguna idea por ahora')}
            body={t('Cuando tengas algo que eMuwarez no tiene, una copia mejor que la suya o episodios que te faltan, saldrá aquí.')}
          />
        ) : (
          <>
            <div className="ideas-barra" role="search">
              <div className="segmented segmented-text" role="group" aria-label={t('Qué ideas ver')}>
                {([['todo', t('Todas'), all], ...KINDS.map(k => [k.kind, k.short, counts[k.kind]])] as [Filter, string, number][]).map(([value, label, n]) => (
                  <button key={value} type="button" className="segmented-option" aria-pressed={current === value}
                    disabled={n === 0 && value !== 'todo'} onClick={() => setFilter(value)}>
                    {label} <span className="ideas-cuenta">{n}</span>
                  </button>
                ))}
              </div>
              <input
                type="search" className="form-input ideas-buscar" placeholder={t('Buscar por título…')}
                aria-label={t('Buscar ideas por título')} value={search} onChange={e => setSearch(e.target.value)}
                autoComplete="off" spellCheck={false}
              />
              {selectButton}
            </div>

            {visibleKinds.length === 0 ? (
              <EmptyState title={t('Nada coincide')} body={t('Prueba con otra búsqueda.')} />
            ) : visibleKinds.map(({ kind, title, help }) => {
              const rows = byKind[kind]
              const limit = shown[kind]
              return (
                <section key={kind} className="activity-section ideas-grupo" aria-labelledby={`ideas-${kind}`}>
                  <header className="ideas-grupo__cabecera">
                    <h2 id={`ideas-${kind}`} className="ideas-grupo__titulo">{title} <span className="ideas-cuenta">{rows.length}</span></h2>
                    <p className="ideas-grupo__ayuda">{help}</p>
                  </header>
                  <ul className="panel-lista ideas-lista">
                    {rows.slice(0, limit).map(item => (
                      <FilaRecomendacion
                        key={kind === 'faltantes' ? `${item.id}-${item.season_number ?? ''}` : item.id}
                        item={item}
                        extra={kind === 'faltantes' && item.missing_count ? t('faltan {n}', { n: item.missing_count }) : undefined}
                        onVerFicha={openDetail}
                        seleccion={kind === 'faltantes' ? undefined : rowSelection}
                        accion={kind === 'faltantes'
                          ? <button type="button" className="btn btn-secondary btn-sm" onClick={() => void openItem(item, 'pedir')}>{t('Pedir')}</button>
                          : <button type="button" className="btn btn-secondary btn-sm" onClick={() => void openItem(item, 'subir')}>{t('Subir')}</button>}
                      />
                    ))}
                  </ul>
                  {rows.length > limit && (
                    <div className="ideas-grupo__pie">
                      <button type="button" className="btn btn-ghost btn-sm"
                        onClick={() => setShown(s => ({ ...s, [kind]: s[kind] + PAGE_ROWS }))}>
                        {t('Ver {n} más', { n: Math.min(PAGE_ROWS, rows.length - limit) })}
                      </button>
                    </div>
                  )}
                </section>
              )
            })}
          </>
        )}
        {selecting && (
          <BarraLote
            className="sticky-action-bar" total={total}
            vacia={t('Marca lo que quieras subir de una vez')}
            textoSubir={t('Subir seleccionadas ({n})', { n: total })}
            onSubir={() => void uploadTicked()} onLimpiar={limpiar}
          />
        )}
      </div>
    </>
  )
}
