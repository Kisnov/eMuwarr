import { t } from '../../i18n'
import { formatNumero } from '../../utils/format'
import { MAX_ELEMENTOS_LOTE } from '../../utils/lote'

/**
 * El pie de la selección para «Subir por lotes»: cuántas hay marcadas (y cuántas de ellas no se ven con el filtro
 * de ahora), «Subir por lotes» y «Limpiar». Va en el flujo de la página, no fija: una barra fija taparía el pie
 * de la barra lateral, y el body tiene zoom (utils/uiScale). El Panel la pone al pie de «Listo para subir» con su
 * propio texto («Subir seleccionadas (N)»).
 */
export function BarraLote({
  total, ocultas = 0, onSubir, onLimpiar, vacia = t('Marca las películas, series o temporadas que quieras subir juntas'),
  textoSubir = t('Subir por lotes'), className,
}: {
  total: number
  ocultas?: number
  onSubir: () => void
  onLimpiar: () => void
  // Lo que dice sin nada marcado.
  vacia?: string
  textoSubir?: string
  className?: string
}) {
  return (
    <div className={className ? `lote-barra ${className}` : 'lote-barra'} role="region" aria-label={t('Selección para subir por lotes')}>
      <span className="lote-barra-cuenta" role="status">
        {total === 0
          ? vacia
          : total === 1 ? t('{n} seleccionada', { n: formatNumero(total) }) : t('{n} seleccionadas', { n: formatNumero(total) })}
        {ocultas > 0 && <span className="text-muted"> {ocultas === 1 ? t('({n} oculta por el filtro)', { n: formatNumero(ocultas) }) : t('({n} ocultas por el filtro)', { n: formatNumero(ocultas) })}</span>}
        {total >= MAX_ELEMENTOS_LOTE && <span className="lote-aviso"> {t('· tope de {max} por lote', { max: MAX_ELEMENTOS_LOTE })}</span>}
      </span>
      <div className="lote-barra-botones">
        <button type="button" className="btn btn-primary btn-sm" onClick={onSubir} disabled={total === 0}>
          {textoSubir}
        </button>
        <button type="button" className="btn btn-secondary btn-sm" onClick={onLimpiar} disabled={total === 0}>
          {t('Limpiar')}
        </button>
      </div>
    </div>
  )
}
