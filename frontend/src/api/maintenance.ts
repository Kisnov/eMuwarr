import { api, ApiClientError, extractErrorDetail, getToken, handleUnauthorized } from './client'
import { guardarArchivo } from '../utils/descargar'
import { t } from '../i18n'
import type { BackgroundRun, RunStarted } from '../types/api'

export interface MaintenanceStatus {
  ok: boolean
  config_inventory: {
    config_dir: string
    exists: boolean
    files: { name: string; size_bytes: number }[]
    total_size_bytes: number
  }
  database: {
    ok: boolean
    db_path?: string
    size_bytes?: number
    page_size?: number
    page_count?: number
    freelist_count?: number
    fragmentation_pct?: number
    error?: string
  }
  backups_count: number
  latest_backup: BackupInfo | null
}

export interface BackupInfo {
  name: string
  path: string
  size_bytes: number
  created_at: string
  tipo: 'manual' | 'automatica' | 'antes_de_restaurar' | 'subida'
  /** null: copia subida, no se sabe si lleva claves. */
  con_claves: boolean | null
}

export interface BackupResult {
  ok: boolean
  archive_path?: string
  archive_name?: string
  size_bytes?: number
  include_secrets?: boolean
  config_dir?: string
  error?: string
}

export interface RestoreResult {
  ok: boolean
  dry_run?: boolean
  action?: string
  archive?: string
  target_dir?: string
  files_in_archive?: number
  files?: string[]
  files_restored?: number
  // A real restore revoked every web session, this one too: any later authenticated request gets a 401.
  sesiones_cerradas?: boolean
  message?: string
  error?: string
}

export interface IntegrityCheckResult {
  ok: boolean
  db_path?: string
  result?: string[]
  message?: string
  error?: string
}

export interface VacuumResult {
  ok: boolean
  dry_run?: boolean
  action?: string
  db_path?: string
  size_bytes_before?: number
  size_bytes_after?: number
  bytes_saved?: number
  freelist_count?: number
  message?: string
  error?: string
}

/** The operations the server runs in the background, one at a time (services/maintenance_runs.py). Each start answers at
 *  once; `mantenimiento-terminado` says that one ended. */
export interface MaintenanceRuns {
  backup: BackgroundRun<BackupResult> | null
  integrity_check: BackgroundRun<IntegrityCheckResult> | null
  vacuum: BackgroundRun<VacuumResult> | null
}

export function getMaintenanceRuns(): Promise<MaintenanceRuns> {
  return api.get<MaintenanceRuns>('/maintenance/operations')
}

export async function getMaintenanceStatus(): Promise<MaintenanceStatus> {
  return api.get<MaintenanceStatus>('/maintenance/status')
}

/** Without the keys. */
export function createBackup(): Promise<RunStarted<BackupResult>> {
  return api.post('/maintenance/backup', { include_secrets: false })
}

export async function listBackups(): Promise<{ ok: boolean; backups: BackupInfo[]; count: number; backup_dir: string }> {
  return api.get('/maintenance/backups')
}

// Descargar y subir van aparte del cliente JSON: el cuerpo es un archivo, y el token solo viaja en la cabecera.
async function peticionDeArchivo(
  path: string, init: { method: 'GET' | 'POST'; body?: File },
): Promise<Response> {
  const token = getToken()
  const headers: Record<string, string> = {}
  if (token) headers['Authorization'] = `Bearer ${token}`
  if (init.body) headers['Content-Type'] = 'application/gzip'
  let resp: Response
  try {
    resp = await fetch(`/api${path}`, { method: init.method, body: init.body, headers })
  } catch (err) {
    throw new ApiClientError(t('No se pudo conectar con el servidor: la petición no llegó a completarse.'), 0, err)
  }
  // A 401 here is a 401 like any other: the app leaves for the login screen (or holds it during a restore).
  if (resp.status === 401) throw handleUnauthorized()
  if (!resp.ok) {
    let cuerpo: unknown = null
    try { cuerpo = await resp.json() } catch { /* sin cuerpo JSON: vale el texto del estado */ }
    throw new ApiClientError(extractErrorDetail(cuerpo, resp.statusText), resp.status, cuerpo)
  }
  return resp
}

