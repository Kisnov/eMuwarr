import { useSync, useSyncProgress } from '../context/SyncContext'
import { LogoTracker } from './LogoTracker'
import { AppLogo } from './AppLogo'
import { ServiceIcon } from './ServiceIcon'
import { useTooltip } from './Tooltip'
import { locale, t } from '../i18n'

// "1m 20s" / "45s" for the catalog ETA.
function fmtEta(s: number): string {
  const m = Math.floor(s / 60)
  const sec = Math.round(s % 60)
  return m > 0 ? `${m}m ${sec}s` : `${sec}s`
}

// Rendered inside the topbar's reserved sync row (see Topbar.tsx), so a sync
// started on any tab shows the same live status everywhere without ever
// pushing the page content down — the topbar's height never changes whether
// this is empty or full.
export function SyncProgressBanner() {
  const { requestsSyncing } = useSync()
  const { libProgress, catalogProgress, requestsProgress, message, messageIsError, messageFadingOut } = useSyncProgress()
  const haySincronizacion = Boolean(libProgress || catalogProgress || requestsSyncing || message)
  // The catalog run reads eMuwarez and then every other tracker with a key: the chip names the one being read.
  // `error` is only ever eMuwarez's (another tracker's failure goes to `error_otros`), so it keeps eMuwarez's name.
  const catalogTracker = catalogProgress?.error ? 'emu' : catalogProgress?.tracker || 'emu'
  const catalogNombre = catalogProgress?.error ? 'eMuwarez' : catalogProgress?.tracker_nombre || 'eMuwarez'

  // La región viva existe siempre (una que aparece ya con texto no la anuncia el lector de pantalla): el aviso de fin
  // de sincronización, para quien no ve la cabecera. El progreso en curso no se lee, sería un parte continuo.
  return (
    <>
      <div className="solo-lector" role="status">{message}</div>
      {haySincronizacion && (
        <div className="topbar-sync-row">
          {message && (
            <div aria-hidden="true" className={`sync-toast${messageIsError ? ' sync-toast-error' : ' sync-toast-ok'}${messageFadingOut ? ' sync-toast-fading' : ''}`}>
              {message}
            </div>
          )}

          {libProgress && (
            <SyncChip
              error={libProgress.error}
              icon={(libProgress.instance_type === 'radarr' || libProgress.instance_type === 'sonarr')
                ? <ServiceIcon type={libProgress.instance_type} size={13} /> : null}
              label={t('Biblioteca')}
              detail={libProgress.error ?? [
                libProgress.instance,
                libProgress.total
                  ? `${libProgress.imported.toLocaleString(locale())}/${libProgress.total.toLocaleString(locale())}`
                  : t('{n} elementos', { n: libProgress.imported.toLocaleString(locale()) }),
                libProgress.missing ? t('{n} no disponibles', { n: libProgress.missing.toLocaleString(locale()) }) : null,
              ].filter(Boolean).join('; ')}
              percent={!libProgress.error && libProgress.total ? Math.min(100, Math.round((libProgress.imported / libProgress.total) * 100)) : null}
              bar
            />
          )}

          {catalogProgress && (
            <SyncChip
              error={catalogProgress.error}
              icon={catalogTracker === 'emu'
                ? <ServiceIcon type="emu" size={13} />
                : <LogoTracker tracker={catalogTracker} nombre={catalogNombre} size={14} />}
              label={catalogNombre}
              detail={catalogProgress.error ?? [
                (catalogProgress.trackers_total ?? 1) > 1 ? `${catalogProgress.tracker_n ?? 1}/${catalogProgress.trackers_total}` : null,
                catalogProgress.total_pages
                  ? t('pág. {page}/{total}', { page: catalogProgress.page, total: catalogProgress.total_pages })
                  // Total pages isn't known yet (still waiting on page 1's own
                  // response) — the torrent count is real progress too, and
                  // showing it beats a bar that looks frozen with no text at all.
                  // Before even that (still on the pre-flight check, or between
                  // phases), fall back to the phase label itself — so the chip
                  // never shows literally nothing while something is happening.
                  : catalogProgress.torrents ? t('{n} torrents', { n: catalogProgress.torrents }) : catalogProgress.phase || null,
                catalogProgress.eta_seconds != null ? `~${fmtEta(catalogProgress.eta_seconds)}` : null,
              ].filter(Boolean).join('; ')}
              percent={!catalogProgress.error && catalogProgress.total_pages
                ? Math.min(100, Math.round((catalogProgress.page / catalogProgress.total_pages) * 100)) : null}
              bar
            />
          )}

          {requestsSyncing && (
            <SyncChip
              error={null}
              icon={<AppLogo size={13} />}
              label={t('Peticiones')}
              // Mientras baja las páginas, la página; después, lo que está haciendo (cruzar, preparar, pósters).
              detail={requestsProgress
                ? (/^(Descargando|Downloading)/.test(requestsProgress.phase) &&requestsProgress.total_pages
                  ? t('pág. {page}/{total}', { page: requestsProgress.page, total: requestsProgress.total_pages }) : requestsProgress.phase)
                : t('Sincronizando…')}
              percent={requestsProgress?.total_pages
                ? Math.min(100, Math.round((requestsProgress.page / requestsProgress.total_pages) * 100)) : 0}
              bar
            />
          )}
        </div>
      )}
    </>
  )
}

function SyncChip({ error, icon, label, detail, percent, bar }: {
  error: string | null | undefined
  icon: React.ReactNode
  label: string
  detail: string
  percent: number | null
  // Reserve the bar's width from the very first render (at 0%) for metrics
  // that will eventually report a percent, so the chip doesn't visibly
  // widen/shift once the real total lands a tick later — it used to render
  // icon+label alone at first, then insert the bar, which re-centers
  // .topbar-center's content and reads as everything jumping left.
  bar: boolean
}) {
  const { triggerProps, tooltipNode } = useTooltip(`${label}${detail ? ` · ${detail}` : ''}`)
  return (
    <div className="sync-chip" {...triggerProps}>
      {error
        ? <span className="sync-chip-error">✗</span>
        : <span className="spinner emusync-spinner" />}
      {icon}
      <span className="sync-chip-label">{label}</span>
      <span className={`sync-chip-detail${error ? ' sync-chip-detail-error' : ''}`}>{detail}</span>
      {bar && (
        <div className="sync-chip-bar">
          <div className="sync-chip-bar-fill" style={{ transform: `scaleX(${(percent ?? 0) / 100})` }} />
        </div>
      )}
      {tooltipNode}
    </div>
  )
}
