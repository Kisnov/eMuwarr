import { useState, useEffect, useRef } from 'react'
import type { LibraryItemResponse, InstanceSafeResponse } from '../types/api'
import { getLibraryItem } from '../api/library'
import { LibraryChildrenSection } from './LibraryChildrenSection'
import { LibraryActionButtons } from './LibraryActionButtons'
import type { LibraryActionKind } from './LibraryTreeRow'
import { posterUrl } from '../utils/libraryItem'
import { DetailPoster, DetailHero, DetailTitle, DetailTitleText } from './DetailCard'
import { TarjetaInfoTecnica } from './TarjetaInfoTecnica'
import { TarjetaIntegridad } from './TarjetaIntegridad'
import { TarjetaEstado, TarjetaIdentificadores } from './TarjetasDeLaFicha'
import { IconoTipo } from './Iconos'
import { useCoincide } from '../hooks/useCoincide'
import { t } from '../i18n'

// Full dedicated detail page (Radarr/Sonarr-style) — replaces the old small
// modal and the large card. Rendered in place of the library list, with a
// back button, a compact header (title + actions, fixed-size poster) and the
// item's fields grouped into semantic cards instead of one long grid.

// El alto del póster y de las tarjetas de la ficha de Biblioteca. Más bajo que el estándar de las otras fichas
// (DETAIL_CARD_HEIGHT, 480): las tres tarjetas caben en esto sin hueco debajo, y la tabla de temporadas o capítulos
// sube a la vista en vez de quedar por debajo del pliegue.
const ALTO_FICHA = 420
// Hasta aquí (el corte del móvil de la ficha) una serie o temporada pone su tabla antes de las tarjetas secundarias:
// con las tres apiladas, «Temporadas» empezaba tras ~1200 px de tarjetas.
export const CONSULTA_FICHA_ESTRECHA = '(max-width: 760px)'

