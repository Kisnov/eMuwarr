import { useId, useState } from 'react'
import { testTrackerConnection } from '../../../api/integrationTests'
import { usePrueba } from '../../../hooks/usePrueba'
import { Campo, EstadoSecreto, Pill, QuitarClave, ResultadoPrueba } from '../Campo'
import { CabeceraTarjeta } from '../CabeceraTarjeta'
import { PausarTracker } from './PausarTracker'
import { TrackerCerrado } from './TrackerCerrado'
import {
  allTrackers, alternar, automaticPrincipal, isClosed, isPaused, principalMark, principalOnHold, principalOptions,
  type ConfigForm, type TrackerRow,
} from './useConfigForm'
import { InfoIcon } from '../../../components/InfoIcon'
import { LogoTracker } from '../../../components/LogoTracker'
import { IconoDesplegar, IconoEnchufe } from '../../../components/Iconos'
import { t } from '../../../i18n'

// Every tracker the same, one collapsed row each: its key, connection test, pause and group marks. None is required, and
// one of them is the principal.

// Which tracker is the principal: only with somewhere to choose. While the chosen one can't be used, says which one
// stands in and asks for another.
function PrincipalField({ form }: { form: ConfigForm }) {
  const { settings, principalTracker, setPrincipalTracker } = form
  const options = principalOptions(settings)
  const noticeId = useId()
  // The saved choice, not the one on screen: the field must not vanish while it is being changed.
  if (options.length < 2 && !principalOnHold(settings)) return null
  const onHold = principalOnHold(settings, principalTracker)
  const what = onHold && { tracker: onHold.chosen.nombre, state: onHold.chosen.state!.toLowerCase() }
  const notice = !onHold || !what ? null
    : onHold.inUse
    ? t('{tracker} no se puede usar ahora ({state}): mientras tanto se usa {other}. Elige otro si no va a volver.', { ...what, other: onHold.inUse })
    : t('{tracker} no se puede usar ahora ({state}) y no hay otro que lo sustituya.', what)
  return (
    <Campo etiqueta={t('Tracker principal')} ayuda={t('El que sale marcado al subir.')}
      info={<InfoIcon text={t('El que sale marcado al subir y va el primero en las listas de trackers. Los enlaces a mensajes y notificaciones de la barra superior son los suyos. En cada subida puedes elegir otros, y lo que subes para una petición va al tracker de la petición. Aquí salen los que tienen su clave puesta. Con «Automático» es el primero en el que se puede subir: eMuwarez, si tiene su clave.')} />}>
      {c => (
        <>
          <select {...c} aria-describedby={notice ? `${c['aria-describedby'] ?? ''} ${noticeId}`.trim() : c['aria-describedby']}
            className="form-input form-select" value={principalTracker} onChange={e => setPrincipalTracker(e.target.value)}>
            <option value="">{automaticPrincipal(settings)}</option>
            {options.map(o => <option key={o.id} value={o.id}>{o.state ? `${o.nombre} (${o.state.toLowerCase()})` : o.nombre}</option>)}
          </select>
          {/* Not the field's `error`: nothing is wrong with the form, and a save must not stop here. */}
          {notice && <span id={noticeId} className="aj-campo__aviso" role="status">{notice}</span>}
        </>
      )}
    </Campo>
  )
}

// «Probar conexión» tries the one typed without saving it, or the saved one with none typed. Saving only checks
// eMuwarez's.
function ClaveTracker({ tracker: { id, nombre, configured, masked }, paused, form }: { tracker: TrackerRow; paused: boolean; form: ConfigForm }) {
  const { trackerKeys, setTrackerKeys, clearTrackerKeys, setClearTrackerKeys } = form
  const valor = trackerKeys[id] ?? ''
  const quitar = !!clearTrackerKeys[id]
  const setQuitar = (q: boolean) => setClearTrackerKeys(prev => ({ ...prev, [id]: q }))
  const clave = valor.trim()
  const prueba = usePrueba(JSON.stringify([clave, quitar]), id)

  return (
    <Campo
      etiqueta={t('API key de {name}', { name: nombre })}
      nota={configured ? t('dejar vacío para mantener la actual') : undefined}
      ayuda={<EstadoSecreto configurado={configured} enmascarado={masked} optional paused={paused} />}
    >
      {c => (
        <>
          <input
            {...c}
            type="password"
            className="form-input"
            value={valor}
            onChange={e => { const v = e.target.value; setTrackerKeys(k => ({ ...k, [id]: v })); setQuitar(false) }}
            placeholder={quitar ? t('Se quitará al guardar') : t('API key de {name}', { name: nombre })}
            autoComplete="new-password"
          />
          {configured && !valor && <QuitarClave quitar={quitar} onCambio={setQuitar} />}
          <div className="aj-acciones aj-acciones--en-control">
            <button className="btn btn-secondary btn-sm" onClick={() => prueba.probar(() => testTrackerConnection(id, clave || undefined))}
              disabled={prueba.probando || (!clave && !configured)} type="button">
              {prueba.probando ? t('Probando…') : t('Probar conexión')}
            </button>
            <ResultadoPrueba resultado={prueba.resultado} />
          </div>
        </>
      )}
    </Campo>
  )
}

// eMuwarez's own: the server has no other way to tell which of its requests are yours.
function UsuarioEmu({ form }: { form: ConfigForm }) {
  return (
    <Campo
      etiqueta={t('Mi usuario de eMuwarez')}
      ayuda={t('Para reconocer tus peticiones en «Mis peticiones».')}
      info={<InfoIcon text={t('Tu nombre de usuario en eMuwarez. Se usa para reconocer cuáles de todas las peticiones descargadas las has creado tú, y así poder mostrártelas en \'Mis peticiones\'.')} />}
    >
      {c => (
        <input
          {...c}
          className="form-input"
          value={form.emuUsername}
          onChange={e => form.setEmuUsername(e.target.value)}
          placeholder={t('Tu nombre de usuario en eMuwarez')}
        />
      )}
    </Campo>
  )
}

