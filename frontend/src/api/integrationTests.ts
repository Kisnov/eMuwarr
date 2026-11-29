import { api } from './client'

export interface IntegrationTestResult {
  ok: boolean
  service: string
  status: string
  message: string
  details?: Record<string, unknown>
}

export function testTmdbConnection(params: {
  api_key?: string
  language?: string
  region?: string
} = {}): Promise<IntegrationTestResult> {
  return api.post<IntegrationTestResult>('/integrations/test/tmdb', params)
}

export function testEmuwarezConnection(params: {
  api_key?: string
} = {}): Promise<IntegrationTestResult> {
  return api.post<IntegrationTestResult>('/integrations/test/emuwarez', params)
}

// La clave escrita (sin guardar) o, sin ella, la guardada de ese tracker (emu, nobs, mnv).
export function testTrackerConnection(tracker: string, api_key?: string): Promise<IntegrationTestResult> {
  return api.post<IntegrationTestResult>('/integrations/test/tracker', { tracker, api_key })
}

export function testArrConnection(params: {
  kind: string
  base_url: string
  api_key: string
}): Promise<IntegrationTestResult> {
  return api.post<IntegrationTestResult>('/integrations/test/arr', params)
}

export function testQbitConnection(params: {
  url?: string
  port?: string
  username?: string
  password?: string
  // "" prueba sin qui aunque esté guardado.
  qui_proxy_url?: string
} = {}): Promise<IntegrationTestResult> {
  return api.post<IntegrationTestResult>('/integrations/test/qbit', params)
}

export function testImghostConnection(host: string, api_key?: string): Promise<IntegrationTestResult> {
  return api.post<IntegrationTestResult>('/integrations/test/imghost', { host, api_key })
}
