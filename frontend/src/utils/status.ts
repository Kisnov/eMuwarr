// Status label and color mappings
import { t } from '../i18n'

export interface StatusInfo {
  label: string
  color: string
  cssClass: string
}

const LOCAL_STATUS_MAP: Record<string, StatusInfo> = {
  'Disponible':              { label: 'Disponible',              color: '#22c55e', cssClass: 'status-available' },
  // Rollup-only (series/season) — some but not all children available.
  'Parcial':                 { label: 'Parcial',                 color: '#f59e0b', cssClass: 'status-partial' },
  'Faltante':                { label: 'Faltante',                color: '#ef4444', cssClass: 'status-missing' },
  'En cola':                 { label: 'En cola',                 color: '#3b82f6', cssClass: 'status-queued' },
  'Descargando':             { label: 'Descargando',             color: '#818cf8', cssClass: 'status-downloading' },
  'Pendiente de importar':   { label: 'Pendiente de importar',   color: '#f59e0b', cssClass: 'status-pending' },
  // Shown as plain "Importación" in amber, not as a red error: Radarr/Sonarr
  // reports this while the file is sitting in the download folder waiting to
  // be imported, which resolves itself most of the time. Painting it red made
  // routine, self-healing states look like something to act on. The KEY stays
  // the raw value Radarr/Sonarr stores — only its presentation changes.
  'Error de importación':    { label: 'Importación',             color: '#f59e0b', cssClass: 'status-pending' },
  'Error de búsqueda':       { label: 'Error de búsqueda',       color: '#ef4444', cssClass: 'status-error' },
  'Subiendo':                { label: 'Subiendo',                color: '#a855f7', cssClass: 'status-uploading' },
  'Subido':                  { label: 'Subido',                  color: '#16a34a', cssClass: 'status-uploaded' },
  'Error':                   { label: 'Error',                   color: '#ef4444', cssClass: 'status-error' },
  'Desconocido':             { label: 'Desconocido',             color: '#6b7280', cssClass: 'status-unknown' },
}

const REQUEST_STATUS_MAP: Record<string, StatusInfo> = {
  'Sin petición':   { label: 'Sin petición',   color: '#9ca3af', cssClass: 'req-none' },
  'Compatible':     { label: 'Compatible',     color: '#22c55e', cssClass: 'req-compatible' },
  'Parcial':        { label: 'Parcial',        color: '#f59e0b', cssClass: 'req-partial' },
  'No compatible':  { label: 'No compatible',  color: '#ef4444', cssClass: 'req-not-compatible' },
  // Shown as "Faltante", in red: there IS an entry in your library for this
  // request, but no file on disk — the very same state Biblioteca calls
  // Faltante. It used to render as a plain dash, which buried an actionable
  // verdict among the genuinely empty cells.
  'No disponible':  { label: 'Faltante',       color: '#ef4444', cssClass: 'req-unavailable' },
  // No library entry at all, not even one without a file. Neutral white
  // rather than red: nothing is wrong with your copy, you simply don't have
  // one. The backend already speaks this value in its status filter, so it's
  // filterable like the rest instead of being an unfilterable dash.
  'Sin coincidencia': { label: 'No importada', color: '#e5e7eb', cssClass: 'req-not-imported' },
  'Reclamado':      { label: 'Reclamada',      color: '#a855f7', cssClass: 'req-claimed' },
  'Pendiente':      { label: 'Pendiente',      color: '#eab308', cssClass: 'req-pending' },
  // Más apagado que 'Sin petición': una petición llena ya está resuelta.
  'Llena':          { label: 'Llena',          color: '#6b7280', cssClass: 'req-filled' },
  'Desconocida':    { label: 'Desconocida',    color: '#6b7280', cssClass: 'req-unknown' },
}

