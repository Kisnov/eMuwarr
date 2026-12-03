import type { DashboardSummaryResponse } from '../../types/api'
import { StatCard } from '../StatCard'
import { formatNumero } from '../../utils/format'
import { t } from '../../i18n'
import { ICON_LIBRARY, ICON_AVAILABLE, ICON_UNIQUE, ICON_REQUESTS, ICON_UPLOADS, EXPLICACION } from '../TarjetasDelPanel'

// La franja de cinco cifras del Panel: las tarjetas de siempre, en una fila, y cada una lleva a su sección. El resto de
// cifras están arriba de Estadísticas.
export function Franja({ resumen: s, onIr }: { resumen: DashboardSummaryResponse; onIr: (seccion: string) => void }) {
  const a = (seccion: string) => ({ href: `/${seccion}`, onIr: () => onIr(seccion) })
  return (
    <div className="panel-franja" role="group" aria-label={t('Cifras de la biblioteca y de las peticiones')} data-tour="dashboard-stats">
      <StatCard
        icon={ICON_LIBRARY}
        label={t('En biblioteca')}
        value={s.library_total}
        info={<>{t('Películas y episodios importados desde tus instancias de Radarr y Sonarr.')}<br />{t('Radarr: {radarr} · Sonarr: {sonarr}', { radarr: formatNumero(s.radarr_items), sonarr: formatNumero(s.sonarr_items) })}</>}
        {...a('library')}
      />
      <StatCard icon={ICON_AVAILABLE} label={t('En disco')} value={s.available} accentColor="var(--color-available)" info={EXPLICACION.available} {...a('library')} />
      <StatCard icon={ICON_UNIQUE} label={t('Únicos sin subir')} value={s.unique_content ?? 0} info={EXPLICACION.unique} {...a('library')} />
      <StatCard icon={ICON_REQUESTS} label={t('Peticiones abiertas')} value={s.requests_total ?? 0} info={EXPLICACION.requests} {...a('requests')} />
      <StatCard icon={ICON_UPLOADS} label={t('Tus subidas')} value={s.uploads_completed ?? 0} info={EXPLICACION.uploads} {...a('uploads')} />
    </div>
  )
}
