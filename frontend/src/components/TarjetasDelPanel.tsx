import type { DashboardSummaryResponse } from '../types/api'
import { StatCard } from './StatCard'
import { ServiceLabel } from './ServiceIcon'
import { IconoPelicula, IconoSerie } from './Iconos'
import { formatNumero, SIN_DATO } from '../utils/format'
import { t } from '../i18n'

// Iconos grandes de las tarjetas, uno por cifra (el `icon` de StatCard solo se pinta dentro del HUD).
export function svgIcon(d: React.ReactNode) {
  // strokeLinecap="round" es lo que hace que el "M12 17h.01" de ICON_MISSING (la forma estándar de dibujar
  // el punto de la exclamación) salga como un punto y no desaparezca: con el "butt" por defecto un
  // trazo de longitud casi cero no pinta nada.
  return <svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round">{d}</svg>
}
export const ICON_LIBRARY = svgIcon(<><ellipse cx="12" cy="5" rx="8" ry="3" /><path d="M4 5v6c0 1.7 3.6 3 8 3s8-1.3 8-3V5" /><path d="M4 11v6c0 1.7 3.6 3 8 3s8-1.3 8-3v-6" /></>)
export const ICON_AVAILABLE = svgIcon(<><path d="M21 15V6a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v9" /><path d="M2 15h20l-2 5H4l-2-5z" /></>)
const ICON_MISSING = svgIcon(<><path d="M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z" /><path d="M12 9v4M12 17h.01" /></>)
export const ICON_UNIQUE = svgIcon(<><path d="M12 3v3M12 18v3M3 12h3M18 12h3M5.6 5.6l2.1 2.1M16.3 16.3l2.1 2.1M18.4 5.6l-2.1 2.1M7.7 16.3l-2.1 2.1" /><circle cx="12" cy="12" r="3.2" /></>)
export const ICON_UPLOADS = svgIcon(<path d="M12 19V5M5 12l7-7 7 7" />)
export const ICON_REQUESTS = svgIcon(<><rect x="9" y="3" width="6" height="4" rx="1" /><path d="M9 12h6M9 16h4" /></>)
const ICON_COMPATIBLE = svgIcon(<><circle cx="12" cy="12" r="9" /><path d="M8.5 12.3l2.3 2.3 4.7-4.7" /></>)
const ICON_PARTIAL = svgIcon(<><circle cx="12" cy="12" r="9" /><path d="M12 3a9 9 0 0 1 0 18z" fill="currentColor" stroke="none" /></>)
const ICON_RECLAIMED = svgIcon(<><path d="M5 21V4" /><path d="M5 4h13l-3.2 4.2L18 12.5H5" /></>)
const ICON_MINE = svgIcon(<><path d="M22 2 11 13" /><path d="M22 2 15 22l-4-9-9-4 20-7z" /></>)

// Explicaciones que comparten estas tarjetas y la franja del Panel.
export const EXPLICACION = {
  available: t('Contenido cuyo archivo está presente en disco, listo para comparar o subir.'),
  unique: t('Contenido disponible que aún no está en eMuwarez: las películas, las temporadas completas de series o documentales y sus capítulos. Son tus oportunidades de subida.'),
  requests: t('Total de peticiones activas descargadas de tus trackers.'),
  uploads: t('Número de subidas que has completado con Uploadrr.'),
}

