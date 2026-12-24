import { useEffect, useMemo, useState } from 'react'
import { getMisSubidas, type StatsTracker } from '../api/estadisticas'
import type { MiTorrent, MisTorrents } from '../types/api'
import { formatDate, formatNumero, SIN_DATO, timeAgo } from '../utils/format'
import { StatCard } from './StatCard'
import { t } from '../i18n'

const ORDENES = {
  completados: { texto: t('Más completadas'), comparar: (a: MiTorrent, b: MiTorrent) => (b.completados ?? 0) - (a.completados ?? 0) },
  semana: { texto: t('Más completadas esta semana'), comparar: (a: MiTorrent, b: MiTorrent) => (b.completados_semana ?? -1) - (a.completados_semana ?? -1) },
  seeders: { texto: t('Menos seeders'), comparar: (a: MiTorrent, b: MiTorrent) => (a.seeders ?? 0) - (b.seeders ?? 0) },
  recientes: { texto: t('Más recientes'), comparar: (a: MiTorrent, b: MiTorrent) => (b.subido_at ?? '').localeCompare(a.subido_at ?? '') },
} as const
type Orden = keyof typeof ORDENES

const cifra = (n: number | null) => (n === null ? SIN_DATO : formatNumero(n))

const EMU: StatsTracker = { id: 'emu', nombre: 'eMuwarez', status: 'active' }

// Tus subidas en `tracker` (eMuwarez sin él): lo que guardó la última lectura (la tarea «Leer tus subidas»,
// cada 6 horas). Se pide cada vez que se entra en Estadísticas (`visible`); no llama al tracker.
export function MisSubidasEmu({ visible, tracker = EMU }: { visible: boolean; tracker?: StatsTracker }) {
  const nombre = tracker.nombre
  const titulo = tracker.id === 'emu' ? 'est-grupo-mis-subidas' : `est-grupo-mis-subidas-${tracker.id}`
  const [datos, setDatos] = useState<MisTorrents | null>(null)
  const [fallo, setFallo] = useState(false)
  const [orden, setOrden] = useState<Orden>('completados')
  const [intento, setIntento] = useState(0)

  useEffect(() => {
    if (!visible) return
    let vigente = true
    getMisSubidas(tracker.id).then(d => { if (vigente) { setDatos(d); setFallo(false) } }, () => { if (vigente) setFallo(true) })
    return () => { vigente = false }
  }, [visible, intento, tracker.id])

  const filas = useMemo(() => (datos ? [...datos.torrents].sort(ORDENES[orden].comparar) : []), [datos, orden])

  const aviso = fallo && (
    <p className="est-nota est-aviso" role="status">
      {datos ? t('No se pudieron cargar tus subidas en {name}; se enseñan las de la última vez.', { name: nombre }) : t('No se pudieron cargar tus subidas en {name}.', { name: nombre })}{' '}
      <button type="button" className="btn btn-ghost btn-sm" onClick={() => setIntento(n => n + 1)}>{t('Reintentar')}</button>
    </p>
  )
  if (!datos) return aviso || null
  const tot = datos.totales
  return (
    <section aria-labelledby={titulo}>
      <h2 className="est-grupo-titulo" id={titulo}>{t('Tus subidas en {name}', { name: nombre })}</h2>
      {aviso}
      {datos.leido_at === null ? (
        <p className="est-nota">{tracker.status === 'closed' ? t('No se llegaron a leer antes de que {name} cerrara.', { name: nombre })
          : tracker.status === 'paused' ? t('Aún no se han leído: {name} está en pausa.', { name: nombre })
            : t('Aún no se han leído: lo hace la tarea «Leer tus subidas», y en Tareas se puede ejecutar ahora.')}</p>
      ) : (
        <>
          <div className="stat-cards-row" role="group" aria-label={t('Totales de tus subidas en {name}', { name: nombre })}>
            <StatCard label={t('Subidas')} value={formatNumero(tot.subidas)} />
            <StatCard label={t('Completadas')} value={formatNumero(tot.completados)} info={t('Veces que alguien ha terminado de bajar alguna de tus subidas.')} />
            <StatCard label={t('Completadas esta semana')} value={cifra(tot.completados_semana)}
              info={t('En los 7 días anteriores a la última lectura. Sale a partir de una semana de lecturas: antes, solo cuentan las subidas de esa semana.')} />
            <StatCard label={t('Seeders')} value={formatNumero(tot.seeders)} info={t('La suma de los seeders de todas tus subidas.')} />
            <StatCard label={t('Sin seeders')} value={formatNumero(tot.sin_seeders)} accentColor={tot.sin_seeders ? 'var(--color-warning)' : undefined}
              info={t('Subidas que nadie siembra ahora mismo: si las tienes, vuelve a sembrarlas.')} />
          </div>
          <div className="est-subidas-cab">
            <p className="est-nota">
              {t('Leídas {time}. Las subidas anónimas no salen: {name} no las da al buscar por usuario.', { time: timeAgo(datos.leido_at), name: nombre })}
            </p>
            <select className="form-input form-select est-subidas-orden" aria-label={t('Orden de tus subidas')} value={orden}
              onChange={e => setOrden(e.target.value as Orden)}>
              {Object.entries(ORDENES).map(([valor, o]) => <option key={valor} value={valor}>{o.texto}</option>)}
            </select>
          </div>
          {filas.length === 0 ? (
            <p className="est-nota">{t('No hay ninguna subida tuya en {name} que no sea anónima.', { name: nombre })}</p>
          ) : (
            <div className="est-tabla est-tabla-marco" tabIndex={0} role="region" aria-label={t('Tus subidas en {name}', { name: nombre })}>
              <table className="data-table">
                <thead>
                  <tr>
                    <th scope="col">{t('Torrent')}</th><th scope="col">{t('Seeders')}</th><th scope="col">{t('Leechers')}</th>
                    <th scope="col">{t('Completadas')}</th><th scope="col">{t('Esta semana')}</th><th scope="col">{t('Subido')}</th>
                  </tr>
                </thead>
                <tbody>
                  {filas.map(f => (
                    <tr key={f.torrent_id}>
                      <th scope="row">
                        {/* A closed tracker's address may be someone else's by now. */}
                        {tracker.status === 'closed' ? f.nombre
                          : <a href={`${datos.url}/torrents/${f.torrent_id}`} target="_blank" rel="noreferrer">{f.nombre}</a>}
                      </th>
                      <td className={f.seeders === 0 ? 'est-sin-seeders' : undefined}>{cifra(f.seeders)}</td>
                      <td>{cifra(f.leechers)}</td>
                      <td>{cifra(f.completados)}</td>
                      <td>{cifra(f.completados_semana)}</td>
                      <td>{formatDate(f.subido_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}
    </section>
  )
}
