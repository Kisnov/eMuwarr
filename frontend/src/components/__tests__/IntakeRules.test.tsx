// @vitest-environment jsdom
// Intake rules: read, save, edits made while saving, a failed read, and an answer for another folder.
import { act } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('../../api/instances', () => ({ getIntakeRules: vi.fn(), saveIntakeRules: vi.fn() }))

import { getIntakeRules, saveIntakeRules, type IntakeRulesResponse } from '../../api/instances'
import { createRoot } from 'react-dom/client'
import { IntakeRules } from '../IntakeRules'
import { boton, campo, desmontar, diferida, escribir, esperar, montar, pulsar, texto } from './dom'

const APAGADA: IntakeRulesResponse = {
  enabled: false, trackers: ['emu'], tag: '', anonymous: false, auto_upload: false,
  available_trackers: [{ id: 'emu', name: 'eMuwarez' }, { id: 'nobs', name: 'N.O.B.S' }],
}

beforeEach(() => {
  vi.mocked(getIntakeRules).mockReset()
  vi.mocked(saveIntakeRules).mockReset()
})
afterEach(desmontar)

describe('IntakeRules', () => {
  it('turns the folder on with its trackers and «Subir sola», and keeps focus on «Guardar»', async () => {
    vi.mocked(getIntakeRules).mockResolvedValue(APAGADA)
    vi.mocked(saveIntakeRules).mockImplementation(async (_id, r) => ({ ...APAGADA, ...r }))
    await montar(<IntakeRules instanceId={3} />)
    await esperar(() => texto().includes('Carpeta de entrada'))
    expect(boton('Guardar')!.getAttribute('aria-disabled')).toBe('true')
    await pulsar(campo<HTMLInputElement>('Preparar lo que llegue'))
    await pulsar(campo<HTMLInputElement>('N.O.B.S'))
    await pulsar(campo<HTMLInputElement>('Subir sola'))
    expect(texto()).toContain('Solo la encola si todas las comprobaciones')
    const guardar = boton('Guardar')!
    guardar.focus()
    await pulsar(guardar)
    await esperar(() => texto().includes('Guardado'))
    expect(saveIntakeRules).toHaveBeenCalledWith(3, {
      enabled: true, trackers: ['emu', 'nobs'], tag: '', anonymous: false, auto_upload: true })
    expect(document.activeElement).toBe(boton('Guardar'))
    expect(boton('Guardar')!.getAttribute('aria-disabled')).toBe('true')   // nothing left to save
  })

  it('says why a save failed and keeps what was typed', async () => {
    vi.mocked(getIntakeRules).mockResolvedValue({ ...APAGADA, enabled: true })
    const { ApiClientError } = await import('../../api/client')
    vi.mocked(saveIntakeRules).mockRejectedValue(new ApiClientError('El grupo no puede tener / ni barra', 400, null))
    await montar(<IntakeRules instanceId={3} />)
    await esperar(() => campo<HTMLInputElement>('Anónima'))
    await pulsar(campo<HTMLInputElement>('Anónima'))
    await pulsar(boton('Guardar'))
    await esperar(() => texto().includes('El grupo no puede tener'))
    expect(campo<HTMLInputElement>('Anónima')!.checked).toBe(true)
  })

  it('keeps what was typed while the save was on its way', async () => {
    vi.mocked(getIntakeRules).mockResolvedValue({ ...APAGADA, enabled: true })
    const slow = diferida<IntakeRulesResponse>()
    vi.mocked(saveIntakeRules).mockReturnValue(slow.promesa)
    await montar(<IntakeRules instanceId={3} />)
    const tagInput = () => document.querySelector<HTMLInputElement>('.inst-intake__tag') ?? undefined
    await escribir(await esperar(tagInput), 'A')
    await pulsar(boton('Guardar'))
    await escribir(tagInput(), 'B')
    await act(async () => { slow.resolver({ ...APAGADA, enabled: true, tag: 'A' }) })
    await esperar(() => texto().includes('Guardado'))
    expect(tagInput()!.value).toBe('B')
    expect(boton('Guardar')!.getAttribute('aria-disabled')).toBeNull()   // still to save
  })

  it('a tracker without a key, ticked again while its removal saved, is still there to see and untick', async () => {
    vi.mocked(getIntakeRules).mockResolvedValue({ ...APAGADA, enabled: true, trackers: ['emu', 'nobs'] })
    const slow = diferida<IntakeRulesResponse>()
    vi.mocked(saveIntakeRules).mockReturnValue(slow.promesa)
    await montar(<IntakeRules instanceId={3} />)
    await esperar(() => campo<HTMLInputElement>('eMuwarez'))
    await pulsar(campo<HTMLInputElement>('eMuwarez'))
    await pulsar(boton('Guardar'))
    await pulsar(campo<HTMLInputElement>('eMuwarez'))
    await act(async () => { slow.resolver({ ...APAGADA, enabled: true, trackers: ['nobs'],
      available_trackers: [{ id: 'nobs', name: 'N.O.B.S' }] }) })
    await esperar(() => texto().includes('Guardado'))
    expect(campo<HTMLInputElement>('eMuwarez')!.checked).toBe(true)
    await pulsar(campo<HTMLInputElement>('eMuwarez'))
    expect(campo<HTMLInputElement>('eMuwarez')).toBeFalsy()   // unticked: no longer offered
  })

  it('a failed read offers a retry', async () => {
    vi.mocked(getIntakeRules).mockRejectedValueOnce(new Error('red')).mockResolvedValue(APAGADA)
    await montar(<IntakeRules instanceId={3} />)
    await esperar(() => texto().includes('No se pudo cargar'))
    await pulsar(boton('Reintentar'))
    await esperar(() => texto().includes('Carpeta de entrada'))
  })

  it('drops the answer for a folder no longer shown', async () => {
    const slow = diferida<IntakeRulesResponse>()
    vi.mocked(getIntakeRules).mockImplementation(id =>
      id === 1 ? slow.promesa : Promise.resolve({ ...APAGADA, tag: 'SEGUNDA' }))
    const caja = document.createElement('div')
    document.body.appendChild(caja)
    const raiz = createRoot(caja)
    await act(async () => { raiz.render(<IntakeRules instanceId={1} />) })
    await act(async () => { raiz.render(<IntakeRules instanceId={2} />) })
    await act(async () => { slow.resolver({ ...APAGADA, enabled: true, tag: 'PRIMERA' }) })
    await esperar(() => texto().includes('Carpeta de entrada'))
    expect(campo<HTMLInputElement>('Preparar lo que llegue')!.checked).toBe(false)
    await act(async () => { raiz.unmount() })
  })
})
