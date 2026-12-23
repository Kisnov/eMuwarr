// @vitest-environment jsdom
// «Integración MCP»: the switch, the hosts, a token shown once and filled into every client's configuration.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { McpStatus } from '../../../../api/mcp'
import { boton, desmontar, escribir, esperar, montar, pulsar, texto } from '../../../../components/__tests__/dom'

const estado: McpStatus = {
  enabled: false, path: '/mcp', local_hosts: ['localhost', '127.0.0.1', '[::1]'], env_hosts: [],
  allowed_hosts: [], scopes: ['read'], tokens: [],
}

const api = vi.hoisted(() => ({
  getMcp: vi.fn(), updateMcp: vi.fn(), createMcpToken: vi.fn(), revokeMcpToken: vi.fn(), revokeAllMcpTokens: vi.fn(),
}))
vi.mock('../../../../api/mcp', () => api)

import { McpCard, hostAllowed, snippets } from '../McpCard'

beforeEach(() => {
  api.getMcp.mockResolvedValue(estado)
  api.updateMcp.mockImplementation(async (body: Partial<McpStatus>) => ({ ...estado, ...body }))
})
afterEach(async () => { await desmontar(); vi.clearAllMocks() })

describe('hostAllowed', () => {
  it('takes an entry without a port for any port, and one with a port only for it', () => {
    expect(hostAllowed('localhost:9494', ['localhost'])).toBe(true)
    expect(hostAllowed('[::1]:9494', ['[::1]'])).toBe(true)
    expect(hostAllowed('nas.lan:9494', ['nas.lan:8080'])).toBe(false)
    expect(hostAllowed('NAS.lan:8080', ['nas.lan:8080'])).toBe(true)
  })
})

describe('snippets', () => {
  it('fills the address and token into HTTP clients that use a literal token', () => {
    const lan = snippets('http://nas.lan:9494/mcp', 'emwmcp_x')
    expect(lan.map(s => s.id)).toEqual(['claude-code', 'codex', 'claude-desktop', 'http', 'open-webui', 'stdio'])
    for (const s of lan.filter(s => s.id !== 'stdio' && s.id !== 'codex')) {
      expect(s.code).toContain('http://nas.lan:9494/mcp')
      expect(s.code).toContain('emwmcp_x')
    }
    const codex = lan.find(s => s.id === 'codex')!
    expect(codex.code).toBe('codex mcp add emuwarr --url "http://nas.lan:9494/mcp" --bearer-token-env-var EMUWARR_MCP_TOKEN')
    expect(codex.code).not.toContain('emwmcp_x')
    expect(lan.find(s => s.id === 'claude-desktop')!.code).toContain('--allow-http')
    expect(snippets('http://localhost:9494/mcp', 't').find(s => s.id === 'claude-desktop')!.code).not.toContain('--allow-http')
    for (const s of lan.filter(s => s.code.trim().startsWith('{'))) expect(() => JSON.parse(s.code)).not.toThrow()
  })
})