export async function downloadBackup(name: string): Promise<void> {
  const resp = await peticionDeArchivo(`/maintenance/backups/${encodeURIComponent(name)}/download`, { method: 'GET' })
  guardarArchivo(await resp.blob(), name)
}

export async function uploadBackup(file: File): Promise<{ ok: boolean; name: string; size_bytes: number }> {
  const resp = await peticionDeArchivo('/maintenance/backups/upload', { method: 'POST', body: file })
  return resp.json()
}

export async function restoreBackup(
  backup_name: string,
  opts: { dry_run?: boolean; apply?: boolean; confirmation?: string } = {},
): Promise<RestoreResult> {
  return api.post<RestoreResult>('/maintenance/restore', {
    backup_name,
    dry_run: opts.dry_run ?? true,
    apply: opts.apply ?? false,
    confirmation: opts.confirmation ?? null,
  })
}

export function runIntegrityCheck(): Promise<RunStarted<IntegrityCheckResult>> {
  return api.post('/maintenance/db/integrity-check', {})
}

/** What VACUUM would free. */
export function previewVacuum(): Promise<VacuumResult> {
  return api.post<VacuumResult>('/maintenance/db/vacuum', { dry_run: true, apply: false })
}

export function runVacuum(confirmation: string): Promise<RunStarted<VacuumResult>> {
  return api.post('/maintenance/db/vacuum', { dry_run: false, apply: true, confirmation })
}

// --- Versión en ejecución y si hay una más nueva publicada ---------------
export interface UltimaVersionPublicada {
  commit?: string | null
  commit_corto?: string | null
  digest?: string | null
  publicada?: string | null
  notas?: string | null
  version?: string | null
  // Sus novedades en el idioma de la interfaz (vacío si el manifiesto no las trae).
  novedades?: { titulo: string; detalle: string }[]
}

export interface VersionInfo {
  version: string
  commit?: string | null
  commit_corto?: string | null
  construida?: string | null
  digest?: string | null
  estado: 'al_dia' | 'hay_novedad' | 'desconocido'
  motivo?: string | null
  ultima: UltimaVersionPublicada
}

// `refrescar` salta la caché de una hora del backend: lo usa "Comprobar ahora".
export function getVersionInfo(refrescar = false): Promise<VersionInfo> {
  return api.get<VersionInfo>(`/runtime/version${refrescar ? '?refrescar=true' : ''}`)
}

export interface ComprobacionRuntime {
  name: string
  status: 'ok' | 'warning' | 'error' | 'unknown'
  message: string
  details: Record<string, unknown>
}

export interface DiagnosticoRuntime {
  ok: boolean
  checks: ComprobacionRuntime[]
  warnings: string[]
  errors: string[]
}

// Las comprobaciones de `web doctor`: carpetas, base, Uploadrr, claves, instancias y herramientas.
export function getDiagnosticoRuntime(): Promise<DiagnosticoRuntime> {
  return api.get<DiagnosticoRuntime>('/runtime/diagnostics')
}

// El texto para pegar en un informe de fallo, sin claves; con `jobId`, también el final del registro de esa subida.
export function getInformeDeFallo(opciones: { jobId?: number; ocultar: boolean }): Promise<string> {
  const qs = new URLSearchParams({ ocultar: String(opciones.ocultar) })
  if (opciones.jobId !== undefined) qs.set('job_id', String(opciones.jobId))
  return api.get<string>(`/runtime/diagnostics/informe?${qs}`)
}

// --- Novedades tras actualizar: se enseñan una vez, en el idioma de la interfaz ---
export interface NovedadesVersion {
  version: string
  entradas: { titulo: string; detalle: string }[]
}

export interface NovedadesEstado {
  version: string
  pendiente?: boolean
  versiones: NovedadesVersion[]
}

// `todas`: el historial entero (el botón «Ver novedades»), sin importar lo que ya se haya visto.
export function getNovedades(todas = false): Promise<NovedadesEstado> {
  return api.get<NovedadesEstado>(`/runtime/novedades${todas ? '?todas=true' : ''}`)
}

export function marcarNovedadesVistas(): Promise<{ ok: boolean }> {
  return api.post<{ ok: boolean }>('/runtime/novedades/vistas')
}
