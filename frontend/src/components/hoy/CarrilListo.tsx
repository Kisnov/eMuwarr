import { useCallback, useEffect, useRef, useState } from 'react'
import type { DashboardRecommendationItem } from '../../api/dashboard'
import type { RecomendacionesRepartidas } from '../../utils/hoy'
import { EmptyState } from '../EmptyState'
import { ErrorState } from '../ErrorState'
import { IconoEstrella } from '../Iconos'
import { BarraLote } from '../lote/BarraLote'
import { HoverTitle, Tooltip } from '../Tooltip'
import { Carril } from './Carril'
import { FilaRecomendacion, type RowSelection } from './FilaRecomendacion'
import { t } from '../../i18n'

// «Subir seleccionadas»: lo marcado vive en el Panel (que lo limpia al salir y al encolar el lote); aquí, la casilla
// de cada fila, el botón «Seleccionar» y la barra al pie del carril.
export interface SeleccionCarril extends RowSelection {
  onAlternarModo: () => void
  total: number
  onSubir: () => void
  onLimpiar: () => void
}

// «Listo para subir»: las peticiones de eMuwarez que tu biblioteca ya cubre, la que más paga primero. What isn't a
// request (unique content, improvements, missing episodes) lives in Biblioteca's Ideas tab: the footer links there with counts.
export function CarrilListo({ recomendaciones, error, onReintentar, onSubir, onVerPeticion, onVerPeticiones, onVerFicha, onVerIdeas, ideaTotals, seleccion, alto = null }: {
  recomendaciones: RecomendacionesRepartidas
  // Si no se pudieron pedir: se dice, en vez de enseñar «Ninguna petición lista», que sería mentira.
  error?: string | null
  onReintentar?: () => void
  onSubir: (item: DashboardRecommendationItem) => void
  onVerPeticion: (item: DashboardRecommendationItem) => void
  // The empty lane's one action: the requests themselves, in Peticiones.
  onVerPeticiones?: () => void
  onVerFicha: (item: DashboardRecommendationItem) => void
  // Biblioteca's Ideas tab, where what isn't a request lives.
  onVerIdeas?: () => void
  // The server's count of each kind before its limit ("2" unique, "3" missing, "4" upgrades); without it, the rows'.
  ideaTotals?: Record<string, number>
  seleccion?: SeleccionCarril
  // How tall the lane may be (see Carril).
  alto?: number | null
}) {
  const { peticiones, unicos, faltantes, mejoras } = recomendaciones
  const otros = unicos.length + faltantes.length + mejoras.length
  const nUnicos = ideaTotals?.['2'] ?? unicos.length
  const nFaltantes = ideaTotals?.['3'] ?? faltantes.length
  const nMejoras = ideaTotals?.['4'] ?? mejoras.length
  const nota = peticiones.length
    ? (peticiones.length === 1 ? t('{n} petición · por recompensa', { n: 1 }) : t('{n} peticiones · por recompensa', { n: peticiones.length }))
    : undefined
  const seleccionables = peticiones.length
  const severalTrackers = new Set(peticiones.map(p => p.rec_request_tracker ?? 'emu')).size > 1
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
  const toggleAll = () => {
    if (todas) {
      tras.current = { que: 'plegar' }
    } else {
      const vistas = listaRef.current ? [...listaRef.current.children].filter(li => !li.hasAttribute('data-clipped')).length : 0
      tras.current = { que: 'desplegar', vistas }
    }
    setTodas(v => !v)
  }
  useEffect(() => {
    const paso = tras.current
    tras.current = null
    if (paso?.que === 'desplegar') {
      const fila = listaRef.current?.children[paso.vistas]
      fila?.querySelector<HTMLElement>('.panel-item-titulo')?.focus()
    } else if (paso?.que === 'plegar') {
      botonRef.current?.scrollIntoView?.({ block: 'nearest' })
    }
  }, [todas])
  // The footer: what doesn't fit, and the batch bar while selecting (it sticks to the bottom of the window).
  const pie = (clipped: string[]) => {
    const filasFuera = clipped.filter(c => c === 'fila').length
    const ver = !selecting && (todas || filasFuera > 0)
    // The way to Ideas, always on view (it is never a clipped row): how many there are of each kind, as one link.
    const ideas = nUnicos + nMejoras + nFaltantes > 0 && onVerIdeas && !selecting
    return (
      <>
        {/* The empty lane's one action, where and as «En curso» puts its own: a quiet link in the footer. */}
        {vacio && onVerPeticiones && (
          <div className="panel-pie" data-foot>
            <HoverTitle as="span" className="hover-link" href="/requests" onClick={onVerPeticiones} tip={t('Abrir Peticiones')}>{t('Ver peticiones')}</HoverTitle>
          </div>
        )}
        {(ver || ideas) && (
          <div className="panel-pie panel-pie-carril" data-foot={todas || ideas ? '' : 'clip'}>
            {ver && (
              <button type="button" className="btn btn-ghost btn-sm panel-ver-todas" aria-expanded={todas} onClick={toggleAll} ref={refBoton}>
                {todas ? t('Ver menos') : t('Ver todas ({n})', { n: peticiones.length })}
              </button>
            )}
            {ideas && (
              <HoverTitle as="span" className="hover-link panel-ideas" href="/library/ideas" onClick={onVerIdeas} tip={t('Abrir las ideas en Biblioteca')}>
                <span className="panel-ideas-titulo">{t('Otras ideas')}</span>
                {[
                  nUnicos === 1 ? t('1 único') : nUnicos > 1 ? t('{n} únicos', { n: nUnicos }) : '',
                  nMejoras === 1 ? t('1 mejora') : nMejoras > 1 ? t('{n} mejoras', { n: nMejoras }) : '',
                  nFaltantes === 1 ? t('1 faltante') : nFaltantes > 1 ? t('{n} faltantes', { n: nFaltantes }) : '',
                ].filter(Boolean).map(texto => <span key={texto} className="panel-ideas-cuenta">{texto}</span>)}
              </HoverTitle>
            )}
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
            <FilaRecomendacion key={item.rec_request_id ?? item.id} item={item} onVerFicha={onVerFicha} seleccion={seleccion}
              tracker={severalTrackers ? item.rec_request_tracker_name ?? item.rec_request_tracker : null}
              verPeticion={item.rec_request_id != null ? () => onVerPeticion(item) : undefined}
              accion={<button type="button" className={`btn ${i === 0 && !selecting ? 'btn-primary' : 'btn-secondary'} btn-sm`} onClick={() => onSubir(item)}>{t('Subir')}</button>} />
          ))}
        </ul>
      )}
      {/* With one or two requests the lane is as tall as they are: this line says nothing else is still loading. */}
      {peticiones.length > 0 && peticiones.length < 3 && (
        <p className="panel-carril-nada-mas" data-row="nota">{t('Nada más listo por ahora')}</p>
      )}

    </Carril>
  )
}