// Las diez tarjetas que antes llenaban el pie del Panel. Las que también salen en la franja del Panel llevan su mismo
// nombre. El color de estado (disponible, faltante, compatible, parcial) va en el icono, no en la cifra.
// Sin resumen (aún no ha llegado, o falló) se pintan igual, con «—»: así el hueco ya está reservado y la página no salta
// cuando llegan las cifras.
// In Estadísticas they are two compact lists side by side (library, requests): one row per figure, not a tile each.
export function TarjetasDelPanel({ resumen }: { resumen: DashboardSummaryResponse | null }) {
  const s: Partial<DashboardSummaryResponse> = resumen ?? {}
  const n = (v: number | null | undefined) => (resumen ? formatNumero(v ?? 0) : SIN_DATO)
  return (
    <div className="est-figures-panels">
      <div className="est-figures-panel">
        <h3 className="est-figures-title" id="est-grupo-biblioteca">{t('Tu biblioteca')}</h3>
        <div className="est-figures-list" role="group" aria-labelledby="est-grupo-biblioteca">
          <StatCard
            icon={ICON_LIBRARY}
            label={t('En biblioteca')}
            value={n(s.library_total)}
            info={t('Total de películas y episodios importados desde tus instancias de Radarr y Sonarr.')}
          >
            <div className="panel-sub-lista panel-sub-scroll">
              <div className="stat-card-sub-row">
                <ServiceLabel type="radarr" label={t('Radarr: {n}', { n: n(s.radarr_items) })} size={13} />
              </div>
              <div className="stat-card-sub-row">
                <ServiceLabel type="sonarr" label={t('Sonarr: {n}', { n: n(s.sonarr_items) })} size={13} />
              </div>
            </div>
          </StatCard>

          <StatCard
            icon={ICON_AVAILABLE}
            label={t('En disco')}
            value={n(s.available)}
            accentColor="var(--color-available)"
            info={EXPLICACION.available}
          />

          <StatCard
            icon={ICON_MISSING}
            label={t('Faltantes')}
            value={n(s.missing)}
            accentColor="var(--color-missing)"
            info={t('Contenido que Radarr/Sonarr conocen pero cuyo archivo aún no está en disco (falta, en cola o con error).')}
          />

          <StatCard
            icon={ICON_UNIQUE}
            label={t('Únicos sin subir')}
            value={n(s.unique_content)}
            info={EXPLICACION.unique}
          >
            <div className="panel-sub-lista">
              <div className="stat-card-sub-row"><IconoPelicula /> <span>{t('{n} películas', { n: n(s.unique_movies) })}</span></div>
              {/* Cada cifra con su palabra: si no cabe, salta la línea entre las dos y no entre el número y «temporadas». */}
              <div className="stat-card-sub-row">
                <IconoSerie />
                <span>
                  <span className="stat-card-sub-cifra">{t('{n} temporadas,', { n: n(s.unique_seasons) })}</span>{' '}
                  <span className="stat-card-sub-cifra">{t('{n} capítulos', { n: n(s.unique_episodes) })}</span>
                </span>
              </div>
            </div>
          </StatCard>

          <StatCard
            icon={ICON_UPLOADS}
            label={t('Tus subidas')}
            value={n(s.uploads_completed)}
            info={EXPLICACION.uploads}
          />
        </div>
      </div>

      <div className="est-figures-panel">
        <h3 className="est-figures-title" id="est-grupo-peticiones">{t('Peticiones')}</h3>
        <div className="est-figures-list" role="group" aria-labelledby="est-grupo-peticiones">
          <StatCard
            icon={ICON_REQUESTS}
            label={t('Peticiones abiertas')}
            value={n(s.requests_total)}
            info={EXPLICACION.requests}
          />
          <StatCard
            icon={ICON_COMPATIBLE}
            label={t('Peticiones compatibles')}
            value={n(s.requests_compatible)}
            accentColor="var(--color-available)"
            info={t('Peticiones cuya mejor coincidencia en tu biblioteca cumple resolución y source: quizás puedas cubrirlas.')}
          />
          <StatCard
            icon={ICON_PARTIAL}
            label={t('Peticiones parciales')}
            value={n(s.requests_partial)}
            accentColor="var(--color-warning)"
            info={t('Peticiones cuya mejor coincidencia cumple solo parte de lo pedido (resolución o source, pero no ambos).')}
          />
          <StatCard
            icon={ICON_RECLAIMED}
            label={t('Peticiones reclamadas')}
            value={n(s.requests_reclaimed)}
            info={t('Peticiones ya Reclamadas en su tracker, tuyas y de otros: es el total. En Peticiones, cada una dice si la reclamaste tú, la reclamó otro usuario o el tracker no indica quién.')}
          />
          <StatCard
            icon={ICON_MINE}
            label={t('Mis peticiones')}
            value={n(s.requests_mine)}
            info={t('Peticiones creadas por tu propio usuario en cada tracker.')}
          />
        </div>
      </div>
    </div>
  )
}
