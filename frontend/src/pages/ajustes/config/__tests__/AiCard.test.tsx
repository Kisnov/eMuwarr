// @vitest-environment jsdom
// «Asistente de IA»: a load that answers late never undoes a change, a save locks the fields while it runs, and
// typed edits count as unsaved changes when leaving.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { AiStatus } from '../../../../api/ai'
import { boton, desmontar, diferida, escribir, esperar, montar, pulsar, repintar, texto } from '../../../../components/__tests__/dom'
import { hasUnsavedChanges } from '../../../../utils/unsavedGuard'

const estado: AiStatus = {
  enabled: false, api_type: 'openai-chat', base_url: 'http://ollama:11434/v1', model: 'qwen3:8b',
  api_key_configured: false, api_key_masked: null, api_types: ['openai-chat', 'anthropic-messages'],
}

const api = vi.hoisted(() => ({ getAi: vi.fn(), updateAi: vi.fn(), testAi: vi.fn() }))
vi.mock('../../../../api/ai', () => api)

import { AiCard } from '../AiCard'

const modelo = () => document.querySelector<HTMLInputElement>('input[placeholder="qwen3:8b"]') ?? undefined

beforeEach(() => {
  api.getAi.mockResolvedValue(estado)
  api.updateAi.mockImplementation(async (body: Partial<AiStatus>) => ({ ...estado, ...body }))
})
afterEach(async () => { await desmontar(); vi.clearAllMocks() })

describe('AiCard', () => {
  it('keeps the switch on when a load started before turning it on answers later', async () => {
    await montar(<AiCard />)
    await esperar(() => texto().includes('Desactivado'))
    const tarde = diferida<AiStatus>()
    api.getAi.mockReturnValueOnce(tarde.promesa)
    await repintar(<AiCard open={false} />)
    await repintar(<AiCard open />)  // a reload is in flight
    await pulsar(document.querySelector('input[role="switch"]')!)
    await esperar(() => texto().includes('Activado'))
    tarde.resolver(estado)  // the old «off» arrives after the change
    await new Promise(r => setTimeout(r, 0))
    expect(texto()).toContain('Activado')
    expect(texto()).not.toContain('Desactivado')
  })

  it('locks the fields while saving and counts typed edits as unsaved', async () => {
    await montar(<AiCard />)
    await esperar(() => texto().includes('Desactivado'))
    expect(hasUnsavedChanges()).toBe(false)
    await escribir(modelo(), 'otro')
    expect(hasUnsavedChanges()).toBe(true)
    const guardado = diferida<AiStatus>()
    api.updateAi.mockReturnValueOnce(guardado.promesa)
    await pulsar(boton('Guardar la conexión'))
    expect(modelo()!.disabled).toBe(true)
    guardado.resolver({ ...estado, model: 'otro' })
    await esperar(() => !modelo()!.disabled)
    expect(modelo()!.value).toBe('otro')
    expect(hasUnsavedChanges()).toBe(false)
  })
})