describe('McpCard', () => {
  it('lets the user copy the Codex command for this server', async () => {
    api.getMcp.mockResolvedValue({ ...estado, path: '/test/mcp' })
    const writeText = vi.fn().mockResolvedValue(undefined)
    const previous = Object.getOwnPropertyDescriptor(navigator, 'clipboard')
    Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText } })
    try {
      await montar(<McpCard />)
      const summary = await esperar(() => [...document.querySelectorAll('summary')].find(el => el.textContent === 'Codex'))
      const details = summary.closest('details')!
      expect(details.open).toBe(false)
      await pulsar(summary)
      expect(details.open).toBe(true)
      const cmd = `codex mcp add emuwarr --url "${window.location.origin}/test/mcp" --bearer-token-env-var EMUWARR_MCP_TOKEN`
      expect(details.querySelector('code')!.textContent).toBe(cmd)
      await pulsar(details.querySelector('button')!)
      expect(writeText).toHaveBeenCalledWith(cmd)
    } finally {
      if (previous) Object.defineProperty(navigator, 'clipboard', previous)
      else Reflect.deleteProperty(navigator, 'clipboard')
    }
  })

  it('turns it on, offers to add the host it is viewed at, and shows a new token once', async () => {
    await montar(<McpCard />)
    await esperar(() => texto().includes('Desactivado'))
    await pulsar(document.querySelector('input[role="switch"]')!)
    expect(api.updateMcp).toHaveBeenCalledWith({ enabled: true })
    await esperar(() => texto().includes('Activado'))

    // jsdom's page is at localhost, which is always allowed: no «Añadir».
    expect(texto()).not.toContain('que no está en la lista')

    api.createMcpToken.mockResolvedValue({
      token: { id: 1, name: 'LM Studio', scope: 'read', created_at: '2026-12-18 10:00:00', last_used_at: null },
      secret: 'emwmcp_secreto',
    })
    api.getMcp.mockResolvedValue({ ...estado, enabled: true, tokens: [
      { id: 1, name: 'LM Studio', scope: 'read', created_at: '2026-12-18 10:00:00', last_used_at: null }] })
    await escribir(document.querySelector<HTMLInputElement>('input[aria-label="Nombre del cliente"]')!, 'LM Studio')
    await pulsar(boton('Crear token'))
    expect(api.createMcpToken).toHaveBeenCalledWith('LM Studio', 'read')
    // Only one scope offered: no permission choice.
    expect(document.querySelector('select[aria-label="Permiso del token"]')).toBeNull()
    await esperar(() => document.querySelector<HTMLInputElement>('input[aria-label="Token de LM Studio"]'))
    expect(document.querySelector('pre')!.textContent).toContain('emwmcp_secreto')
    expect(texto()).toContain('sin usar todavía')

    api.revokeMcpToken.mockResolvedValue({ ...estado, enabled: true })
    await pulsar(boton('Revocar'))
    await pulsar([...document.querySelectorAll('.btn-danger')].find(b => b.textContent === 'Revocar'))
    expect(api.revokeMcpToken).toHaveBeenCalledWith(1)
    await esperar(() => texto().includes('Todavía no hay ningún token.'))
    // The revoked secret is gone from the card and from the configurations.
    expect(document.querySelector('input[aria-label="Token de LM Studio"]')).toBeNull()
    expect(document.querySelector('pre')!.textContent).not.toContain('emwmcp_secreto')
  })

  it('a failed re-read after creating a token does not report the creation as failed', async () => {
    api.getMcp.mockResolvedValue({ ...estado, enabled: true })
    api.createMcpToken.mockResolvedValue({
      token: { id: 3, name: 'Cliente', scope: 'read', created_at: '2026-12-18 10:00:00', last_used_at: null },
      secret: 'emwmcp_nuevo',
    })
    await montar(<McpCard />)
    await esperar(() => texto().includes('Activado'))
    api.getMcp.mockRejectedValue(new Error('relectura caída'))
    await escribir(document.querySelector<HTMLInputElement>('input[aria-label="Nombre del cliente"]')!, 'Cliente')
    await pulsar(boton('Crear token'))
    await esperar(() => document.querySelector<HTMLInputElement>('input[aria-label="Token de Cliente"]'))
    expect(texto()).not.toContain('relectura caída')
    expect(texto()).toContain('sin usar todavía')
  })

  it('lets the token be created with the sync permission when the server offers it', async () => {
    api.getMcp.mockResolvedValue({ ...estado, enabled: true, scopes: ['read', 'process'] })
    api.createMcpToken.mockResolvedValue({
      secret: 'emwmcp_s',
      token: { id: 2, name: 'Claude', scope: 'process', created_at: '2026-12-18 10:00:00', last_used_at: null },
    })
    await montar(<McpCard />)
    const select = await esperar(() => document.querySelector<HTMLSelectElement>('select[aria-label="Permiso del token"]'))
    expect([...select.options].map(o => o.textContent)).toEqual(['Solo lectura', 'Lectura y sincronizar'])
    select.value = 'process'
    select.dispatchEvent(new Event('change', { bubbles: true }))
    await escribir(document.querySelector<HTMLInputElement>('input[aria-label="Nombre del cliente"]')!, 'Claude')
    await pulsar(boton('Crear token'))
    expect(api.createMcpToken).toHaveBeenCalledWith('Claude', 'process')
  })
})
