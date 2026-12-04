import type { UploadJob } from '../../types/api'
import { lineaDeTiempo } from '../../utils/lineaDeTiempo'
import { formatSecondsHM } from '../../utils/uploadStatus'
import { t } from '../../i18n'

// Cuánto tardó cada fase de una subida terminada: barra proporcional al total y el tiempo en texto (no depende del color).
// Una fase sin marcas de tiempo enseña solo su estado; sin fases no sale (el total ya está en la tarjeta del resultado).
export function DondeSeFueElTiempo({ job }: { job: UploadJob }) {
  const { tramos, totalSegundos } = lineaDeTiempo(job)
  if (tramos.length === 0) return null
  const mayor = tramos.reduce<number | null>((m, x) => (x.segundos != null && x.segundos > 0 && (m == null || x.segundos > m) ? x.segundos : m), null)
  return (
    <section className="dsub-panel dsub-tiempo" aria-labelledby="dsub-tiempo-titulo">
      <h2 id="dsub-tiempo-titulo" className="dsub-panel-titulo">
        {t('Dónde se fue el tiempo')}
        {totalSegundos != null && <span className="dsub-tiempo-total">{t('Total')} <strong>{formatSecondsHM(totalSegundos)}</strong></span>}
      </h2>
      <div className="detail-card dsub-caja">
        <ol className="dsub-tramos">
          {tramos.map(x => (
            <li key={x.clave} className={x.segundos != null && x.segundos === mayor ? 'dsub-tramo dsub-tramo-mayor' : 'dsub-tramo'}>
              <span className="dsub-tramo-nombre">{x.nombre}</span>
              <span className="dsub-tramo-pista" aria-hidden="true">
                {x.fraccion > 0 && <span className="dsub-tramo-barra" style={{ width: `${Math.max(x.fraccion * 100, 0.6)}%` }} />}
              </span>
              <span className="dsub-tramo-valor">{x.segundos != null ? formatSecondsHM(x.segundos) : x.estado}</span>
            </li>
          ))}
        </ol>
      </div>
    </section>
  )
}
