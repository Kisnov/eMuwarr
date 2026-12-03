import { useEffect, useId, useRef } from 'react'
import { useInstancias } from '../../hooks/useInstancias'
import { t } from '../../i18n'
import { registrarEstado } from '../../utils/asistenteSesion'
import { posterUrl } from '../../utils/libraryItem'
import { DetailHero, DetailPoster, DetailTitle, DetailTitleText } from '../DetailCard'
import { IconoTipo } from '../Iconos'
import { Modal } from '../Modal'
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
// Lleva la cabecera de la ficha de Biblioteca (fondo, título, póster y sus tres tarjetas a un lado): al
// pulsar «Subir» en la ficha, lo que cambia es lo de debajo, no la pantalla.
//
// El estado y la lógica están en useAsistente.ts; cada paso se pinta en su propio componente.
export function PantallaAsistente(props: PropsAsistente) {
  const a = useAsistente(props)
  useAvance(a, props.onAvance)
  const { item, step, needsSelection, targetIsSeason, batchQueue, seasonQueue, episodeQueue } = a
  const { cerrarModal, confirmandoCierre, setConfirmandoCierre, onClose, estadoParaLaSesion } = a
  const pasos = pasosDelAsistente(needsSelection)
  const idTitulo = useId()
  const instancias = useInstancias()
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
      <div className="bibdet-barra">
        <div className="bibdet-volver">
          <button type="button" className="btn btn-ghost btn-sm" onClick={cerrarModal}>{t('Cerrar el asistente')}</button>
        </div>
      </div>
      <div className="bibdet-titulo">
        <DetailTitle>
          <h1 className="detcard-h1" id={idTitulo}><DetailTitleText title={item.display_title || item.title} /></h1>
        </DetailTitle>
      </div>

      <div className="asist-ficha">
      <aside className="asist-lado" aria-label={t('Ficha del contenido')}>
        <DetailPoster
          url={item.poster_url ? posterUrl(item.poster_url, 'w500') : null}
          alt={item.title}
          fallbackIcon={<IconoTipo serie={item.item_type !== 'movie'} />}
        />
        <TarjetaEstado item={item} instances={instancias} />
        <TarjetaInfoTecnica item={item} />
        <TarjetaIdentificadores item={item} />
      </aside>

      {/* La hoja: los pasos, el paso y su pie, en una tarjeta como las del resto de la aplicación. */}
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

      {step === 0 && <PasoSeleccion a={a} />}
      {step === 1 && targetIsSeason && <PasoTemporada a={a} />}
      {step === 1 && !targetIsSeason && <PasoArchivo a={a} />}
      {step === 2 && batchQueue.length > 1 && <PasoSubidaTanda a={a} irA={irA} />}
      {step === 2 && seasonQueue.length <= 1 && episodeQueue.length <= 1 && <PasoSubida a={a} irA={irA} />}
      </div>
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
              <button className="btn btn-danger" type="button" onClick={onClose}>{t('Cerrar y descartar')}</button>
            </div>
          </div>
        </Modal>
      )}
    </section>
  )
}
