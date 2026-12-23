import { api } from './client'
import type { InstanceSafeResponse, InstanceTestResponse, OkResponse, RunStarted, SyncResponse } from '../types/api'

export async function getInstances(): Promise<InstanceSafeResponse[]> {
  return api.get<InstanceSafeResponse[]>('/instances')
}

export interface AddInstancePayload {
  type: string
  name: string
  url: string
  api_key: string
  is_4k?: boolean
  is_anime?: boolean
}

export async function addInstance(payload: AddInstancePayload): Promise<OkResponse> {
  return api.post<OkResponse>('/instances', payload)
}

export interface UpdateInstancePayload {
  name?: string
  url?: string
  api_key?: string
  enabled?: boolean
  is_4k?: boolean
  is_anime?: boolean
}

export async function updateInstance(id: number, payload: UpdateInstancePayload): Promise<InstanceSafeResponse> {
  return api.put<InstanceSafeResponse>(`/instances/${id}`, payload)
}

export async function testInstance(id: number): Promise<InstanceTestResponse> {
  return api.post<InstanceTestResponse>(`/instances/${id}/test`)
}

/** What the user confirmed a sync may remove at once, as the dialog showed it (`InstanceLastSync`): how many titles
 *  (videos, for a manual folder) and, for a folder, which ones. */
export interface AcceptedRemovals {
  held: number
  heldSet: string | null
}

/** Starts it in the server; its outcome comes in the list (`sync_run`) once `sync-terminada` arrives. */
export async function syncInstance(id: number, accepted?: AcceptedRemovals): Promise<RunStarted<SyncResponse>> {
  const query = new URLSearchParams()
  if (accepted && accepted.held > 0) {
    query.set('accepted_removals', String(accepted.held))
    if (accepted.heldSet) query.set('accepted_set', accepted.heldSet)
  }
  const params = query.toString()
  return api.post<RunStarted<SyncResponse>>(`/instances/${id}/sync${params ? `?${params}` : ''}`)
}

export async function deleteInstance(id: number): Promise<OkResponse> {
  return api.delete<OkResponse>(`/instances/${id}`)
}

/** A manual folder's intake rules (services/intake_folder.py). */
export interface IntakeRules {
  enabled: boolean
  trackers: string[]
  tag: string
  anonymous: boolean
  auto_upload: boolean
}

export interface IntakeRulesResponse extends IntakeRules {
  /** The trackers it can upload to now, to choose from. */
  available_trackers: { id: string; name: string }[]
}

export async function getIntakeRules(id: number): Promise<IntakeRulesResponse> {
  return api.get<IntakeRulesResponse>(`/instances/${id}/entrada`)
}

export async function saveIntakeRules(id: number, rules: IntakeRules): Promise<IntakeRulesResponse> {
  return api.put<IntakeRulesResponse>(`/instances/${id}/entrada`, rules)
}
