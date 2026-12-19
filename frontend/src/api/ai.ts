import { api } from './client'

// Configuración → «Asistente de IA»: the language model that suggests names in manual folders. The key is never
// sent back, only whether it is set and a masked copy.
export interface AiStatus {
  enabled: boolean
  api_type: string
  base_url: string
  model: string
  api_key_configured: boolean
  api_key_masked: string | null
  api_types: string[]
}

export interface AiUpdate {
  enabled?: boolean
  api_type?: string
  base_url?: string
  model?: string
  api_key?: string
  clear_key?: boolean
}

export function getAi(): Promise<AiStatus> {
  return api.get('/ai')
}

export function updateAi(body: AiUpdate): Promise<AiStatus> {
  return api.put('/ai', body)
}

export function testAi(): Promise<{ ok: boolean; message: string }> {
  return api.post('/ai/test', {})
}
