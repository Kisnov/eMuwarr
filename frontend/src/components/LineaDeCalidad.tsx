import { Fragment, type ReactNode } from 'react'
import type { LibraryItemResponse } from '../types/api'
import { formatItemType } from '../utils/format'
import { t } from '../i18n'
import { GruposDeRelease, gruposDeRelease } from './GruposDeRelease'

/** Lo que dice la línea bajo el título, en orden: lo que ninguna columna filtra (tipo, códec e idiomas del audio). */
export function especificaciones(item: LibraryItemResponse): string[] {
  return [formatItemType(item.item_type), item.video_codec, item.audio_languages].filter((p): p is string => !!p)
}

/** El grupo de release de la columna «Grupo»; sin él, «sin grupo». */
export function GrupoDeLaFila({ item }: { item: LibraryItemResponse }) {
  const grupos = gruposDeRelease(item)
  return grupos.length > 0
    ? <GruposDeRelease grupos={grupos} junto plano />
    : <span className="bib-rg-ninguno">{t('sin grupo')}</span>
}

/** Words set apart by a real space (CSS widens the gap): a screen reader and a copy read «Película x264 spa / eng»,
 *  not the words glued together. What is empty is left out, so no space is doubled. */
export function withSpaces(partes: ReactNode[]): ReactNode[] {
  return partes.filter(p => p != null && p !== false && p !== '')
    .map((p, i) => <Fragment key={i}>{i > 0 && ' '}{p}</Fragment>)
}

/** A line under the title with what isn't filtered: one word per fact, separated by spaces (like the Calidad cell),
 *  not by dots. The whole text goes in the tooltip, in case it is cut. */
export function LineaDeCalidad({ item }: { item: LibraryItemResponse }) {
  const partes = especificaciones(item)
  return (
    <div className="bib-spec">
      <span className="bib-spec-texto" title={partes.join(' ')}>
        {withSpaces(partes.map((p, i) => <span key={i}>{p}</span>))}
      </span>
    </div>
  )
}
