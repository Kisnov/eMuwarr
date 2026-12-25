import { useEffect, useId, useRef, useState } from 'react'
import { getUploadConcurrencyEstimate, type UploadConcurrencyEstimate } from '../../../api/system'
import { InfoIcon } from '../../../components/InfoIcon'
import { Modal } from '../../../components/Modal'
import { TAMANOS, TAMANO_POR_DEFECTO, tamanoUi, guardarTamano } from '../../../utils/uiScale'
import { currentTheme, onThemeChange, saveTheme, type Theme } from '../../../utils/theme'
import {
  BACKDROP_SCENES, currentBackdrop, currentScene, lastMotion, onBackdropChange, onSceneChange, saveBackdrop,
  saveScene, type Backdrop, type BackdropScene,
} from '../../../utils/backdrop'
import { IconoLibros, IconoSubida } from '../../../components/Iconos'
import { ThemePicker } from './ThemePicker'
import { MODOS_PISTAS, normalizarModo } from '../../../utils/modoPistas'
import { Campo, Interruptor } from '../Campo'
import { LANGUAGES, t, type Language } from '../../../i18n'
import { CabeceraTarjeta } from '../CabeceraTarjeta'
import { automaticPrincipal, principalOnHold, principalOptions, type ConfigForm } from './useConfigForm'

// What used to be one catch-all «Otros» card, split into the areas it really holds: Subida (how a file is prepared
// before it goes up), Biblioteca (what the library counts and which copies it leaves out) and Interfaz (language,
// size and theme). They all write to the one shared form, so their changes still save together.

