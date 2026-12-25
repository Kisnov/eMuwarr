import { useEffect, useId, useLayoutEffect, useRef, useState } from 'react'
import { useInstancias } from '../../hooks/useInstancias'
import { t } from '../../i18n'
import { registrarEstado } from '../../utils/asistenteSesion'
import { posterUrl } from '../../utils/libraryItem'
import { DetailHero, DetailPoster, DetailTitle, DetailTitleText } from '../DetailCard'
import { IconoDesplegar, IconoTipo } from '../Iconos'
import { Modal } from '../Modal'
import { StatusBadge } from '../StatusBadge'
import { AvisoSinTrackers } from './AvisoSinTrackers'
import { PasoArchivo } from './PasoArchivo'
import { PasoSeleccion } from './PasoSeleccion'
import { PasoSubida } from './PasoSubida'
import { PasoSubidaTanda } from './PasoSubidaTanda'
import { PasoTemporada } from './PasoTemporada'
import { TarjetaInfoTecnica } from '../TarjetaInfoTecnica'
import { TarjetaEstado, TarjetaIdentificadores } from '../TarjetasDeLaFicha'
import { useIrAlArreglo } from './arreglos'
import { useAsistente, type PropsAsistente } from './useAsistente'
import { useAvance } from './useAvance'

// Los pasos que de verdad tiene cada camino: «Contenido» solo existe al abrir una serie o una temporada.
function pasosDelAsistente(needsSelection: boolean): { paso: 0 | 1 | 2; nombre: string }[] {
  return [
    ...(needsSelection ? [{ paso: 0 as const, nombre: t('Contenido') }] : []),
    { paso: 1, nombre: t('Nombre y pistas') },
    { paso: 2, nombre: t('Resumen') },
  ]
}

