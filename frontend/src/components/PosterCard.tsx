import { memo, useState } from 'react'
import type { LibraryItemResponse } from '../types/api'
import { PosterStatusIcon } from './PosterStatusIcon'
import { ChipPorIdentificar } from './ChipPorIdentificar'
import { CasillaLote } from './lote/CasillaLote'
import { IconoTipo } from './Iconos'
import { posterUrl } from '../utils/libraryItem'
import { formatBytes, formatItemType } from '../utils/format'
import { getEmuStatusInfo, getRequestStatusInfo } from '../utils/status'
import { estadoCastellano, CASTELLANO_INFO, type EstadoCastellano } from '../utils/castellano'
import { razonNoMarcable, seleccionableEnLote } from '../utils/lote'
import { t } from '../i18n'

// What a screen reader says for a card: «Título (año)».
const tituloDeTarjeta = (it: LibraryItemResponse) => (it.year ? `${it.title} (${it.year})` : it.title)

// What a Spanish state means in full, for the tooltip of its short badge. «solo» only when the other side was read
// and has none: subtitles MediaInfo couldn't read may still be Spanish.
function spanishTip(state: Exclude<EstadoCastellano, 'desconocido'>, item: LibraryItemResponse) {
  switch (state) {
    case 'ambos': return t('Castellano en el audio y en los subtítulos')
    case 'audio': return item.has_spanish_subs === 0 ? t('Castellano solo en el audio') : t('Castellano en el audio')
    case 'subs': return item.has_spanish_audio === 0 ? t('Castellano solo en los subtítulos') : t('Castellano en los subtítulos')
    case 'no': return t('Sin castellano ni en el audio ni en los subtítulos')
  }
}

/** The Spanish badge: the list's «Español» column, prefixed so it reads on its own. Nothing when it is unknown. */
function SpanishBadge({ item }: { item: LibraryItemResponse }) {
  const state = estadoCastellano(item)
  if (state === 'desconocido') return null
  const { label, cssClass } = CASTELLANO_INFO[state]
  return <span className={`badge ${cssClass}`} title={spanishTip(state, item)}>{t('ES {estado}', { estado: label })}</span>
}

/** The eMuwarez badge: the list's «eMuwarez» column, or «Aportas» when your copy would improve what it has. */
function EmuBadge({ item }: { item: LibraryItemResponse }) {
  const tip = item.emu_in_catalog == null ? null
    : item.emu_in_catalog === 0 ? t('No está en eMuwarez') : item.emu_in_catalog === 2 ? t('En eMuwarez solo en parte') : t('Ya está en eMuwarez')
  // «Aportas» is what decides an upload, so it takes the badge; the catalog state (a series eMuwarez has only in
  // part can still gain from one of your seasons) stays in its tooltip, ahead of what your copy adds.
  if (item.emu_aportes?.length) {
    const adds = item.emu_aportes.map(a => a.detail).join(' · ')
    return <span className="badge bib-tarjeta-aportas" title={tip ? `${tip}. ${adds}` : adds}>{t('EMU Aportas')}</span>
  }
  if (item.emu_in_catalog == null) return null
  const status = item.emu_in_catalog === 0 ? 'No' : item.emu_in_catalog === 2 ? 'Parcial' : 'Sí'
  const info = getEmuStatusInfo(status)
  return <span className={`badge ${info.cssClass}`} title={tip ?? undefined}>{t('EMU {estado}', { estado: info.label })}</span>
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
  // A season or episode with no request of its own that its series' or season's request covers: a muted badge, as the
  // list's dimmed «de la serie», since the filter still goes by the item's own state.
  const inherited = !request && item.peticion_heredada ? item.peticion_heredada : null
  // The artwork failed to load (host down, gone): the same placeholder as an item without one, not an empty frame.
  // Cleared whenever a sync changes the URL (even to none and back to the same one), so the card tries it again.
  const [imageFailed, setImageFailed] = useState(false)
  const [shownUrl, setShownUrl] = useState(item.poster_url)
  if (shownUrl !== item.poster_url) {
    setShownUrl(item.poster_url)
    setImageFailed(false)
  }
  return (
    <div
      className={['clickable bib-tarjeta', seleccionado && 'lote-marcada', (!item.poster_url || imageFailed) && 'bib-tarjeta-sin-poster']
        .filter(Boolean).join(' ')}
      onClick={() => onSelect(item)}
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
        {request && (
          <span className={`badge ${request.cssClass} bib-tarjeta-peticion`}>{t('Petición: {estado}', { estado: request.label })}</span>
        )}
        {inherited && (
          <span className="badge bib-tarjeta-peticion bib-tarjeta-peticion-heredada"
            title={inherited === 'serie' ? t('Sin petición propia: la cubre la petición de la serie') : t('Sin petición propia: la cubre la petición de la temporada')}>
            {t('Petición: {estado}', { estado: inherited === 'serie' ? t('de la serie') : t('de la temporada') })}
          </span>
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
          says what it is. The checkbox, the state, the request badge and the info panel (for their tooltips) sit above it. */}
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
