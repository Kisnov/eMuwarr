import type { LibraryItemResponse } from '../types/api'
import { getEmuStatusInfo, getRequestStatusInfo } from '../utils/status'
import { estadoCastellano, CASTELLANO_INFO, type EstadoCastellano } from '../utils/castellano'
import { RequestButtonIcon } from './DetailCard'
import { t } from '../i18n'

// The badges that decide an upload (Spanish, eMuwarez, request), shared by the list and the poster cards so both
// views say the same thing with the same words: «ES Ambos», «EMU No», «Petición: Compatible».

// What a Spanish state means in full, for the tooltip of its short badge. «solo» only when the other side was read
// and has none: subtitles MediaInfo couldn't read may still be Spanish.
function spanishTip(state: Exclude<EstadoCastellano, 'desconocido'>, item: LibraryItemResponse) {
  switch (state) {
    case 'ambos': return t('Castellano en el audio y español en los subtítulos')
    case 'audio': return item.has_spanish_subs === 0 ? t('Castellano solo en el audio') : t('Castellano en el audio')
    case 'subs': return item.has_spanish_audio === 0 ? t('Español solo en los subtítulos') : t('Español en los subtítulos')
    case 'no': return t('Sin castellano ni en el audio ni en los subtítulos')
  }
}

/** The Spanish badge, prefixed so it reads on its own. Nothing when it is unknown. */
export function SpanishBadge({ item }: { item: LibraryItemResponse }) {
  const state = estadoCastellano(item)
  if (state === 'desconocido') return null
  const { label, cssClass } = CASTELLANO_INFO[state]
  return <span className={`badge bib-insignia-es ${cssClass}`} title={spanishTip(state, item)}>{t('ES {estado}', { estado: label })}</span>
}

/** The eMuwarez badge, or «Aportas» when your copy would improve what it has. Nothing before the catalog sync. */
export function EmuBadge({ item }: { item: LibraryItemResponse }) {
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
 * The request on the tracker that matches the item, as «Petición: Compatible». A season or episode with no request of
 * its own that its series' or season's request covers gets a muted badge (the filter still goes by its own state).
 * Nothing when there is no request at all: «Sin petición» is the normal case and would fill the list with grey.
 *
 * `short` (on a poster's artwork): the request icon stands for «Petición:», which stays for a screen reader and in the
 * tooltip, so the pill only shows the state and fits the narrowest card whole.
 */
export function RequestBadge({ item, className = '', short = false }: { item: LibraryItemResponse; className?: string; short?: boolean }) {
  const own = item.request_status && item.request_status !== 'Sin petición' ? getRequestStatusInfo(item.request_status) : null
  const inherited = !own && item.peticion_heredada ? item.peticion_heredada : null
  if (!own && !inherited) return null
  const state = own ? own.label : inherited === 'serie' ? t('de la serie') : t('de la temporada')
  const complete = t('Petición: {estado}', { estado: state })
  const tip = own ? (short ? complete : undefined)
    : inherited === 'serie' ? t('Sin petición propia: la cubre la petición de la serie') : t('Sin petición propia: la cubre la petición de la temporada')
  const classes = `badge ${own ? own.cssClass : 'bib-peticion-heredada'}${short ? ' bib-peticion-corta' : ''} ${className}`.trim()
  return (
    <span className={classes} title={tip}>
      {short
        ? <><RequestButtonIcon /><span><span className="solo-lector">{t('Petición:')} </span>{state}</span></>
        : complete}
    </span>
  )
}
