import { memo, useState, type MouseEvent } from 'react'
import type { LibraryItemResponse } from '../types/api'
import { PosterStatusIcon } from './PosterStatusIcon'
import { StatusBadge } from './StatusBadge'
import { ChipPorIdentificar } from './ChipPorIdentificar'
import { CasillaLote } from './lote/CasillaLote'
import { IconoTipo } from './Iconos'
import { UploadButtonIcon } from './DetailCard'
import type { LibraryActionKind } from './LibraryTreeRow'
import { posterUrl } from '../utils/libraryItem'
import { formatBytes, formatItemType } from '../utils/format'
import { SpanishBadge, EmuBadge, RequestBadge } from './LibraryBadges'
import { withSpaces } from './LineaDeCalidad'
import { razonNoMarcable, seleccionableEnLote } from '../utils/lote'
import { t } from '../i18n'

// What a screen reader says for a card: «Título (año)».
const tituloDeTarjeta = (it: LibraryItemResponse) => (it.year ? `${it.title} (${it.year})` : it.title)

/**
 * A library item in the posters view: the artwork with its state on top, and below it a fixed-height panel with the
 * name, year and size, the quality and the columns that decide an upload (Spanish, eMuwarez).
 *
 * Every card is exactly as tall as the others whatever it holds (RejillaVirtual measures the first one and uses that
 * height for every row): the panel's lines have fixed heights and cut with an ellipsis (the Spanish and eMuwarez
 * badges wrap instead, onto a second line the panel keeps for them), and the image, the checkbox and the badges on
 * the artwork are out of the layout. A Ctrl/Cmd+click opens the detail in another tab, as a row of the list.
 *
 * On the artwork: the type at the top left only when it isn't a movie (on a wall of movies a «Película» on every card
 * is noise), the state at the top right, and at the bottom the request and, on hover or keyboard focus, a quick
 * «Subir» (the same wizard as the list's button; not for what can't be uploaded, nor in batch mode, nor without a
 * mouse: a tap opens the detail, which has the button).
 *
 * «Subir por lotes»: with `onToggle`, a movie, a series or a season carries its checkbox at the top left; the state,
 * or «Por identificar» for a manual folder with no TMDb match, goes at the top right. In that mode a mouse click on the
 * card ticks it, like a row of the list; the keyboard (Enter on the card's button) still opens the detail.
 */
