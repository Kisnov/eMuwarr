import { useRef, useState } from 'react'
import type { DashboardRecommendationItem } from '../../api/dashboard'
import { claveDelPanel } from '../../utils/lote'
import { lineaDeEspecificaciones, textoDeAporte, titleParts } from '../../utils/hoy'
import { recompensaDeRecomendacion } from '../../utils/recomendaciones'
import { LanguageValueIcon, PlainValue, ReleaseGroupValueIcon, SubtitleValueIcon } from '../DetailCard'
import { IconoPuntos } from '../Iconos'
import { CasillaLote } from '../lote/CasillaLote'
import { HoverTitle } from '../Tooltip'
import { Cartel } from './Cartel'
import { gruposDeRelease } from '../GruposDeRelease'
import { t } from '../../i18n'

// One recommendation row (poster, title, spec line, what the copy adds, group and languages, reward and action),
// shared by the Panel's «Listo para subir» and Biblioteca's Ideas tab.
const esSerie = (item: DashboardRecommendationItem) => ['series', 'season', 'episode'].includes(item.item_type)

function RowTitle({ title }: { title: string }) {
  const { name, year, tail, rest } = titleParts(title)
  if (!year && !tail) return <span className="panel-titulo-nombre">{name}</span>
  return (
    <>
      <span className="panel-titulo-nombre">{name}</span>{year && ' '}
      <span className="panel-titulo-cola">{year && <span className="detcard-anio">{year}</span>}{tail}</span>
      {rest && <>{' '}<span className="panel-titulo-resto">{rest}</span></>}
    </>
  )
}

// Whether a part of the title is cut short on view (side by side, a long name ends in «…»).
const isCut = (linea: HTMLElement | null) =>
  !!linea && [...linea.querySelectorAll<HTMLElement>('.panel-titulo-nombre, .panel-titulo-resto, .panel-titulo-cola')].some(el => el.scrollWidth > el.clientWidth + 1)

// What a row needs from a batch selection (the Panel's «Listo para subir» and Ideas): its tick box while selecting.
export interface RowSelection {
  activa: boolean
  // By the row's key (`claveDelPanel`).
  tiene: (clave: string) => boolean
  alternar: (item: DashboardRecommendationItem) => void
  lleno: boolean
}

export function FilaRecomendacion({ item, tracker, extra, verPeticion, accion, onVerFicha, seleccion }: {
  item: DashboardRecommendationItem
  // The request's tracker, when the list has requests from more than one: without it the same content asked for on two
  // trackers gives two identical rows.
  tracker?: string | null
  extra?: string
  verPeticion?: () => void
  accion: React.ReactNode
  onVerFicha: (item: DashboardRecommendationItem) => void
  // Con la selección encendida, la fila lleva su casilla (no en faltantes, que solo se piden).
  seleccion?: RowSelection
}) {
  const recompensa = recompensaDeRecomendacion(item)
  const spec = [tracker, lineaDeEspecificaciones(item), extra].filter(Boolean).join(' · ')
  // A season whose episodes come from several groups says «Varios (n)», with the groups in the tip.
  const grupos = gruposDeRelease(item)
  const grupo = grupos.length > 1 ? t('Varios ({n})', { n: grupos.length }) : grupos[0]?.trim()
  const audio = item.audio_languages ?? []
  const subs = item.subtitle_languages ?? []
  // A title cut short shows itself whole in its tip; checked as the pointer or the focus comes to it, not on every
  // resize. Only then: otherwise the tip (the link's description) would repeat its name.
  const linea = useRef<HTMLDivElement>(null)
  const [tituloCortado, setTituloCortado] = useState(false)
  const comprobar = () => setTituloCortado(isCut(linea.current))
  return (
    <li className="panel-item" data-row="fila" data-key={claveDelPanel(item)}>
      {seleccion?.activa && (
        <CasillaLote
          item={item} titulo={item.content_name} seleccionado={seleccion.tiene(claveDelPanel(item))}
          bloqueada={seleccion.lleno} onAlternar={seleccion.alternar}
        />
      )}
      <Cartel url={item.poster_url} serie={esSerie(item)} />
      <div className="panel-item-texto">
        {/* «Ver petición» on the title line, not with the chips: there it wrapped onto a line of its own in a narrow lane,
            and the row grew by a line. Every row is as tall as the others, so the lane's room counts whole rows. Stacked,
            the title wraps and «Ver petición» follows its last word (panel.css). */}
        <div className="panel-item-linea" ref={linea} onMouseOver={comprobar} onFocus={comprobar}>
          <HoverTitle className="hover-link panel-item-titulo" href={`/library/${item.id}`} onClick={() => onVerFicha(item)}
            tip={tituloCortado ? t('{title} · Ver ficha del contenido', { title: item.content_name }) : t('Ver ficha del contenido')}>
            <RowTitle title={item.content_name} />
          </HoverTitle>
          {/* Stacked, the space before «Ver petición»: one that, unlike a margin, isn't left at the start of a line. */}
          {verPeticion && <span className="panel-item-hueco"> </span>}
          {verPeticion && <HoverTitle as="span" className="hover-link panel-item-ver" href={`/requests/${item.rec_request_id}`} onClick={verPeticion} tip={t('Abrir la petición en Peticiones')}>{t('Ver petición')}</HoverTitle>}
        </div>
        <div className="panel-item-spec">{spec}</div>
        {(item.rec_aportes ?? []).length > 0 && (
          <div className="panel-item-aportes">
            <span className="solo-lector">{t('Tu copia aporta: ')}</span>
            {(item.rec_aportes ?? []).map((a, i) => <span key={i} className="panel-aporte">{textoDeAporte(a)}</span>)}
          </div>
        )}
        {/* A request's row keeps this line even with nothing in it, so all its rows are equally tall. */}
        {(grupo || audio.length > 0 || subs.length > 0 || verPeticion) && (
          <div className="panel-item-meta">
            {grupo && (
              <span className="panel-rg" title={grupos.join(', ')}>
                <span className="vicon"><ReleaseGroupValueIcon /></span>
                <span className="solo-lector">{t('Grupo de release: ')}</span><span className="panel-rg-texto">{grupo}</span>
              </span>
            )}
            {audio.length > 0 && (
              <span className="panel-idiomas" title={t('Audio: {list}', { list: audio.join(', ') })}>
                <PlainValue icon={<LanguageValueIcon />}><span className="solo-lector">{t('Audio: ')}</span>{audio.join(', ')}</PlainValue>
              </span>
            )}
            {subs.length > 0 && (
              <span className="panel-idiomas" title={t('Subtítulos: {list}', { list: subs.join(', ') })}>
                <PlainValue icon={<SubtitleValueIcon />}><span className="solo-lector">{t('Subtítulos: ')}</span>{subs.join(', ')}</PlainValue>
              </span>
            )}
          </div>
        )}
      </div>
      <div className="panel-item-accion">
        {recompensa !== null && <PlainValue icon={<IconoPuntos />}><span className="solo-lector">{t('Recompensa: ')}</span>{recompensa}</PlainValue>}
        {accion}
      </div>
    </li>
  )
}
