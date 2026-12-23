// Paso 1 de un pack de temporada (una o varias): el plan del pack, sus campos
// con el nombre del torrent, el idioma de las pistas sin idioma, y MediaInfo,
// pistas y nombres de cada capítulo.
import { useId, useState } from 'react'
import { t } from '../../i18n'
import { textoOrigenProveedor } from '../../utils/origenProveedor'
import { etiquetaPistaSinIdioma, SIN_IDIOMAS, type IdiomasPorPosicion } from '../../utils/idiomasPack'
import { FitText, FitTextPair } from '../FitText'
import { IconoAviso } from '../Iconos'
import { Modal } from '../Modal'
import { SourceComparisonModal } from '../SourceComparisonModal'
import { EpisodePicker } from './Capitulos'
import { Detectado } from './Detectado'
import { ListaTanda } from './ListaTanda'
import { FIELD_INFO, INTERNAL_TITLE_LABEL, TITLE_KIND_LABEL, labelStyle } from './constantes'
import { MediaInfoTable } from './MediaInfoTable'
import { AvisoSubidaExistente, BotonComparacionSource, CampoTag, DatosDerivados, FieldLabel, GeneratingHint, MarcoPaso, TableLoadingSpinner } from './piezas'
import { Pestanas, type Pestana } from './Pestanas'
import { AvisoModoPistas, RemuxTable } from './RemuxTable'
import type { Asistente, PestanaArchivo } from './useAsistente'

