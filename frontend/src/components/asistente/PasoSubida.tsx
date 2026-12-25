// Paso Resumen de un solo elemento: lo que se sube, las comprobaciones previas y
// el botón que encola la subida.
import { t, tj } from '../../i18n'
import { motivoDelBloqueo } from '../../utils/comprobaciones'
import { listDisplayTitle } from '../../utils/libraryItem'
import { ConfirmarIncierta } from '../ConfirmarIncierta'
import { useTooltip } from '../Tooltip'
import { arregloDe, type Arreglo } from './arreglos'
import { checkInProgressText } from './constantes'
import { BotonArreglo, CheckRow, MarcoPaso, ResultadoAnterior, VeredictoPie } from './piezas'
import { ResumenSubida } from './ResumenSubida'
import type { Asistente } from './useAsistente'

// Why the button stays off with the checks passed (canUpload): the ticked trackers and their rules, or the trailer.
// `error` is false while some tracker's rules haven't arrived. null when nothing is missing.
function loQueFalta({ destinos, destinosListos, sinLista, mirandoNormas, hayOtros, reglas, trailerInvalid }: Asistente): { texto: string; error: boolean } | null {
  if (sinLista) return { texto: t('No se pudo leer a qué trackers puedes subir.'), error: true }
  if (!destinosListos || mirandoNormas) return { texto: t('Mirando a qué trackers puedes subir…'), error: false }
  if (!destinos.length) return { texto: t('Elige al menos un tracker.'), error: true }
  const conReglas = hayOtros ? destinos : []  // with eMuwarez alone, the checks already say it
  const rechazos = conReglas.flatMap(d => {
    const r = reglas.get(d.id)
    // Most reasons already name the tracker.
    return r && !r.permitido ? [r.motivo.includes(d.nombre) ? r.motivo : `${d.nombre}: ${r.motivo || t('no lo admite.')}`] : []
  })
  if (rechazos.length) return { texto: rechazos.join(' '), error: true }
  if (trailerInvalid) return { texto: t('No es un enlace de YouTube: corrígelo o bórralo para subir.'), error: true }
  const pendientes = conReglas.filter(d => !reglas.has(d.id))
  if (pendientes.length) {
    return { texto: `${pendientes.map(d => d.nombre).join(', ')}: ${t('comprobando sus normas de idioma…')}`, error: false }
  }
  return null
}

