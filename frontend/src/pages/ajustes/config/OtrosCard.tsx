import { useEffect, useState } from 'react'
import { getUploadConcurrencyEstimate, type UploadConcurrencyEstimate } from '../../../api/system'
import { InfoIcon } from '../../../components/InfoIcon'
import { Modal } from '../../../components/Modal'
import { TAMANOS, TAMANO_POR_DEFECTO, tamanoUi, guardarTamano } from '../../../utils/uiScale'
import { THEMES, currentTheme, onThemeChange, saveTheme, type Theme } from '../../../utils/theme'
import { MODOS_PISTAS, normalizarModo } from '../../../utils/modoPistas'
import { Campo, Interruptor } from '../Campo'
import { LANGUAGES, t, type Language } from '../../../i18n'
import { CabeceraTarjeta } from '../CabeceraTarjeta'
import type { ConfigForm } from './useConfigForm'

export function OtrosCard({ form }: { form: ConfigForm }) {
  const { modoDePistas, setModoDePistas, sinCopiasReflink, setSinCopiasReflink, sincronizarAlVolver, setSincronizarAlVolver, sourceEngine, setSourceEngine, addLogo, setAddLogo, capturasPorCapitulo, setCapturasPorCapitulo, plantillaDescripcion, setPlantillaDescripcion, uploadMaxConcurrent, setUploadMaxConcurrent, ignoreSpecials, setIgnoreSpecials, excludeGroups, setExcludeGroups, excludedGroups, setExcludedGroups, recentLimit, setRecentLimit, uiLanguage, setUiLanguage } = form
  // Tamaño de interfaz. Arranca de lo que ya está aplicado (utils/uiScale lo
  // puso al cargar la página desde localStorage), no de un valor por defecto:
  // si no, el desplegable diría 100% mientras la interfaz está al 130%.
  const [tamanoInterfaz, setTamanoInterfaz] = useState(tamanoUi)
  const [theme, setTheme] = useState<Theme>(currentTheme)
  // Another tab can change it while this one is open (see utils/theme.ts).
  useEffect(() => onThemeChange(setTheme), [])
  const [testingConcurrency, setTestingConcurrency] = useState(false)
  const [concurrencyEstimate, setConcurrencyEstimate] = useState<UploadConcurrencyEstimate | null>(null)

  async function handleTestConcurrency() {
    setTestingConcurrency(true)
    setConcurrencyEstimate(null)
    try {
      const r = await getUploadConcurrencyEstimate()
      setConcurrencyEstimate(r)
    } catch {
      // Silently give up — the button itself just goes back to idle, same
      // as any other "Probar…" button here when the request fails.
    } finally {
      setTestingConcurrency(false)
    }
  }

  return (
    <div className="placeholder-card">
      <CabeceraTarjeta
        icono={(
          <svg width={18} height={18} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" aria-hidden>
            <line x1="4" y1="21" x2="4" y2="14" /><line x1="4" y1="10" x2="4" y2="3" />
            <line x1="12" y1="21" x2="12" y2="12" /><line x1="12" y1="8" x2="12" y2="3" />
            <line x1="20" y1="21" x2="20" y2="16" /><line x1="20" y1="12" x2="20" y2="3" />
            <line x1="1" y1="14" x2="7" y2="14" /><line x1="9" y1="8" x2="15" y2="8" /><line x1="17" y1="16" x2="23" y2="16" />
          </svg>
        )}
        titulo={t('Otros')}
        descripcion={t('Cómo se preparan las subidas, qué copias de otros trackers se dejan fuera, qué cuenta la biblioteca y el tamaño y el tema de esta interfaz.')}
      />
      <section className="aj-grupo" aria-labelledby="aj-otros-subida">
        <h3 className="aj-grupo__titulo" id="aj-otros-subida">{t('Subida')}</h3>
        <Campo etiqueta={t('Renombrar/Ordenar pistas')} info={<InfoIcon text={t('Qué se le hace a las pistas de audio y subtítulos antes de subir. Renombrar les pone nombre siguiendo las reglas de eMuwarez y cambia solo la cabecera del archivo: es casi instantáneo por grande que sea. Reordenar las coloca en orden (Español, Català, Inglés, resto) y obliga a reescribir el contenedor entero, y tarda en proporción al tamaño. Si el archivo lo comparte un torrent (un hardlink), no se escribe en él: renombrar y el título interno se hacen en una copia por reflink en la carpeta de subidas (o se omiten, con «No hacer nunca copias reflink») y reordenar se omite. Con Ninguno el archivo se sube tal cual, sin tocar tampoco el título interno. En los tres primeros se marca la pista predeterminada, que es lo que decide qué audio suena al abrirlo.')} />}>
          {c => (
            <select {...c} className="form-input form-select" value={modoDePistas}
                    onChange={e => setModoDePistas(normalizarModo(e.target.value))}>
              {MODOS_PISTAS.map(m => <option key={m.value} value={m.value}>{m.label}</option>)}
            </select>
          )}
        </Campo>
        <Interruptor etiqueta={t('Subir el logo del contenido')} info={<InfoIcon text={t('Incrusta el logo del contenido al principio de la descripción del torrent, en español cuando TMDb lo tiene en ese idioma. Desactivado, la descripción se sube sin logo; el resto (capturas, ficha técnica y tráiler) no cambia.')} />} marcado={addLogo} onCambio={setAddLogo} />
        <Campo etiqueta={t('Plantilla de descripción')} info={<InfoIcon text={t('El texto (BBCode) con el que empieza la descripción propia del Resumen de cada subida, por ejemplo tu firma. En cada subida se puede cambiar o borrar. Va al final de la descripción generada, tras el tráiler y antes de las capturas, y a todos los trackers de la subida.')} />}>
          {c => (
            <textarea {...c} className="form-input asist-descripcion" rows={4} maxLength={30000} spellCheck={false}
                      value={plantillaDescripcion} onChange={e => setPlantillaDescripcion(e.target.value)} />
          )}
        </Campo>
        <Interruptor etiqueta={t('No hacer nunca copias reflink')} info={<InfoIcon text={t('Si el archivo lo comparte un torrent o la biblioteca (un hardlink), renombrar las pistas y poner el título interno se hacen en una copia por reflink dentro de la carpeta de subidas, para no tocar el original. Activado, nunca se hace esa copia: esas ediciones se omiten con un aviso en el registro de la subida y se sube el archivo tal cual, con un enlace duro. Un archivo que no comparte nadie se sigue editando en su sitio.')} />} marcado={sinCopiasReflink} onCambio={setSinCopiasReflink} />
        <Campo etiqueta={t('Capturas de los packs')} info={<InfoIcon text={t('En un pack de temporada o de serie completa, de qué capítulos genera y sube capturas Uploadrr. Por defecto, solo del primero (el de número más bajo, sin contar los especiales si el pack trae otra temporada). Con todos los capítulos, cada uno lleva además las suyas en un desplegable de la descripción, y con muchos capítulos la subida tarda bastante más.')} />}>
          {c => (
            <select {...c} className="form-input form-select" value={capturasPorCapitulo ? 'true' : 'false'} onChange={e => setCapturasPorCapitulo(e.target.value === 'true')}>
              <option value="false">{t('Solo del primer capítulo')}</option>
              <option value="true">{t('De todos los capítulos')}</option>
            </select>
          )}
        </Campo>
        <Campo etiqueta={t('Máximo de subidas en paralelo')} info={<InfoIcon text={t('Cuántas subidas pueden estar en curso a la vez, de principio a fin (verificación previa, nomenclatura, remux, hasheo del torrent y transferencia a eMuwarez). No es solo una cola visual: las demás no dan ni un paso hasta que se libera un hueco. Sin límite las deja correr todas a la vez. El botón «Ver máximo» estima cuántas puede aguantar este equipo según su RAM y CPU disponibles.')} />}>
          {c => (
            <div className="aj-fila-campo">
              <select {...c} className="form-input form-select" value={uploadMaxConcurrent} onChange={e => setUploadMaxConcurrent(Number(e.target.value))}>
                <option value={0}>{t('Sin límite')}</option>
                {[1, 2, 3, 4, 5, 6, 7, 8, 9, 10].map(n => <option key={n} value={n}>{n}</option>)}
              </select>
              <button
                className="btn btn-secondary btn-sm"
                type="button"
                onClick={handleTestConcurrency}
                disabled={testingConcurrency}
              >
                {testingConcurrency ? t('Consultando…') : t('Ver máximo')}
              </button>
            </div>
          )}
        </Campo>
        {concurrencyEstimate && (
          <Modal titulo={t('Máximo de subidas en paralelo')} onClose={() => setConcurrencyEstimate(null)} className="aj-modal-860">
            <div className="modal-body">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>{t('Recurso')}</th>
                    <th>{t('Disponible')}</th>
                    <th>{t('Uso estimado por 1 subida')}</th>
                    <th>{t('Qué lo consume')}</th>
                    <th>{t('Subidas soportadas')}</th>
                  </tr>
                </thead>
                <tbody>
                  <tr>
                    <td>RAM</td>
                    <td>{concurrencyEstimate.available_ram_gb} GB</td>
                    <td>{concurrencyEstimate.assumed_ram_gb_per_slot} GB</td>
                    <td className="aj-muted-12">
                      {t('Capturas con FFmpeg: extraer y escalar fotogramas. Es casi todo el gasto.')}
                    </td>
                    <td>{concurrencyEstimate.ram_limited_to}</td>
                  </tr>
                  <tr>
                    <td>CPU</td>
                    <td>{t('{n} núcleos', { n: concurrencyEstimate.cpu_cores })}</td>
                    <td>{t('1 núcleo')}</td>
                    <td className="aj-muted-12">
                      {t('Hasheo del torrent con torf: satura un núcleo entero. Y las capturas con FFmpeg.')}
                    </td>
                    <td>{concurrencyEstimate.cpu_limited_to}</td>
                  </tr>
                </tbody>
              </table>
              <div className="aj-barra-modal">
                <span className="form-hint">
                  {t('Estimación orientativa, no tiene en cuenta la velocidad del disco o de la red. El trabajo sobre las pistas no entra en estos números, ni activando «Reordenar pistas»: reordenar con mkvmerge copia los flujos sin recodificar, así que tarda lo que tarde el disco pero apenas gasta RAM ni CPU. Y solo renombrar es aún más barato: mkvpropedit toca la cabecera en el sitio, sin releer el archivo.')}
                </span>
                <button
                  className="btn btn-secondary btn-sm aj-no-encoge"
                  type="button"
                  onClick={() => { setUploadMaxConcurrent(concurrencyEstimate.recommended); setConcurrencyEstimate(null) }}
                >
                  {t('Establecer {n}', { n: concurrencyEstimate.recommended })}
                </button>
              </div>
            </div>
          </Modal>
        )}
      </section>

      <section className="aj-grupo" aria-labelledby="aj-otros-peticiones">
        <h3 className="aj-grupo__titulo" id="aj-otros-peticiones">{t('Otros trackers')}</h3>
        <Interruptor etiqueta={t('Excluir grupos de otros trackers')} info={<InfoIcon text={t('Las copias de estos grupos de release no se recomiendan para subir ni salen en la Biblioteca: son grupos de otros trackers privados que no permiten resubir su contenido. Una petición atendida con una de ellas pasa a Parcial con el motivo. Una serie o temporada se oculta si todos sus capítulos en disco son de estos grupos. No distingue mayúsculas.')} />} marcado={excludeGroups} onCambio={setExcludeGroups} />
        {excludeGroups && (
          <Campo etiqueta={t('Grupos excluidos')} info={<InfoIcon text={t('Separados por comas. Si dejas la lista vacía vuelve a la de fábrica; para no excluir ninguno, desactiva el interruptor.')} />}>
            {c => (
              <input {...c} className="form-input" value={excludedGroups} spellCheck={false}
                     onChange={e => setExcludedGroups(e.target.value)} />
            )}
          </Campo>
        )}
      </section>

      <section className="aj-grupo" aria-labelledby="aj-otros-biblioteca">
        <h3 className="aj-grupo__titulo" id="aj-otros-biblioteca">{t('Biblioteca')}</h3>
        <Interruptor etiqueta={t('Sincronizar al volver una instancia')} info={<InfoIcon text={t('Radarr y Sonarr se suelen encender solo para subir y pasan días apagados. Cada pocos minutos se comprueba si responden, y cuando una que no respondía vuelve a hacerlo se sincroniza sola, para tener la biblioteca al día en cuanto la enciendes. Una instancia caída nunca borra nada de la biblioteca. Desactivado, solo sincroniza la tarea periódica de Sincronizar bibliotecas.')} />} marcado={sincronizarAlVolver} onCambio={setSincronizarAlVolver} />
        <Interruptor etiqueta={t('Ignorar temporadas especiales')} info={<InfoIcon text={t('Excluye la temporada especial (temporada 0) del estado global de una serie. Si tienes todas las temporadas y capítulos salvo los especiales, la serie aparece como completa en las columnas Estado y eMuwarez de la Biblioteca. Sus atributos consolidados (resolución, source, códecs, audio y subtítulos) se calculan ignorando los especiales, y en el Panel sus capítulos faltantes no cuentan como faltantes.')} />} marcado={ignoreSpecials} onCambio={setIgnoreSpecials} />
        <Interruptor etiqueta={<>Internal Source Tool <span className="badge status-pending">{t('Experimental')}</span></>} info={<InfoIcon text={t('Experimental. Deduce el source analizando el archivo real con MediaInfo, FFprobe y MKVToolNix, sin mirar el nombre. Sigue en desarrollo y puede fallar, por eso viene desactivada. Activada, consume más recursos y las comprobaciones y los análisis tardan más. También añade su columna a la comparación de Source y participa en el aviso de discrepancia. Desactivada, esa columna sale vacía y el aviso compara solo el nombre del archivo con Radarr/Sonarr; el source final no cambia salvo en archivos donde ni el nombre ni Radarr/Sonarr dicen nada, que siguen con la estimación por bitrate.')} />} marcado={sourceEngine} onCambio={setSourceEngine} />
        <Campo etiqueta={t('Máximo de elementos en Recomendaciones')} info={<InfoIcon text={t('Cuántos elementos como máximo se muestran en Recomendaciones. Sin límite los muestra todos.')} />}>
          {c => (
            <select {...c} className="form-input form-select" value={recentLimit} onChange={e => setRecentLimit(Number(e.target.value))}>
              <option value={0}>{t('Sin límite')}</option>
              {[50, 100, 150, 200, 250, 300].map(n => <option key={n} value={n}>{n}</option>)}
            </select>
          )}
        </Campo>
        <Campo etiqueta={t('Idioma')} info={<InfoIcon text={t('El idioma de la interfaz en esta instalación. Al guardar, la página se recarga en el nuevo idioma.')} />}>
          {c => (
            <select {...c} className="form-input form-select" value={uiLanguage} onChange={e => setUiLanguage(e.target.value as Language)}>
              {LANGUAGES.map(l => <option key={l.value} value={l.value}>{l.label}</option>)}
            </select>
          )}
        </Campo>
      </section>

      {/* El único ajuste de esta pestaña que NO se guarda con el botón: es de este navegador, no de la instalación, y se
          aplica y se recuerda al elegirlo. Ver utils/uiScale.ts. */}
      <section className="aj-grupo" aria-labelledby="aj-otros-interfaz">
        <h3 className="aj-grupo__titulo" id="aj-otros-interfaz">{t('Esta interfaz')}<span className="form-hint">{t(' · solo en este navegador')}</span></h3>
        <Campo etiqueta={t('Tamaño de interfaz')} info={<InfoIcon text={t('Agranda o encoge la interfaz entera, para ajustarla a tu pantalla. La misma resolución se ve muy distinta según el tamaño del monitor y a la distancia que lo tengas, así que aquí no se adivina nada: lo eliges tú y se aplica al momento. Se guarda solo en este navegador, así que puedes tener un tamaño en el sobremesa y otro en el portátil, y no entra en el backup de configuración.')} />}>
          {c => (
            <select {...c} className="form-input form-select" value={tamanoInterfaz}
                    onChange={e => setTamanoInterfaz(guardarTamano(Number(e.target.value)))}>
              {TAMANOS.map(n => (
                <option key={n} value={n}>{n}%{n === TAMANO_POR_DEFECTO ? t(' (por defecto)') : ''}</option>
              ))}
            </select>
          )}
        </Campo>
        <Campo etiqueta={t('Tema')} info={<InfoIcon text={t('Los colores de la interfaz. HUD azul es el de siempre. Grafito es un gris oscuro neutro, sin el tinte azul ni los brillos. Alto contraste pone texto blanco sobre negro, bordes marcados y un contorno amarillo más grueso en el elemento con el foco del teclado. Los demás cambian el fondo y el color de acento. Se aplica al momento y se guarda solo en este navegador, como el tamaño.')} />}>
          {c => (
            <select {...c} className="form-input form-select" value={theme}
                    onChange={e => setTheme(saveTheme(e.target.value))}>
              {THEMES.map(id => <option key={id} value={id}>{THEME_LABELS[id]()}</option>)}
            </select>
          )}
        </Campo>
      </section>
    </div>
  )
}

// Functions, not strings: t() has to run after the language is loaded, at render time.
const THEME_LABELS: Record<Theme, () => string> = {
  hud: () => t('HUD azul (por defecto)'),
  graphite: () => t('Grafito'),
  'high-contrast': () => t('Alto contraste'),
  oled: () => t('Negro OLED'),
  terminal: () => t('Terminal'),
  cinema: () => t('Cine'),
  neon: () => t('Neón'),
  amber: () => t('Ámbar'),
  slate: () => t('Pizarra'),
}
