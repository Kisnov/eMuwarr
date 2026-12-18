import { api } from './client'

// The MCP server (`/mcp`): on/off, the hosts that may reach it and its clients' tokens. A token is only seen whole
// when it is created; after that the server keeps its hash.
export interface McpToken {
  id: number
  name: string
  scope: string
  created_at: string
  last_used_at: string | null
}

export interface McpStatus {
  enabled: boolean
  path: string
  local_hosts: string[]
  env_hosts: string[]
  allowed_hosts: string[]
  scopes: string[]
  tokens: McpToken[]
}

export function getMcp(): Promise<McpStatus> {
  return api.get('/mcp')
}

export function updateMcp(body: { enabled?: boolean; allowed_hosts?: string[] }): Promise<McpStatus> {
  return api.put('/mcp', body)
}

export function createMcpToken(name: string, scope = 'read'): Promise<{ token: McpToken; secret: string }> {
  return api.post('/mcp/tokens', { name, scope })
}

export function revokeMcpToken(id: number): Promise<McpStatus> {
  return api.delete(`/mcp/tokens/${id}`)
}

export function revokeAllMcpTokens(): Promise<McpStatus> {
  return api.delete('/mcp/tokens')
}
