import { useCallback, useEffect, useRef, useState } from 'react'
import type { DashboardRecommendationItem } from '../../api/dashboard'
import { claveDelPanel } from '../../utils/lote'
import { lineaDeEspecificaciones, textoDeAporte, titleParts, type RecomendacionesRepartidas } from '../../utils/hoy'
import { recompensaDeRecomendacion } from '../../utils/recomendaciones'
import { LanguageValueIcon, PlainValue, ReleaseGroupValueIcon, SubtitleValueIcon } from '../DetailCard'
import { EmptyState } from '../EmptyState'
import { ErrorState } from '../ErrorState'
import { IconoEstrella, IconoPuntos } from '../Iconos'
import { BarraLote } from '../lote/BarraLote'
import { CasillaLote } from '../lote/CasillaLote'
import { HoverTitle, Tooltip } from '../Tooltip'
import { Carril } from './Carril'
import { Cartel } from './Cartel'
import { t } from '../../i18n'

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

// «Subir seleccionadas»: lo marcado vive en el Panel (que lo limpia al salir y al encolar el lote); aquí, la casilla
// de cada fila, el botón «Seleccionar» y la barra al pie del carril.
export interface SeleccionCarril {
  activa: boolean
  onAlternarModo: () => void
  // Por la clave de la fila (`claveDelPanel`).
  tiene: (clave: string) => boolean
  alternar: (item: DashboardRecommendationItem) => void
  lleno: boolean
  total: number
  onSubir: () => void
  onLimpiar: () => void
}