// Which tracker is the principal: only with somewhere to choose. While the chosen one can't be used, says which one
// stands in and asks for another.
function PrincipalField({ form }: { form: ConfigForm }) {
  const { settings, principalTracker, setPrincipalTracker } = form
  const options = principalOptions(settings)
  const onHold = principalOnHold(settings)
  const noticeId = useId()
  if (options.length < 2 && !onHold) return null
  const what = onHold && { tracker: onHold.chosen.nombre, state: onHold.chosen.state!.toLowerCase() }
  const notice = !onHold || !what || principalTracker !== onHold.chosen.id ? null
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

// `active`: the area is on screen. Leaving it drops the «Ver máximo» dialog and any answer still on its way: a dialog
// opened inside a hidden area would keep the keyboard's Tab with nothing visible to close.
export function UploadCard({ form, active = true }: { form: ConfigForm; active?: boolean }) {
  const { modoDePistas, setModoDePistas, sinCopiasReflink, setSinCopiasReflink, addLogo, setAddLogo, capturasPorCapitulo, setCapturasPorCapitulo, plantillaDescripcion, setPlantillaDescripcion, uploadMaxConcurrent, setUploadMaxConcurrent } = form
  const [testingConcurrency, setTestingConcurrency] = useState(false)
  const [concurrencyEstimate, setConcurrencyEstimate] = useState<UploadConcurrencyEstimate | null>(null)
  const request = useRef(0)
  const [wasActive, setWasActive] = useState(active)
  if (wasActive !== active) {
    setWasActive(active)
    if (!active) setConcurrencyEstimate(null)
  }
  useEffect(() => { if (!active) request.current++ }, [active])

  async function handleTestConcurrency() {
    const mine = ++request.current
    setTestingConcurrency(true)
    setConcurrencyEstimate(null)
    try {
      const r = await getUploadConcurrencyEstimate()
      if (mine === request.current) setConcurrencyEstimate(r)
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
        icono={<IconoSubida size={18} />}
        titulo={t('Subida')}
        descripcion={t('Cómo se prepara cada archivo antes de subirlo: sus pistas, la descripción, las capturas y cuántas subidas van a la vez.')}
      />
        <PrincipalField form={form} />
        <Campo etiqueta={t('Renombrar/Ordenar pistas')} ayuda={t('Qué se hace con las pistas de audio y subtítulos antes de subir.')} info={<InfoIcon text={t('Qué se le hace a las pistas de audio y subtítulos antes de subir. Renombrar les pone nombre siguiendo las reglas de eMuwarez y cambia solo la cabecera del archivo: es casi instantáneo por grande que sea. Reordenar las coloca en orden (Español, Català, Inglés, resto) y obliga a reescribir el contenedor entero, y tarda en proporción al tamaño. Si el archivo lo comparte un torrent (un hardlink), no se escribe en él: renombrar y el título interno se hacen en una copia por reflink en la carpeta de subidas (o se omiten, con «No hacer nunca copias reflink») y reordenar se omite. Con Ninguno el archivo se sube tal cual, sin tocar tampoco el título interno. En los tres primeros se marca la pista predeterminada, que es lo que decide qué audio suena al abrirlo.')} />}>
          {c => (
            <select {...c} className="form-input form-select" value={modoDePistas}
                    onChange={e => setModoDePistas(normalizarModo(e.target.value))}>
              {MODOS_PISTAS.map(m => <option key={m.value} value={m.value}>{m.label}</option>)}
            </select>
          )}
        </Campo>
        <Interruptor etiqueta={t('Subir el logo del contenido')} ayuda={t('Al principio de la descripción del torrent.')} info={<InfoIcon text={t('Incrusta el logo del contenido al principio de la descripción del torrent, en español cuando TMDb lo tiene en ese idioma. Desactivado, la descripción se sube sin logo; el resto (capturas, ficha técnica y tráiler) no cambia.')} />} marcado={addLogo} onCambio={setAddLogo} />
        <Campo etiqueta={t('Plantilla de descripción')} ayuda={t('El texto (BBCode) con el que empieza la descripción de cada subida.')} info={<InfoIcon text={t('El texto (BBCode) con el que empieza la descripción propia del Resumen de cada subida, por ejemplo tu firma. En cada subida se puede cambiar o borrar. Va al final de la descripción generada, tras el tráiler y antes de las capturas, y a todos los trackers de la subida.')} />}>
          {c => (
            <textarea {...c} className="form-input asist-descripcion" rows={4} maxLength={30000} spellCheck={false}
                      value={plantillaDescripcion} onChange={e => { setPlantillaDescripcion(e.target.value); if (!e.target.value.trim()) form.setTemplateSignature(false) }} />
          )}
        </Campo>
        <Interruptor etiqueta={t('Incluye mi firma personal')} ayuda={t('Si el tracker lo permite, el crédito de eMuwarr será solo texto. No marques esta opción por una portada o captura.')}
          marcado={form.templateSignature} onCambio={form.setTemplateSignature} />
        <Interruptor etiqueta={t('No hacer nunca copias reflink')} ayuda={t('Con un archivo compartido (hardlink), omite esas ediciones en vez de copiarlo.')} info={<InfoIcon text={t('Si el archivo lo comparte un torrent o la biblioteca (un hardlink), renombrar las pistas y poner el título interno se hacen en una copia por reflink dentro de la carpeta de subidas, para no tocar el original. Activado, nunca se hace esa copia: esas ediciones se omiten con un aviso en el registro de la subida y se sube el archivo tal cual, con un enlace duro. Un archivo que no comparte nadie se sigue editando en su sitio.')} />} marcado={sinCopiasReflink} onCambio={setSinCopiasReflink} />
        <Campo etiqueta={t('Capturas de los packs')} ayuda={t('De qué capítulos de un pack se hacen capturas.')} info={<InfoIcon text={t('En un pack de temporada o de serie completa, de qué capítulos genera y sube capturas Uploadrr. Por defecto, solo del primero (el de número más bajo, sin contar los especiales si el pack trae otra temporada). Con todos los capítulos, cada uno lleva además las suyas en un desplegable de la descripción, y con muchos capítulos la subida tarda bastante más.')} />}>
          {c => (
            <select {...c} className="form-input form-select" value={capturasPorCapitulo ? 'true' : 'false'} onChange={e => setCapturasPorCapitulo(e.target.value === 'true')}>
              <option value="false">{t('Solo del primer capítulo')}</option>
              <option value="true">{t('De todos los capítulos')}</option>
            </select>
          )}
        </Campo>
        <Campo etiqueta={t('Máximo de subidas en paralelo')} ayuda={t('Cuántas subidas pueden estar en curso a la vez.')} info={<InfoIcon text={t('Cuántas subidas pueden estar en curso a la vez, de principio a fin (verificación previa, nomenclatura, remux, hasheo del torrent y transferencia a eMuwarez). No es solo una cola visual: las demás no dan ni un paso hasta que se libera un hueco. Sin límite quita el tope de subidas en paralelo, pero la preparación tiene su propio límite. El botón «Ver máximo» estima cuántas puede aguantar este equipo según su RAM y CPU disponibles.')} />}>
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
        {concurrencyEstimate && active && (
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
    </div>
  )
}

export function LibraryUseCard({ form }: { form: ConfigForm }) {
  const { sincronizarAlVolver, setSincronizarAlVolver, ignoreSpecials, setIgnoreSpecials, excludeGroups, setExcludeGroups, excludedGroups, setExcludedGroups, recentLimit, setRecentLimit } = form
  return (
    <div className="placeholder-card">
      <CabeceraTarjeta
        icono={<IconoLibros size={18} />}
        titulo={t('Biblioteca')}
        descripcion={t('Cuándo se sincroniza, qué cuenta y qué copias de otros trackers se dejan fuera.')}
      />
      <section className="aj-grupo">
        <Interruptor etiqueta={t('Sincronizar al volver una instancia')} ayuda={t('Radarr o Sonarr se sincronizan en cuanto vuelven a responder.')} info={<InfoIcon text={t('Radarr y Sonarr se suelen encender solo para subir y pasan días apagados. Cada pocos minutos se comprueba si responden, y cuando una que no respondía vuelve a hacerlo se sincroniza sola, para tener la biblioteca al día en cuanto la enciendes. Una instancia caída nunca borra nada de la biblioteca. Desactivado, solo sincroniza la tarea periódica de Sincronizar bibliotecas.')} />} marcado={sincronizarAlVolver} onCambio={setSincronizarAlVolver} />
        <Interruptor etiqueta={t('Ignorar temporadas especiales')} ayuda={t('La temporada 0 no cuenta para dar una serie por completa.')} info={<InfoIcon text={t('Excluye la temporada especial (temporada 0) del estado global de una serie. Si tienes todas las temporadas y capítulos salvo los especiales, la serie aparece como completa en las columnas Estado y eMuwarez de la Biblioteca. Sus atributos consolidados (resolución, source, códecs, audio y subtítulos) se calculan ignorando los especiales, y en el Panel sus capítulos faltantes no cuentan como faltantes.')} />} marcado={ignoreSpecials} onCambio={setIgnoreSpecials} />
        <Campo etiqueta={t('Máximo de elementos en Recomendaciones')} ayuda={t('Cuántos elementos se muestran en Recomendaciones.')} info={<InfoIcon text={t('Cuántos elementos como máximo se muestran en Recomendaciones. Sin límite los muestra todos.')} />}>
          {c => (
            <select {...c} className="form-input form-select" value={recentLimit} onChange={e => setRecentLimit(Number(e.target.value))}>
              <option value={0}>{t('Sin límite')}</option>
              {[50, 100, 150, 200, 250, 300].map(n => <option key={n} value={n}>{n}</option>)}
            </select>
          )}
        </Campo>
      </section>

      <section className="aj-grupo" aria-labelledby="aj-otros-peticiones">
        <h3 className="aj-grupo__titulo" id="aj-otros-peticiones">{t('Copias de otros trackers')}</h3>
        <Interruptor etiqueta={t('Excluir grupos de otros trackers')} ayuda={t('Sus copias no se recomiendan para subir ni salen en la Biblioteca.')} info={<InfoIcon text={t('Las copias de estos grupos de release no se recomiendan para subir ni salen en la Biblioteca: son grupos de otros trackers privados que no permiten resubir su contenido. Una petición atendida con una de ellas pasa a Parcial con el motivo. Una serie o temporada se oculta si todos sus capítulos en disco son de estos grupos. No distingue mayúsculas.')} />} marcado={excludeGroups} onCambio={setExcludeGroups} />
        {excludeGroups && (
          <Campo etiqueta={t('Grupos excluidos')} ayuda={t('Separados por comas.')} info={<InfoIcon text={t('Separados por comas. Si dejas la lista vacía vuelve a la de fábrica; para no excluir ninguno, desactiva el interruptor.')} />}>
            {c => (
              <input {...c} className="form-input" value={excludedGroups} spellCheck={false}
                     onChange={e => setExcludedGroups(e.target.value)} />
            )}
          </Campo>
        )}
      </section>

    </div>
  )
}

export function InterfaceCard({ form }: { form: ConfigForm }) {
  const { uiLanguage, setUiLanguage } = form
  // Interface size. It starts from what is already applied (utils/uiScale set it from localStorage when the page
  // loaded), not from a default: otherwise the drop-down would say 100% while the interface is at 130%.
  const [tamanoInterfaz, setTamanoInterfaz] = useState(tamanoUi)
  const [theme, setTheme] = useState<Theme>(currentTheme)
  // Another tab can change it while this one is open (see utils/theme.ts).
  useEffect(() => onThemeChange(setTheme), [])
  const [backdrop, setBackdrop] = useState<Backdrop>(currentBackdrop)
  useEffect(() => onBackdropChange(setBackdrop), [])
  const [scene, setScene] = useState<BackdropScene>(currentScene)
  useEffect(() => onSceneChange(setScene), [])
  return (
    <div className="placeholder-card">
      <CabeceraTarjeta
        icono={(
          <svg width={18} height={18} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" aria-hidden>
            <rect x="3" y="4" width="18" height="13" rx="2" /><path d="M8 21h8M12 17v4" />
          </svg>
        )}
        titulo={t('Interfaz')}
        descripcion={t('El idioma de esta instalación, y el tamaño y el tema de este navegador.')}
      />
      <section className="aj-grupo">
        <Campo etiqueta={t('Idioma')} ayuda={t('De toda la instalación. Al guardar, la página se recarga.')} info={<InfoIcon text={t('El idioma de la interfaz en esta instalación. Al guardar, la página se recarga en el nuevo idioma.')} />}>
          {c => (
            <select {...c} className="form-input form-select" value={uiLanguage} onChange={e => setUiLanguage(e.target.value as Language)}>
              {LANGUAGES.map(l => <option key={l.value} value={l.value}>{l.label}</option>)}
            </select>
          )}
        </Campo>
      </section>
      {/* The only settings of this area NOT saved with the button: they belong to this browser, not the installation,
          and apply and are remembered as soon as they are chosen. See utils/uiScale.ts and utils/theme.ts. */}
      <section className="aj-grupo" aria-labelledby="aj-otros-interfaz">
        <h3 className="aj-grupo__titulo" id="aj-otros-interfaz">{t('Solo en este navegador')}</h3>
        <Campo etiqueta={t('Tamaño de interfaz')} ayuda={t('Agranda o encoge la interfaz entera.')} info={<InfoIcon text={t('Agranda o encoge la interfaz entera, para ajustarla a tu pantalla. La misma resolución se ve muy distinta según el tamaño del monitor y a la distancia que lo tengas, así que aquí no se adivina nada: lo eliges tú y se aplica al momento. Se guarda solo en este navegador, así que puedes tener un tamaño en el sobremesa y otro en el portátil, y no entra en el backup de configuración.')} />}>
          {c => (
            <select {...c} className="form-input form-select" value={tamanoInterfaz}
                    onChange={e => setTamanoInterfaz(guardarTamano(Number(e.target.value)))}>
              {TAMANOS.map(n => (
                <option key={n} value={n}>{n}%{n === TAMANO_POR_DEFECTO ? t(' (por defecto)') : ''}</option>
              ))}
            </select>
          )}
        </Campo>
        <ThemePicker
          theme={theme}
          onChoose={id => setTheme(saveTheme(id))}
          label={id => THEME_LABELS[id]()}
          info={<InfoIcon text={t('Los colores de la interfaz. HUD azul es el de siempre. Grafito es un gris oscuro neutro, sin el tinte azul ni los brillos. Alto contraste pone texto blanco sobre negro, bordes marcados y un contorno amarillo más grueso en el elemento con el foco del teclado. Los demás cambian el fondo y el color de acento. Se aplica al momento y se guarda solo en este navegador, como el tamaño.')} />}
        />
        <Campo etiqueta={t('Fondo')} ayuda={t('El dibujo detrás del contenido.')} info={<InfoIcon text={t('Llena el espacio vacío alrededor del contenido con un dibujo suave en el color del tema. Según el tema usa el propio de cada uno: constelaciones en Espacio y formas geométricas en los demás. Geométrico son anillos, hexágonos y una trama; Constelaciones, un cielo de estrellas con figuras que se iluminan por turnos y alguna estrella fugaz; Hiperespacio, estrellas que salen disparadas desde un punto, como un salto a la velocidad de la luz. Liso vuelve al fondo plano. En Alto contraste no se dibuja. Se guarda solo en este navegador, como el tema.')} />}>
          {c => (
            <select {...c} className="form-input form-select" value={backdrop === 'off' ? 'off' : scene}
                    onChange={e => {
                      if (e.target.value === 'off') { setBackdrop(saveBackdrop('off')); return }
                      setScene(saveScene(e.target.value))
                      if (currentBackdrop() === 'off') setBackdrop(saveBackdrop(lastMotion()))
                    }}>
              {BACKDROP_SCENES.map(id => <option key={id} value={id}>{SCENE_LABELS[id]()}</option>)}
              <option value="off">{t('Liso')}</option>
            </select>
          )}
        </Campo>
        {backdrop !== 'off' && (
          <Campo etiqueta={t('Movimiento del fondo')} ayuda={t('Si el dibujo se mueve o se queda quieto.')} info={<InfoIcon text={t('Animado, el fondo se mueve despacio; se detiene mientras la pestaña está oculta y se queda quieto si el sistema pide reducir el movimiento. Quieto deja el mismo dibujo sin movimiento, para equipos justos de potencia o si te distrae.')} />}>
            {c => (
              <select {...c} className="form-input form-select" value={backdrop}
                      onChange={e => setBackdrop(saveBackdrop(e.target.value))}>
                <option value="animated">{t('Animado (por defecto)')}</option>
                <option value="static">{t('Quieto')}</option>
              </select>
            )}
          </Campo>
        )}
      </section>
    </div>
  )
}

const SCENE_LABELS: Record<BackdropScene, () => string> = {
  auto: () => t('Según el tema (por defecto)'),
  geometric: () => t('Geométrico'),
  constellations: () => t('Constelaciones'),
  hyperspace: () => t('Hiperespacio'),
}

// Functions, not strings (exported for the overview's summary): t() has to run after the language is loaded, at render time.
export const THEME_LABELS: Record<Theme, () => string> = {
  hud: () => t('HUD azul (por defecto)'),
  graphite: () => t('Grafito'),
  'high-contrast': () => t('Alto contraste'),
  oled: () => t('Negro OLED'),
  terminal: () => t('Terminal'),
  cinema: () => t('Cine'),
  neon: () => t('Neón'),
  amber: () => t('Ámbar'),
  slate: () => t('Pizarra'),
  space: () => t('Espacio'),
  lavender: () => t('Lavanda'),
  coffee: () => t('Café'),
  light: () => t('Claro (beta)'),
}
