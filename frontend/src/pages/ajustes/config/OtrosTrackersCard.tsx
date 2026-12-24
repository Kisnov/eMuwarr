import { useState } from 'react'
import { testTrackerConnection } from '../../../api/integrationTests'
import { usePrueba } from '../../../hooks/usePrueba'
import { Campo, EstadoSecreto, QuitarClave, ResultadoPrueba } from '../Campo'
import { CabeceraTarjeta } from '../CabeceraTarjeta'
import { PausarTracker } from './PausarTracker'
import { TrackerCerrado } from './TrackerCerrado'
import { alternar, isClosed, isPaused, type ConfigForm } from './useConfigForm'
import { LogoTracker } from '../../../components/LogoTracker'
import { IconoDesplegar, IconoEnchufe } from '../../../components/Iconos'
import { t } from '../../../i18n'

// Las claves de los otros trackers (fase B del plan multitracker). Opcionales: sin clave no se sube a ese tracker.
// No se prueban al guardar; «Probar conexión» prueba la escrita sin guardarla (o la guardada, si no hay otra).
function ClaveTracker({ id, nombre, configurado, enmascarado, paused, valor, setValor, quitar, setQuitar }: {
  id: string
  nombre: string
  configurado?: boolean
  enmascarado?: string | null
  paused: boolean
  valor: string
  setValor: (v: string) => void
  quitar: boolean
  setQuitar: (quitar: boolean) => void
}) {
  const clave = valor.trim()
  const prueba = usePrueba(JSON.stringify([clave, quitar]), id)

  return (
    <>
      <Campo
        etiqueta={t('API key de {name}', { name: nombre })}
        nota={configurado ? t('dejar vacío para mantener la actual') : undefined}
        ayuda={<EstadoSecreto configurado={configurado} enmascarado={enmascarado} optional paused={paused} />}
      >
        {c => (
          <>
            <input
              {...c}
              type="password"
              className="form-input"
              value={valor}
              onChange={e => { setValor(e.target.value); setQuitar(false) }}
              placeholder={quitar ? t('Se quitará al guardar') : t('API key de {name}', { name: nombre })}
              autoComplete="new-password"
            />
            {configurado && !valor && <QuitarClave quitar={quitar} onCambio={setQuitar} />}
            <div className="aj-acciones aj-acciones--en-control">
              <button className="btn btn-secondary btn-sm" onClick={() => prueba.probar(() => testTrackerConnection(id, clave || undefined))}
                disabled={prueba.probando || (!clave && !configurado)} type="button">
                {prueba.probando ? t('Probando…') : t('Probar conexión')}
              </button>
              <ResultadoPrueba resultado={prueba.resultado} />
            </div>
          </>
        )}
      </Campo>
    </>
  )
}

// Personal release / Anónimo de cada grupo en este tracker: los de eMuwarez hasta que se marcan aparte.
function MarcasTracker({ id, nombre, form }: { id: string; nombre: string; form: ConfigForm }) {
  const { tags, gruposPR, gruposAnon, marcasTrackers, setMarcasTrackers } = form
  const marcas = marcasTrackers[id] ?? null
  const poner = (m: typeof marcas) => setMarcasTrackers(prev => ({ ...prev, [id]: m }))
  return (
    <div className="form-group aj-campo aj-campo--fila aj-campo--ancho">
      <div className="aj-campo__texto">
        <span className="form-label aj-campo__etiqueta">{t('Marcas de los grupos')}</span>
        <span className="form-hint">{t('Personal release o anónimo, por grupo, en las subidas a este tracker.')}</span>
      </div>
      <div className="aj-campo__control">
      <label className="checkbox-label aj-fs-13">
        <input type="checkbox" checked={!marcas}
          onChange={e => poner(e.target.checked ? null : { personal_release: gruposPR, anonimos: gruposAnon })} />
        {t('Las mismas que en eMuwarez')}
      </label>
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

export function OtrosTrackersCard({ form }: { form: ConfigForm }) {
  const { settings, trackerKeys, setTrackerKeys, clearTrackerKeys, setClearTrackerKeys } = form
  const [expanded, setExpanded] = useState<Record<string, boolean>>({})
  const others = settings?.other_trackers ?? []
  const names = others.filter(o => !isClosed(settings, o.id)).map(o => o.nombre)
  const list = names.length > 1 ? t('{list} y {last}', { list: names.slice(0, -1).join(', '), last: names[names.length - 1] }) : names[0] ?? t('otros trackers')
  return (
    <div className="placeholder-card">
      <CabeceraTarjeta
        icono={<IconoEnchufe size={18} />}
        titulo={t('Otros trackers')}
        descripcion={t('Para subir también a {trackers}, con el mismo fichero que en eMuwarez. Con su clave puesta, el Resumen del asistente y el de «Subir por lotes» dejan elegirlos (una subida por tracker).', { trackers: list })}
      />
      <ul className="aj-trackers">
        {others.map(({ id, nombre, configured, masked }) => {
          const isOpen = !!expanded[id]
          const paused = configured && isPaused(settings, id)
          const closed = isClosed(settings, id)
          const inUse = configured && !paused && !closed
          const quitar = !!clearTrackerKeys[id]
          const setQuitar = (q: boolean) => setClearTrackerKeys(prev => ({ ...prev, [id]: q }))
          return (
            <li key={id} className={`aj-tracker${isOpen ? ' aj-tracker--open' : ''}`} data-name={nombre}>
              <button type="button" className="aj-tracker__cabecera" aria-expanded={isOpen} aria-controls={`aj-tracker-${id}`}
                onClick={() => setExpanded(a => ({ ...a, [id]: !a[id] }))}>
                <LogoTracker tracker={id} nombre={nombre} size={18} conNombre />
                {/* Optional: a tracker without a key is just not offered, so its state is neutral, not an error. */}
                <span className={`aj-estado aj-estado--${inUse ? 'ok' : 'neutro'} aj-tracker__estado`}>
                  {inUse && <span className="aj-estado__punto" aria-hidden />}
                  {closed ? t('Cerrado') : paused ? t('En pausa') : configured ? t('Configurada') : t('Sin clave')}
                </span>
                <span className="aj-tracker__flecha"><IconoDesplegar abierto={isOpen} size={12} /></span>
              </button>
              {/* Stays mounted when collapsed: what was typed is kept and the settings search finds it. */}
              <div id={`aj-tracker-${id}`} className="aj-tracker__cuerpo" hidden={!isOpen}>
                {closed ? (
                  <TrackerCerrado nombre={nombre} configurado={configured} enmascarado={masked} quitar={quitar} setQuitar={setQuitar} />
                ) : (
                  <>
                    <ClaveTracker id={id} nombre={nombre} configurado={configured} enmascarado={masked} paused={paused}
                      valor={trackerKeys[id] ?? ''} setValor={v => setTrackerKeys(k => ({ ...k, [id]: v }))}
                      quitar={quitar} setQuitar={setQuitar} />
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
