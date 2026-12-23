import { useState, useCallback, useEffect, useMemo, useRef, memo, type MouseEvent } from 'react'
import { getLibrary } from '../api/library'
import type { LibraryItemResponse, InstanceSafeResponse } from '../types/api'
import { StatusBadge } from './StatusBadge'
import { SpanishBadge, EmuBadge, RequestBadge } from './LibraryBadges'
import { formatBytes } from '../utils/format'
import { buildDeepLink, posterUrl, listDisplayTitle, tituloEnFicha } from '../utils/libraryItem'
import { ServiceLabel } from './ServiceIcon'
import { ProviderTag } from './ProviderIcon'
import { estadoCastellano } from '../utils/castellano'
import { GrupoDeLaFila, LineaDeCalidad, withSpaces } from './LineaDeCalidad'
import { LibraryActionButtons } from './LibraryActionButtons'
import { useTooltip } from './Tooltip'
import { DetailTitleText } from './DetailCard'
import { IconoDesplegar, IconoTipo } from './Iconos'
import { CasillaLote } from './lote/CasillaLote'
import { ChipPorIdentificar } from './ChipPorIdentificar'
import { razonNoMarcable, seleccionableEnLote } from '../utils/lote'
import { t } from '../i18n'

const NESTED_PAGE_SIZE = 25
// Título, Calidad, Estado, eMuwarez, Tamaño and Acciones: every grouped column holds two lines (see LibraryPage's header).
export const LIBRARY_COLUMNS = 6
// Seasons per series — well under the API's max limit=500 (a season list
// is never paginated, unlike episodes), but still bounded defensively.
const MAX_SEASONS_PER_SERIES = 500

export type LibraryActionKind = 'upload' | 'request' | 'identificar'

interface LibraryTreeRowProps {
  item: LibraryItemResponse
  depth: number
  instances: InstanceSafeResponse[]
  onSelect: (item: LibraryItemResponse) => void
  onAction: (kind: LibraryActionKind, item: LibraryItemResponse) => void
  // Called after a nomenclature check so the list can refresh the badges.
  onReload?: () => void
  // Compact mode (used inside a Series detail): hides the Actualizado and
  // Acciones columns.
  compact?: boolean
  // Above-the-fold rows (top of the list on initial load) — eager + high
  // fetch priority so their poster is already there instead of popping in
  // as the browser's own lazy-load catches up.
  priority?: boolean
  // Avisa al desplegar y plegar. La lista de Biblioteca solo pinta las filas
  // que se ven (FilasVirtuales), y así mantiene montada una serie desplegada
  // aunque salga de la pantalla: dentro guarda sus temporadas y su página.
  onExpandedChange?: (id: number, expanded: boolean) => void
  // «Subir por lotes»: con `onAlternar`, una película, una serie o una temporada lleva su casilla dentro de la
  // celda del título (sin columna nueva); un capítulo no. Va un booleano y una función estable, nunca la selección
  // entera: rompería el memo de cada fila. Una serie se lo pasa a sus temporadas, no una temporada a sus
  // capítulos; la ficha (LibraryChildrenSection) no lo pasa.
  seleccionado?: boolean
  loteLleno?: boolean
  onAlternar?: (item: LibraryItemResponse) => void
  // Más de un tracker con clave: los idiomas los mira el lote (razonNoMarcable).
  variosTrackers?: boolean
  // Solo en una serie: los ids de sus temporadas marcadas, separados por comas («» si ninguna). Un texto y no un
  // Set, para que el memo compare por valor: marcar algo de otra serie no repinta esta.
  temporadasMarcadas?: string
  // En la tabla de la ficha de una serie o temporada: el título sin el nombre de la serie (ver tituloEnFicha).
  tituloCorto?: boolean
}

