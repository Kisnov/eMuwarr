import { api } from './client'
import type { DashboardSummaryResponse, EmuPerfil } from '../types/api'

// Phase 11G — dashboard "Recomendaciones": actionable content in three ranked
// groups (1 compatible request · 2 unique/upload · 3 missing/request · 4 mejora posible: ya está en eMuwarez y tu
// copia aporta algo).
export interface AporteRecomendacion { dim: string; detail: string }

export interface DashboardRecommendationItem {
  id: number
  rec_group: number
  item_type: string
  title: string | null
  content_name: string
  year: number | null
  poster_url: string | null
  local_status: string | null
  season_number: number | null
  episode_number: number | null
  size_bytes: number | null
  resolution: string | null
  source: string | null
  instance_type: string | null
  instance_id: number | null
  tmdb_id: string | null
  title_slug: string | null
  missing_count: number | null
  rec_request_id: number | null
  // El tracker de esa petición (emu, nobs…): al que el asistente propone subir.
  rec_request_tracker?: string | null
  // Its name, for the rows of a list with requests from several trackers.
  rec_request_tracker_name?: string | null
  // La recompensa de la petición (grupo 1); null en los grupos 2 y 3 o si eMuwarez no la dice.
  rec_points: number | null
  // Solo grupo 1: la fila a la que se refiere la petición (la temporada o el capítulo, no la serie que cruzó el
  // emparejador) y su castellano; resolution/source ya son los de esa fila.
  library_target_id?: number | null
  has_spanish_audio?: number | null
  has_spanish_subs?: number | null
  // La copia que se subiría: su grupo de release y sus idiomas como códigos de eMuwarez (ESP primero).
  release_group?: string | null
  // Every group of that copy: a season's lists its episodes' (several when they differ, and then release_group is null).
  release_groups?: string[]
  audio_languages?: string[]
  subtitle_languages?: string[]
  // Solo grupo 4: lo que tu copia aporta frente a lo que ya hay en eMuwarez.
  rec_aportes?: AporteRecomendacion[]
}

export interface DashboardRecommendations {
  items: DashboardRecommendationItem[]
  // Rows of groups 2, 3 and 4 before `limit` cut them, by group ("2", "3", "4"): the Panel's link to Ideas says them.
  group_totals?: Record<string, number>
}

export async function getDashboardRecommendations(limit = 60): Promise<DashboardRecommendations> {
  return api.get<DashboardRecommendations>(`/dashboard/recommendations?limit=${limit}`)
}

export async function getDashboardSummary(): Promise<DashboardSummaryResponse> {
  return api.get<DashboardSummaryResponse>('/dashboard/summary')
}

export async function getEmuPerfil(): Promise<EmuPerfil> {
  return api.get<EmuPerfil>('/dashboard/emu-perfil')
}

export async function actualizarEmuPerfil(): Promise<EmuPerfil> {
  return api.post<EmuPerfil>('/dashboard/emu-perfil/actualizar')
}
