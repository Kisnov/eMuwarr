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

// The status badge, read whole: «Desactivado» contains «Activado».
const insignia = () => document.querySelector('.aj-estado')?.textContent ?? null
const modelo = () => document.querySelector<HTMLInputElement>('input[placeholder="qwen3:8b"]') ?? undefined

beforeEach(() => {
  api.getAi.mockResolvedValue(estado)
  api.updateAi.mockImplementation(async (body: Partial<AiStatus>) => ({ ...estado, ...body }))
})
afterEach(async () => { await desmontar(); vi.clearAllMocks() })

describe('AiCard', () => {
  it('keeps the switch on when a load started before turning it on answers later', async () => {
    await montar(<AiCard />)
    await esperar(() => insignia() === 'Desactivado')
    const tarde = diferida<AiStatus>()
    api.getAi.mockReturnValueOnce(tarde.promesa)
    await repintar(<AiCard open={false} />)
    await repintar(<AiCard open />)  // a reload is in flight
    await pulsar(document.querySelector('input[role="switch"]')!)
    await esperar(() => insignia() === 'Activado')
    tarde.resolver(estado)  // the old «off» arrives after the change
    await new Promise(r => setTimeout(r, 0))
    expect(insignia()).toBe('Activado')
  })

  it('locks the fields while saving and counts typed edits as unsaved', async () => {
    await montar(<AiCard />)
    await esperar(() => insignia() === 'Desactivado')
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

  // A reload that starts and answers while a change is still waiting for the server may carry the state from before
  // it: it is dropped, so nothing on screen moves until the change itself answers.
  async function recargaDurante(respuesta: AiStatus) {
    const antes = modelo()!.value
    const estadoAntes = insignia()
    api.getAi.mockResolvedValueOnce(respuesta)
    await repintar(<AiCard open={false} />)
    await repintar(<AiCard open />)
    await new Promise(r => setTimeout(r, 0))
    expect(api.getAi.mock.calls.length).toBeGreaterThanOrEqual(2)
    expect(modelo()!.value).toBe(antes)
    expect(insignia()).toBe(estadoAntes)
  }

  it('drops a load that answers while turning the switch on is pending', async () => {
    await montar(<AiCard />)
    await esperar(() => insignia() === 'Desactivado')
    const cambio = diferida<AiStatus>()
    api.updateAi.mockReturnValueOnce(cambio.promesa)
    await pulsar(document.querySelector('input[role="switch"]')!)
    await recargaDurante({ ...estado, model: 'viejo' })
    api.getAi.mockResolvedValue({ ...estado, enabled: true })  // the server, once the change is in
    cambio.resolver({ ...estado, enabled: true })
    await esperar(() => insignia() === 'Activado')
    expect(insignia()).toBe('Activado')
  })

  it('drops a load that answers while a save is pending', async () => {
    await montar(<AiCard />)
    await esperar(() => insignia() === 'Desactivado')
    await escribir(modelo(), 'otro')
    const guardado = diferida<AiStatus>()
    api.updateAi.mockReturnValueOnce(guardado.promesa)
    await pulsar(boton('Guardar la conexión'))
    await recargaDurante({ ...estado, enabled: true, model: 'viejo' })
    api.getAi.mockResolvedValue({ ...estado, model: 'otro' })
    guardado.resolver({ ...estado, model: 'otro' })
    await esperar(() => !modelo()!.disabled)
    expect(modelo()!.value).toBe('otro')
    expect(hasUnsavedChanges()).toBe(false)
  })

  it('drops a load that answers while removing the key is pending', async () => {
    const conClave = { ...estado, api_key_configured: true, api_key_masked: 'sk-…abcd' }
    api.getAi.mockResolvedValue(conClave)
    await montar(<AiCard />)
    await esperar(() => texto().includes('Quitar la clave'))
    const quitada = diferida<AiStatus>()
    api.updateAi.mockReturnValueOnce(quitada.promesa)
    await pulsar(boton('Quitar la clave'))
    await recargaDurante({ ...conClave, model: 'viejo' })
    api.getAi.mockResolvedValue(estado)
    quitada.resolver(estado)
    await esperar(() => !texto().includes('Quitar la clave'))
    expect(texto()).not.toContain('sk-…abcd')
  })

  it('loads again after a connection test during which a load was dropped', async () => {
    await montar(<AiCard />)
    await esperar(() => insignia() === 'Desactivado')
    const prueba = diferida<{ ok: boolean; message: string }>()
    api.testAi.mockReturnValueOnce(prueba.promesa)
    await pulsar(boton('Probar conexión'))
    await recargaDurante({ ...estado, enabled: true })
    api.getAi.mockResolvedValueOnce({ ...estado, enabled: true })  // turned on elsewhere meanwhile
    prueba.resolver({ ok: true, message: 'ok' })
    await esperar(() => insignia() === 'Activado')
  })
})