// Series -> Season -> Episode collapsible tree, one row per level, reused
// as-is in the list view, the small detail modal (for a selected Series),
// and the large "Serr-style" detail card. Series/season rows are rollup
// entities with no file of their own, so their Nomenclatura/Campos/Subir
// buttons are placeholders here — the batch action wiring for them lands
// in Phase 6; showing them disabled-with-explanation now avoids calling
// single-item endpoints with a rollup id that would error.
// Memoized: the list can hold hundreds of rows, and typing in the title
// search box (LibraryPage's own `search` state) used to re-render every one
// of them on every keystroke even though their own props hadn't changed —
// this (plus onSelect/onAction/onReload staying referentially stable at the
// call site) is what makes that skip actually happen.
export const LibraryTreeRow = memo(function LibraryTreeRow({ item, depth, instances, onSelect, onAction, onReload, compact = false, priority = false, onExpandedChange, seleccionado = false, loteLleno = false, onAlternar, variosTrackers = false, temporadasMarcadas = '', tituloCorto = false }: LibraryTreeRowProps) {
  const [expanded, setExpanded] = useState(false)
  const [children, setChildren] = useState<LibraryItemResponse[]>([])
  const [childTotal, setChildTotal] = useState(0)
  const [childOffset, setChildOffset] = useState(0)
  const [loadingChildren, setLoadingChildren] = useState(false)
  const [errorHijos, setErrorHijos] = useState(false)
  const hijosVistos = useRef(0)
  hijosVistos.current = children.length
  // Solo vale la última petición de hijos: pulsar «Siguiente» varias veces seguidas lanza varias.
  const ultimaCargaHijos = useRef(0)
  const deepLink = buildDeepLink(item, instances)
  const { triggerProps: originTip, tooltipNode: originTooltip } = useTooltip(deepLink ? t('Abrir en {name}', { name: item.instance_name ?? item.instance_type ?? '' }) : null)
  const { triggerProps: expandTip, tooltipNode: expandTooltip } = useTooltip(expanded ? t('Ocultar') : t('Desplegar'))

  // Desmontada desplegada (un filtro la ha quitado de la lista): que la lista
  // deje de tenerla por abierta, o la seguiría pintando fuera de la vista.
  const expandedRef = useRef(expanded)
  expandedRef.current = expanded
  useEffect(() => () => {
    if (expandedRef.current) onExpandedChange?.(item.id, false)
    // eslint-disable-next-line react-hooks/exhaustive-deps -- solo al desmontar; lee expanded por la ref
  }, [])

  const isSeries = item.item_type === 'series'
  const isSeason = item.item_type === 'season'
  const expandable = isSeries || isSeason              // has children to load
  // Episodes are leaf rows: no dropdown — their title opens their own detail
  // card, which is where you consult their data.
  const canExpand = expandable
  const childType = isSeries ? 'season' : 'episode'
  const marcadasHijas = useMemo(
    () => new Set(temporadasMarcadas.split(',').filter(Boolean).map(Number)), [temporadasMarcadas])

  // `porDetras`: refresca lo que ya se ve sin cambiarlo por «Cargando…»; si falla se queda lo de antes.
  const loadChildren = useCallback(async (off: number, porDetras = false) => {
    const esta = ++ultimaCargaHijos.current
    if (!porDetras) {
      setLoadingChildren(true)
      setErrorHijos(false)
    }
    try {
      const result = await getLibrary({
        parent_id: item.id,
        type: childType,
        limit: isSeries ? MAX_SEASONS_PER_SERIES : NESTED_PAGE_SIZE,
        offset: isSeries ? 0 : off,
      })
      if (esta !== ultimaCargaHijos.current) return
      setChildren(result.items)
      setChildTotal(result.total)
      setChildOffset(off)
      setErrorHijos(false)
    } catch {
      if (esta !== ultimaCargaHijos.current) return
      // Una recarga por detrás que falla deja lo que ya se ve; sin nada que ver, es un error como otro.
      if (porDetras && hijosVistos.current > 0) return
      setChildren([])
      setChildTotal(0)
      setErrorHijos(true)
    } finally {
      if (esta === ultimaCargaHijos.current) setLoadingChildren(false)
    }
  }, [item.id, childType, isSeries])

  // La lista se recarga (sincronización, filtro, acción) y trae la fila nueva: lo desplegado se refresca,
  // porque la fila sigue montada con sus temporadas o capítulos de antes.
  const paginaDeHijos = useRef(0)
  paginaDeHijos.current = childOffset
  useEffect(() => {
    if (expandedRef.current && expandable) loadChildren(paginaDeHijos.current, true)
    // eslint-disable-next-line react-hooks/exhaustive-deps -- solo cuando llega la fila nueva; expanded y la página van por refs
  }, [item])

  function toggle() {
    if (expanded) {
      setExpanded(false)
      onExpandedChange?.(item.id, false)
      return
    }
    setExpanded(true)
    onExpandedChange?.(item.id, true)
    // Only series/season load child rows; an episode just reveals its own
    // inline detail panel (no children to fetch).
    if (expandable && children.length === 0) loadChildren(0)
  }

  const indent = depth * 20
  const colSpan = compact ? LIBRARY_COLUMNS - 1 : LIBRARY_COLUMNS
  // Las filas hijas (temporadas y capítulos de una serie abierta) se leen como un nivel más adentro; la marcada
  // para el lote y la abierta se distinguen sin tocar el alto de la fila.
  const clasesFila = ['bib-fila', 'clickable', depth > 0 && 'bib-fila-hija', expanded && 'bib-fila-abierta', seleccionado && 'bib-fila-marcada']
    .filter(Boolean).join(' ')
  // Un capítulo (o una fila anidada) sin póster no reserva el hueco de la carátula: son las filas más numerosas y
  // sin ella caben el doble en pantalla.
  const sinMiniatura = !item.poster_url && (item.item_type === 'episode' || depth > 0)

  // Batch mode: a mouse click on a series row unfolds it, as before the whole-row click (its seasons are what one
  // usually ticks; a poster card can't unfold, so there it ticks the series). A movie or a season ticks its checkbox
  // when the batch takes it (its checkbox says why not): a season's episodes never go in a batch, so unfolding it
  // there would offer nothing to tick. An episode opens its detail as outside the mode. Returns whether the click was
  // the batch's.
  function batchClick(): boolean {
    if (!onAlternar) return false
    if (canExpand && item.item_type === 'series') { toggle(); return true }
    if (!seleccionableEnLote(item)) return false
    if (seleccionado || (!loteLleno && !razonNoMarcable(item, variosTrackers))) onAlternar(item)
    return true
  }

  // The whole row opens the detail (Ctrl/Cmd+click: in another tab, as the title link). Not when the click lands on
  // something of its own (a link, a button, the batch checkbox, the expand toggle, a badge that opens a dialog, or
  // anywhere in the actions cell, a disabled «Subir» and the gap between buttons included) or ends a text selection
  // (copying a title).
  function onRowClick(e: MouseEvent<HTMLTableRowElement>) {
    if (e.defaultPrevented || e.button !== 0) return
    if ((e.target as HTMLElement).closest('a, button, input, label, select, textarea, [role="button"], [role="dialog"], td.col-actions')) return
    const sel = window.getSelection?.()
    if (sel && !sel.isCollapsed && sel.anchorNode && e.currentTarget.contains(sel.anchorNode)) return
    // Modified clicks do what they do on the title link, in batch mode too: Ctrl/Cmd opens another tab, Shift/Alt are
    // left alone.
    if (e.shiftKey || e.altKey) return
    if (e.metaKey || e.ctrlKey) { window.open(`/library/${item.id}`, '_blank', 'noopener'); return }
    if (batchClick()) return
    onSelect(item)
  }

  return (
    <>
      <tr className={clasesFila} onClick={onRowClick} data-library-id={item.id}>
        <td className="bib-celda-titulo">
          {/* La sangría depende de la profundidad: se queda en línea. */}
          <div className="bib-titulo-fila" style={{ paddingLeft: indent }}>
            {onAlternar && seleccionableEnLote(item) && (
              <CasillaLote item={item} seleccionado={seleccionado} bloqueada={loteLleno} motivo={razonNoMarcable(item, variosTrackers)} onAlternar={onAlternar} />
            )}
            {canExpand ? (
              // Sin recuadro: el triángulo se ilumina él solo al pasar por
              // encima (.tree-expander). Un botón con caja aquí competía
              // visualmente con la carátula que tiene al lado.
              <button
                type="button"
                className="tree-expander"
                onClick={e => { e.stopPropagation(); toggle() }}
                aria-expanded={expanded}
                aria-label={expanded ? t('Ocultar') : t('Desplegar')}
                {...expandTip}
              >
                <IconoDesplegar abierto={expanded} size={12} />
                {expandTooltip}
              </button>
            ) : item.item_type === 'episode' && item.episode_number != null ? (
              // Episodes use the chevron's slot to show their episode number.
              <span className="bib-num-episodio">
                {item.episode_number}
              </span>
            ) : depth > 0 ? (
              // Una fila hoja ANIDADA sí reserva el hueco del triángulo, para
              // quedar un nivel más adentro que su padre.
              <span className="bib-hueco-triangulo" />
            ) : null}
            {!sinMiniatura && <div className="poster-thumb bib-miniatura">
              {item.poster_url ? (
                <img
                  src={posterUrl(item.poster_url, 'w154')}
                  alt=""
                  width={44}
                  height={66}
                  loading={priority ? 'eager' : 'lazy'}
                  fetchPriority={priority ? 'high' : 'auto'}
                  decoding="async"
                  className="bib-tarjeta-img"
                  onError={e => { (e.currentTarget as HTMLImageElement).style.display = 'none' }}
                />
              ) : (
                <span className="bib-miniatura-icono">
                  <IconoTipo serie={item.item_type !== 'movie'} />
                </span>
              )}
            </div>}
            <div className="bib-titulo-caja">
              {/* The whole row opens the detail; the title stays a real link (to /library/:id, the route that opens
                  it) so the keyboard reaches it, Enter opens it and it can open in another tab. */}
              <a
                href={`/library/${item.id}`}
                className="lib-title-link bib-titulo-enlace"
                onClick={e => {
                  e.stopPropagation()
                  if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey || e.button !== 0) return
                  e.preventDefault()
                  // A mouse click on the title is a click on the row (batch mode included); Enter on it (`detail` 0)
                  // always opens the detail: it is the row's keyboard path.
                  if (e.detail !== 0 && batchClick()) return
                  onSelect(item)
                }}
              >
                <DetailTitleText title={tituloCorto ? tituloEnFicha(item) : listDisplayTitle(item)} />
              </a>
              <LineaDeCalidad item={item} />
              {/* On a phone the other columns are hidden: the state when it isn't «Disponible» and the eMuwarez badges
                  go under the title, aligned with it. CSS shows exactly one of the two places, so a screen reader hears
                  them once. */}
              <span className="bib-insignias-movil">
                {item.por_identificar
                  ? <ChipPorIdentificar item={item} onIdentificar={it => onAction('identificar', it)} />
                  : item.local_status !== 'Disponible' && <StatusBadge status={item.local_status} type="local" />}
                <SpanishBadge item={item} />{' '}<EmuBadge item={item} />{' '}<RequestBadge item={item} />
              </span>
            </div>
          </div>
        </td>
        {/* Calidad: resolution and source on top, the release group and the provider under them. */}
        <td className="bib-celda-dos bib-celda-calidad">
          <span className="bib-l1">
            {item.resolution || item.source
              ? withSpaces([item.resolution && <span className="bib-resolucion">{item.resolution}</span>, item.source && <span>{item.source}</span>])
              : <span className="bib-guion">—</span>}
          </span>
          <span className="bib-l2">
            {/* A narrow list drops the Tamaño column: the size comes here instead (CSS shows one of the two). */}
            {withSpaces([
              <GrupoDeLaFila item={item} />,
              item.provider && <ProviderTag code={item.provider} label={item.provider_label} size={13} />,
              item.size_bytes ? <span className="bib-tamano-en-calidad">{formatBytes(item.size_bytes)}</span> : null,
            ])}
          </span>
        </td>
        {/* Estado: what is on disk, and where it comes from. A manual folder is always on disk: what the state of one
            with no TMDb match says is that it still has to be identified. */}
        <td className="bib-celda-dos bib-celda-estado">
          <span className="bib-l1">
            {item.por_identificar
              ? <ChipPorIdentificar item={item} onIdentificar={it => onAction('identificar', it)} />
              : <StatusBadge status={item.local_status} type="local" />}
          </span>
          <span className="bib-l2 bib-celda-origen">
            {item.instance_type
              ? deepLink
                ? <a className="hover-link" href={deepLink} target="_blank" rel="noreferrer" onClick={e => e.stopPropagation()} {...originTip}><ServiceLabel type={item.instance_type} label={item.instance_name ?? item.instance_type} size={12} />{originTooltip}</a>
                : <ServiceLabel type={item.instance_type} label={item.instance_name ?? item.instance_type} size={12} />
              : <span className="bib-guion">—</span>}
          </span>
        </td>
        {/* eMuwarez: the badges that decide an upload, with the same words as the poster cards. */}
        <td className="bib-celda-dos bib-celda-tracker">
          <span className="bib-l1 bib-insignias">
            {item.emu_in_catalog == null && !item.emu_aportes?.length && estadoCastellano(item) === 'desconocido'
              ? <span className="bib-guion">—</span>
              : <><SpanishBadge item={item} />{' '}<EmuBadge item={item} /></>}
          </span>
          <span className="bib-l2"><RequestBadge item={item} /></span>
        </td>
        <td className="bib-celda-tamano">
          {item.size_bytes ? formatBytes(item.size_bytes) : <span className="bib-guion">—</span>}
        </td>
        {!compact && (
          <td className="col-actions" headers="bib-cab-acciones">
            <div className="bib-acciones-fila">
              {/* Same multi-season wizard the series' own page opens: the
                  two used to disagree, and "Subir" on a series meaning two
                  different things depending on where you clicked it was the
                  bug, not the feature. */}
              <LibraryActionButtons item={item} onAction={onAction} soloIcono />
            </div>
          </td>
        )}
      </tr>
      {expanded && loadingChildren && (
        <tr>
          <td colSpan={colSpan} className="bib-aviso">
            {t('Cargando…')}
          </td>
        </tr>
      )}
      {expanded && !loadingChildren && errorHijos && (
        <tr>
          <td colSpan={colSpan} className="bib-aviso" style={{ paddingLeft: indent + 20 }}>
            {t('No se pudo cargar')}{' '}
            <button type="button" className="btn btn-secondary btn-sm" onClick={e => { e.stopPropagation(); loadChildren(childOffset) }}>
              {t('Reintentar')}
            </button>
          </td>
        </tr>
      )}
      {expanded && !loadingChildren && !errorHijos && children.length === 0 && (
        <tr>
          <td colSpan={colSpan} className="bib-aviso" style={{ paddingLeft: indent + 20 }}>
            {childType === 'season' ? t('Sin temporadas') : t('Sin episodios')}
          </td>
        </tr>
      )}
      {expanded && !loadingChildren && children.map(child => (
        <LibraryTreeRow
          key={child.id}
          item={child}
          depth={depth + 1}
          instances={instances}
          onSelect={onSelect}
          onAction={onAction}
          onReload={onReload}
          compact={compact}
          tituloCorto={tituloCorto}
          {...(isSeries && onAlternar
            ? { onAlternar, loteLleno, variosTrackers, seleccionado: marcadasHijas.has(child.id) }
            : {})}
        />
      ))}
      {expanded && !loadingChildren && !isSeries && childTotal > NESTED_PAGE_SIZE && (
        <tr>
          <td colSpan={colSpan} className="bib-paginacion">
            <div className="bib-paginacion-fila" style={{ paddingLeft: indent }}>
              <button
                className="btn btn-secondary btn-sm"
                disabled={childOffset === 0}
                onClick={() => loadChildren(Math.max(0, childOffset - NESTED_PAGE_SIZE))}
              >
                {t('Anterior')}
              </button>
              <span className="bib-paginacion-cuenta">
                {Math.floor(childOffset / NESTED_PAGE_SIZE) + 1} / {Math.ceil(childTotal / NESTED_PAGE_SIZE)}
              </span>
              <button
                className="btn btn-secondary btn-sm"
                disabled={childOffset + NESTED_PAGE_SIZE >= childTotal}
                onClick={() => loadChildren(childOffset + NESTED_PAGE_SIZE)}
              >
                {t('Siguiente')}
              </button>
            </div>
          </td>
        </tr>
      )}
    </>
  )
})
