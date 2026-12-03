import type { RequestSyncStatusResponse } from '../types/api'
import { Tooltip } from './Tooltip'
import { RetryButtonIcon } from './DetailCard'
import { locale, t } from '../i18n'

// Shared by RequestsPage and the Dashboard's "Peticiones eMuwarez" sync
// button — both surface the same 1h eMuwarez request-sync throttle
// (services/requests.py::MIN_SYNC_SECONDS), so this used to be duplicated.
export function SyncInfo({ syncStatus, onSync, syncing, blocked = false, label = t('Sincronizar'), allowForce = true, title }: {
  syncStatus: RequestSyncStatusResponse | null
  onSync: (force: boolean) => void
  syncing: boolean
  // True while a DIFFERENT sync is running — disables the buttons without
  // showing this sync's own "Sincronizando…" label (that's reserved for `syncing`).
  blocked?: boolean
  label?: string
  allowForce?: boolean
  title?: string
}) {
  // Render the button even before the throttle status has loaded (or if it
  // failed), so the sync action is always visible; treat unknown as "can sync".
  const can_sync = syncStatus?.can_sync ?? true
  const wait_seconds = syncStatus?.wait_seconds ?? 0
  const last_sync_at = syncStatus?.last_sync_at ?? null
  const mins = Math.ceil(wait_seconds / 60)
  return (
    <div className="sync-info">
      {last_sync_at && (
        <span className="sync-info__last">
          {t('Última sync: {date}', { date: new Date(last_sync_at).toLocaleString(locale()) })}
        </span>
      )}
      {!can_sync && (
        <span className="sync-info__throttle">{t('Disponible en {n} min', { n: mins })}</span>
      )}
      <Tooltip content={!can_sync ? t('Disponible en {n} min', { n: mins }) : blocked ? t('Otra sincronización en curso') : (title ?? t('Sincronizar'))}>
        <button className="btn btn-primary btn-sm" onClick={() => onSync(false)} disabled={syncing || blocked || !can_sync}>
          {syncing ? <><span className="spinner emusync-spinner" /> {t('Sincronizando…')}</> : <><RetryButtonIcon /> {label}</>}
        </button>
      </Tooltip>
      {!can_sync && allowForce && (
        <Tooltip content={t('Forzar sync')}>
          <button className="btn btn-secondary btn-sm" onClick={() => onSync(true)} disabled={syncing || blocked}>
            {t('Forzar')}
          </button>
        </Tooltip>
      )}
    </div>
  )
}