const NOMENCLATURE_STATUS_MAP: Record<string, StatusInfo> = {
  'Correcta':      { label: 'Correcta',      color: '#22c55e', cssClass: 'nom-correct' },
  'No comprobada': { label: 'No comprobada', color: '#9ca3af', cssClass: 'nom-unchecked' },
  'Parcial':       { label: 'Parcial',       color: '#f59e0b', cssClass: 'nom-partial' },
  'No adaptada':   { label: 'No adaptada',   color: '#ef4444', cssClass: 'nom-not-adapted' },
  'N/A':           { label: 'N/A',           color: '#6b7280', cssClass: 'nom-na' },
  'Desconocida':   { label: 'Desconocida',   color: '#6b7280', cssClass: 'nom-unknown' },
}

// eMuwarez catalog comparison. "No" (not on the tracker) is the actionable
// opportunity → green like "Disponible"; "Sí" (already there) is neutral →
// gray like "No adaptada"; "Nuevo" (aportes cell, content not on eMuwarez at
// all) → green like "Disponible".
const EMU_STATUS_MAP: Record<string, StatusInfo> = {
  'No':      { label: 'No',      color: '#22c55e', cssClass: 'status-available' },
  'Sí':      { label: 'Sí',      color: '#9ca3af', cssClass: 'nom-na' },
  // Series with some seasons on eMuwarez and some not — amber, like other "Parcial".
  'Parcial': { label: 'Parcial', color: '#f59e0b', cssClass: 'status-partial' },
  'Nuevo':   { label: 'Nuevo',   color: '#22c55e', cssClass: 'status-available' },
}

// Castilian audio ("Español" column). Opposite polarity to EMU_STATUS_MAP
// above: eMuwarez all but requires Spanish audio, so "Sí" is the healthy state
// (green) and "No" is what you need to act on (red).
const SPANISH_STATUS_MAP: Record<string, StatusInfo> = {
  'Sí': { label: 'Sí', color: '#22c55e', cssClass: 'status-available' },
  'No': { label: 'No', color: '#ef4444', cssClass: 'status-missing' },
}

export function getSpanishStatusInfo(status: string): StatusInfo {
  return SPANISH_STATUS_MAP[status] ?? { label: status, color: '#6b7280', cssClass: 'status-unknown' }
}

// task_runs.status values written by the backend (services/tasks.py):
// 'running' | 'completed' | 'failed'. Keyed by the raw backend value so the
// dashboard no longer collapses everything to "Desconocido".
const TASK_STATUS_MAP: Record<string, StatusInfo> = {
  'running':    { label: 'Ejecutando',  color: '#3b82f6', cssClass: 'status-queued' },
  'completed':  { label: 'Completado',  color: '#22c55e', cssClass: 'status-available' },
  'failed':     { label: 'Error',       color: '#ef4444', cssClass: 'status-error' },
  'skipped':    { label: 'Omitido',     color: '#f59e0b', cssClass: 'status-partial' },
  'queued':     { label: 'En cola',     color: '#3b82f6', cssClass: 'status-queued' },
  'pending':    { label: 'Pendiente',   color: '#f59e0b', cssClass: 'status-pending' },
}

// Preparación de una petición: request_readiness.status y recommended_action (services/request_readiness.py).
// tests/test_copias_frontend.py vigila que no falte ninguno.
const READINESS_STATUS_LABELS: Record<string, string> = {
  ready_to_upload: 'Lista para subir',
  preflight_needed: 'Falta la comprobación previa',
  needs_nomenclature: 'Falta adaptar la nomenclatura',
  downloading: 'Descargando',
  pending_import: 'Pendiente de importar',
  uploading: 'Subiendo',
  partially_available: 'Parcialmente disponible',
  spec_mismatch: 'La copia no cumple lo pedido',
  no_castellano: 'Sin castellano',
  no_local_match: 'Sin copia en la biblioteca',
  file_missing: 'Archivo no encontrado',
  import_error: 'Error de importación',
  claimed: 'Reclamada por otro',
  claimed_unknown: 'Reclamada',
  pending_approval: 'Pendiente de aprobación',
  filled: 'Ya llena en eMuwarez',
  already_exists: 'Ya existe en eMuwarez',
  uploaded: 'Subida',
}