export function LibraryDetailPage({ item, instances, onBack, onSelect, onAction, onOpenRequest, focusOnOpen = false }: {
  item: LibraryItemResponse
  instances: InstanceSafeResponse[]
  onBack: () => void
  onSelect: (item: LibraryItemResponse) => void
  onAction: (kind: LibraryActionKind, item: LibraryItemResponse) => void
  /** Abre una petición en su ficha de Peticiones (la fila «Petición»). */
  onOpenRequest?: (requestId: number) => void
  /** Opened from inside the app (a row, a link, Back/Forward): the title takes the focus on the first render too.
   *  Without it (the app starting on the item's address) the focus stays where the browser put it. */
  focusOnOpen?: boolean
}) {
  const isRollup = item.item_type === 'series' || item.item_type === 'season'
  // Ancestor navigation: a season can go up to its series; an episode can go up
  // to its season and to its series. We only have parent_id, so fetch the chain
  // (episode -> season -> series) and offer a "back to …" button per ancestor.
  const [parentSeason, setParentSeason] = useState<LibraryItemResponse | null>(null)
  const [parentSeries, setParentSeries] = useState<LibraryItemResponse | null>(null)
  // Pliega el póster y las tres tarjetas para que la tabla de temporadas o
  // capítulos se quede con ese alto: la tabla ya llena el hueco que le sobra
  // (LibraryChildrenSection), así que encoger esto la agranda sola.
  //
  // No se guarda en ninguna parte: se abre desplegada al entrar en Biblioteca y
  // se olvida al recargar. Sí se mantiene mientras navegas de una serie a su
  // temporada, que es justo cuando lo has plegado para ver capítulos y no
  // querrías tener que volver a plegarlo en cada salto.
  const [fichaPlegada, setFichaPlegada] = useState(false)
  const tieneTabla = item.item_type === 'series' || item.item_type === 'season'
  const secundariasAbajo = useCoincide(CONSULTA_FICHA_ESTRECHA) && tieneTabla

  useEffect(() => {
    let alive = true
    setParentSeason(null)
    setParentSeries(null)
    async function loadAncestors() {
      if (item.item_type === 'season' && item.parent_id != null) {
        const series = await getLibraryItem(item.parent_id).catch(() => null)
        if (alive && series) setParentSeries(series)
      } else if (item.item_type === 'episode' && item.parent_id != null) {
        const season = await getLibraryItem(item.parent_id).catch(() => null)
        if (alive && season) {
          setParentSeason(season)
          if (season.parent_id != null) {
            const series = await getLibraryItem(season.parent_id).catch(() => null)
            if (alive && series) setParentSeries(series)
          }
        }
      }
    }
    loadAncestors()
    return () => { alive = false }
  }, [item.id, item.item_type, item.parent_id])

  // Las dos tarjetas que no hacen falta para elegir qué subir. En una ventana estrecha bajan de la ficha al final
  // de la página (tras la tabla de temporadas o capítulos); en una ancha van junto a la de Estado.
  const tarjetasSecundarias = (
    <>
      <TarjetaInfoTecnica item={item} />

      {/* Only a film or an episode has one file to decode (its prepared copy when that exists), and only on disk. */}
      {(item.item_type === 'movie' || item.item_type === 'episode') && item.local_status !== 'Faltante'
        && (item.path || item.prepared_path) && <TarjetaIntegridad item={item} />}

      <TarjetaIdentificadores item={item} />
    </>
  )

  // Opening an item moves the focus to its title, so a keyboard or screen-reader user lands on what opened (the list
  // it came from is gone). Only when another item opens: a refresh keeps the focus where it is.
  // On the first render only when opened from inside the app (see focusOnOpen). Compared with the item it was last
  // placed for, not a first-run flag, so StrictMode's repeated effect changes nothing.
  const headingRef = useRef<HTMLHeadingElement>(null)
  const enfocadoPara = useRef<number | null>(focusOnOpen ? null : item.id)
  useEffect(() => {
    if (enfocadoPara.current === item.id) return
    enfocadoPara.current = item.id
    headingRef.current?.focus({ preventScroll: true })
  }, [item.id])

  return (
    <div className="bibdet-pagina">
      <div className="bibdet-cabecera">
      <DetailHero backdropUrl={item.backdrop_url}>
      <div className="bibdet-barra">
        <div className="bibdet-volver">
          <button className="btn btn-ghost btn-sm" onClick={onBack}>{t('Volver a la biblioteca')}</button>
          {parentSeason && (
            <button className="btn btn-ghost btn-sm" onClick={() => onSelect(parentSeason)}>{t('Volver a la temporada')}</button>
          )}
          {parentSeries && (
            <button className="btn btn-ghost btn-sm" onClick={() => onSelect(parentSeries)}>{t('Volver a la serie')}</button>
          )}
        </div>
      </div>

      {/* El nombre y lo que se hace con él, en la misma línea: las acciones estaban en otra fila, lejos de lo que actúan. */}
      <div className="bibdet-titulo">
        <DetailTitle><h1 className="detcard-h1 bibdet-h1" ref={headingRef} tabIndex={-1}><DetailTitleText title={item.display_title || item.title} /></h1></DetailTitle>
        <div className="bibdet-acciones">
          <LibraryActionButtons
            item={item}
            onAction={onAction}
            title={isRollup ? t('Ver season pack') : undefined}
          />
        </div>
      </div>

      {/* Lo que se pliega con la flecha del título de Temporadas/Capítulos: el
          póster y las tres tarjetas. Fuera se quedan el título del elemento y
          sus botones, que son lo que sigue haciendo falta con la tabla grande. */}
      {/* El alto de la ficha va en una variable: la usan el póster y la rejilla, y el CSS la quita en una pantalla estrecha. */}
      <div className={`bibdet-ficha${fichaPlegada && tieneTabla ? ' bibdet-ficha-plegada' : ''}`}
        style={{ '--alto-ficha': `${ALTO_FICHA}px` } as React.CSSProperties}>
        <DetailPoster
          url={item.poster_url ? posterUrl(item.poster_url, 'w500') : null}
          alt={item.title}
          alto={ALTO_FICHA}
          fallbackIcon={<IconoTipo serie={item.item_type !== 'movie'} />}
        />

        <div className="bibdet-tarjetas">
          <div className={`bibdet-rejilla${secundariasAbajo ? ' bibdet-rejilla-sola' : ''}`}>
            <TarjetaEstado item={item} instances={instances} onOpenRequest={onOpenRequest} conEmu />

            {!secundariasAbajo && tarjetasSecundarias}
          </div>
        </div>
      </div>
      </DetailHero>

      </div>

      {item.item_type === 'series' && (
        <LibraryChildrenSection parentId={item.id} childType="season" title={t('Temporadas')} instances={instances} onSelect={onSelect} onAction={onAction}
          fichaPlegada={fichaPlegada} onAlternarFicha={() => setFichaPlegada(v => !v)} />
      )}

      {item.item_type === 'season' && (
        <LibraryChildrenSection parentId={item.id} childType="episode" title={t('Capítulos')} instances={instances} onSelect={onSelect} onAction={onAction}
          fichaPlegada={fichaPlegada} onAlternarFicha={() => setFichaPlegada(v => !v)} />
      )}

      {secundariasAbajo && !fichaPlegada && <div className="bibdet-rejilla bibdet-secundarias">{tarjetasSecundarias}</div>}
    </div>
  )
}
