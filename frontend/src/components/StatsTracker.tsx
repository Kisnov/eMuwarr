import { useCallback, useEffect, useRef, useState } from 'react'
import { getTrackerStats, type TrackerStats } from '../api/trackerStats'
import type { UploadJob } from '../types/api'
import { formatDateTimeSeconds, formatNumero } from '../utils/format'
import { t } from '../i18n'

// Solo la subida completada que llegó a su tracker tiene ficha (`result_url`) de la que pedir sus contadores.
const tieneFicha = (job: UploadJob) => job.status === 'completed' && /\/torrents\/\d+/.test(job.result_url ?? '')

// El bloque «En <tracker>» del detalle de una subida: seeders, leechers y veces completado. Se pide al entrar y con
// «Actualizar», nunca por reloj: la clave de eMuwarez se comparte con Sonarr, Radarr y otras aplicaciones.
export function StatsTrackerBloque({ job }: { job: UploadJob }) {
  const aplica = tieneFicha(job)
  const nombre = job.tracker_nombre ?? 'eMuwarez'
  const [datos, setDatos] = useState<TrackerStats | null>(null)
  const [cargando, setCargando] = useState(false)
  const ultima = useRef(0)
  const vivo = useRef(true)

  const cargar = useCallback((forzar = false) => {
    if (job.id == null) return
    const n = ++ultima.current
    setCargando(true)
    getTrackerStats(job.id, forzar)
      .then(d => { if (vivo.current && n === ultima.current) setDatos(d) })
      .catch(() => { if (vivo.current && n === ultima.current) setDatos(null) })
      .finally(() => { if (vivo.current && n === ultima.current) setCargando(false) })
  }, [job.id])

  useEffect(() => {
    vivo.current = true
    if (aplica) cargar()
    return () => { vivo.current = false }
  }, [aplica, cargar])

  if (!aplica) return null
  const sinDatos = !datos || !datos.disponible
  return (
    <div className="dsub-panel" data-testid="stats-tracker">
      <h2 className="dsub-panel-titulo">
        {t('En {name}', { name: nombre })}
        {cargando && <span className="spinner dsub-spinner-13" />}
      </h2>
      <div className="detail-card dsub-caja seeding-caja">
        {sinDatos ? (
          <div className="seeding-sin-datos">
            <strong>{datos?.pendiente_moderacion ? t('Pendiente de moderación') : t('Sin datos de {name}', { name: nombre })}</strong>
            <span className="sub-muted sub-t12">
              {datos?.mensaje ?? (cargando ? t('Consultando…') : t('No se pudo consultar. Esto no afecta a la subida.'))}
            </span>
          </div>
        ) : (
          <dl className="seeding-datos">
            <div><dt>{t('Seeders')}</dt><dd>{formatNumero(datos.seeders)}</dd></div>
            <div><dt>{t('Leechers')}</dt><dd>{formatNumero(datos.leechers)}</dd></div>
            <div><dt>{t('Completado')}</dt><dd>{datos.completadas === 1 ? t('{n} vez', { n: formatNumero(datos.completadas) }) : t('{n} veces', { n: formatNumero(datos.completadas) })}</dd></div>
            {datos.freeleech && <div><dt>Freeleech</dt><dd>{datos.freeleech}</dd></div>}
            {datos.doble_subida && <div><dt>{t('Subida')}</dt><dd>{t('Doble')}</dd></div>}
          </dl>
        )}
        <div className="seeding-pie">
          <span className="sub-muted sub-t11">
            {datos?.actualizado ? t('Leído {date}', { date: formatDateTimeSeconds(datos.actualizado) }) : ''}
          </span>
          <button type="button" className="btn btn-secondary btn-sm" disabled={cargando} onClick={() => cargar(true)}>
            {t('Actualizar')}
          </button>
        </div>
      </div>
    </div>
  )
}