const READINESS_ACTION_LABELS: Record<string, string> = {
  upload: 'Subir',
  run_preflight: 'Hacer la comprobación previa',
  adapt_nomenclature: 'Adaptar la nomenclatura',
  wait_download: 'Esperar la descarga',
  view_upload: 'Ver la subida',
  review_arr: 'Revisar en Radarr/Sonarr',
  verify_file: 'Comprobar el archivo',
  ignore_already_exists: 'Ignorar: ya existe',
  none: 'Ninguna',
}

// Quién tiene reclamada una petición (reclamada_por del backend): el texto y, si hace falta, una aclaración.
export function getReclamadaInfo(reclamada: string | null | undefined): { label: string; hint: string | null } | null {
  if (reclamada === 'ti') return { label: 'Reclamada por ti', hint: null }
  if (reclamada === 'otro') return { label: 'Reclamada por otro', hint: null }
  if (reclamada === 'desconocido') {
    return { label: 'Reclamada', hint: 'eMuwarez no dice quién la reclamó: se trata como si fuera de otro.' }
  }
  return null
}

// `tracker`: el de la petición, que sustituye a eMuwarez en «Ya existe en eMuwarez» y «Ya llena en eMuwarez».
export function getReadinessLabel(status: string, tracker = 'eMuwarez'): string {
  // Los otros trackers admiten también latino o catalán: lo que falla es el idioma, no solo el castellano.
  if (status === 'no_castellano' && tracker !== 'eMuwarez') return 'Idioma no admitido'
  return (READINESS_STATUS_LABELS[status] ?? status).replace('eMuwarez', tracker)
}

export function getReadinessActionLabel(action: string): string {
  return READINESS_ACTION_LABELS[action] ?? action
}

export function getLocalStatusInfo(status: string): StatusInfo {
  return LOCAL_STATUS_MAP[status] ?? { label: status, color: '#6b7280', cssClass: 'status-unknown' }
}

// The raw status as written by the backend, translated (unlike the badge label, 'Error de importación' stays whole).
const LOCAL_STATUS_NAMES: Record<string, string> = {
  'Disponible': t('Disponible'),
  'Parcial': t('Parcial'),
  'Faltante': t('Faltante'),
  'En cola': t('En cola'),
  'Descargando': t('Descargando'),
  'Pendiente de importar': t('Pendiente de importar'),
  'Error de importación': t('Error de importación'),
  'Error de búsqueda': t('Error de búsqueda'),
  'Subiendo': t('Subiendo'),
  'Subido': t('Subido'),
  'Error': t('Error'),
  'Desconocido': t('Desconocido'),
}

export function getLocalStatusName(status: string): string {
  return LOCAL_STATUS_NAMES[status] ?? status
}

export function getRequestStatusInfo(status: string): StatusInfo {
  return REQUEST_STATUS_MAP[status] ?? { label: status, color: '#6b7280', cssClass: 'req-unknown' }
}

export function getNomenclatureStatusInfo(status: string): StatusInfo {
  return NOMENCLATURE_STATUS_MAP[status] ?? { label: status, color: '#6b7280', cssClass: 'nom-unknown' }
}

export function getEmuStatusInfo(status: string): StatusInfo {
  return EMU_STATUS_MAP[status] ?? { label: status, color: '#6b7280', cssClass: 'status-unknown' }
}

export function getTaskStatusInfo(status: string | null): StatusInfo {
  if (!status) return { label: 'Desconocido', color: '#6b7280', cssClass: 'status-unknown' }
  return TASK_STATUS_MAP[status] ?? { label: status, color: '#6b7280', cssClass: 'status-unknown' }
}
