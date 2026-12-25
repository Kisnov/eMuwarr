// Paso Resumen con varios elementos (temporadas o capítulos): el resumen de la
// tanda, las comprobaciones de cada uno, las comunes a todos, y «Subir todas/todos»
// con su resultado. La lista de «Lo que se sube» los enseña todos y elige de cuál
// se ven las comprobaciones, que van a su lado.
import type { UploadCheck } from '../../api/uploads'
import { t } from '../../i18n'
import { motivoDelBloqueo } from '../../utils/comprobaciones'
import { arregloDe, type Arreglo } from './arreglos'
import { BotonArreglo, CheckRow, MarcoPaso, ResultadoAnterior, VeredictoPie } from './piezas'
import { ResumenSubida } from './ResumenSubida'
import type { Asistente } from './useAsistente'

export function PasoSubidaTanda({ a, irA }: { a: Asistente; irA: (arreglo: Arreglo, id?: number) => void }) {
  const {
    needsSelection, batchQueue, batchIsEpisodes, batchItemTitle, batchItemLabel, batchPhase, batchResults,
    batchViewId, batchEnvChecks, batchContentChecks, batchChecksLoading, batchChecksIndex,
    batchChecksError, batchAnterior, repetirComprobacionesTanda, mirandoNormas,
    recalculandoIdioma, setStep, uploadAllEpisodes, uploadAllSeasons, onDone, onNavigate, onClose,
    hayOtros, destinos, destinoSubida, editarElemento, nombresTanda,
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
  // An episode without a name (its nomenclature failed) doesn't go up either: «Subir todos» skips it.
  const sinNombre = (id: number) => batchIsEpisodes && nombresTanda.get(id) === null
  const bloqueadosEn = (m: ReadonlyMap<number, { ready: boolean }>) =>
    batchQueue.filter(id => m.get(id)?.ready === false || sinNombre(id))
  const blocked = bloqueadosEn(batchContentChecks)
  // The verdict waits for the episodes' names too, as «Subir todos» needs them.
  const completas = !!batchEnvChecks && batchQueue.every(id => batchContentChecks.has(id))
    && (!batchIsEpisodes || batchQueue.every(id => nombresTanda.has(id)))
  const envReady = batchEnvChecks?.ready === true
  const resumen = !batchChecksLoading && !mirandoNormas && (completas || !!batchChecksError)
  // Lo que se enseña: lo de ahora o, mientras se repite, lo de antes.
  const verEnv = previo ? previo.env : batchEnvChecks
  const verContenido = previo ? previo.contenido : batchContentChecks
  const verError = previo ? previo.error : batchChecksError
  const vistos = bloqueadosEn(verContenido)
  const todoBien = !verError && vistos.length === 0 && verEnv?.ready === true
  // El veredicto va en el pie, junto al botón que lo obedece.
  const veredicto = !resumen && !previo ? ''
    : verError ? t('✗ No se pudieron completar las comprobaciones: {error}', { error: verError })
    : verEnv?.ready !== true ? `✗ ${motivoDelBloqueo(verEnv?.checks)}`
    : vistos.length === 0 ? (batchIsEpisodes ? t('✓ Todo listo: {n} capítulos', { n: batchQueue.length }) : t('✓ Todo listo: {n} temporadas', { n: batchQueue.length }))
    : vistos.length === 1 ? t('✗ {n} de {total} no se puede subir', { n: vistos.length, total: batchQueue.length })
    : t('✗ {n} de {total} no se pueden subir', { n: vistos.length, total: batchQueue.length })
  const pie = batchPhase === 'idle' ? (
    <>
      <button className="btn btn-secondary" onClick={() => setStep(1)} type="button">{t('← Volver')}</button>
      <VeredictoPie texto={veredicto} clase={veredicto ? (todoBien ? 'asist-ok' : 'asist-error') : ''} anterior={!!previo} />
      <button
        className="btn btn-primary"
        onClick={batchIsEpisodes ? uploadAllEpisodes : uploadAllSeasons}
        disabled={batchChecksLoading || mirandoNormas || recalculandoIdioma || !!batchChecksError || !completas || !envReady || blocked.length === batchQueue.length || !destinoSubida}
        type="button"
      >
        {batchIsEpisodes ? t('Subir todos') : t('Subir todas')}{hayOtros && destinoSubida ? ` ${t('a {tracker}', { tracker: destinoSubida })}` : ''}
      </button>
    </>
  ) : batchPhase === 'done' ? (
    <button className="btn btn-primary" onClick={() => { onDone?.(); onNavigate?.('uploads'); onClose() }} type="button">
      {t('Ir a Subidas')}
    </button>
  ) : undefined
  return (
    <MarcoPaso pie={pie} finPie={batchPhase === 'done'}>
      {batchPhase === 'idle' && (() => {
        const contentChecks = verContenido.get(viewId)
        const nActual = Math.min(batchChecksIndex + 1, batchQueue.length)
        const comprobandoN = batchIsEpisodes
          ? t('Comprobando capítulo {n} de {total}…', { n: nActual, total: batchQueue.length })
          : t('Comprobando temporada {n} de {total}…', { n: nActual, total: batchQueue.length })
        return (
          <>
            <ResumenSubida a={a} junto={
            <section className="detail-card asist-panel asist-comprobaciones-tanda" aria-labelledby="asist-comprobaciones-de">
              <div className="asist-fila-titulo">
                {/* With the batch-wide block on top, just «Comprobaciones»: naming one item there claimed the shared
                    failures for it. The item's own checks carry its name as a sub-label. */}
                <h3 className="asist-panel-titulo" id="asist-comprobaciones-de">
                  {verEnv ? t('Comprobaciones') : t('Comprobaciones de {title}', { title: batchItemLabel(viewId) })}
                </h3>
                {batchChecksLoading || mirandoNormas
                  ? <span className="spinner asist-spinner-14" />
                  : (
                    <button
                      type="button" className="btn btn-secondary btn-sm" aria-label={t('Editar {title}', { title: batchItemTitle(viewId) })}
                      onClick={() => editarElemento(viewId)}
                    >
                      {t('Editar')}
                    </button>
                  )}
              </div>

              {previo && (
                <div className="asist-t12 text-muted">
                  {comprobandoN}
                </div>
              )}
              <ResultadoAnterior anterior={!!previo}>
                {/* The shared checks first, run once for the whole batch: a failure there (the output folder, the client)
                    blocks every item, and at the bottom it was out of view. */}
                {verEnv && (
                  <>
                    <div className="asist-etiqueta asist-mb-8">
                      {batchIsEpisodes ? t('Comunes a todos los capítulos') : t('Comunes a todas las temporadas')}
                    </div>
                    {verEnv.checks.map(filaDe(null))}
                  </>
                )}

                {/* Then the checks of the item being viewed. */}
                {/* Named as soon as the shared block is up, also while its own checks are still coming. */}
                {verEnv && (
                  <div className="asist-etiqueta asist-mt-14 asist-mb-8">{batchItemLabel(viewId)}</div>
                )}
                {contentChecks
                  ? contentChecks.checks.map(filaDe(viewId))
                  : !verError && !previo && <div className="asist-t12 text-muted">
                      {comprobandoN}
                    </div>}
              </ResultadoAnterior>

              {/* Repite solo lo que falló o no llegó; lo elegido y editado se queda. */}
              {resumen && (!!batchChecksError || !envReady || blocked.length > 0) && (
                <button className="btn btn-secondary btn-sm asist-mt-12 asist-t12" onClick={repetirComprobacionesTanda} type="button">
                  {t('↻ Volver a comprobar')}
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
                        <p className="asist-bloqueo">✗ {batchItemTitle(id)}: {fallo?.message || t('Alguna comprobación falló')}</p>
                        {fallo && <BotonArreglo arreglo={arregloDe(fallo, contexto)} de={batchItemTitle(id)} disabled={!!previo} onIr={r => irA(r, id)} />}
                      </div>
                    )
                  })}
                  <p className="asist-nota-saltan">
                    {t('Se saltarán. El resto se subirá igualmente.')}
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
            {batchIsEpisodes ? t('Encolando {n} capítulos…', { n: batchQueue.length }) : t('Encolando {n} temporadas…', { n: batchQueue.length })}
          </div>
        </div>
      )}
      {batchPhase === 'done' && (
        <>
          <div className="asist-resultado-titulo">
            {(() => {
              const vars = { n: batchResults.filter(r => r.status === 'queued').length, total: batchResults.length }
              return destinos.length > 1 ? t('{n} de {total} subida(s) encolada(s)', vars)
                : batchIsEpisodes ? t('{n} de {total} capítulo(s) encolado(s)', vars) : t('{n} de {total} temporada(s) encolada(s)', vars)
            })()}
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
