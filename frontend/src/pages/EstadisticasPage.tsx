import { useEffect, useLayoutEffect, useRef, useState, type CSSProperties } from 'react'
import { getDashboardSummary } from '../api/dashboard'
import { getEstadisticasCuenta, getStatsTrackers, type StatsTracker } from '../api/estadisticas'
import { EmptyState } from '../components/EmptyState'
import { ErrorState } from '../components/ErrorState'
import { GraficoLinea } from '../components/GraficoLinea'
import { IconoAviso } from '../components/Iconos'
import { LoadingState } from '../components/LoadingState'
import { MisSubidasEmu } from '../components/MisSubidasEmu'
import { ObjetivosCuenta } from '../components/ObjetivosCuenta'
import { StatCard } from '../components/StatCard'
import { ICON_UPLOADS, svgIcon, TarjetasDelPanel } from '../components/TarjetasDelPanel'
import { useSeccionVisible } from '../context/SeccionVisible'
import { useAccountGoals } from '../hooks/useAccountGoals'
import type { DashboardSummaryResponse, PuntoCuenta, RitmosCuenta } from '../types/api'
import { formatBytes, formatNumero, SIN_DATO } from '../utils/format'
import { formatDia, type PuntoSerie } from '../utils/graficos'
import { t } from '../i18n'

const RANGOS = [30, 90, 365]
// La proyección del ratio: a cuántos días vista.
const DIAS_PROYECCION = 30

// formatBytes enseña una raya para el cero; en un eje o en la tabla, 0 es una cifra. El buffer puede ser negativo.
const bytes = (n: number) => (n === 0 ? '0\u00A0B' : n < 0 ? `−${formatBytes(-n)}` : formatBytes(n))
const ratio = (n: number) => formatNumero(n, 2)
const entero = (n: number) => formatNumero(n)

type CampoNumerico = Exclude<keyof PuntoCuenta, 'dia' | 'grupo'>
const serie = (puntos: PuntoCuenta[], campo: CampoNumerico): PuntoSerie[] =>
  puntos.map(p => ({ dia: p.dia, valor: p[campo] }))

const celda = (n: number | null, formato: (n: number) => string) => (n === null ? SIN_DATO : formato(n))

const ICON_DESCARGA = svgIcon(<path d="M12 5v14M5 12l7 7 7-7" />)
const ICON_BONUS = svgIcon(<><circle cx="12" cy="12" r="9" /><path d="M12 7v10M9.5 9.5h3.75a1.75 1.75 0 0 1 0 3.5h-2.5a1.75 1.75 0 0 0 0 3.5H15" /></>)
const ICON_RATIO = svgIcon(<><path d="M4 19 10 13l4 4 6-7" /><path d="M15 10h5v5" /></>)
const ICON_GRUPO = svgIcon(<><circle cx="12" cy="8" r="4" /><path d="M5 21a7 7 0 0 1 14 0" /></>)

// El ratio dentro de DIAS_PROYECCION días si sigues al ritmo de la última semana; null sin ritmo o sin datos.
function ratioProyectado(ultimo: PuntoCuenta | undefined, r: RitmosCuenta): number | null {
  if (!ultimo || ultimo.subido_bytes === null || ultimo.bajado_bytes === null) return null
  if (r.subido_dia === null || r.bajado_dia === null) return null
  const bajado = ultimo.bajado_bytes + r.bajado_dia * DIAS_PROYECCION
  return bajado > 0 ? (ultimo.subido_bytes + r.subido_dia * DIAS_PROYECCION) / bajado : null
}

