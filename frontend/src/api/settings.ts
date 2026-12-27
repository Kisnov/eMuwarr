import { api } from './client'
import type { ModoPistas } from '../utils/modoPistas'
import type { ModoAvisoLote } from '../utils/lote'
import type { ModoAvisoPeticiones } from '../utils/avisoPeticiones'


// Las marcas de los grupos en otro tracker; null: las de eMuwarez.
export type MarcasTracker = { personal_release: string[]; anonimos: string[] } | null

export interface OtherTracker {
  id: string
  nombre: string
  url: string
  configured: boolean
  masked: string | null
  // False while the app can't upload there yet: its key only reads its catalog and requests.
  ids_checked: boolean
}

export interface SettingsData {
  default_release_tag: string
  upload_tags?: string[]
  // Los grupos cuyas subidas van como Personal release / anónimas.
  upload_tags_personal_release?: string[]
  upload_tags_anonimos?: string[]
  provider_priority_order: string[]
  tmdb_watch_region: string
  tmdb_localize_series_titles: boolean
  qbit_url: string | null
  qbit_tag: string | null
  qbit_public_url: string | null
  emu_add_logo: boolean
  upload_sin_grupo: boolean
  requests_exclude_groups: boolean
  requests_excluded_groups: string
  emu_per_episode_screens: boolean
  template_personal_signature?: boolean
  descripcion_plantilla: string | null
  remux_track_mode: ModoPistas
  remux_no_reflink_copies: boolean
  qbit_username: string | null
  qbit_password_configured: boolean
  qbit_qui_configured: boolean
  qbit_configured: boolean
  image_hosts_available: { id: string; label: string; needs_key: boolean; url?: string; favicon?: string | null }[]
  image_hosts_enabled: string[]
  image_host_keys_configured: string[]
  tmdb_api_key_configured: boolean
  tmdb_api_key_masked: string | null
  emu_api_key_configured: boolean
  emu_api_key_masked: string | null
  // Every tracker but eMuwarez (services/trackers.py), with the state of its optional API key.
  other_trackers: OtherTracker[]
  // The trackers paused, eMuwarez too: they keep their key, but are neither read nor uploaded to.
  paused_trackers?: string[]
  // The ones whose site is gone (`site.status` in their file).
  closed_trackers?: string[]
  // The tracker chosen as the principal ('': none yet) and the one that is now: another while the chosen one can't be used.
  principal_tracker?: string
  principal_in_use?: string
  marcas_por_tracker?: Record<string, MarcasTracker>
  emu_username: string | null
  uploadrr_timeout: number
  library_additional_roots?: string[]
  uploadrr_allowed_roots: string[]
  notify_discord_enabled: boolean
  notify_discord_webhook_configured: boolean
  notify_discord_webhook_masked: string | null
  notify_telegram_enabled: boolean
  notify_telegram_bot_token_configured: boolean
  notify_telegram_bot_token_masked: string | null
  notify_telegram_chat_id: string | null
  notify_ui_enabled: boolean
  notify_event_types: { code: string; label: string }[]
  notify_ui_events: string[]
  notify_discord_events: string[]
  notify_telegram_events: string[]
  notify_lote_modo: ModoAvisoLote
  notify_peticiones_modo: ModoAvisoPeticiones
  notify_app_url: string | null
  series_ignore_specials: boolean
  sincronizar_al_volver_instancia: boolean
  recent_activity_limit: number
  ui_language: string
  upload_max_concurrent: number
  path_mappings: { from: string; to: string }[]
}

export interface SettingsUpdatePayload {
  // Secretos a quitar: un valor vacío deja el que hay. 'qbit_password',
  // 'notify_discord_webhook_url', 'notify_telegram_bot_token' o 'image_host_key:<id>'.
  clear?: string[]
  default_release_tag?: string
  upload_tags?: string[]
  upload_tags_personal_release?: string[]
  upload_tags_anonimos?: string[]
  provider_priority_order?: string[]
  tmdb_watch_region?: string
  tmdb_localize_series_titles?: boolean
  qbit_url?: string
  qbit_tag?: string
  qbit_public_url?: string
  emu_add_logo?: boolean
  upload_sin_grupo?: boolean
  requests_exclude_groups?: boolean
  requests_excluded_groups?: string
  emu_per_episode_screens?: boolean
  template_personal_signature?: boolean
  descripcion_plantilla?: string
  remux_track_mode?: ModoPistas
  remux_no_reflink_copies?: boolean
  qbit_username?: string
  qbit_password?: string
  qbit_qui_proxy_url?: string
  qbit_qui_proxy_clear?: boolean
  image_hosts_enabled?: string[]
  image_host_keys?: Record<string, string>
  tmdb_api_key?: string
  emu_api_key?: string
  // {tracker id: paused}, only the switches that changed.
  tracker_paused?: Record<string, boolean>
  principal_tracker?: string
  // {tracker id: API key}; an empty one leaves the saved key (removing it is `clear: ['<id>_api_key']`).
  tracker_api_keys?: Record<string, string>
  marcas_por_tracker?: Record<string, MarcasTracker>
  emu_username?: string
  uploadrr_timeout?: number
  library_additional_roots?: string[]
  uploadrr_allowed_roots?: string[] | string
  notify_discord_enabled?: boolean
  notify_discord_webhook_url?: string
  notify_telegram_enabled?: boolean
  notify_telegram_bot_token?: string
  notify_telegram_chat_id?: string
  notify_ui_enabled?: boolean
  notify_ui_events?: string[]
  notify_discord_events?: string[]
  notify_telegram_events?: string[]
  notify_lote_modo?: ModoAvisoLote
  notify_peticiones_modo?: ModoAvisoPeticiones
  notify_app_url?: string
  series_ignore_specials?: boolean
  sincronizar_al_volver_instancia?: boolean
  recent_activity_limit?: number
  ui_language?: string
  upload_max_concurrent?: number
  path_mappings?: { from: string; to: string }[]
}

export function fetchSettings(): Promise<SettingsData> {
  return api.get<SettingsData>('/settings')
}

export function updateSettings(payload: SettingsUpdatePayload): Promise<SettingsData> {
  return api.put<SettingsData>('/settings', payload)
}
