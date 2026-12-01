// Paso Resumen con varios elementos (temporadas o capítulos): el resumen de la
// tanda, las comprobaciones de cada uno, las comunes a todos, y «Subir todas/todos»
// con su resultado. La lista de «Lo que se sube» los enseña todos y elige de cuál
// se ven las comprobaciones, que van a su lado.
import type { UploadCheck } from '../../api/uploads'
import { motivoDelBloqueo } from '../../utils/comprobaciones'
import { arregloDe, type Arreglo } from './arreglos'
import { BotonArreglo, CheckRow, MarcoPaso, ResultadoAnterior, VeredictoPie } from './piezas'
import { ResumenSubida } from './ResumenSubida'
import type { Asistente } from './useAsistente'

export function PasoSubidaTanda({ a, irA }: { a: Asistente; irA: (arreglo: Arreglo, id?: number) => void }) {
  const {
    needsSelection, batchQueue, batchIsEpisodes, batchItemTitle, batchPhase, batchResults,
    batchViewId, batchEnvChecks, batchContentChecks, batchChecksLoading, batchChecksIndex,
    batchChecksError, batchAnterior, repetirComprobacionesTanda,
    recalculandoIdioma, setStep, uploadAllEpisodes, uploadAllSeasons, onDone, onNavigate, onClose,
    trackersParaSubir, trackersElegidos, destinoSubida, editarElemento,
  } = a
  // El pie, según la fase: antes de subir, Volver y «Subir todos»; al terminar, ir a Subidas; mientras sube, ninguno.
  const viewId = batchViewId ?? batchQueue[0]
  const contexto = { pack: !batchIsEpisodes, tanda: true, capitulos: batchIsEpisodes, seleccion: needsSelection }
  // Lo de un elemento se arregla en su paso 1; lo común, en Configuración.
  // Volviendo a comprobar, se ve lo de la pasada anterior, atenuado, hasta que acaba la nueva.
  const previo = batchChecksLoading ? batchAnterior : null
  const filaDe = (id: number | null) => (c: UploadCheck) => (
    <CheckRow key={c.id} c={c} accion={
      <BotonArreglo arreglo={arregloDe(c, contexto)} de={id == null ? undefined : batchItemTitle(id)} disabled={!!previo}
        onIr={r => irA(r, id ?? undefined)} />
    } />
  )
  const bloqueadosEn = (m: ReadonlyMap<number, { ready: boolean }>) => batchQueue.filter(id => m.get(id)?.ready === false)
  const blocked = bloqueadosEn(batchContentChecks)
  const completas = !!batchEnvChecks && batchQueue.every(id => batchContentChecks.has(id))
  const envReady = batchEnvChecks?.ready === true
  const resumen = !batchChecksLoading && (completas || !!batchChecksError)
  // Lo que se enseña: lo de ahora o, mientras se repite, lo de antes.
  const verEnv = previo ? previo.env : batchEnvChecks
  const verContenido = previo ? previo.contenido : batchContentChecks
  const verError = previo ? previo.error : batchChecksError
  const vistos = bloqueadosEn(verContenido)
  const todoBien = !verError && vistos.length === 0 && verEnv?.ready === true
  // El veredicto va en el pie, junto al botón que lo obedece.
  const veredicto = !resumen && !previo ? ''
    : verError ? `✗ No se pudieron completar las comprobaciones: ${verError}`
    : verEnv?.ready !== true ? `✗ ${motivoDelBloqueo(verEnv?.checks)}`
    : vistos.length === 0 ? `✓ Todo listo: ${batchQueue.length} ${batchIsEpisodes ? 'capítulos' : 'temporadas'}`
    : `✗ ${vistos.length} de ${batchQueue.length} no se ${vistos.length === 1 ? 'puede' : 'pueden'} subir`
  const pie = batchPhase === 'idle' ? (
    <>
      <button className="btn btn-secondary" onClick={() => setStep(1)} type="button">← Volver</button>
      <VeredictoPie texto={veredicto} clase={veredicto ? (todoBien ? 'asist-ok' : 'asist-error') : ''} anterior={!!previo} />
      <button
        className="btn btn-primary"
        onClick={batchIsEpisodes ? uploadAllEpisodes : uploadAllSeasons}
        disabled={batchChecksLoading || recalculandoIdioma || !!batchChecksError || !completas || !envReady || blocked.length === batchQueue.length || !destinoSubida}
        type="button"
      >
        {batchIsEpisodes ? 'Subir todos' : 'Subir todas'}{trackersParaSubir.length > 1 && destinoSubida ? ` a ${destinoSubida}` : ''}
      </button>
    </>
  ) : batchPhase === 'done' ? (
    <button className="btn btn-primary" onClick={() => { onDone?.(); onNavigate?.('uploads'); onClose() }} type="button">
      Ir a Subidas
    </button>
  ) : undefined
  return (
    <MarcoPaso pie={pie} finPie={batchPhase === 'done'}>
      {batchPhase === 'idle' && (() => {
        const contentChecks = verContenido.get(viewId)
        return (
          <>
            <ResumenSubida a={a} junto={
            <section className="detail-card asist-panel" aria-labelledby="asist-comprobaciones-de">
              <div className="asist-fila-titulo">
                <h3 className="asist-panel-titulo" id="asist-comprobaciones-de">Comprobaciones de {batchItemTitle(viewId)}</h3>
                {batchChecksLoading
                  ? <span className="spinner asist-spinner-14" />
                  : (
                    <button
                      type="button" className="btn btn-secondary btn-sm" aria-label={`Editar ${batchItemTitle(viewId)}`}
                      onClick={() => editarElemento(viewId)}
                    >
                      Editar
                    </button>
                  )}
              </div>

              {previo && (
                <div className="asist-t12 text-muted">
                  Comprobando {batchIsEpisodes ? 'capítulo' : 'temporada'} {Math.min(batchChecksIndex + 1, batchQueue.length)} de {batchQueue.length}…
                </div>
              )}
              <ResultadoAnterior anterior={!!previo}>
                {/* Las del elemento que estés mirando. */}
                {contentChecks
                  ? contentChecks.checks.map(filaDe(viewId))
                  : !verError && !previo && <div className="asist-t12 text-muted">
                      Comprobando {batchIsEpisodes ? 'capítulo' : 'temporada'} {Math.min(batchChecksIndex + 1, batchQueue.length)} de {batchQueue.length}…
                    </div>}

                {/* Y las compartidas, hechas una sola vez para la tanda. */}
                {verEnv && (
                  <>
                    <div className="asist-etiqueta asist-mt-14 asist-mb-8">
                      Comunes a {batchIsEpisodes ? 'todos los capítulos' : 'todas las temporadas'}
                    </div>
                    {verEnv.checks.map(filaDe(null))}
                  </>
                )}
              </ResultadoAnterior>

              {/* Repite solo lo que falló o no llegó; lo elegido y editado se queda. */}
              {resumen && (!!batchChecksError || !envReady || blocked.length > 0) && (
                <button className="btn btn-secondary btn-sm asist-mt-12 asist-t12" onClick={repetirComprobacionesTanda} type="button">
                  ↻ Volver a comprobar
                </button>
              )}
            </section>
            } />

            {/* Qué se va a saltar y por qué, antes de pulsar nada. */}
            {(previo || !batchChecksLoading) && vistos.length > 0 && (
              <div className="detail-card asist-tarjeta asist-mt-12">
                <ResultadoAnterior anterior={!!previo}>
                  {vistos.map(id => {
                    const fallo = verContenido.get(id)?.checks.find(c => c.status === 'fail')
                    return (
                      <div key={id} className="asist-bloqueo-fila">
                        <p className="asist-bloqueo">✗ {batchItemTitle(id)}: {fallo?.message || 'Alguna comprobación falló'}</p>
                        {fallo && <BotonArreglo arreglo={arregloDe(fallo, contexto)} de={batchItemTitle(id)} disabled={!!previo} onIr={r => irA(r, id)} />}
                      </div>
                    )
                  })}
                  <p className="asist-nota-saltan">
                    Se saltarán. El resto se subirá igualmente.
                  </p>
                </ResultadoAnterior>
              </div>
            )}

          </>
        )
      })()}
      {batchPhase === 'processing' && (
        <div className="asist-espera asist-espera-corta">
          <span className="spinner asist-spinner-28" />
          <div className="asist-negrita asist-t14">
            Encolando {batchQueue.length} {batchIsEpisodes ? 'capítulos' : 'temporadas'}…
          </div>
        </div>
      )}
      {batchPhase === 'done' && (
        <>
          <div className="asist-resultado-titulo">
            {batchResults.filter(r => r.status === 'queued').length} de {batchResults.length} {trackersElegidos.length > 1 ? 'subida(s) encolada(s)' : batchIsEpisodes ? 'capítulo(s) encolado(s)' : 'temporada(s) encolada(s)'}
          </div>
          {batchResults.some(r => r.status === 'failed') && (
            <div className="detail-card asist-tarjeta asist-mb-14">
              {batchResults.filter(r => r.status === 'failed').map(r => (
                <p key={`${r.seasonId}:${r.title}`} className="asist-bloqueo">
                  ✗ {r.title}: {r.reason}
                </p>
              ))}
            </div>
          )}
        </>
      )}
    </MarcoPaso>
  )
}
