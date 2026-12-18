import { api } from './client'
import type { InstanceSafeResponse, InstanceTestResponse, OkResponse, SyncResponse } from '../types/api'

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

export async function syncInstance(id: number): Promise<SyncResponse> {
  return api.post<SyncResponse>(`/instances/${id}/sync`)
}

export async function deleteInstance(id: number): Promise<OkResponse> {
  return api.delete<OkResponse>(`/instances/${id}`)
}

/** A manual folder's intake rules (services/intake_folder.py): new files are prepared and announced, and with
 *  `auto_upload` (beta) queued when nothing could be wrong. */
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
