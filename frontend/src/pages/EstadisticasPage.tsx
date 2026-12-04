import { useEffect, useState } from 'react'
import { getDashboardSummary } from '../api/dashboard'
import { getEstadisticasCuenta } from '../api/estadisticas'
import { fetchTrackersParaSubir, type TrackerParaSubir } from '../api/uploads'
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

// Tu cuenta ahora y lo que crece: grupo, ritmos de la última semana y adónde va el ratio.
function TarjetasDeRitmo({ puntos, ritmos, nombre }: { puntos: PuntoCuenta[]; ritmos: RitmosCuenta; nombre: string }) {
  const ultimo = puntos[puntos.length - 1]
  const proyectado = ratioProyectado(ultimo, ritmos)
  const semana = t('De las lecturas de los últimos {n} días: la mediana de lo que cambia entre una y la siguiente.', { n: ritmos.dias })
  return (
    <>
      <h2 className="est-grupo-titulo" id="est-grupo-ritmo">{t('Tu cuenta, a este ritmo')}</h2>
      <div className="stat-cards-row" role="group" aria-labelledby="est-grupo-ritmo">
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
  dias: number; tracker: string; puntos: PuntoCuenta[] | null; ritmos: RitmosCuenta | null; error: string | null
}

const EMU: TrackerParaSubir = { id: 'emu', nombre: 'eMuwarez' }

// Arriba, las cifras de tu biblioteca y de tus peticiones (las tarjetas que tenía el Panel); debajo, la evolución de
// tu cuenta de eMuwarez: una instantánea al día, que el servidor guarda al leer tu perfil (cada hora, con la tarea
// «Leer tu cuenta»).
// Todo se pide al entrar en la sección y la evolución también al cambiar de rango; no hay sondeo.
export function EstadisticasPage() {
  const seVe = useSeccionVisible()
  const [resumen, setResumen] = useState<DashboardSummaryResponse | null>(null)
  const [dias, setDias] = useState(90)
  const [intento, setIntento] = useState(0)
  const [intentoResumen, setIntentoResumen] = useState(0)
  const [resumenFallo, setResumenFallo] = useState(false)
  const [resultado, setResultado] = useState<Resultado | null>(null)
  // eMuwarez y los demás trackers con clave: con más de uno, se elige de cuál es la evolución.
  const [trackers, setTrackers] = useState<TrackerParaSubir[]>([EMU])
  const [tracker, setTracker] = useState(EMU)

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
    fetchTrackersParaSubir().then(lista => {
      if (!vigente) return
      setTrackers(lista)
      // El elegido ya no tiene clave: vuelve a eMuwarez (sin selector no se podría cambiar).
      setTracker(actual => (lista.some(x => x.id === actual.id) ? actual : EMU))
    }, () => { /* sin lista: solo eMuwarez */ })
    return () => { vigente = false }
  }, [seVe])

  useEffect(() => {
    if (!seVe) return
    let vigente = true
    const idTracker = tracker.id
    getEstadisticasCuenta(dias, idTracker).then(
      r => { if (vigente) setResultado({ dias, tracker: idTracker, puntos: r.puntos, ritmos: r.ritmos, error: null }) },
      () => { if (vigente) setResultado({ dias, tracker: idTracker, puntos: null, ritmos: null, error: t('No se pudo cargar la evolución de tu cuenta.') }) },
    )
    return () => { vigente = false }
  }, [seVe, dias, intento, tracker.id])

  // Al cambiar de rango se queda lo que había (atenuado) hasta que llegan los datos nuevos: si no, los gráficos
  // desaparecen, la página se acorta y el contenido salta. Tras un error o la primera carga no hay nada que conservar.
  const enCurso = resultado !== null && (resultado.dias !== dias || resultado.tracker !== tracker.id)
  const sinMostrar = resultado === null || (enCurso && resultado.error !== null)
  const puntos = resultado?.puntos ?? []
  const diasMostrados = resultado?.dias ?? dias
  // Lo que se ve es del tracker de las cifras que hay, no del recién elegido mientras llegan las suyas.
  const mostrado = trackers.find(x => x.id === resultado?.tracker) ?? tracker
  // Sin hover (una pantalla táctil) el gráfico se lee con el dedo, no con el ratón.
  const [tactil] = useState(() => window.matchMedia?.('(hover: none)').matches ?? false)

  return (
    <div className="est-pagina" data-tour="stats-content">
      <div className="page-header">
        <div>
          <h1 className="page-title">{t('Estadísticas')}</h1>
          <div className="page-subtitle">{t('Tu biblioteca y tus peticiones, y cómo evoluciona tu cuenta de eMuwarez: una instantánea al día, que se guarda sola al leer tu perfil.')}</div>
        </div>
        <div className="est-rangos" role="group" aria-label={t('Rango de días')}>
          {RANGOS.map(r => (
            <button key={r} type="button" className={`btn btn-sm ${r === dias ? 'btn-primary' : 'btn-secondary'}`}
              aria-pressed={r === dias} onClick={() => setDias(r)}>
              {t('{n} días', { n: r })}
            </button>
          ))}
        </div>
        {trackers.length > 1 && (
          <div className="est-rangos" role="group" aria-label={t('Tracker de la evolución')}>
            {trackers.map(x => (
              <button key={x.id} type="button" className={`btn btn-sm ${x.id === tracker.id ? 'btn-primary' : 'btn-secondary'}`}
                aria-pressed={x.id === tracker.id} onClick={() => setTracker(x)}>
                {x.nombre}
              </button>
            ))}
          </div>
        )}
      </div>

      {/* Las tarjetas están desde el principio (con «—» hasta que llegan las cifras): si entraran después, empujarían
          hacia abajo lo que ya se ve. */}
      <TarjetasDelPanel resumen={resumen} />
      {resumenFallo && (
        <p className="est-nota est-aviso" role="status">
          {resumen ? t('No se pudieron cargar las cifras de la biblioteca y las peticiones; se enseñan las de la última vez.') : t('No se pudieron cargar las cifras de la biblioteca y las peticiones.')}{' '}
          <button type="button" className="btn btn-ghost btn-sm" onClick={() => setIntentoResumen(n => n + 1)}>{t('Reintentar')}</button>
        </p>
      )}

      {sinMostrar ? (
        <LoadingState label={t('Cargando estadísticas…')} />
      ) : resultado.error || puntos.length === 0 ? (
        // Sin instantáneas los objetivos se pueden poner igual (la fecha de alta, las metas): el progreso llegará con ellas.
        <>
          {resultado.error ? (
            <ErrorState message={resultado.error} onRetry={() => { setResultado(null); setIntento(n => n + 1) }} />
          ) : (
            <EmptyState
              title={t('Todavía no hay datos')}
              body={t('Se empieza a guardar hoy: la primera instantánea sale en cuanto la tarea «Leer tu cuenta» lea tu perfil de {name} (hace falta su API key en Configuración).', { name: tracker.nombre })}
            />
          )}
          {tracker.id === 'emu' && <ObjetivosCuenta visible={seVe} ultimo={undefined} ritmos={null} />}
        </>
      ) : (
        <div className={enCurso ? 'est-cargando' : undefined} aria-busy={enCurso}>
          {resultado.ritmos && <TarjetasDeRitmo puntos={puntos} ritmos={resultado.ritmos} nombre={mostrado.nombre} />}
          {/* Los objetivos son los de tu cuenta de eMuwarez. */}
          {mostrado.id === 'emu' && <ObjetivosCuenta visible={seVe} ultimo={puntos[puntos.length - 1]} ritmos={resultado.ritmos} />}
          {/* Los H&R casi nunca cambian y lo normal es 0: un aviso cuando hay alguno, no un gráfico. */}
          {(puntos[puntos.length - 1]?.hit_and_runs ?? 0) > 0 && (
            <p className="est-nota est-aviso" role="status">
              <IconoAviso /> {t('Tienes {n} H&R en {name}: siembra esos torrents hasta cumplir el tiempo mínimo antes de que se acumulen.', { n: formatNumero(puntos[puntos.length - 1].hit_and_runs!), name: mostrado.nombre })}
            </p>
          )}
          {puntos.length === 1 ? (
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
        </div>
      )}

      {trackers.map(x => <MisSubidasEmu key={x.id} visible={seVe} tracker={x} />)}
    </div>
  )
}