// Personal release / Anónimo of each group on this tracker: the general marks (Subida) until it has its own.
function MarcasTracker({ id, nombre, form }: { id: string; nombre: string; form: ConfigForm }) {
  const { tags, gruposPR, gruposAnon, marcasTrackers, setMarcasTrackers } = form
  const marcas = marcasTrackers[id] ?? null
  const poner = (m: typeof marcas) => setMarcasTrackers(prev => ({ ...prev, [id]: m }))
  // eMuwarez's row has nothing to change, so the search must not lead to it.
  return (
    <div className="form-group aj-campo aj-campo--fila aj-campo--ancho" data-unsearched={id === 'emu' || undefined}>
      <div className="aj-campo__texto">
        <span className="form-label aj-campo__etiqueta">{t('Marcas de los grupos en {name}', { name: nombre })}</span>
        <span className="form-hint">{t('Personal release o anónimo, por grupo, en las subidas a este tracker.')}</span>
      </div>
      <div className="aj-campo__control">
        {/* The general marks are eMuwarez's own ones on the server, so it can't have others. */}
        {id === 'emu' ? <span className="form-hint">{t('Usa las generales, que están en Subida.')}</span> : (
          <label className="checkbox-label aj-fs-13">
            <input type="checkbox" checked={!marcas}
              onChange={e => poner(e.target.checked ? null : { personal_release: gruposPR, anonimos: gruposAnon })} />
            {t('Las generales, que están en Subida')}
          </label>
        )}
        {marcas && (
          <ul className="aj-grupos" aria-label={t('Marcas de los grupos en {name}', { name: nombre })}>
            {tags.map(tag => (
              <li key={tag} className="aj-grupos__fila">
                <span className="aj-grupos__nombre">{tag}</span>
                <label className="aj-grupos__marca">
                  <input type="checkbox" checked={marcas.personal_release.includes(tag)}
                    onChange={e => poner({ ...marcas, personal_release: alternar(marcas.personal_release, tag, e.target.checked) })} />
                  {t('Personal release')}
                </label>
                <label className="aj-grupos__marca">
                  <input type="checkbox" checked={marcas.anonimos.includes(tag)}
                    onChange={e => poner({ ...marcas, anonimos: alternar(marcas.anonimos, tag, e.target.checked) })} />
                  {t('Anónimo')}
                </label>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  )
}

export function TrackersCard({ form }: { form: ConfigForm }) {
  const { settings, clearTrackerKeys, setClearTrackerKeys } = form
  const [expanded, setExpanded] = useState<Record<string, boolean>>({})
  const principal = principalMark(settings, form.principalTracker)
  return (
    <div className="placeholder-card">
      <CabeceraTarjeta
        icono={<IconoEnchufe size={18} />}
        titulo="Trackers"
        lateral={settings && !allTrackers(settings).some(o => o.configured && !isClosed(settings, o.id)) ? <Pill tone="falta" text={t('Sin clave')} /> : undefined}
        descripcion={t('Con la clave de uno ya puedes empezar. Los que tienen la suya salen como destino al subir, y se leen su catálogo y sus peticiones.')}
      />
      <PrincipalField form={form} />
      <ul className="aj-trackers">
        {allTrackers(settings).map(tracker => {
          const { id, nombre, configured, masked } = tracker
          const isOpen = !!expanded[id]
          const paused = configured && isPaused(settings, id)
          const closed = isClosed(settings, id)
          const inUse = configured && !paused && !closed
          const quitar = !!clearTrackerKeys[id]
          return (
            <li key={id} className={`aj-tracker${isOpen ? ' aj-tracker--open' : ''}`} data-name={nombre} data-tracker={id}>
              <button type="button" className="aj-tracker__cabecera" aria-expanded={isOpen} aria-controls={`aj-tracker-${id}`}
                onClick={() => setExpanded(a => ({ ...a, [id]: !a[id] }))}>
                <span className="aj-tracker__nombre">
                  <LogoTracker tracker={id} nombre={nombre} size={18} conNombre />
                  {id === principal && <span className="badge status-available aj-tracker__principal">{t('Principal')}</span>}
                </span>
                {/* A tracker without a key is just not offered, so its state is neutral, not an error. */}
                <span className={`aj-estado aj-estado--${inUse ? 'ok' : 'neutro'} aj-tracker__estado`}>
                  {inUse && <span className="aj-estado__punto" aria-hidden />}
                  {closed ? t('Cerrado') : paused ? t('En pausa') : configured ? t('Configurada') : t('Sin clave')}
                </span>
                <span className="aj-tracker__flecha"><IconoDesplegar abierto={isOpen} size={12} /></span>
              </button>
              {/* Stays mounted when collapsed: what was typed is kept and the settings search finds it. */}
              <div id={`aj-tracker-${id}`} className="aj-tracker__cuerpo" hidden={!isOpen}>
                {closed ? (
                  <TrackerCerrado nombre={nombre} configurado={configured} enmascarado={masked} quitar={quitar}
                    setQuitar={q => setClearTrackerKeys(prev => ({ ...prev, [id]: q }))} />
                ) : (
                  <>
                    <ClaveTracker tracker={tracker} paused={paused} form={form} />
                    {id === 'emu' && <UsuarioEmu form={form} />}
                    {configured && !quitar && <PausarTracker id={id} nombre={nombre} form={form} />}
                    <MarcasTracker id={id} nombre={nombre} form={form} />
                  </>
                )}
              </div>
            </li>
          )
        })}
      </ul>
    </div>
  )
}
