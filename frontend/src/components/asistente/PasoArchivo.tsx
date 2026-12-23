// Paso 1 de una película o un capítulo (uno o varios): los campos de la
// nomenclatura con la vista previa del nombre, y MediaInfo y pistas del archivo.
import { useId } from 'react'
import { t } from '../../i18n'
import { esTanda } from '../../utils/seleccionSubida'
import { listDisplayTitle } from '../../utils/libraryItem'
import { normalizarModo, renombra, tocaElFichero } from '../../utils/modoPistas'
import { FitText } from '../FitText'
import { IconoAviso } from '../Iconos'
import { SourceComparisonModal } from '../SourceComparisonModal'
import { FIELD_INFO, INTERNAL_TITLE_LABEL, TITLE_KIND_LABEL } from './constantes'
import { Detectado } from './Detectado'
import { ListaTanda } from './ListaTanda'
import { MediaInfoTable } from './MediaInfoTable'
import { AvisoSubidaExistente, BotonComparacionSource, CampoTag, DatosDerivados, FieldLabel, GeneratingHint, MarcoPaso, TableLoadingSpinner } from './piezas'
import { Pestanas, type Pestana } from './Pestanas'
import { AvisoModoPistas, RemuxTable } from './RemuxTable'
import type { Asistente, PestanaArchivo } from './useAsistente'