function Fila({ item, extra, verPeticion, accion, onVerFicha, seleccion }: {
  item: DashboardRecommendationItem
  extra?: string
  verPeticion?: () => void
  accion: React.ReactNode
  onVerFicha: (item: DashboardRecommendationItem) => void
  // Con la selección encendida, la fila lleva su casilla (no en faltantes, que solo se piden).
  seleccion?: SeleccionCarril
}) {
  const recompensa = recompensaDeRecomendacion(item)
  const spec = [lineaDeEspecificaciones(item), extra].filter(Boolean).join(' · ')
  const grupo = item.release_group?.trim()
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
              <span className="panel-rg" title={grupo}>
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

// «Listo para subir»: las peticiones de eMuwarez que tu biblioteca ya cubre, la que más paga primero. Debajo, plegado,
// lo que no es una petición: contenido único que podrías subir y faltantes que podrías pedir.
export function CarrilListo({ recomendaciones, error, onReintentar, onSubir, onVerPeticion, onVerPeticiones, onVerFicha, onSubirUnico, onPedir, seleccion, alto = null }: {
  recomendaciones: RecomendacionesRepartidas
  // Si no se pudieron pedir: se dice, en vez de enseñar «Ninguna petición lista», que sería mentira.
  error?: string | null
  onReintentar?: () => void
  onSubir: (item: DashboardRecommendationItem) => void
  onVerPeticion: (item: DashboardRecommendationItem) => void
  // The empty lane's one action: the requests themselves, in Peticiones.
  onVerPeticiones?: () => void
  onVerFicha: (item: DashboardRecommendationItem) => void
  onSubirUnico: (item: DashboardRecommendationItem) => void
  onPedir: (item: DashboardRecommendationItem) => void
  seleccion?: SeleccionCarril
  // How tall the lane may be (see Carril).
  alto?: number | null
}) {
  const { peticiones, unicos, faltantes, mejoras } = recomendaciones
  const otros = unicos.length + faltantes.length + mejoras.length
  const nota = peticiones.length
    ? (peticiones.length === 1 ? t('{n} petición · por recompensa', { n: 1 }) : t('{n} peticiones · por recompensa', { n: peticiones.length }))
    : undefined
  const seleccionables = peticiones.length + unicos.length + mejoras.length
  // «Ver todas»: the lane shows every row at its own height and the page scrolls, instead of the rows that fit. While
  // selecting it shows them all as well, so any of them can be ticked.
  const [todas, setTodas] = useState(false)
  const selecting = !!seleccion?.activa
  // Nothing to show and nothing failed: «Ninguna petición lista», with its way to Peticiones in the footer.
  const vacio = peticiones.length === 0 && !error
  // Starting a selection drops «Ver todas»: the lane shows every row while selecting anyway, and once the selection
  // ends it goes back to the rows that fit (a «Ver menos» left on view while selecting would do nothing visible and,
  // gone on the next render, take the focus with it). Adjusted while rendering, not in an effect.
  const [antes, setAntes] = useState(selecting)
  if (antes !== selecting) {
    setAntes(selecting)
    if (selecting) setTodas(false)
  }
  const masRef = useRef<HTMLDetailsElement>(null)
  const listaRef = useRef<HTMLUListElement>(null)
  const botonRef = useRef<HTMLButtonElement | null>(null)
  // Folded back once the window is wide enough for every row, «Ver menos» goes once the lane is measured again: the
  // focus it had moves to the last row on view instead of dropping to the page.
  const refBoton = useCallback((el: HTMLButtonElement | null) => {
    const leaving = !el && botonRef.current && document.activeElement === botonRef.current
    botonRef.current = el
    if (!leaving) return
    requestAnimationFrame(() => {
      if (document.activeElement && document.activeElement !== document.body) return
      const shown = [...(listaRef.current?.children ?? [])].filter(li => !li.hasAttribute('data-clipped'))
      shown[shown.length - 1]?.querySelector<HTMLElement>('.panel-item-titulo')?.focus()
    })
  }, [])
  // After «Ver todas» the focus goes to the first row that was left out (the button is now far below, off screen);
  // after «Ver menos» it stays on the button, brought into view.
  const tras = useRef<{ que: 'desplegar'; vistas: number } | { que: 'plegar' } | null>(null)
  // `openIdeas`: «Ver otras ideas» (only the ideas were left out) opens them too, or the lane would grow and show nothing new.
  const toggleAll = (openIdeas = false) => {
    if (todas) {
      // Folding back with «Otras ideas» open would leave its summary out of view: it folds too.
      if (masRef.current) masRef.current.open = false
      tras.current = { que: 'plegar' }
    } else {
      const vistas = listaRef.current ? [...listaRef.current.children].filter(li => !li.hasAttribute('data-clipped')).length : 0
      tras.current = { que: 'desplegar', vistas }
      if (openIdeas && masRef.current) masRef.current.open = true
    }
    setTodas(v => !v)
  }
  useEffect(() => {
    const paso = tras.current
    tras.current = null
    if (paso?.que === 'desplegar') {
      const fila = listaRef.current?.children[paso.vistas]
      const destino = fila?.querySelector<HTMLElement>('.panel-item-titulo') ?? masRef.current?.querySelector('summary')
      destino?.focus()
    } else if (paso?.que === 'plegar') {
      botonRef.current?.scrollIntoView?.({ block: 'nearest' })
    }
  }, [todas])
  // The footer: what doesn't fit, and the batch bar while selecting (it sticks to the bottom of the window).
  const pie = (clipped: string[]) => {
    const filasFuera = clipped.filter(c => c === 'fila').length
    const ideasFuera = clipped.includes('mas')
    const ver = !selecting && (todas || filasFuera > 0 || ideasFuera)
    return (
      <>
        {/* The empty lane's one action, where and as «En curso» puts its own: a quiet link in the footer. */}
        {vacio && onVerPeticiones && (
          <div className="panel-pie" data-foot>
            <HoverTitle as="span" className="hover-link" href="/requests" onClick={onVerPeticiones} tip={t('Abrir Peticiones')}>{t('Ver peticiones')}</HoverTitle>
          </div>
        )}
        {ver && (
          <div className="panel-pie panel-pie-carril" data-foot={todas ? '' : 'clip'}>
            <button type="button" className="btn btn-ghost btn-sm panel-ver-todas" aria-expanded={todas} onClick={() => toggleAll(filasFuera === 0 && ideasFuera)} ref={refBoton}>
              {todas ? t('Ver menos')
                : filasFuera > 0 ? t('Ver todas ({n})', { n: peticiones.length })
                  : t('Ver otras ideas')}
            </button>
          </div>
        )}
        {seleccion?.activa && (
          <BarraLote
            className="lote-barra-carril sticky-action-bar" total={seleccion.total}
            vacia={t('Marca lo que quieras subir de una vez')}
            textoSubir={t('Subir seleccionadas ({n})', { n: seleccion.total })}
            onSubir={seleccion.onSubir} onLimpiar={seleccion.onLimpiar}
          />
        )}
      </>
    )
  }

  return (
    <Carril
      titulo={t('Listo para subir')} nota={nota} tour="dashboard-ready" expanded={todas || selecting} alto={alto} minRows={3}
      accion={seleccion && (seleccionables > 0 || seleccion.activa) && (
        <Tooltip content={t('Marca varias para subirlas de una vez')}>
          <button
            type="button"
            className={`btn btn-secondary btn-sm${seleccion.activa ? ' lote-boton-activo' : ''}`}
            onClick={seleccion.onAlternarModo}
            aria-pressed={seleccion.activa}
          >
            {t('Seleccionar')}
          </button>
        </Tooltip>
      )}
      pie={pie}
    >
      {/* Un fallo se dice siempre. Sin nada que enseñar ocupa el carril; con recomendaciones de una carga anterior,
          es un aviso discreto encima y la lista se queda (puede estar desactualizada). */}
      {error && (peticiones.length === 0 && otros === 0 ? (
        <ErrorState title={t('No se pudo cargar')} message={error} onRetry={onReintentar} />
      ) : (
        <div className="panel-aviso-carga" role="status" data-row="aviso">
          <span>{error}</span>
          {onReintentar && <button type="button" className="btn btn-secondary btn-sm" onClick={onReintentar}>{t('Reintentar')}</button>}
        </div>
      ))}
      {peticiones.length === 0 ? (
        // Con el fallo, «Ninguna petición lista» sería mentira: no se sabe.
        !error && (
          <EmptyState
            icon={<IconoEstrella />}
            title={t('Ninguna petición lista')}
            body={t('Cuando una petición de eMuwarez coincida con algo de tu biblioteca, aparecerá aquí con lo que paga.')}
          />
        )
      ) : (
        <ul className="panel-lista" ref={listaRef}>
          {/* Un solo botón principal: el de la primera, la que más paga (la lista va por recompensa). */}
          {peticiones.map((item, i) => (
            <Fila key={item.rec_request_id ?? item.id} item={item} onVerFicha={onVerFicha} seleccion={seleccion}
              verPeticion={item.rec_request_id != null ? () => onVerPeticion(item) : undefined}
              accion={<button type="button" className={`btn ${i === 0 && !selecting ? 'btn-primary' : 'btn-secondary'} btn-sm`} onClick={() => onSubir(item)}>{t('Subir')}</button>} />
          ))}
        </ul>
      )}
      {/* With one or two requests the lane is as tall as they are: this line says nothing else is still loading. */}
      {peticiones.length > 0 && peticiones.length < 3 && (
        <p className="panel-carril-nada-mas" data-row="nota">{t('Nada más listo por ahora')}</p>
      )}

      {otros > 0 && (
        // Opening it shows everything: its rows don't fit in what's left of the lane. While selecting everything is on view
        // already, and «Ver todas» set then would keep the lane open once the selection ends.
        <details className="panel-mas" data-row="mas" ref={masRef} onToggle={e => { if (!selecting && (e.currentTarget as HTMLDetailsElement).open) setTodas(true) }}>
          <summary>{t('Otras ideas (sin petición)')}</summary>
          {unicos.length > 0 && (
            <>
              <div className="upload-panel-group">{t('Contenido único que puedes subir')}</div>
              <ul className="panel-lista">
                {unicos.map(item => (
                  <Fila key={item.id} item={item} onVerFicha={onVerFicha} seleccion={seleccion}
                    accion={<button type="button" className="btn btn-secondary btn-sm" onClick={() => onSubirUnico(item)}>{t('Subir')}</button>} />
                ))}
              </ul>
            </>
          )}
          {mejoras.length > 0 && (
            <>
              <div className="upload-panel-group">{t('Mejoras posibles: ya está en eMuwarez, pero tu copia aporta')}</div>
              <ul className="panel-lista">
                {mejoras.map(item => (
                  <Fila key={item.id} item={item} onVerFicha={onVerFicha} seleccion={seleccion}
                    accion={<button type="button" className="btn btn-secondary btn-sm" onClick={() => onSubirUnico(item)}>{t('Subir')}</button>} />
                ))}
              </ul>
            </>
          )}
          {faltantes.length > 0 && (
            <>
              <div className="upload-panel-group">{t('Faltantes que podrías pedir a eMuwarez')}</div>
              <ul className="panel-lista">
                {faltantes.map(item => (
                  <Fila key={`${item.id}-${item.season_number ?? ''}`} item={item} extra={item.missing_count ? t('faltan {n}', { n: item.missing_count }) : undefined}
                    onVerFicha={onVerFicha}
                    accion={<button type="button" className="btn btn-secondary btn-sm" onClick={() => onPedir(item)}>{t('Pedir')}</button>} />
                ))}
              </ul>
            </>
          )}
        </details>
      )}
    </Carril>
  )
}
