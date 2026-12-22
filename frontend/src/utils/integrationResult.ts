import type { IntegrationTestResult } from '../api/integrationTests'
import { t } from '../i18n'

// Single source of truth for turning a "Probar conexión" result into a
// label (its colour now comes from ResultadoPrueba's classes). Used to live duplicated (and drifting — e.g. only some
// call sites handled 'timeout') across SetupWizard, SettingsPage and
// InstancesPage; now shared so every "Probar conexión" button in the app
// reads the same status the same way.
// Mirrors services/integration_tests.py: qBittorrent answers, but doesn't see an uploads folder at the same path.
export const UPLOADS_FOLDER_NOT_SEEN = 'uploads_folder_not_seen'

const STATUS_LABELS: Record<string, string> = {
  not_configured: t('⚠ Sin configurar'),
  invalid_key: t('✗ API key inválida'),
  invalid_kind: t('✗ Tipo inválido'),
  invalid_url: t('✗ URL inválida'),
  timeout: t('✗ Timeout'),
  not_found: t('✗ No encontrado'),
  connection_error: t('✗ Error de conexión'),
  rate_limited: t('⏳ Demasiadas pruebas'),
  unexpected_error: t('✗ Error inesperado'),
}

export function testResultLabel(result: IntegrationTestResult): string {
  // La prueba de un tracker dice lo que no ha comprobado: «Lectura correcta; el permiso de subida no se comprueba».
  if (result.ok && result.details?.solo_lectura) return `✓ ${result.message}`
  // It connects but can't find the uploads folder: the message says where and what to do.
  if (result.ok && result.status === UPLOADS_FOLDER_NOT_SEEN) return `⚠ ${result.message}`
  if (result.ok) {
    const version = result.details?.version
    const username = result.details?.username
    let label = t('✓ Conectado')
    // qBittorrent already says «v5.0.3»; Radarr and Sonarr, just the number.
    if (version) label += ` (v${String(version).replace(/^v/i, '')})`
    if (username) label += ` — ${username}`
    return label
  }
  // A tracker that is rate limiting says how long to wait; that is more use than the bare status.
  if (result.status === 'rate_limited' && result.message) return `⏳ ${result.message}`
  return STATUS_LABELS[result.status] ?? `✗ ${result.message}`
}