export const PosterCard = memo(function PosterCard({ item, onSelect, onAction, priority, seleccionado = false, loteLleno = false, onToggle, onIdentificar, variosTrackers = false }: {
  item: LibraryItemResponse
  // Stable (openDetail): an inline closure per card would defeat the memo.
  onSelect: (item: LibraryItemResponse) => void
  // The quick «Subir». Stable too (LibraryPage's handleTreeAction).
  onAction?: (kind: LibraryActionKind, item: LibraryItemResponse) => void
  // Above the fold: load the artwork first.
  priority?: boolean
  seleccionado?: boolean
  loteLleno?: boolean
  onToggle?: (item: LibraryItemResponse) => void
  onIdentificar?: (item: LibraryItemResponse) => void
  // More than one tracker with a key: the batch checks the languages (razonNoMarcable).
  variosTrackers?: boolean
}) {
  const size = item.size_bytes ? formatBytes(item.size_bytes) : null
  const group = item.release_group || (item.release_groups?.length ? item.release_groups.join(', ') : null)
  const tickable = !!onToggle && seleccionableEnLote(item)
  const blockReason = tickable ? razonNoMarcable(item, variosTrackers) : null
  const uploadable = !!onAction && !onToggle && item.local_status !== 'Faltante' && !item.por_identificar
  // The artwork failed to load (host down, gone): the same placeholder as an item without one, not an empty frame.
  // Cleared whenever a sync changes the URL (even to none and back to the same one), so the card tries it again.
  const [imageFailed, setImageFailed] = useState(false)
  const [shownUrl, setShownUrl] = useState(item.poster_url)
  if (shownUrl !== item.poster_url) {
    setShownUrl(item.poster_url)
    setImageFailed(false)
  }
  function handleClick(e: MouseEvent<HTMLDivElement>) {
    // Dragging over the title to copy it opens nothing.
    const sel = window.getSelection?.()
    if (sel && !sel.isCollapsed && sel.anchorNode && e.currentTarget.contains(sel.anchorNode)) return
    // Ctrl/Cmd+click: the detail in another tab, as a row of the list (in batch mode too).
    if (e.metaKey || e.ctrlKey) { window.open(`/library/${item.id}`, '_blank', 'noopener'); return }
    // Batch mode: a mouse click ticks the card (when the batch takes it: its checkbox says why not). `detail` is 0 for
    // a click made with the keyboard, which opens the detail as the card's button says.
    if (tickable && e.detail !== 0) {
      if (seleccionado || (!loteLleno && !blockReason)) onToggle!(item)
      return
    }
    onSelect(item)
  }
  return (
    <div
      className={['clickable bib-tarjeta', seleccionado && 'lote-marcada', (!item.poster_url || imageFailed) && 'bib-tarjeta-sin-poster']
        .filter(Boolean).join(' ')}
      onClick={handleClick}
      data-library-id={item.id}
    >
      <div className="bib-tarjeta-marco">
        {item.poster_url && !imageFailed ? (
          <img
            src={posterUrl(item.poster_url, 'w342')}
            alt=""
            width={342}
            height={513}
            loading={priority ? 'eager' : 'lazy'}
            fetchPriority={priority ? 'high' : 'auto'}
            className="bib-tarjeta-img"
            onError={() => setImageFailed(true)}
          />
        ) : (
          <div className="bib-tarjeta-sin-img">
            <IconoTipo serie={item.item_type === 'series' || item.item_type === 'episode'} />
          </div>
        )}
      </div>
      <div className="bib-tarjeta-info">
        <span className="bib-tarjeta-titulo" title={tituloDeTarjeta(item)}>{item.title}</span>
        {/* Year and size, then resolution, source and group: words set apart by space and weight, as in the list's
            Calidad cell, not by dots. */}
        <span className="bib-tarjeta-meta">
          {item.year || size ? withSpaces([item.year && <span>{item.year}</span>, size && <span>{size}</span>]) : <span>—</span>}
        </span>
        <span className="bib-tarjeta-tecnica" title={[item.resolution, item.source, group].filter(Boolean).join(' ') || undefined}>
          {item.resolution || item.source || group
            ? withSpaces([
                item.resolution && <span className="bib-tarjeta-resolucion">{item.resolution}</span>,
                item.source && <span>{item.source}</span>,
                group && <span className="bib-tarjeta-grupo">{group}</span>,
              ])
            : <span>—</span>}
        </span>
        <span className="bib-tarjeta-insignias">
          <SpanishBadge item={item} />{' '}<EmuBadge item={item} />
        </span>
      </div>
      {/* The real control that opens the detail covers the whole card: the keyboard reaches it and a screen reader
          says what it is. The layer on the artwork and the info panel (for their tooltips) sit above it; a click on
          what isn't a control still reaches the card. */}
      <button type="button" className="bib-tarjeta-abrir" aria-label={t('Abrir la ficha de {title}', { title: tituloDeTarjeta(item) })} />
      <div className="bib-tarjeta-capa">
        <div className="bib-tarjeta-arriba">
          {tickable && (
            <CasillaLote item={item} seleccionado={seleccionado} bloqueada={loteLleno} motivo={blockReason} onAlternar={onToggle!} className="lote-casilla-poster" />
          )}
          {item.item_type !== 'movie' && <span className="bib-tarjeta-tipo">{formatItemType(item.item_type)}</span>}
          <span className="bib-tarjeta-estado">
            {item.por_identificar && onIdentificar
              ? <ChipPorIdentificar item={item} onIdentificar={onIdentificar} />
              // Disponible is the normal case and stays a quiet tick; any other state says its name, with the same
              // word as the list's Estado column (a dot alone didn't say «Importación»).
              : item.local_status === 'Disponible'
                ? <PosterStatusIcon status={item.local_status} />
                : <span className="bib-tarjeta-estado-fondo"><StatusBadge status={item.local_status} type="local" /></span>}
          </span>
        </div>
        <div className="bib-tarjeta-pie">
          {uploadable && (
            <button
              type="button"
              className="btn btn-primary btn-sm bib-tarjeta-subir"
              onClick={e => { e.stopPropagation(); onAction!('upload', item) }}
              aria-label={t('Subir {title}', { title: tituloDeTarjeta(item) })}
            >
              <UploadButtonIcon /> {t('Subir')}
            </button>
          )}
          <RequestBadge item={item} short className="bib-tarjeta-peticion" />
        </div>
      </div>
    </div>
  )
})