export function PasoSubida({ a, irA }: { a: Asistente; irA: (arreglo: Arreglo) => void }) {
  const {
    item, seasons, episodes, targetId, needsSelection, targetIsSeason, checks, checksLoading, checksError, liveChecks, checksAnteriores, runChecks,
    uploadMsg, uploading, canUpload, recalculandoIdioma, setStep, doUpload, destinoSubida, incierta, setIncierta, destinos, releerReglas,
  } = a
  // Volviendo a comprobar, lo de la pasada anterior sigue a la vista, atenuado, hasta que llega lo nuevo.
  const previo = checksLoading && !uploadMsg ? checksAnteriores : null
  const vistas = previo ? previo.checks : checksLoading ? null : checks
  const errorVisto = previo ? previo.error : checksLoading ? null : checksError
  const falta = loQueFalta(a)
  // Lo que dice el pie: el fallo al encolar, si lo hubo; si no, lo que dijeron las comprobaciones y, si pasan, lo que
  // aún no deja subir.
  const veredicto = uploadMsg
    // A failed attempt stays until the next one: what blocks it now goes after it.
    ? { texto: falta?.error ? `${uploadMsg} ${falta.texto}` : uploadMsg, clase: uploadMsg.startsWith('✗') ? 'asist-error' : 'asist-ok' }
    : errorVisto
    ? { texto: t('✗ No se pudieron completar las comprobaciones: {error}', { error: errorVisto }), clase: 'asist-error' }
    : vistas
    ? vistas.ready
      ? falta
        ? { texto: falta.error ? `✗ ${falta.texto}` : falta.texto, clase: falta.error ? 'asist-error' : '' }
        : { texto: t('✓ Todo listo para subir'), clase: 'asist-ok' }
      : { texto: `✗ ${motivoDelBloqueo(vistas.checks)}`, clase: 'asist-error' }
    // With no tracker ticked there are no checks at all.
    : !checksLoading && !destinos.length && falta ? { texto: falta.error ? `✗ ${falta.texto}` : falta.texto, clase: falta.error ? 'asist-error' : '' }
    : { texto: '', clase: '' }
  const contexto = { pack: targetIsSeason, tanda: false, capitulos: false, seleccion: needsSelection }
  // What goes up: the season or episode chosen in step 0, not the series or season the wizard was opened on.
  const fila = [...seasons, ...episodes].find(x => x.id === targetId)
  const tituloSubida = fila ? listDisplayTitle(fila) : item.title
  const uploadBtnTip = useTooltip(canUpload ? null
    : !checksLoading && checks && !checks.ready ? motivoDelBloqueo(checks.checks)
    : !checksLoading && falta && (checks || !destinos.length) ? falta.texto
    : t('Alguna comprobación ha fallado o aún está en curso'))
  return (
    <MarcoPaso
      pie={<>
        <button className="btn btn-secondary" onClick={() => setStep(1)} disabled={uploading}>{t('← Volver')}</button>
        {/* El veredicto va en el pie, junto al botón que lo obedece: así se ve sin bajar por la lista (llega a los ~30 s). */}
        <VeredictoPie texto={veredicto.texto} clase={veredicto.clase} anterior={!!previo} />
        <button
          className="btn btn-primary"
          onClick={() => doUpload()}
          disabled={!canUpload || uploading || checksLoading || recalculandoIdioma}
          {...uploadBtnTip.triggerProps}
        >
          {uploading ? t('Subiendo…') : destinoSubida ? t('Subir a {tracker}', { tracker: destinoSubida }) : t('Subir')}
          {uploadBtnTip.tooltipNode}
        </button>
      </>}
    >
      <ResumenSubida a={a} />

      {/* Pre-upload checks card */}
      <div className="detail-card asist-tarjeta asist-mt-14">
        <div className="asist-fila-titulo">
          <div className="asist-etiqueta">{t('Comprobaciones previas')}</div>
          {checksLoading && <span className="spinner asist-spinner-14" />}
        </div>
        {checksLoading && (
          // Progressive reveal: one line naming what is being checked (the content, then each environment check),
          // instead of a silent wait (the full run is real network calls, ~30s).
          <div className="asist-t12 text-muted">
            {checkInProgressText(liveChecks, targetIsSeason, destinos)}
          </div>
        )}
        <ResultadoAnterior anterior={!!previo}>
          {vistas?.checks.map(c => (
            <CheckRow key={c.id} c={c} accion={<BotonArreglo arreglo={arregloDe(c, contexto)} disabled={!!previo} onIr={irA} />} />
          ))}
        </ResultadoAnterior>
        {!checksLoading && (
          <button className="btn btn-secondary btn-sm asist-mt-12 asist-t12" type="button"
            onClick={() => { releerReglas(); void runChecks() }}>
            {t('↻ Volver a comprobar')}
          </button>
        )}
      </div>

      {canUpload && (
        <p className="asist-mt-12 asist-t13">
          {tj('¿Seguro que quieres subir {title} a {tracker}? Se iniciará la subida real.', {
            title: <strong>{t('«{title}»', { title: tituloSubida })}</strong>, tracker: destinoSubida || 'eMuwarez',
          })}
        </p>
      )}

      {incierta && (
        <ConfirmarIncierta titulo={incierta.titulo} tracker={incierta.nombre} verbo="subir"
          yaSubido={incierta.yaSubido} reenviable={incierta.reenviable}
          esperando={!canUpload || uploading || checksLoading || recalculandoIdioma}
          onNo={() => setIncierta(null)} onSi={() => doUpload(incierta.id, incierta.jobId, !!incierta.yaSubido)} />
      )}
    </MarcoPaso>
  )
}
