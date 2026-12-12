import { memo } from 'react'
import type { LibraryItemResponse } from '../types/api'
import { PosterStatusIcon } from './PosterStatusIcon'
import { ChipPorIdentificar } from './ChipPorIdentificar'
import { CasillaLote } from './lote/CasillaLote'
import { IconoTipo } from './Iconos'
import { posterUrl } from '../utils/libraryItem'
import { formatBytes, formatItemType } from '../utils/format'
import { getEmuStatusInfo, getRequestStatusInfo } from '../utils/status'
import { estadoCastellano, CASTELLANO_INFO } from '../utils/castellano'
import { razonNoMarcable, seleccionableEnLote } from '../utils/lote'
import { t } from '../i18n'

// What a screen reader says for a card: «Título (año)».
const tituloDeTarjeta = (it: LibraryItemResponse) => (it.year ? `${it.title} (${it.year})` : it.title)

// What each Spanish state means in full, for the tooltip of its short badge.
const SPANISH_TIP = {
  ambos: t('Castellano en el audio y en los subtítulos'),
  audio: t('Castellano solo en el audio'),
  subs: t('Castellano solo en los subtítulos'),
  no: t('Sin castellano ni en el audio ni en los subtítulos'),
} as const

/** The Spanish badge: the list's «Español» column, prefixed so it reads on its own. Nothing when it is unknown. */
function SpanishBadge({ item }: { item: LibraryItemResponse }) {
  const state = estadoCastellano(item)
  if (state === 'desconocido') return null
  const { label, cssClass } = CASTELLANO_INFO[state]
  return <span className={`badge ${cssClass}`} title={SPANISH_TIP[state]}>{t('ES {estado}', { estado: label })}</span>
}

/** The eMuwarez badge: the list's «eMuwarez» column, or «Aportas» when your copy would improve what it has. */
function EmuBadge({ item }: { item: LibraryItemResponse }) {
  if (item.emu_aportes?.length) {
    return <span className="badge bib-tarjeta-aportas" title={item.emu_aportes.map(a => a.detail).join(' · ')}>{t('EMU Aportas')}</span>
  }
  if (item.emu_in_catalog == null) return null
  const status = item.emu_in_catalog === 0 ? 'No' : item.emu_in_catalog === 2 ? 'Parcial' : 'Sí'
  const info = getEmuStatusInfo(status)
  const tip = item.emu_in_catalog === 0 ? t('No está en eMuwarez') : item.emu_in_catalog === 2 ? t('En eMuwarez solo en parte') : t('Ya está en eMuwarez')
  return <span className={`badge ${info.cssClass}`} title={tip}>{t('EMU {estado}', { estado: info.label })}</span>
}

/**
 * A library item in the posters view: the artwork with its state on top, and below it a fixed-height panel with the
 * name, what it is and the columns that decide an upload (quality, Spanish, eMuwarez).
 *
 * Every card is exactly as tall as the others whatever it holds (RejillaVirtual measures the first one and uses that
 * height for every row): the panel's lines have fixed heights and cut with an ellipsis, and the image, the checkbox
 * and the badges on the artwork are out of the layout.
 *
 * «Subir por lotes»: with `onToggle`, a movie, a series or a season carries its checkbox at the top left; the state,
 * or «Por identificar» for a manual folder with no TMDb match, goes at the top right.
 */
export const PosterCard = memo(function PosterCard({ item, onSelect, priority, seleccionado = false, loteLleno = false, onToggle, onIdentificar, variosTrackers = false }: {
  item: LibraryItemResponse
  // Stable (openDetail): an inline closure per card would defeat the memo.
  onSelect: (item: LibraryItemResponse) => void
  // Above the fold: load the artwork first.
  priority?: boolean
  seleccionado?: boolean
  loteLleno?: boolean
  onToggle?: (item: LibraryItemResponse) => void
  onIdentificar?: (item: LibraryItemResponse) => void
  // More than one tracker with a key: the batch checks the languages (razonNoMarcable).
  variosTrackers?: boolean
}) {
  const meta = [formatItemType(item.item_type), item.year, item.size_bytes ? formatBytes(item.size_bytes) : null]
    .filter(Boolean).join(' · ')
  const group = item.release_group || (item.release_groups?.length ? item.release_groups.join(', ') : null)
  const tech = [item.resolution, item.source, group].filter(Boolean).join(' · ')
  const request = item.request_status && item.request_status !== 'Sin petición' ? getRequestStatusInfo(item.request_status) : null
  return (
    <div
      className={['clickable bib-tarjeta', seleccionado && 'lote-marcada', !item.poster_url && 'bib-tarjeta-sin-poster']
        .filter(Boolean).join(' ')}
      onClick={() => onSelect(item)}
    >
      <div className="bib-tarjeta-marco">
        {item.poster_url ? (
          <img
            src={posterUrl(item.poster_url, 'w342')}
            alt=""
            width={342}
            height={513}
            loading={priority ? 'eager' : 'lazy'}
            fetchPriority={priority ? 'high' : 'auto'}
            className="bib-tarjeta-img"
            onError={e => { (e.currentTarget as HTMLImageElement).style.display = 'none' }}
          />
        ) : (
          <div className="bib-tarjeta-sin-img">
            <IconoTipo serie={item.item_type === 'series' || item.item_type === 'episode'} />
          </div>
        )}
        {request && (
          <span className={`badge ${request.cssClass} bib-tarjeta-peticion`}>{t('Petición: {estado}', { estado: request.label })}</span>
        )}
      </div>
      <div className="bib-tarjeta-info">
        <span className="bib-tarjeta-titulo" title={tituloDeTarjeta(item)}>{item.title}</span>
        <span className="bib-tarjeta-meta">{meta}</span>
        <span className="bib-tarjeta-tecnica">{tech || '—'}</span>
        <span className="bib-tarjeta-insignias">
          <SpanishBadge item={item} />
          <EmuBadge item={item} />
        </span>
      </div>
      {/* The real control that opens the detail covers the whole card: the keyboard reaches it and a screen reader
          says what it is. The checkbox, the state and the info panel (for its tooltips) sit above it. */}
      <button type="button" className="bib-tarjeta-abrir" aria-label={t('Abrir la ficha de {title}', { title: tituloDeTarjeta(item) })} />
      {onToggle && seleccionableEnLote(item) && (
        <CasillaLote item={item} seleccionado={seleccionado} bloqueada={loteLleno} motivo={razonNoMarcable(item, variosTrackers)} onAlternar={onToggle} className="lote-casilla-poster" />
      )}
      <div className="bib-tarjeta-estado">
        {item.por_identificar && onIdentificar
          ? <ChipPorIdentificar item={item} onIdentificar={onIdentificar} />
          : <PosterStatusIcon status={item.local_status} />}
      </div>
    </div>
  )
})
