import { testEmuwarezConnection } from '../../../api/integrationTests'
import { usePrueba } from '../../../hooks/usePrueba'
import { ServiceIcon } from '../../../components/ServiceIcon'
import { IconoCerrar } from '../../../components/Iconos'
import { InfoIcon } from '../../../components/InfoIcon'
import { Campo, EstadoSecreto, Interruptor, QuitarClave, ResultadoPrueba } from '../Campo'
import { CabeceraTarjeta } from '../CabeceraTarjeta'
import { PausarTracker } from './PausarTracker'
import { TrackerCerrado } from './TrackerCerrado'
import { alternar, isClosed, isPaused, otherTrackerHasKey, type ConfigForm } from './useConfigForm'
import { t } from '../../../i18n'

export function EmuwarezCard({ form }: { form: ConfigForm }) {
  const {
    settings, newEmuKey, setNewEmuKey, emuUsername, setEmuUsername, tags, setTags, sinGrupo, setSinGrupo, nuevoTag, setNuevoTag, borrador,
    gruposPR, setGruposPR, gruposAnon, setGruposAnon, clearTrackerKeys, setClearTrackerKeys,
  } = form
  const clave = newEmuKey.trim()
  const quitar = !!clearTrackerKeys.emu
  const setQuitar = (q: boolean) => setClearTrackerKeys(prev => ({ ...prev, emu: q }))
  const configurada = settings?.emu_api_key_configured
  const closed = isClosed(settings, 'emu')
  const prueba = usePrueba(JSON.stringify([clave, quitar]), 'emuwarez')

  function anadirTag() {
    const tag = nuevoTag.trim()
    if (tag && !tags.includes(tag)) setTags([...tags, tag])
    setNuevoTag('')
  }

  return (
    <div className="placeholder-card">
      <CabeceraTarjeta
        icono={<ServiceIcon type="emu" size={18} />}
        titulo="eMuwarez"
        lateral={<EstadoSecreto configurado={configurada} enmascarado={settings?.emu_api_key_masked} optional={otherTrackerHasKey(settings)}
          paused={isPaused(settings, 'emu')} closed={closed} />}
        descripcion={t('El tracker principal: su clave para subir y leer peticiones, tu usuario y los grupos con los que subes.')}
      />
      {closed ? (
        <TrackerCerrado nombre="eMuwarez" configurado={configurada} enmascarado={settings?.emu_api_key_masked} quitar={quitar} setQuitar={setQuitar} />
      ) : (
        <>
          <Campo
            etiqueta={configurada ? t('Nueva API key') : 'API key'}
            nota={configurada ? t('dejar vacío para mantener la actual') : undefined}
            ayuda={t('Usada para leer el catálogo y las peticiones de eMuwarez.')}
          >
            {c => (
              <>
                <input
                  {...c}
                  type="password"
                  className="form-input"
                  value={newEmuKey}
                  onChange={e => { setNewEmuKey(e.target.value); if (quitar) setQuitar(false) }}
                  placeholder={quitar ? t('Se quitará al guardar') : t('API key de eMuwarez')}
                  autoComplete="new-password"
                />
                {configurada && !newEmuKey && <QuitarClave quitar={quitar} onCambio={setQuitar} />}
                <div className="aj-acciones aj-acciones--en-control">
                  <button
                    className="btn btn-secondary btn-sm"
                    onClick={() => prueba.probar(() => testEmuwarezConnection(clave ? { api_key: clave } : {}))}
                    disabled={prueba.probando}
                    type="button"
                  >
                    {prueba.probando ? t('Probando…') : t('Probar conexión')}
                  </button>
                  <ResultadoPrueba resultado={prueba.resultado} />
                </div>
              </>
            )}
          </Campo>
          {configurada && !quitar && <PausarTracker id="emu" nombre="eMuwarez" form={form} />}
        </>
      )}
      <Campo
        etiqueta={t('Mi usuario de eMuwarez')}
        ayuda={t('Para reconocer tus peticiones en «Mis peticiones».')}
        info={<InfoIcon text={t('Tu nombre de usuario en eMuwarez. Se usa para reconocer cuáles de todas las peticiones descargadas las has creado tú, y así poder mostrártelas en \'Mis peticiones\'.')} />}
      >
        {c => (
          <input
            {...c}
            className="form-input"
            value={emuUsername}
            onChange={e => setEmuUsername(e.target.value)}
            placeholder={t('Tu nombre de usuario en eMuwarez')}
          />
        )}
      </Campo>
      <Campo
        etiqueta={t('Grupos de subida')}
        ayuda={t('El tag tras el último «-» del nombre; el primero va por defecto.')}
        wide
        info={<InfoIcon text={t('El tag que va tras el último «-» en el nombre del torrent (tu grupo/usuario). El primero es el que sale por defecto al subir; los demás se eligen en el asistente. Marca «Personal release» o «Anónimo» en un grupo y sus subidas irán así a eMuwarez (y a los otros trackers que no tengan marcas propias); en el Resumen de cada subida se puede cambiar solo para ella.')} />}
      >
        {c => (
          <>
            <ul className="aj-grupos" aria-label={t('Grupos guardados')}>
              {tags.map((tag, i) => (
                <li key={tag} className="aj-grupos__fila">
                  <span className="aj-grupos__nombre">{tag}</span>
                  <label className="aj-grupos__marca">
                    <input type="checkbox" checked={gruposPR.includes(tag)}
                      onChange={e => setGruposPR(alternar(gruposPR, tag, e.target.checked))} />
                    {t('Personal release')}
                  </label>
                  <label className="aj-grupos__marca">
                    <input type="checkbox" checked={gruposAnon.includes(tag)}
                      onChange={e => setGruposAnon(alternar(gruposAnon, tag, e.target.checked))} />
                    {t('Anónimo')}
                  </label>
                  {i === 0
                    ? <span className="badge status-available">{t('por defecto')}</span>
                    : <button type="button" className="btn-icon" title={t('Usar por defecto')} aria-label={t('Usar {tag} por defecto', { tag })}
                        onClick={() => setTags([tag, ...tags.filter(x => x !== tag)])}>☆</button>}
                  {tags.length > 1 && (
                    <button type="button" className="btn-icon" aria-label={t('Quitar {tag}', { tag })}
                      onClick={() => { setTags(tags.filter(x => x !== tag)); if (borrador === tag) setNuevoTag('') }}><IconoCerrar size={14} /></button>
                  )}
                </li>
              ))}
            </ul>
            <div className="aj-fila-campo">
              <input {...c} className="form-input" value={nuevoTag} onChange={e => setNuevoTag(e.target.value)}
                onKeyDown={e => { if (e.key === 'Enter') { e.preventDefault(); anadirTag() } }}
                placeholder={t('Añadir otro grupo')} />
              <button type="button" className="btn btn-secondary btn-sm" onClick={anadirTag} disabled={!nuevoTag.trim()}>{t('Añadir')}</button>
            </div>
          </>
        )}
      </Campo>
      <Interruptor etiqueta={t('Subir sin grupo si el archivo no tiene release group')} ayuda={t('Sin grupo en el archivo, se sube sin tag en vez de con el de por defecto.')} info={<InfoIcon text={t('Cuando los archivos no traen un grupo de release, se suben sin tag en vez de con el primer grupo de la lista. Un tag elegido a mano en el asistente se respeta. Desactivado, se usa el grupo por defecto.')} />} marcado={sinGrupo} onCambio={setSinGrupo} />
    </div>
  )
}