// Your account now and how it grows: group, last week's pace and where the ratio is heading.
function TarjetasDeRitmo({ puntos, ritmos, nombre }: { puntos: PuntoCuenta[]; ritmos: RitmosCuenta; nombre: string }) {
  const ultimo = puntos[puntos.length - 1]
  const proyectado = ratioProyectado(ultimo, ritmos)
  const semana = t('De las lecturas de los últimos {n} días: la mediana de lo que cambia entre una y la siguiente.', { n: ritmos.dias })
  return (
    <>
      {/* The account heading above already names the tracker: this one is for screen readers' heading list. */}
      <h3 className="solo-lector" id="est-grupo-ritmo">{t('A este ritmo')}</h3>
      {/* A compact strip, not five tall tiles: it is the account's pulse, and the charts below are the page's body. */}
      <div className="est-kpis" role="group" aria-labelledby="est-grupo-ritmo">
        <StatCard icon={ICON_GRUPO} label={t('Grupo')} value={ultimo?.grupo ?? SIN_DATO}
          info={ultimo?.grupo
            ? t('Tu grupo en {name} en la última lectura: {group}. Si cambia, se ve en la tabla de abajo.', { name: nombre, group: ultimo.grupo })
            : t('Tu grupo en {name} en la última lectura. Si cambia, se ve en la tabla de abajo.', { name: nombre })} />
        <StatCard icon={ICON_UPLOADS} label={t('Subido al día')} value={celda(ritmos.subido_dia, bytes)} info={semana} />
        <StatCard icon={ICON_DESCARGA} label={t('Bajado al día')} value={celda(ritmos.bajado_dia, bytes)} info={semana} />
        <StatCard icon={ICON_BONUS} label={t('Bonus por hora')} value={celda(ritmos.bonus_hora, n => formatNumero(n, 1))}
          info={t('Estimado con lo que sube tu bonus entre lectura y lectura; los tramos en los que gastas no cuentan. {name} no da la cifra exacta por la API. {week}', { name: nombre, week: semana })} />
        <StatCard icon={ICON_RATIO} label={t('Ratio en {n} días', { n: DIAS_PROYECCION })} value={celda(proyectado, ratio)}
          info={t('El ratio que tendrías dentro de {n} días si subes y bajas al ritmo de la última semana.', { n: DIAS_PROYECCION })} />
      </div>
    </>
  )
}

type Resultado = {
  dias: number; tracker: StatsTracker; puntos: PuntoCuenta[] | null; ritmos: RitmosCuenta | null; error: string | null
}

const EMU: StatsTracker = { id: 'emu', nombre: 'eMuwarez', status: 'active' }

