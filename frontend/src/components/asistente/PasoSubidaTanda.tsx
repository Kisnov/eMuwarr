// Paso Resumen con varios elementos (temporadas o capítulos): el resumen de la
// tanda, las comprobaciones de cada uno, las comunes a todos, y «Subir todas/todos»
// con su resultado. La lista de «Lo que se sube» los enseña todos y elige de cuál
// se ven las comprobaciones, que van a su lado.
import type { UploadCheck } from '../../api/uploads'
import { motivoDelBloqueo } from '../../utils/comprobaciones'
import { arregloDe, type Arreglo } from './arreglos'
import { BotonArreglo, CheckRow, MarcoPaso } from './piezas'
import { ResumenSubida } from './ResumenSubida'
import type { Asistente } from './useAsistente'

export function PasoSubidaTanda({ a, irA }: { a: Asistente; irA: (arreglo: Arreglo, id?: number) => void }) {
  const {
    needsSelection, batchQueue, batchIsEpisodes, batchItemTitle, batchPhase, batchResults,
    batchViewId, batchEnvChecks, batchContentChecks, batchChecksLoading, batchChecksIndex,
    batchChecksError, repetirComprobacionesTanda,
    recalculandoIdioma, setStep, uploadAllEpisodes, uploadAllSeasons, onDone, onNavigate, onClose,
    trackersParaSubir, trackersElegidos, destinoSubida, editarElemento,
  } = a
  // El pie, según la fase: antes de subir, Volver y «Subir todos»; al terminar, ir a Subidas; mientras sube, ninguno.
  const viewId = batchViewId ?? batchQueue[0]
  const contexto = { pack: !batchIsEpisodes, tanda: true, capitulos: batchIsEpisodes, seleccion: needsSelection }
  // Lo de un elemento se arregla en su paso 1; lo común, en Configuración.
  const filaDe = (id: number | null) => (c: UploadCheck) => (
    <CheckRow key={c.id} c={c} accion={
      <BotonArreglo arreglo={arregloDe(c, contexto)} de={id == null ? undefined : batchItemTitle(id)} onIr={r => irA(r, id ?? undefined)} />
    } />
  )
  const blocked = batchQueue.filter(id => batchContentChecks.get(id)?.ready === false)
  const completas = !!batchEnvChecks && batchQueue.every(id => batchContentChecks.has(id))
  const envReady = batchEnvChecks?.ready === true
  const resumen = !batchChecksLoading && (completas || !!batchChecksError)
  const todoBien = !batchChecksError && blocked.length === 0 && envReady
  // El veredicto va en el pie, junto al botón que lo obedece; la región existe siempre para que el lector lo anuncie.
  const veredicto = !resumen ? ''
    : batchChecksError ? `✗ No se pudieron completar las comprobaciones: ${batchChecksError}`
    : !envReady ? `✗ ${motivoDelBloqueo(batchEnvChecks?.checks)}`
    : blocked.length === 0 ? `✓ Todo listo: ${batchQueue.length} ${batchIsEpisodes ? 'capítulos' : 'temporadas'}`
    : `✗ ${blocked.length} de ${batchQueue.length} no se ${blocked.length === 1 ? 'puede' : 'pueden'} subir`
  const pie = batchPhase === 'idle' ? (
    <>
      <button className="btn btn-secondary" onClick={() => setStep(1)} type="button">← Volver</button>
      <div role="status" className={`asist-pie-estado ${resumen ? (todoBien ? 'asist-ok' : 'asist-error') : ''}`}>{veredicto}</div>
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
        const contentChecks = batchContentChecks.get(viewId)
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

              {/* Las del elemento que estés mirando. */}
              {contentChecks
                ? contentChecks.checks.map(filaDe(viewId))
                : !batchChecksError && <div className="asist-t12 text-muted">
                    Comprobando {batchIsEpisodes ? 'capítulo' : 'temporada'} {Math.min(batchChecksIndex + 1, batchQueue.length)} de {batchQueue.length}…
                  </div>}

              {/* Y las compartidas, hechas una sola vez para la tanda. */}
              {batchEnvChecks && (
                <>
                  <div className="asist-etiqueta asist-mt-14 asist-mb-8">
                    Comunes a {batchIsEpisodes ? 'todos los capítulos' : 'todas las temporadas'}
                  </div>
                  {batchEnvChecks.checks.map(filaDe(null))}
                </>
              )}

              {/* Repite solo lo que falló o no llegó; lo elegido y editado se queda. */}
              {resumen && (!!batchChecksError || !envReady || blocked.length > 0) && (
                <button className="btn btn-secondary btn-sm asist-mt-12 asist-t12" onClick={repetirComprobacionesTanda} type="button">
                  ↻ Volver a comprobar
                </button>
              )}
            </section>
            } />

            {/* Qué se va a saltar y por qué, antes de pulsar nada. */}
            {!batchChecksLoading && blocked.length > 0 && (
              <div className="detail-card asist-tarjeta asist-mt-12">
                {blocked.map(id => {
                  const fallo = batchContentChecks.get(id)?.checks.find(c => c.status === 'fail')
                  return (
                    <div key={id} className="asist-bloqueo-fila">
                      <p className="asist-bloqueo">✗ {batchItemTitle(id)}: {fallo?.message || 'Alguna comprobación falló'}</p>
                      {fallo && <BotonArreglo arreglo={arregloDe(fallo, contexto)} de={batchItemTitle(id)} onIr={r => irA(r, id)} />}
                    </div>
                  )
                })}
                <p className="asist-nota-saltan">
                  Se saltarán. El resto se subirá igualmente.
                </p>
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