// El asistente de «Subir», a pantalla completa (pages/SubirPage.tsx lo monta en /subir/<id>). Con una serie o una
// temporada pregunta primero qué subir; el paso 1 genera la nomenclatura —título y año de Radarr/Sonarr, Source y
// Proveedor del nombre del fichero, el resto de MediaInfo— en casillas editables con el nombre final a la vista; el
// paso 2 hace las comprobaciones previas y, confirmado, ENCOLA la subida (services/upload_queue.py hace integridad,
// nomenclatura, remux y arranque en el servidor, en el momento o cuando queda libre una plaza de «Subidas en
// paralelo») y pasa a Subidas: aquí no se aplica la nomenclatura ni se arranca Uploadrr.
//
// Era una ventana emergente: con una tanda de 30 temporadas no cabía, y mientras calculaba no dejaba usar el resto.
// Como pantalla se queda montada al cambiar de sección, igual que las demás, y se vuelve a ella desde el menú.
//
// It carries the backdrop and title of Biblioteca's detail page, with a small poster beside the title, and the page's
// three cards in a rail to the right of the sheet, compact, so the facts are in view without scrolling.
//
// El estado y la lógica están en useAsistente.ts; cada paso se pinta en su propio componente.
export function PantallaAsistente(props: PropsAsistente) {
  const a = useAsistente(props)
  useAvance(a, props.onAvance)
  const { item, step, needsSelection, targetIsSeason, batchQueue, seasonQueue, episodeQueue } = a
  const { cerrarModal, descartarYCerrar, confirmandoCierre, setConfirmandoCierre, estadoParaLaSesion } = a
  const pasos = pasosDelAsistente(needsSelection)
  const idTitulo = useId()
  const instancias = useInstancias()
  // On a phone the rail is folded after the step; where it fits beside it (or below, on a tablet) it is always shown and
  // the button doesn't appear.
  const [factsOpen, setFactsOpen] = useState(false)
  const factsId = useId()
  const rail = useRef<HTMLElement>(null)
  const railLoose = useRailFitsOrScrolls(rail)
  // Al cambiar de paso el foco pasa al paso nuevo, para que el lector lo anuncie y Tab siga desde arriba.
  const pasoActual = useRef<HTMLLIElement>(null)
  const primerPintado = useRef(true)
  useEffect(() => {
    if (primerPintado.current) { primerPintado.current = false; return }
    pasoActual.current?.focus()
  }, [step])
  // «Ir a …» de una comprobación: después del efecto de arriba, para que el foco acabe en el campo.
  const hoja = useRef<HTMLDivElement>(null)
  const irA = useIrAlArreglo(a, hoja)
  // La sesión pregunta por este asistente al recargar la pestaña y al pulsar «Subir» en otro contenido.
  const suEstado = useRef(estadoParaLaSesion)
  suEstado.current = estadoParaLaSesion
  useEffect(() => registrarEstado(() => suEstado.current()), [])
  return (
    <section className="asist-pantalla" aria-labelledby={idTitulo}>
      <DetailHero backdropUrl={item.backdrop_url} className="asist-hero">
      {/* The header and the sheet on the left and, on the right from the very top, the rail with the content's facts,
          sticky while a long step scrolls. It comes last in reading order (and on a phone, after the sheet): the user
          came here to upload. */}
      <div className="asist-ficha">
      {/* The way out, where Biblioteca's detail page has «Volver a la biblioteca», in the same ghost style. */}
      <div className="bibdet-barra asist-barra">
        <div className="bibdet-volver">
          <button type="button" className="btn btn-ghost btn-sm" onClick={cerrarModal}>{t('Cerrar el asistente')}</button>
        </div>
      </div>
      {/* The small poster beside the title. The library and request status badges sit under the title only when the
          rail isn't beside the sheet (otherwise the rail already shows them at the top right). */}
      <div className="asist-cabecera">
        <DetailTitle>
          <DetailPoster
            url={item.poster_url ? posterUrl(item.poster_url, 'w185') : null}
            alt="" alto={90}
            fallbackIcon={<IconoTipo serie={item.item_type !== 'movie'} />}
          />
          <div className="asist-titulo-texto">
            <h1 className="detcard-h1" id={idTitulo}><DetailTitleText title={item.display_title || item.title} /></h1>
            <div className="asist-titulo-estado">
              <StatusBadge status={item.local_status} type="local" />
              {/* «Sin petición» is the normal case: Biblioteca hides it too, and a request the season inherits from its
                  series is in the Estado card below. */}
              {item.request_status && item.request_status !== 'Sin petición' && <StatusBadge status={item.request_status} type="request" />}
            </div>
          </div>
        </DetailTitle>
      </div>

      <div className="asist-hoja" ref={hoja}>
      <nav aria-label={t('Pasos de la subida')} className="asist-pasos">
        <ol>
          {pasos.map(({ paso, nombre }, i) => {
            const estado = paso < step ? 'hecho' : paso === step ? 'actual' : 'pendiente'
            return (
              <li
                key={paso} className={`asist-paso asist-paso-${estado}`}
                aria-current={estado === 'actual' ? 'step' : undefined}
                ref={estado === 'actual' ? pasoActual : undefined} tabIndex={estado === 'actual' ? -1 : undefined}
              >
                {estado === 'hecho' && <span aria-hidden="true">✓ </span>}{i + 1} · {nombre}
                {estado === 'hecho' && <span className="solo-lector"> {t('(hecho)')}</span>}
              </li>
            )
          })}
        </ol>
      </nav>

      {a.sinLista && <AvisoSinTrackers leyendo={a.leyendoTrackers} onReintentar={a.leerTrackers} pasoActual={pasoActual} />}
      {step === 0 && <PasoSeleccion a={a} />}
      {step === 1 && targetIsSeason && <PasoTemporada a={a} />}
      {step === 1 && !targetIsSeason && <PasoArchivo a={a} />}
      {step === 2 && batchQueue.length > 1 && <PasoSubidaTanda a={a} irA={irA} />}
      {step === 2 && seasonQueue.length <= 1 && episodeQueue.length <= 1 && <PasoSubida a={a} irA={irA} />}
      </div>

      <aside ref={rail} className={railLoose ? 'asist-lado asist-lado-suelto' : 'asist-lado'} aria-label={t('Ficha del contenido')}>
        {/* Only on a phone, where the rail is folded after the step. */}
        <button
          type="button" className="asist-lado-plegar" aria-expanded={factsOpen} aria-controls={factsId}
          onClick={() => setFactsOpen(v => !v)}
        >
          <span>{t('Ficha del contenido')}</span>
          <IconoDesplegar abierto={factsOpen} />
        </button>
        <div id={factsId} className={factsOpen ? 'asist-lado-datos' : 'asist-lado-datos asist-lado-plegado'}>
          <TarjetaEstado item={item} instances={instancias} compact />
          <TarjetaInfoTecnica item={item} compact />
          <div className="asist-lado-ids"><TarjetaIdentificadores item={item} compact /></div>
        </div>
      </aside>
      </div>
      </DetailHero>

      {confirmandoCierre && (
        <Modal titulo={t('¿Descartar los cambios?')} onClose={() => setConfirmandoCierre(false)} className="modal-estrecho">
          <div className="modal-body">
            <p className="text-muted">
              {t('Has cambiado datos de la subida y todavía no se ha encolado. Si cierras ahora se perderán los cambios sin guardar; la nomenclatura que ya guardaste al pasar de paso se queda como está.')}
            </p>
            <div className="modal-actions">
              <button className="btn btn-secondary" type="button" onClick={() => setConfirmandoCierre(false)}>{t('Seguir editando')}</button>
              <button className="btn btn-danger" type="button" onClick={descartarYCerrar}>{t('Cerrar y descartar')}</button>
            </div>
          </div>
        </Modal>
      )}
    </section>
  )
}

// The rail is sticky only while it fits whole in the page's scroll area: taller, it would have to scroll inside the page
// (a scrollbar inside another one) or hide its end, so it scrolls with the page instead. True when it doesn't fit.
function useRailFitsOrScrolls(rail: React.RefObject<HTMLElement | null>): boolean {
  const [loose, setLoose] = useState(false)
  // Measured before the first paint, so a rail that doesn't fit is never painted sticky and then moved.
  useLayoutEffect(() => {
    const el = rail.current
    if (!el || typeof ResizeObserver === 'undefined') return
    const scroller = el.closest('.page-container')
    const measure = () => {
      let room = window.innerHeight
      if (scroller) {
        const cs = getComputedStyle(scroller)
        room = scroller.clientHeight - parseFloat(cs.paddingTop || '0') - parseFloat(cs.paddingBottom || '0')
      }
      setLoose(el.offsetHeight > room)
    }
    measure()
    const ro = new ResizeObserver(measure)
    ro.observe(el)
    if (scroller) ro.observe(scroller)
    window.addEventListener('resize', measure)
    return () => { ro.disconnect(); window.removeEventListener('resize', measure) }
  }, [rail])
  return loose
}