export function PasoArchivo({ a }: { a: Asistente }) {
  const idCampo = useId()
  const {
    seleccion, targetId, episodeQueue, episodes, batchItemLabel, needsSelection, existingJob, existingJobBlocking, existingJobActive, precargaCompleta,
    episodePrepping, episodePrepIndex, loading, error, reintentarNomenclatura,
    fields, setField, titleOptions, titleWarning, sources, providers, opcionesTag, detectingProvider,
    sourceRequiresProvider, sourceWarning, avisoSource, audioWarning, preview,
    sourceComparison, showSourceCompare, setShowSourceCompare, showEngineDetail, setShowEngineDetail,
    pestana, elegirPestana, miReport, miLoading, miError, runMediaInfo,
    remuxPreview, remuxLoading, remuxError, remuxEdits, runTrackRemux,
    setRemuxEdit, elegirIdioma, cambiarElemento, setStep, goToUpload, preparing, recalculandoIdioma,
  } = a

  const fieldBox = (
    <>
      <div className="asist-rejilla-campos">
        <div className="asist-campo">
          <label htmlFor={`${idCampo}-titulo`}><FieldLabel label={t('Título')} info={FIELD_INFO.title} />
            {/* Spanish by default (it leads title_options), original as the
                alternative. Falls back to the old read-only input when the
                backend couldn't offer a choice at all, so the field never
                silently turns into an empty select. */}
            {titleOptions.length > 0 ? (
              <select id={`${idCampo}-titulo`}
                className="form-input form-select"
                value={fields.title || ''}
                onChange={e => setField('title', e.target.value)}
                disabled={titleOptions.length < 2}
              >
                {titleOptions.map(o => (
                  <option key={o.value} value={o.value}>{TITLE_KIND_LABEL[o.kind] ?? o.label}: {o.value}</option>
                ))}
              </select>
            ) : (
              <input id={`${idCampo}-titulo`} className="form-input" value={fields.title || ''} disabled />
            )}
            {titleWarning && (
              <span className="asist-aviso-campo"><IconoAviso /> {titleWarning}</span>
            )}
          </label>
          <Detectado a={a} campo="title" />
        </div>
        <div className="asist-campo">
          <label htmlFor={`${idCampo}-source`}><FieldLabel label="Source" info={FIELD_INFO.source} />
            <div className="asist-fila-source">
              <select id={`${idCampo}-source`} className="form-input form-select asist-crece" value={fields.source || ''} onChange={e => setField('source', e.target.value)}>
                <option value="">{t('— Seleccionar —')}</option>
                {sources.map(s => <option key={s.code} value={s.code}>{s.label}</option>)}
              </select>
              {sourceComparison && (
                <BotonComparacionSource
                  comparison={sourceComparison}
                  onClick={() => { setShowEngineDetail(false); setShowSourceCompare(v => !v) }}
                />
              )}
            </div>
            {sourceWarning && (
              <span className="asist-aviso-campo"><IconoAviso /> {sourceWarning}</span>
            )}
            {avisoSource && (
              <span className="asist-aviso-campo"><IconoAviso /> {avisoSource}</span>
            )}
          </label>
          <Detectado a={a} campo="source" />
        </div>
        {sourceRequiresProvider && (
          <div className="asist-campo">
            <label htmlFor={`${idCampo}-proveedor`}><FieldLabel label={t('Proveedor')} info={FIELD_INFO.provider} />
              {detectingProvider ? (
                <div className="form-input asist-detectando">
                  <span className="spinner asist-spinner-12" /> {t('Detectando…')}
                </div>
              ) : (
                <select id={`${idCampo}-proveedor`} className="form-input form-select" value={fields.provider || ''} onChange={e => setField('provider', e.target.value || null)}>
                  <option value="">{t('— Sin proveedor —')}</option>
                  {providers.map(p => <option key={p.code} value={p.code}>{p.name} ({p.code})</option>)}
                </select>
              )}
            </label>
            {!detectingProvider && <Detectado a={a} campo="provider" />}
          </div>
        )}
        <div className="asist-campo">
          <CampoTag value={fields.tag} opciones={opcionesTag} onChange={v => setField('tag', v)} />
          <Detectado a={a} campo="tag" />
        </div>
      </div>
      {/* Temporada / Episodio tampoco se edita: el nombre del release y el del archivo saldrían de lo que se escribiera. */}
      <DatosDerivados datos={[
        { etiqueta: t('Año'), info: FIELD_INFO.year, valor: fields.year },
        ...(fields.season_episode != null
          ? [{ etiqueta: t('Temporada / Episodio'), info: FIELD_INFO.season_episode, valor: fields.season_episode }] : []),
        { etiqueta: t('Resolución'), info: FIELD_INFO.resolution, valor: fields.resolution },
        { etiqueta: t('Códec de vídeo'), info: FIELD_INFO.video_codec, valor: fields.video_codec },
        { etiqueta: t('Audio'), info: FIELD_INFO.audio, valor: fields.audio_summary, avisos: [audioWarning] },
        { etiqueta: t('Subtítulos'), info: FIELD_INFO.subs, valor: fields.subs },
      ]} />
      <div className="asist-mt-16">
        <div className="asist-etiqueta">{INTERNAL_TITLE_LABEL}</div>
        {preview?.internal_mkv_title ? <div translate="no"><FitText min={11} text={preview.internal_mkv_title} /></div> : <GeneratingHint />}
      </div>
    </>
  )


  // Las pistas de audio sin idioma esperan una elección: la pestaña lo dice sin abrirla.
  const sinIdioma = (remuxPreview?.ordered_tracks ?? []).filter(p => p.type === 'audio' && p.sin_idioma && !p.language_after && !remuxEdits[p.id]?.language).length
  const pestanas: Pestana<PestanaArchivo>[] = [
    { id: 'nomenclatura', etiqueta: t('Nomenclatura') },
    { id: 'pistas', etiqueta: t('Pistas'), aviso: sinIdioma > 0 ? t('{n} sin idioma', { n: sinIdioma }) : undefined },
    { id: 'mediainfo', etiqueta: 'MediaInfo' },
  ]
  const listo = !loading && !error && !episodePrepping
  const enTanda = esTanda(seleccion)

  return (
    <MarcoPaso
      pie={<>
        {needsSelection
          ? <button className="btn btn-secondary" type="button" onClick={() => setStep(0)}>{t('Volver a la selección')}</button>
          : <span />}
        {/* In a batch the episode in view doesn't hold up the rest: the Resumen skips the ones that can't go, with why. */}
        <button className="btn btn-primary" type="button" onClick={goToUpload}
          disabled={preparing || recalculandoIdioma || (enTanda ? episodePrepping || loading || !precargaCompleta : !listo || !preview || existingJobBlocking)}>
          {preparing ? t('Preparando…') : t('Continuar')}
        </button>
      </>}
    >
      <div className={episodeQueue.length > 1 ? 'asist-tanda' : undefined}>
      {episodeQueue.length > 1 && (
        <aside className="detail-card asist-panel asist-tanda-lista">
          <h3 className="asist-panel-titulo">{t('{n} capítulos', { n: episodeQueue.length })}</h3>
          <ListaTanda
            etiqueta={t('Capítulos de la tanda')} ids={episodeQueue} actual={targetId} titulo={batchItemLabel}
            onElegir={cambiarElemento} deshabilitada={episodePrepping}
          />
        </aside>
      )}
      <div className="asist-tanda-detalle">
      <AvisoSubidaExistente job={existingJob} bloquea={existingJobBlocking} enCurso={existingJobActive} />
      {episodePrepping && (
        <div className="asist-espera">
          <span className="spinner asist-spinner-28" />
          <div className="asist-espera-titulo">{t('Generando Nomenclatura para eMuwarez…')}</div>
          <div className="asist-t125 text-muted">
            {t('Capítulo {n} de {total}', { n: Math.min(episodePrepIndex + 1, episodeQueue.length), total: episodeQueue.length })}
            {(() => {
              const ep = episodes.find(x => x.id === episodeQueue[episodePrepIndex])
              return ep ? `: ${listDisplayTitle(ep)}` : ''
            })()}
          </div>
        </div>
      )}
      {loading && !episodePrepping && (
        <div className="asist-espera">
          <span className="spinner asist-spinner-28" />
          <div className="asist-espera-titulo">{t('Generando Nomenclatura para eMuwarez…')}</div>
        </div>
      )}
      {error && !loading && !episodePrepping && (
        <div className="asist-bloque-error">
          <div className="alert alert-error asist-alerta" role="alert">
            <IconoAviso /> {error}
            {/* La causa de casi siempre: el contenedor no ve los medios en la ruta que da Radarr/Sonarr. */}
            {/no accesible|not accessible/i.test(error) && (
              <p className="asist-alerta-pista">
                {t('Comprueba que la carpeta de medios está montada en el contenedor en la misma ruta que en Radarr/Sonarr.')}
              </p>
            )}
          </div>
          <button className="btn btn-secondary btn-sm" type="button" onClick={reintentarNomenclatura}>{t('↻ Reintentar')}</button>
        </div>
      )}
      {listo && (
        <>
          {/* El nombre que saldrá, a la vista en las tres pestañas: lo que se cambie en cualquiera lo mueve. */}
          <div className="detail-card asist-tarjeta">
            <div className="asist-etiqueta">{t('Nombre final del torrent (eMuwarez)')}</div>
            {preview?.torrent_name ? <div translate="no"><FitText min={11} text={preview.torrent_name} /></div> : <GeneratingHint />}
          </div>

          <Pestanas nombre={t('Detalle del archivo')} pestanas={pestanas} activa={pestana} onCambiar={elegirPestana}>
            {pestana === 'nomenclatura' && (
              <>
                <p className="text-muted asist-t12 asist-mt-0 asist-mb-12">
                  {t('El título y el año vienen de Radarr/Sonarr, el Source y el Proveedor del nombre del archivo, y el resto se lee con MediaInfo del archivo real. Puedes ajustar los campos editables.')}
                </p>
                {fieldBox}
              </>
            )}

            {pestana === 'pistas' && (
              <>
                <div className="asist-fila-titulo-pestana">
                  <AvisoModoPistas plan={remuxPreview} />
                </div>
                {remuxLoading && !remuxPreview && <TableLoadingSpinner label={t('Cargando pistas del archivo…')} />}
                {remuxError && !remuxLoading && (
                  <>
                    <p className="text-error asist-t12 asist-mt-0 asist-mb-10" role="alert"><IconoAviso /> {remuxError}</p>
                    <button className="btn btn-secondary btn-sm" type="button" onClick={runTrackRemux}>{t('↻ Reintentar')}</button>
                  </>
                )}
                {/* Editable solo si el modo renombra: sin eso la
                    columna ofrece escribir un nombre que no se va a
                    aplicar. Lo decide Configuración → Otros, no una
                    casilla aquí: la casilla solo salía subiendo una
                    película o un capítulo suelto, nunca en una
                    temporada entera. */}
                {remuxPreview && (
                  <>
                    {/* En una tanda "Subir todos" no lleva las ediciones: se
                        enseñan las pistas pero no se pueden tocar. */}
                    {enTanda && (
                      <p className="text-muted asist-t12 asist-mt-0">
                        {t('Al subir varios capítulos a la vez se aplican los nombres automáticos. Para cambiarlos, sube el capítulo suelto.')}
                      </p>
                    )}
                    <RemuxTable
                      plan={remuxPreview}
                      editable={!enTanda && tocaElFichero(normalizarModo(remuxPreview.track_mode))}
                      nameEditable={!enTanda && renombra(normalizarModo(remuxPreview.track_mode))}
                      edits={remuxEdits}
                      onEdit={setRemuxEdit}
                      // Con las pistas en «Ninguno» el idioma no se escribe: no se ofrece.
                      onIdioma={enTanda || !tocaElFichero(normalizarModo(remuxPreview.track_mode)) ? undefined : elegirIdioma}
                    />
                  </>
                )}
              </>
            )}

            {pestana === 'mediainfo' && (
              <>
                {miLoading && !miReport && <TableLoadingSpinner label={t('Cargando MediaInfo…')} />}
                {miError && !miLoading && (
                  <>
                    <p className="text-error asist-t12 asist-mt-0 asist-mb-10" role="alert"><IconoAviso /> {miError}</p>
                    <button className="btn btn-secondary btn-sm" type="button" onClick={runMediaInfo}>{t('↻ Reintentar')}</button>
                  </>
                )}
                {miReport && (
                  <MediaInfoTable
                    report={miReport}
                    onSourceToolClick={sourceComparison ? () => { setShowEngineDetail(true); setShowSourceCompare(true) } : undefined}
                  />
                )}
              </>
            )}
          </Pestanas>
        </>
      )}
      </div>
      </div>
      {/* Fuera de las pestañas: se abre igual desde el botón de Source (Nomenclatura) que desde MediaInfo. */}
      {showSourceCompare && sourceComparison && (
        <SourceComparisonModal
          comparison={sourceComparison}
          initialShowDetail={showEngineDetail}
          onClose={() => setShowSourceCompare(false)}
        />
      )}
    </MarcoPaso>
  )
}
