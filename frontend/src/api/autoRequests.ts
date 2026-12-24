import { api } from './client'

// Automatic requests (/api/requests/auto): what Radarr/Sonarr have been missing for too long, to request on a tracker.

export interface AutoRequestsConfig {
  tracker: string
  days: number
  movies: boolean
  seasons: boolean
  /** A label of the tracker's form ('' = any). */
  type: string
  resolution: string
  bounty: number
}

export interface AutoRequestTracker {
  id: string
  name: string
  types: string[]
  resolutions: string[]
  series: boolean
}

export interface AutoRequestCandidate {
  library_item_id: number
  item_type: 'movie' | 'season'
  name: string
  poster_url: string | null
  season_number: number | null
  wanted_since: string
  days_waiting: number
  due_at: string
  create_url: string
}

export interface AutoRequestCandidates {
  tracker: string
  tracker_name: string
  blocked: 'paused' | 'closed' | 'catalog_not_read' | 'requests_not_read' | null
  candidates: AutoRequestCandidate[]
  waiting: AutoRequestCandidate[]
}

export const getAutoRequestsConfig = () => api.get<AutoRequestsConfig>('/requests/auto/config')
export const saveAutoRequestsConfig = (changes: Partial<AutoRequestsConfig>) =>
  api.put<AutoRequestsConfig>('/requests/auto/config', changes)
export const getAutoRequestTrackers = () => api.get<AutoRequestTracker[]>('/requests/auto/trackers')
export const getAutoRequestCandidates = () => api.get<AutoRequestCandidates>('/requests/auto/candidates')