export function PasoTemporada({ a }: { a: Asistente }) {
  const idCampo = useId()
  const {
    targetId, seasonQueue, needsSelection, existingJob, existingJobBlocking, existingJobActive,
    seasonPlan, seasonPlanLoading, seasonPlanError, seasonProgress, loadSeasonPlan, seasonDisplayTitle,
    fields, setField, detectado, sources, providers, opcionesTag, sourceRequiresProvider, avisoSource, audioWarning,
    sourceComparison, setSourceComparison, showSourceCompare, setShowSourceCompare, showEngineDetail, setShowEngineDetail,
    idiomasPackEnVuelo, idiomasPorTemporada, elegirIdiomaPack, recalculandoIdioma,
    pestana, elegirPestana, detalles,
    cambiarElemento, setStep, goToUpload, preparing, aplicarATodas, batchItemLabel,
  } = a
  // Hasta que se toque otra vez el Source o el Tag: que el botón ya hizo lo suyo.
  const [aplicadoCon, setAplicadoCon] = useState<string | null>(null)
  const claveAplicar = `${fields.source ?? ''}|${fields.tag ?? ''}`
  const {
    seasonNames, seasonNamesLoading, showSeasonNamesCard, setShowSeasonNamesCard,
    seasonNamesEpisodeId, setSeasonNamesEpisodeId, loadSeasonNames,
    seasonMi, seasonMiLoading, seasonMiError, miEpisodeId, setMiEpisodeId, loadSeasonMi,
    seasonRemux, seasonRemuxLoading, seasonRemuxError, remuxEpisodeId, setRemuxEpisodeId, loadSeasonRemux,
  } = detalles

  // Season target: same field-by-field confirmation grid a movie/episode
  // shows. Título/Año/Resolución/Códec/Audio/Subtítulos stay read-only (read
  // straight from the actual files — every episode already has to agree, or
  // build_season_pack_plan blocks otherwise). Source/Proveedor/Tag are
  // editable: Source and Tag only change the pack's own name, Proveedor also
  // applies to every episode.
  const seasonTitleOptions = seasonPlan?.title_options ?? []
  // Los avisos del plan, tanto si el pack es válido como si está bloqueado.
  const avisosDelPlan = seasonPlan?.warnings?.map((w, i) => (
    <p key={i} className="text-warning asist-aviso-linea"><IconoAviso /> {w}</p>
  ))
  const idiomasPackActuales: IdiomasPorPosicion =
    idiomasPackEnVuelo ?? (targetId != null ? idiomasPorTemporada.get(targetId) : undefined) ?? SIN_IDIOMAS
  // Elegido a mano lo dice la línea de «restaurar»; sin un detectado (proveedores en conflicto), esta.
  const origenProveedor = detectado?.provider !== undefined
    ? (fields.provider === detectado.provider
        ? textoOrigenProveedor(detectado.provider, detectado.detalleProveedor, fields.provider) : null)
    : textoOrigenProveedor(seasonPlan?.provider, seasonPlan?.provider_source_detail, fields.provider)

  // El idioma de las pistas sin idioma del pack: junto al Audio y, si el plan está bloqueado (puede ser por eso: la
  // norma del castellano cuenta lo elegido), en el error.
  const etiquetaIdioma = (code: string) => seasonPlan?.idiomas_elegibles?.find(o => o.code === code)?.label ?? code
  const selectorIdiomas = (seasonPlan?.pistas_sin_idioma?.length ?? 0) > 0 && (
    <div className="asist-col-completa asist-pila">
      {(seasonPlan?.pistas_sin_idioma ?? []).map(p => (
        <label htmlFor={`${idCampo}-pista-${p.posicion}`} key={p.posicion}>
          <FieldLabel label={etiquetaPistaSinIdioma(p.posicion, p.pista, p.capitulos)} info={p.named?.length ? FIELD_INFO.idioma_pista_por_nombre : FIELD_INFO.idioma_pista_pack} />
          <select id={`${idCampo}-pista-${p.posicion}`}
            className="form-input form-select"
            value={idiomasPackActuales[p.posicion] ?? ''}
            onChange={e => elegirIdiomaPack(p.posicion, e.target.value)}
          >
            <option value="">{p.missing === false && p.named?.length
              ? t('— El que dice su nombre: {language} —', { language: p.named.map(etiquetaIdioma).join(' / ') })
              : t('— Sin idioma (und): falta el dato —')}</option>
            {(seasonPlan?.idiomas_elegibles ?? []).map(o => <option key={o.code} value={o.code}>{o.label}</option>)}
          </select>
        </label>
      ))}
      {recalculandoIdioma && <span className="form-hint"><span className="spinner asist-spinner-10" /> {t('Recalculando el nombre del pack…')}</span>}
    </div>
  )

  const seasonFieldBox = (
    <div className="asist-rejilla-campos">
      <div className="asist-campo">
        <label htmlFor={`${idCampo}-titulo`}><FieldLabel label={t('Título')} info={FIELD_INFO.title} />
          {seasonTitleOptions.length > 0 ? (
            <select id={`${idCampo}-titulo`}
              className="form-input form-select"
              value={fields.title || seasonPlan?.series_title || ''}
              onChange={e => setField('title', e.target.value)}
              disabled={seasonTitleOptions.length < 2}
            >
              {seasonTitleOptions.map(o => (
                <option key={o.value} value={o.value}>{TITLE_KIND_LABEL[o.kind] ?? o.label}: {o.value}</option>
              ))}
            </select>
          ) : (
            <input id={`${idCampo}-titulo`} className="form-input" value={seasonPlan?.series_title || ''} disabled />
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
                representativo
                onClick={() => { setShowEngineDetail(false); setShowSourceCompare(v => !v) }}
              />
            )}
          </div>
        </label>
        <Detectado a={a} campo="source" />
      </div>
      {avisoSource && (
        <p className="text-warning asist-col-completa asist-t12 asist-m0"><IconoAviso /> {avisoSource}</p>
      )}
      {sourceRequiresProvider && (
        <div className="asist-campo">
          <label htmlFor={`${idCampo}-proveedor`}><FieldLabel label={t('Proveedor')} info={FIELD_INFO.provider} />
            <select id={`${idCampo}-proveedor`} className="form-input form-select" value={fields.provider || ''} onChange={e => setField('provider', e.target.value || null)}>
              <option value="">{t('— Sin proveedor —')}</option>
              {providers.map(p => <option key={p.code} value={p.code}>{p.name} ({p.code})</option>)}
            </select>
            {origenProveedor && <span className="form-hint">{origenProveedor}</span>}
          </label>
          <Detectado a={a} campo="provider" antes={t('Elegido a mano; se aplica a todos los capítulos.')} />
        </div>
      )}
      <div className="asist-campo">
        <CampoTag value={fields.tag} opciones={opcionesTag} onChange={v => setField('tag', v)} />
        <Detectado a={a} campo="tag" />
      </div>
      {selectorIdiomas}
    </div>
  )
  const seasonDerivados = (
    <DatosDerivados datos={[
      { etiqueta: t('Año'), info: FIELD_INFO.year, valor: seasonPlan?.year },
      { etiqueta: t('Resolución'), info: FIELD_INFO.resolution, valor: seasonPlan?.resolution },
      { etiqueta: t('Códec de vídeo'), info: FIELD_INFO.video_codec, valor: seasonPlan?.video_codec },
      { etiqueta: t('Audio'), info: FIELD_INFO.audio, valor: fields.audio_summary ?? seasonPlan?.audio_summary,
        avisos: [seasonPlan?.audio_warning, audioWarning] },
      { etiqueta: t('Subtítulos'), info: FIELD_INFO.subs, valor: seasonPlan?.subtitle_summary },
    ]} />
  )

  // El resumen del pack (la tarjeta del nombre va sobre las pestañas): cuántos capítulos y el nombre de cada uno.
  const resumenPack = seasonPlan?.status === 'valid' && (
    <div className="asist-resumen-temporada">
      <span>{t('✓ {n} capítulo(s) listos, coherentes entre sí', { n: seasonPlan.episodes.length })}</span>
      <button
        className="btn btn-secondary btn-sm"
        type="button"
        onClick={() => { setShowSeasonNamesCard(true); setSeasonNamesEpisodeId(null); if (!seasonNames && !seasonNamesLoading) loadSeasonNames() }}
      >
        {t('Ver nombre de todos los capítulos')}
      </button>
    </div>
  )

  const sinIdioma = seasonPlan?.pistas_sin_idioma?.filter(p => p.missing !== false).length ?? 0
  const pestanas: Pestana<PestanaArchivo>[] = [
    { id: 'nomenclatura', etiqueta: t('Nomenclatura') },
    { id: 'pistas', etiqueta: t('Pistas'), aviso: sinIdioma > 0 ? t('{n} sin idioma', { n: sinIdioma }) : undefined },
    { id: 'mediainfo', etiqueta: 'MediaInfo' },
  ]
  const listo = !seasonPlanLoading && !seasonPlanError && !!seasonPlan

  return (
    <MarcoPaso
      pie={<>
        {needsSelection
          ? <button className="btn btn-secondary" type="button" onClick={() => setStep(0)}>{t('Volver a la selección')}</button>
          : <span />}
        {/* In a batch the season in view doesn't hold up the rest: the Resumen skips the ones that can't go, with why. */}
        <button className="btn btn-primary" type="button" onClick={goToUpload}
          disabled={preparing || recalculandoIdioma || (seasonQueue.length > 1 ? seasonPlanLoading : !listo || seasonPlan?.status !== 'valid' || existingJobBlocking)}>
          {preparing ? t('Preparando…') : t('Continuar')}
        </button>
      </>}
    >
      <div className={seasonQueue.length > 1 ? 'asist-tanda' : undefined}>
      {seasonQueue.length > 1 && (
        <aside className="detail-card asist-panel asist-tanda-lista">
          <h3 className="asist-panel-titulo">{t('{n} temporadas', { n: seasonQueue.length })}</h3>
          <button
            className="btn btn-secondary btn-sm asist-tanda-aplicar" type="button"
            disabled={!seasonPlan || seasonPlanLoading || aplicadoCon === claveAplicar}
            onClick={() => { aplicarATodas(); setAplicadoCon(claveAplicar) }}
          >
            {t('Usar este Source y Tag en todas')}
          </button>
          <p className="asist-dato-nota" role="status">
            {aplicadoCon === claveAplicar
              ? t('Aplicado a las {n} temporadas.', { n: seasonQueue.length })
              : t('El Source y el Tag de la temporada elegida pasan a las demás; cada una conserva su Proveedor.')}
          </p>
          <ListaTanda
            etiqueta={t('Temporadas de la tanda')} ids={seasonQueue} actual={targetId} titulo={batchItemLabel}
            onElegir={id => { setAplicadoCon(null); cambiarElemento(id) }} deshabilitada={seasonPlanLoading}
          />
        </aside>
      )}
      <div className="asist-tanda-detalle">
      <AvisoSubidaExistente job={existingJob} bloquea={existingJobBlocking} enCurso={existingJobActive} />
      {seasonPlanLoading && (
        <div className="asist-espera">
          <span className="spinner asist-spinner-28" />
          <div className="asist-espera-titulo">
            {seasonProgress.total > 0
              ? t('Generando Nomenclatura para eMuwarez… ({done} de {total} capítulos)', { done: seasonProgress.done, total: seasonProgress.total })
              : t('Generando Nomenclatura para eMuwarez…')}
          </div>
          {seasonProgress.current_title && (
            <div className="asist-t12 text-muted">{seasonProgress.current_title}</div>
          )}
        </div>
      )}
      {seasonPlanError && !seasonPlanLoading && (
        <div className="asist-bloque-error">
          <p className="text-error asist-mt-0 asist-mb-10"><IconoAviso /> {seasonPlanError}</p>
          {avisosDelPlan}
          {selectorIdiomas}
          {(seasonPlan?.provider_conflict?.length ?? 0) > 0 && (
            // El error pide elegir un proveedor: el selector tiene que estar aquí.
            <label htmlFor={`${idCampo}-proveedor-pack`} className="asist-bloque asist-mb-10"><FieldLabel label={t('Proveedor')} info={FIELD_INFO.provider} />
              <select id={`${idCampo}-proveedor-pack`} className="form-input form-select" value="" onChange={e => { if (e.target.value) loadSeasonPlan(e.target.value) }}>
                <option value="">{t('— Elegir proveedor para todo el pack —')}</option>
                {providers.map(p => <option key={p.code} value={p.code}>{p.name} ({p.code})</option>)}
              </select>
            </label>
          )}
          {seasonPlan?.fix === 'tag' && (
            // The error is a group the tracker refuses: another Tag (or «Sin Tag») builds the plan again with it.
            <div className="asist-bloque asist-mb-10">
              <CampoTag value={fields.tag} opciones={opcionesTag} onChange={v => setField('tag', v)} />
            </div>
          )}
          <button className="btn btn-secondary btn-sm" type="button" onClick={() => loadSeasonPlan()}>{t('↻ Reintentar')}</button>
        </div>
      )}
      {listo && (
        <>
          {/* El nombre del pack, a la vista en las tres pestañas. */}
          <div className="detail-card asist-tarjeta">
            <div className="asist-etiqueta">{t('Nombre final del torrent (eMuwarez)')}</div>
            {seasonDisplayTitle ? <div translate="no"><FitText min={11} text={seasonDisplayTitle} /></div> : <GeneratingHint />}
          </div>

          <Pestanas nombre={t('Detalle de los capítulos')} pestanas={pestanas} activa={pestana} onCambiar={elegirPestana}>
            {pestana === 'nomenclatura' && (
              <>
                <p className="text-muted asist-t12 asist-mt-0 asist-mb-12">
                  {t('Se sube como un único pack de temporada. Si los capítulos difieren en códec de vídeo, resolución o source, se avisa y el nombre lleva el de más capítulos. Source y Tag solo cambian el nombre del pack: cada capítulo conserva su source y su grupo (sin grupo, va sin Tag). El Proveedor se aplica también a todos los capítulos.')}
                </p>
                {seasonFieldBox}
                {seasonDerivados}
                {avisosDelPlan}
                {resumenPack}
              </>
            )}

            {pestana === 'pistas' && (
              <>
                <div className="asist-fila-titulo-pestana">
                  <AvisoModoPistas plan={seasonRemux?.[0]?.plan} />
                </div>
                {seasonRemuxLoading && !seasonRemux && <TableLoadingSpinner label={t('Calculando las pistas de cada capítulo…')} />}
                {seasonRemuxError && !seasonRemuxLoading && (
                  <>
                    <p className="text-error asist-t12 asist-mt-0 asist-mb-10">✗ {seasonRemuxError}</p>
                    <button className="btn btn-secondary btn-sm" type="button" onClick={loadSeasonRemux}>{t('↻ Reintentar')}</button>
                  </>
                )}
                {seasonRemux && seasonRemux.length > 0 && (() => {
                  const current = seasonRemux.find(e => e.episode_id === remuxEpisodeId) ?? seasonRemux[0]
                  return (
                    <>
                      <EpisodePicker episodes={seasonRemux} currentId={current.episode_id} onChange={setRemuxEpisodeId} />
                      <RemuxTable plan={current.plan} editable={false} />
                    </>
                  )
                })()}
              </>
            )}

            {pestana === 'mediainfo' && (
              <>
                {seasonMiLoading && !seasonMi && <TableLoadingSpinner label={t('Leyendo MediaInfo de cada capítulo…')} />}
                {seasonMiError && !seasonMiLoading && (
                  <>
                    <p className="text-error asist-t12 asist-mt-0 asist-mb-10">✗ {seasonMiError}</p>
                    <button className="btn btn-secondary btn-sm" type="button" onClick={loadSeasonMi}>{t('↻ Reintentar')}</button>
                  </>
                )}
                {seasonMi && seasonMi.length > 0 && (() => {
                  const current = seasonMi.find(e => e.episode_id === miEpisodeId) ?? seasonMi[0]
                  return (
                    <>
                      <EpisodePicker episodes={seasonMi} currentId={current.episode_id} onChange={setMiEpisodeId} />
                      <MediaInfoTable
                        report={current.report}
                        onSourceToolClick={current.source_comparison ? () => {
                          setSourceComparison(current.source_comparison!)
                          setShowEngineDetail(true)
                          setShowSourceCompare(true)
                        } : undefined}
                      />
                    </>
                  )
                })()}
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

      {showSeasonNamesCard && (
        <Modal titulo={t('Nombre de todos los capítulos')} onClose={() => setShowSeasonNamesCard(false)} className="modal-wide asist-modal-ancho">
          <div className="modal-body">
            {seasonNamesLoading && !seasonNames && <TableLoadingSpinner label={t('Generando el nombre de cada capítulo…')} />}
            {seasonNames && seasonNames.length > 0 && (() => {
              const current = seasonNames.find(e => e.episode_id === seasonNamesEpisodeId) ?? seasonNames[0]
              return (
                <>
                  {seasonNames.length > 1 && (
                    <div className="asist-selector-fila">
                      <select
                        className="form-input form-select asist-select-auto"
                        aria-label={t('Capítulo')}
                        value={current.episode_id}
                        onChange={e => setSeasonNamesEpisodeId(Number(e.target.value))}
                      >
                        {seasonNames.map(ep => (
                          <option key={ep.episode_id} value={ep.episode_id}>{ep.display_title}</option>
                        ))}
                      </select>
                    </div>
                  )}
                  {current.error ? (
                    <p className="text-error asist-t12 asist-m0">✗ {current.error}</p>
                  ) : (
                    <FitTextPair
                      min={11}
                      items={[
                        { label: t('Nombre del torrent'), text: current.torrent_name || '—', labelStyle },
                        { label: INTERNAL_TITLE_LABEL, text: current.internal_mkv_title || '—', labelStyle },
                      ]}
                    />
                  )}
                </>
              )
            })()}
          </div>
        </Modal>
      )}
    </MarcoPaso>
  )
}