// First your account in the chosen tracker: its pace, your goals, then its history (one snapshot a day, which the
// server saves when it reads your profile: every hour, with the «Leer tu cuenta» task) in charts and a table. Below,
// the figures of your library and your requests (the cards the Panel had) and your uploads in each tracker.
// Everything is fetched on entering the section, and the history again when the range changes; there is no polling.
export function EstadisticasPage() {
  const seVe = useSeccionVisible()
  const [resumen, setResumen] = useState<DashboardSummaryResponse | null>(null)
  const [dias, setDias] = useState(90)
  const [intento, setIntento] = useState(0)
  const [intentoResumen, setIntentoResumen] = useState(0)
  const [resumenFallo, setResumenFallo] = useState(false)
  const [resultado, setResultado] = useState<Resultado | null>(null)
  // The trackers with a key, and the paused or closed ones with figures: with more than one, you choose whose these are.
  const [trackers, setTrackers] = useState<StatsTracker[]>([EMU])
  const [tracker, setTracker] = useState(EMU)
  const chosen = useRef(false)

  // Si falla, se quedan las cifras de la vez anterior (o ninguna) y una nota lo dice: la evolución de la cuenta es lo que
  // da la página, así que no la tapa.
  useEffect(() => {
    if (!seVe) return
    let vigente = true
    getDashboardSummary().then(
      r => { if (vigente) { setResumen(r); setResumenFallo(false) } },
      () => { if (vigente) setResumenFallo(true) },
    )
    return () => { vigente = false }
  }, [seVe, intentoResumen])

  useEffect(() => {
    if (!seVe) return
    let vigente = true
    getStatsTrackers().then(lista => {
      if (!vigente) return
      // Ninguno tiene clave: eMuwarez, como sin lista.
      const hay = lista.length ? lista : [EMU]
      setTrackers(hay)
      // The one shown is not on the list (eMuwarez's key is not required either), or it is paused or closed and nobody
      // chose it: the first, which is one in use if there is any.
      setTracker(actual => {
        const same = hay.find(x => x.id === actual.id)
        if (!same || !(chosen.current || same.status === 'active')) return hay[0]
        return same.status === actual.status ? actual : same  // paused or resumed since: its texts change
      })
    }, () => { /* sin lista: solo eMuwarez */ })
    return () => { vigente = false }
  }, [seVe])

  useEffect(() => {
    if (!seVe) return
    let vigente = true
    getEstadisticasCuenta(dias, tracker.id).then(
      r => { if (vigente) setResultado({ dias, tracker, puntos: r.puntos, ritmos: r.ritmos, error: null }) },
      () => { if (vigente) setResultado({ dias, tracker, puntos: null, ritmos: null, error: t('No se pudo cargar la evolución de tu cuenta.') }) },
    )
    return () => { vigente = false }
  }, [seVe, dias, intento, tracker])

  // Al cambiar de rango se queda lo que había (atenuado) hasta que llegan los datos nuevos: si no, los gráficos
  // desaparecen, la página se acorta y el contenido salta. Tras un error o la primera carga no hay nada que conservar.
  const enCurso = resultado !== null && (resultado.dias !== dias || resultado.tracker.id !== tracker.id)
  const sinMostrar = resultado === null || (enCurso && resultado.error !== null)
  // Figures to draw: pace, charts and table (otherwise the error or the empty state goes under the goals).
  const conHistoria = resultado !== null && !sinMostrar && !resultado.error && (resultado.puntos?.length ?? 0) > 0
  const puntos = resultado?.puntos ?? []
  const diasMostrados = resultado?.dias ?? dias
  // Lo que se ve es del tracker de las cifras que hay, no del recién elegido mientras llegan las suyas.
  // Its name comes with them: it may be gone from the list (its key was removed).
  const mostrado = resultado?.tracker ?? tracker
  // The account heading: the tracker being loaded while nothing is shown, otherwise the one of the figures shown.
  const headingTracker = sinMostrar ? tracker : mostrado
  // Sin hover (una pantalla táctil) el gráfico se lee con el dedo, no con el ratón.
  const [tactil] = useState(() => window.matchMedia?.('(hover: none)').matches ?? false)

  // The goals are your eMuwarez account's, but their slot above the charts stays on every tracker, so switching
  // tracker never moves the charts: on another one it holds a one-line note, as tall as the goals panel was last
  // drawn. Their read lives here, not in the panel, so coming back to eMuwarez paints them with its figures.
  const goals = useAccountGoals(seVe)
  const goalsSlot = useRef<HTMLDivElement>(null)
  const [goalsHeight, setGoalsHeight] = useState(0)
  // After every paint, on purpose: the panel's height follows its figures. It only stores a different height, so it settles.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useLayoutEffect(() => {
    const el = goalsSlot.current
    // Only the eMuwarez panel at rest counts: not its editor, not the note, not the shell before the first read.
    if (el?.dataset.goals !== 'emu' || !goals.data || el.querySelector('form')) return
    const h = el.offsetHeight
    if (h && h !== goalsHeight) setGoalsHeight(h)
  })
  // Another width (the window, or the sidebar folding) redraws the panel at another height: the old measurement no
  // longer holds until it is taken again, so the note goes without it meanwhile.
  useEffect(() => {
    const el = goalsSlot.current
    if (!el || typeof ResizeObserver === 'undefined') return
    let width = el.offsetWidth
    const observer = new ResizeObserver(() => {
      // Hidden while loading it measures 0: that is no new width.
      if (el.offsetWidth && el.offsetWidth !== width) { width = el.offsetWidth; setGoalsHeight(0) }
    })
    observer.observe(el)
    return () => observer.disconnect()
  }, [])
  const reserved: CSSProperties | undefined = goalsHeight ? { minHeight: goalsHeight } : undefined
  // The panel stays mounted on every tracker (hidden on another one), so goals being edited keep their draft when
  // the user looks at another tracker and comes back.
  const onEmu = mostrado.id === 'emu'
  const goalsSlotFor = (ultimo: PuntoCuenta | undefined, ritmos: RitmosCuenta | null) => (
    <div className="est-goals-slot" ref={goalsSlot} data-goals={onEmu ? 'emu' : undefined}
      style={onEmu && goals.data ? undefined : reserved}>
      <div hidden={!onEmu}>
        <ObjetivosCuenta visible={seVe} ultimo={ultimo} ritmos={ritmos} goals={goals} />
      </div>
      {!onEmu && (
        <section className="est-objetivos est-goals-note" aria-labelledby="est-goals-note-title">
          <div className="est-objetivos-cab">
            <h3 className="est-grupo-titulo" id="est-goals-note-title">{t('Objetivos')}</h3>
          </div>
          <p className="est-nota">{t('Los objetivos son de tu cuenta de eMuwarez.')}</p>
        </section>
      )}
    </div>
  )

  return (
    <div className="est-pagina" data-tour="stats-content">
      <div className="page-header">
        <div>
          <h1 className="page-title">{t('Estadísticas')}</h1>
          <div className="page-subtitle">{t('Cómo evoluciona tu cuenta en cada tracker, con una instantánea al día que se guarda sola al leer tu perfil; debajo, las cifras de tu biblioteca y tus peticiones.')}</div>
        </div>
      </div>

      {/* The tracker and the range only change the account below, so they sit right above it, in every state. */}
      <div className="est-toolbar">
        {trackers.length > 1 && (
          <div className="segmented segmented-text" role="group" aria-label={t('Tracker de la evolución')}>
            {trackers.map(x => (
              <button key={x.id} type="button" className="segmented-option" aria-pressed={x.id === tracker.id} onClick={() => { chosen.current = true; setTracker(x) }}>
                {x.status === 'closed' ? t('{name} (cerrado)', { name: x.nombre })
                  : x.status === 'paused' ? t('{name} (en pausa)', { name: x.nombre }) : x.nombre}
              </button>
            ))}
          </div>
        )}
        <div className="segmented segmented-text est-rangos" role="group" aria-label={t('Rango de días')}>
          {RANGOS.map(r => (
            <button key={r} type="button" className="segmented-option" aria-pressed={r === dias} onClick={() => setDias(r)}>
              {t('{n} días', { n: r })}
            </button>
          ))}
        </div>
      </div>

      {/* The account, in one order in every state: its name, its pace, the goals, then its history (or why there is
          none). The heading names the tracker the figures below belong to, also while loading or after an error. */}
      <section className="est-account" aria-labelledby="est-account-heading">
        <h2 className="est-grupo-titulo est-account-title" id="est-account-heading">
          {t('Tu cuenta en {name}', { name: headingTracker.nombre })}
        </h2>
        {sinMostrar && <LoadingState label={t('Cargando estadísticas…')} />}
        {/* One tree in every state, with the goals slot always at the same place in it: switching tracker (to one with
            history, none or an error) or reloading never unmounts the goals panel, so a draft being edited survives. */}
        <div className={enCurso && !sinMostrar ? 'est-cargando' : undefined} aria-busy={enCurso && !sinMostrar} hidden={sinMostrar}>
          {conHistoria && resultado.ritmos && <TarjetasDeRitmo puntos={puntos} ritmos={resultado.ritmos} nombre={mostrado.nombre} />}
          {/* H&Rs hardly ever change and are usually 0: a warning when there are some, not a chart. */}
          {conHistoria && mostrado.status !== 'closed' && (puntos[puntos.length - 1]?.hit_and_runs ?? 0) > 0 && (
            <p className="est-nota est-aviso" role="status">
              <IconoAviso /> {t('Tienes {n} H&R en {name}: siembra esos torrents hasta cumplir el tiempo mínimo antes de que se acumulen.', { n: formatNumero(puntos[puntos.length - 1].hit_and_runs!), name: mostrado.nombre })}
            </p>
          )}
          {/* The goals right under the pace, which says when you reach them. With no snapshots they can be set anyway
              (the sign-up date, the targets): progress comes with them. */}
          {goalsSlotFor(conHistoria ? puntos[puntos.length - 1] : undefined, conHistoria ? resultado.ritmos : null)}
        {sinMostrar ? null : !conHistoria ? (
          <>
            <div className="est-history-head">
              <h3 className="est-grupo-titulo">{t('Evolución')}</h3>
            </div>
            {resultado.error ? (
              <ErrorState message={resultado.error} onRetry={() => { setResultado(null); setIntento(n => n + 1) }} />
            ) : (
              <EmptyState
                title={t('Todavía no hay datos')}
                body={headingTracker.status === 'closed'
                  ? t('{name} ha cerrado y no se llegó a guardar ninguna instantánea de tu cuenta.', { name: headingTracker.nombre })
                  : headingTracker.status === 'paused'
                    ? t('{name} está en pausa y aún no se había guardado ninguna instantánea de tu cuenta.', { name: headingTracker.nombre })
                    : t('Se empieza a guardar hoy: la primera instantánea sale en cuanto la tarea «Leer tu cuenta» lea tu perfil de {name} (hace falta su API key en Configuración).', { name: headingTracker.nombre })}
              />
            )}
          </>
        ) : (
          <>
            {/* The history: its heading and the snapshot note share one line. */}
            <div className="est-history-head">
              <h3 className="est-grupo-titulo">{t('Evolución')}</h3>
              {mostrado.status !== 'active' ? (
                <p className="est-nota">{t('Ya no se lee: la última instantánea es del {date}.', { date: formatDia(puntos[puntos.length - 1].dia) })}</p>
              ) : puntos.length === 1 ? (
                <p className="est-nota" role="status">{t('Solo hay un día guardado: la línea aparecerá a partir de mañana.')}</p>
              ) : (
                <p className="est-nota">
                  {t('{n} de los últimos {days} días tienen instantánea. {hint}', {
                    n: puntos.length, days: diasMostrados,
                    hint: tactil
                      ? t('Toca o desliza el dedo por un gráfico para ver cada día.')
                      : t('Pasa el ratón por un gráfico, o enfócalo y usa las flechas, para ver cada día.'),
                  })}
                </p>
              )}
            </div>
            <div className="est-rejilla-graficos">
              <GraficoLinea titulo={t('Subido y bajado')} formato={bytes} ancho
                series={[
                  { nombre: t('Subido'), clase: 'est-serie-subido', puntos: serie(puntos, 'subido_bytes') },
                  { nombre: t('Bajado'), clase: 'est-serie-bajado', puntos: serie(puntos, 'bajado_bytes') },
                ]} />
              <GraficoLinea titulo={t('Ratio')} formato={ratio}
                series={[{ nombre: t('Ratio'), clase: 'est-serie-ratio', puntos: serie(puntos, 'ratio') }]} />
              <GraficoLinea titulo={t('Bonus')} formato={entero}
                series={[{ nombre: t('Bonus'), clase: 'est-serie-bonus', puntos: serie(puntos, 'bonus') }]} />
              <GraficoLinea titulo={t('Buffer')} formato={bytes}
                series={[{ nombre: t('Buffer'), clase: 'est-serie-buffer', puntos: serie(puntos, 'buffer_bytes') }]} />
              <GraficoLinea titulo={t('Seeding y leeching')} formato={entero}
                series={[
                  { nombre: t('Seeding'), clase: 'est-serie-seeding', puntos: serie(puntos, 'seeding') },
                  { nombre: t('Leeching'), clase: 'est-serie-leeching', puntos: serie(puntos, 'leeching') },
                ]} />
            </div>

            <details className="est-tabla">
              <summary>{puntos.length === 1 ? t('Ver los datos en una tabla ({n} día)', { n: 1 }) : t('Ver los datos en una tabla ({n} días)', { n: puntos.length })}</summary>
              {/* Con 365 filas la tabla se desplaza por dentro; con el foco en ella, se recorre con las flechas. */}
              <div className="est-tabla-marco" tabIndex={0} role="region" aria-label={t('Tabla de instantáneas diarias')}>
              <table className="data-table">
                <caption className="solo-lector">{t('Instantáneas diarias de tu cuenta, de la más reciente a la más antigua')}</caption>
                <thead>
                  <tr>
                    <th scope="col">{t('Día')}</th><th scope="col">{t('Ratio')}</th><th scope="col">{t('Subido')}</th>
                    <th scope="col">{t('Bajado')}</th><th scope="col">{t('Bonus')}</th><th scope="col">{t('Buffer')}</th>
                    <th scope="col">{t('Seeding')}</th><th scope="col">{t('Leeching')}</th><th scope="col">{t('H&R')}</th>
                    <th scope="col">{t('Grupo')}</th>
                  </tr>
                </thead>
                <tbody>
                  {[...puntos].reverse().map(p => (
                    <tr key={p.dia}>
                      <th scope="row">{formatDia(p.dia)}</th>
                      <td>{celda(p.ratio, ratio)}</td>
                      <td>{celda(p.subido_bytes, bytes)}</td>
                      <td>{celda(p.bajado_bytes, bytes)}</td>
                      <td>{celda(p.bonus, entero)}</td>
                      <td>{celda(p.buffer_bytes, bytes)}</td>
                      <td>{celda(p.seeding, entero)}</td>
                      <td>{celda(p.leeching, entero)}</td>
                      <td>{celda(p.hit_and_runs, entero)}</td>
                      <td>{p.grupo ?? SIN_DATO}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              </div>
            </details>
          </>
        )}
        </div>
      </section>

      {/* The library and request counts don't depend on the tracker or the range: a compact secondary block below
          the account. They are there from the start (with «—» until the figures arrive), so nothing jumps. */}
      <section className="est-figures" aria-labelledby="est-figures-group">
        <div className="est-figures-head">
          <h2 className="est-grupo-titulo" id="est-figures-group">{t('Tu biblioteca y tus peticiones')}</h2>
          <span className="est-figures-scope">{t('No cambian con el tracker ni con el rango.')}</span>
        </div>
        {resumenFallo && (
          <p className="est-nota est-aviso" role="status">
            {resumen ? t('No se pudieron cargar las cifras de la biblioteca y las peticiones; se enseñan las de la última vez.') : t('No se pudieron cargar las cifras de la biblioteca y las peticiones.')}{' '}
            <button type="button" className="btn btn-ghost btn-sm" onClick={() => setIntentoResumen(n => n + 1)}>{t('Reintentar')}</button>
          </p>
        )}
        <TarjetasDelPanel resumen={resumen} />
      </section>

      {trackers.map(x => <MisSubidasEmu key={x.id} visible={seVe} tracker={x} />)}
    </div>
  )
}
