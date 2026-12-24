// @vitest-environment jsdom
// El asistente de primera configuración: la key de eMuwarez va oculta, el aviso de «prueba la key» no es un error
// hasta que la prueba falla, y desde el paso siguiente a eMuwarez se puede volver atrás sin perder lo escrito.
import { act, StrictMode } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { SetupStatusResponse } from '../../types/api'

vi.mock('../../api/setup', () => ({
  setupAdmin: vi.fn(), setupTmdb: vi.fn(), setupTracker: vi.fn(), setupInstance: vi.fn(),
  setupQbit: vi.fn(), setupProviders: vi.fn(), setupImghosts: vi.fn(), setupComplete: vi.fn(),
}))
vi.mock('../../api/auth', () => ({ login: vi.fn() }))
vi.mock('../../api/library', () => ({ startLibrarySync: vi.fn() }))
vi.mock('../../api/settings', () => ({ fetchSettings: vi.fn(), updateSettings: vi.fn() }))
vi.mock('../../api/integrationTests', () => ({
  testTmdbConnection: vi.fn(), testEmuwarezConnection: vi.fn(), testTrackerConnection: vi.fn(), testArrConnection: vi.fn(),
  testQbitConnection: vi.fn(), testImghostConnection: vi.fn(),
}))

import { setupTracker, setupProviders } from '../../api/setup'
import { fetchSettings, updateSettings } from '../../api/settings'
import { testArrConnection, testEmuwarezConnection, testTrackerConnection } from '../../api/integrationTests'
import { SetupWizard } from '../SetupWizard'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const ESTADO: SetupStatusResponse = {
  initialized: false, admin_configured: true, tmdb_configured: false, tracker_configured: false,
  radarr_instances: 0, sonarr_instances: 0, next_step: 'emu',
}

let raiz: Root
let contenedor: HTMLDivElement

async function esperar() {
  await act(async () => { await new Promise(r => setTimeout(r, 0)) })
}

async function montar(estado: SetupStatusResponse = ESTADO, estricto = false) {
  contenedor = document.createElement('div')
  document.body.appendChild(contenedor)
  raiz = createRoot(contenedor)
  const asistente = <SetupWizard setupStatus={estado} onComplete={() => {}} />
  await act(async () => { raiz.render(estricto ? <StrictMode>{asistente}</StrictMode> : asistente) })
  await esperar()
}

function boton(texto: string): HTMLButtonElement | undefined {
  return [...contenedor.querySelectorAll('button')].find(b => b.textContent?.trim() === texto)
}

async function pulsar(el: HTMLElement) {
  await act(async () => { el.dispatchEvent(new MouseEvent('click', { bubbles: true })) })
  await esperar()
}

async function escribir(el: HTMLInputElement, valor: string) {
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(el, valor)
    el.dispatchEvent(new Event('input', { bubbles: true }))
  })
}

const titulo = () => contenedor.querySelector('h2')?.textContent ?? ''
const alertas = () => [...contenedor.querySelectorAll('[role="alert"]')].map(a => a.textContent ?? '')

beforeEach(() => {
  vi.mocked(fetchSettings).mockResolvedValue({ provider_priority_order: [], image_hosts_available: [] } as unknown as Awaited<ReturnType<typeof fetchSettings>>)
  vi.mocked(updateSettings).mockResolvedValue({} as Awaited<ReturnType<typeof updateSettings>>)
  vi.mocked(setupTracker).mockResolvedValue(undefined as unknown as Awaited<ReturnType<typeof setupTracker>>)
  vi.mocked(setupProviders).mockResolvedValue(undefined as unknown as Awaited<ReturnType<typeof setupProviders>>)
})

afterEach(async () => {
  await act(async () => { raiz.unmount() })
  contenedor.remove()
  vi.clearAllMocks()
})

describe('Asistente de primera configuración', () => {
  it('el título del paso dice cuántos hay', async () => {
    await montar()
    expect(contenedor.querySelector('.wizard-logo img')?.getAttribute('src')).toBe('/favicon.svg?v=2')
    expect(contenedor.querySelector('h2 img')?.getAttribute('alt')).toBe('eMuwarez')
    expect(titulo()).toBe('Tu tracker · paso 3 de 9')
  })

  it('la key de eMuwarez va oculta y se puede mostrar; lo que se envía no cambia', async () => {
    vi.mocked(testEmuwarezConnection).mockResolvedValue({ ok: true, service: 'emuwarez', status: 'ok', message: '' })
    await montar()
    const key = contenedor.querySelector<HTMLInputElement>('#setup-campo-4')!
    expect(key.type).toBe('password')
    await pulsar(contenedor.querySelector<HTMLButtonElement>('button[aria-label="Mostrar la key"]')!)
    expect(key.type).toBe('text')
    expect(contenedor.querySelector('button[aria-label="Ocultar la key"]')?.getAttribute('aria-pressed')).toBe('true')
    await escribir(key, 'clave-123')
    await pulsar(boton('Probar conexión')!)
    expect(testEmuwarezConnection).toHaveBeenCalledWith({ api_key: 'clave-123' })
    await pulsar(boton('Continuar')!)
    expect(setupTracker).toHaveBeenCalledWith('clave-123', 'emu')
  })

  describe('with several trackers to choose from', () => {
    const TRACKERS = [
      { id: 'emu', name: 'eMuwarez', url: 'https://emu-warez.com' }, { id: 'nobs', name: 'N.O.B.S', url: 'https://nobs.rawsmoke.net' },
    ]
    const elegir = async (id: string) => {
      const lista = contenedor.querySelector<HTMLSelectElement>('#setup-tracker')!
      await act(async () => { lista.value = id; lista.dispatchEvent(new Event('change', { bubbles: true })) })
      await esperar()
    }

    it('any tracker will do: its key is tested and saved, with no eMuwarez user nor group', async () => {
      vi.mocked(testTrackerConnection).mockResolvedValue({ ok: true, service: 'nobs', status: 'ok', message: '' })
      await montar({ ...ESTADO, trackers: TRACKERS })
      expect(contenedor.querySelector<HTMLSelectElement>('#setup-tracker')!.value).toBe('emu')
      await elegir('nobs')
      expect(contenedor.querySelector('h2 img')?.getAttribute('alt')).toBe('N.O.B.S')
      expect(contenedor.querySelector('label[for="setup-campo-4"]')?.textContent).toContain('API key de N.O.B.S')
      expect(contenedor.querySelector('#setup-campo-5')).toBeNull()
      expect(contenedor.querySelector<HTMLInputElement>('#setup-campo-6')!.value).toBe('')
      await escribir(contenedor.querySelector<HTMLInputElement>('#setup-campo-4')!, 'clave-nobs')
      await pulsar(boton('Probar conexión')!)
      expect(testTrackerConnection).toHaveBeenCalledWith('nobs', 'clave-nobs')
      expect(testEmuwarezConnection).not.toHaveBeenCalled()
      await pulsar(boton('Continuar')!)
      expect(setupTracker).toHaveBeenCalledWith('clave-nobs', 'nobs')
      // «Sin grupo» is saved: the default tag is eMuwarez's.
      expect(updateSettings).toHaveBeenCalledWith({ upload_sin_grupo: true })
      expect(titulo()).toContain('Instancias')
    })

    it('a group that is not saved leaves the key unsaved too, so a reload comes back to this step', async () => {
      vi.mocked(testTrackerConnection).mockResolvedValue({ ok: true, service: 'nobs', status: 'ok', message: '' })
      vi.mocked(updateSettings).mockRejectedValueOnce(new Error('sin red'))
      await montar({ ...ESTADO, trackers: TRACKERS })
      await elegir('nobs')
      await escribir(contenedor.querySelector<HTMLInputElement>('#setup-campo-4')!, 'clave-nobs')
      await pulsar(boton('Probar conexión')!)
      await pulsar(boton('Continuar')!)
      expect(setupTracker).not.toHaveBeenCalled()
      expect(contenedor.textContent).toContain('sin red')
      await pulsar(boton('Continuar')!)
      expect(setupTracker).toHaveBeenCalledWith('clave-nobs', 'nobs')
      expect(titulo()).toContain('Instancias')
    })

    it('an emptied eMuwarez group saves its default one, not whatever was saved before', async () => {
      vi.mocked(testEmuwarezConnection).mockResolvedValue({ ok: true, service: 'emuwarez', status: 'ok', message: '' })
      await montar({ ...ESTADO, trackers: TRACKERS })
      await escribir(contenedor.querySelector<HTMLInputElement>('#setup-campo-6')!, '')
      await escribir(contenedor.querySelector<HTMLInputElement>('#setup-campo-4')!, 'clave-emu')
      await pulsar(boton('Probar conexión')!)
      await pulsar(boton('Continuar')!)
      expect(updateSettings).toHaveBeenCalledWith({ default_release_tag: 'EMUWAREZ', upload_sin_grupo: false })
    })

    it('back from another tracker, a key already saved that passes the test is enough, and the group is back', async () => {
      vi.mocked(testEmuwarezConnection).mockResolvedValue({ ok: true, service: 'emuwarez', status: 'ok', message: '' })
      await montar({ ...ESTADO, trackers: TRACKERS })
      await elegir('nobs')
      await elegir('emu')
      await pulsar(boton('Probar conexión')!)
      await pulsar(boton('Continuar')!)
      expect(setupTracker).not.toHaveBeenCalled()
      expect(updateSettings).toHaveBeenCalledWith({ default_release_tag: 'EMUWAREZ', upload_sin_grupo: false })
      expect(titulo()).toContain('Instancias')
    })

    it('the key cannot change while it is being tested', async () => {
      let answer = (_: Awaited<ReturnType<typeof testTrackerConnection>>) => {}
      vi.mocked(testTrackerConnection).mockReturnValue(new Promise(resolve => { answer = resolve }))
      await montar({ ...ESTADO, trackers: TRACKERS })
      await elegir('nobs')
      const key = () => contenedor.querySelector<HTMLInputElement>('#setup-campo-4')!
      await escribir(key(), 'clave-nobs')
      await pulsar(boton('Probar conexión')!)
      expect(key().readOnly).toBe(true)
      await act(async () => answer({ ok: true, service: 'nobs', status: 'ok', message: '' }))
      expect(key().readOnly).toBe(false)
    })

    it('changing tracker keeps a group typed, and an emptied one goes back to the default', async () => {
      await montar({ ...ESTADO, trackers: TRACKERS })
      const group = () => contenedor.querySelector<HTMLInputElement>('#setup-campo-6')!
      await escribir(group(), '')
      await elegir('nobs')
      await elegir('emu')
      expect(group().value).toBe('EMUWAREZ')
      await escribir(group(), 'GRUPO')
      await elegir('nobs')
      expect(group().value).toBe('GRUPO')
    })

    it("changing tracker forgets the other one's key and its test", async () => {
      vi.mocked(testEmuwarezConnection).mockResolvedValue({ ok: true, service: 'emuwarez', status: 'ok', message: '' })
      await montar({ ...ESTADO, trackers: TRACKERS })
      await escribir(contenedor.querySelector<HTMLInputElement>('#setup-campo-4')!, 'clave-emu')
      await pulsar(boton('Probar conexión')!)
      expect(boton('Continuar')!.disabled).toBe(false)
      await elegir('nobs')
      expect(contenedor.querySelector<HTMLInputElement>('#setup-campo-4')!.value).toBe('')
      expect(boton('Continuar')!.disabled).toBe(true)
    })
  })

  it('antes de probar la key no hay ningún error; si la prueba falla, sí', async () => {
    vi.mocked(testEmuwarezConnection).mockResolvedValue({ ok: false, service: 'emuwarez', status: 'invalid_key', message: '' })
    await montar()
    expect(alertas()).toEqual([])
    expect(contenedor.textContent).toContain('Pulsa «Probar conexión»: hace falta una key válida para seguir.')
    expect(boton('Continuar')!.disabled).toBe(true)
    await escribir(contenedor.querySelector<HTMLInputElement>('#setup-campo-4')!, 'mala')
    await pulsar(boton('Probar conexión')!)
    expect(alertas().join(' ')).toContain('La key no ha pasado la prueba.')
    // El resultado de la prueba lleva su tono por clase, no por un color en línea.
    expect(contenedor.querySelector('.aj-resultado--error')?.textContent).toBe('✗ API key inválida')
  })

  it('desde Instancias se vuelve a eMuwarez con lo escrito; desde eMuwarez no hay «Atrás»', async () => {
    vi.mocked(testEmuwarezConnection).mockResolvedValue({ ok: true, service: 'emuwarez', status: 'ok', message: '' })
    await montar()
    expect(boton('Atrás')).toBeUndefined()
    await escribir(contenedor.querySelector<HTMLInputElement>('#setup-campo-4')!, 'clave-123')
    await pulsar(boton('Probar conexión')!)
    await pulsar(boton('Continuar')!)
    expect(titulo()).toContain('Instancias')
    await pulsar(boton('Atrás')!)
    expect(titulo()).toContain('Tu tracker')
    expect(contenedor.querySelector<HTMLInputElement>('#setup-campo-4')!.value).toBe('clave-123')
    // La prueba ya hecha sigue valiendo: se puede continuar sin repetirla.
    expect(boton('Continuar')!.disabled).toBe(false)
  })

  it('al cambiar de paso el foco va al título del nuevo; al abrir no se mueve', async () => {
    vi.mocked(testEmuwarezConnection).mockResolvedValue({ ok: true, service: 'emuwarez', status: 'ok', message: '' })
    await montar()
    const h2 = () => contenedor.querySelector('h2')!
    expect(document.activeElement).not.toBe(h2())
    await escribir(contenedor.querySelector<HTMLInputElement>('#setup-campo-4')!, 'clave-123')
    await pulsar(boton('Probar conexión')!)
    await pulsar(boton('Continuar')!)
    expect(titulo()).toContain('Instancias')
    expect(document.activeElement).toBe(h2())
    await pulsar(boton('Atrás')!)
    expect(titulo()).toContain('Tu tracker')
    expect(document.activeElement).toBe(h2())
  })

  it('al abrir no se mueve el foco tampoco en StrictMode, que repite los efectos', async () => {
    vi.mocked(testEmuwarezConnection).mockResolvedValue({ ok: true, service: 'emuwarez', status: 'ok', message: '' })
    await montar(ESTADO, true)
    const h2 = () => contenedor.querySelector('h2')!
    expect(document.activeElement).not.toBe(h2())
    await escribir(contenedor.querySelector<HTMLInputElement>('#setup-campo-4')!, 'clave-123')
    await pulsar(boton('Probar conexión')!)
    await pulsar(boton('Continuar')!)
    expect(document.activeElement).toBe(h2())
  })

  it('«Entiendo, continuar sin añadir instancias» habilita Continuar y se queda para poder desmarcarla', async () => {
    await montar({ ...ESTADO, tracker_configured: true, next_step: 'instances' })
    expect(titulo()).toContain('Instancias')
    expect(boton('Continuar')!.disabled).toBe(true)
    const casilla = () => [...contenedor.querySelectorAll('label')]
      .find(l => l.textContent?.includes('continuar sin añadir instancias'))?.querySelector('input')
    await pulsar(casilla()!)
    expect(boton('Continuar')!.disabled).toBe(false)
    expect(casilla()?.checked).toBe(true)
    await pulsar(casilla()!)
    expect(boton('Continuar')!.disabled).toBe(true)
  })

  it('al añadir una instancia, cada error sale en su campo, marcado como inválido', async () => {
    await montar({ ...ESTADO, tracker_configured: true, next_step: 'instances' })
    await escribir(contenedor.querySelector<HTMLInputElement>('#setup-campo-8')!, 'ftp://mal')
    await pulsar(boton('+ Añadir instancia')!)
    const nombre = contenedor.querySelector<HTMLInputElement>('#setup-campo-7')!
    const url = contenedor.querySelector<HTMLInputElement>('#setup-campo-8')!
    expect(nombre.getAttribute('aria-invalid')).toBe('true')
    expect(nombre.closest('.form-group')?.textContent).toContain('Escribe un nombre.')
    expect(url.closest('.form-group')?.textContent).toContain('La URL debe empezar por http://')
    expect(contenedor.querySelector<HTMLInputElement>('#setup-campo-9')!.getAttribute('aria-invalid')).toBe('true')
    expect(testArrConnection).not.toHaveBeenCalled()
  })

  it('probar la key de eMuwarez vacía no saca la alerta roja: el resultado ya dice «Sin configurar»', async () => {
    vi.mocked(testEmuwarezConnection).mockResolvedValue({ ok: false, service: 'emuwarez', status: 'not_configured', message: '' })
    await montar()
    await pulsar(boton('Probar conexión')!)
    expect(contenedor.textContent).toContain('Sin configurar')
    expect(alertas().join(' ')).not.toContain('La key no ha pasado la prueba.')
    expect(contenedor.textContent).toContain('Pulsa «Probar conexión»: hace falta una key válida para seguir.')
  })

  it('tras recargar en un paso posterior no ofrece volver a uno sin su prueba hecha', async () => {
    await montar({ ...ESTADO, tracker_configured: true, next_step: 'tmdb' })
    expect(titulo()).toContain('TMDb')
    expect(boton('Atrás')).toBeUndefined()
  })

  it.each([['emu', 0], ['providers', 1]] as const)('at the step «%s» asks for the settings %i times: the first run has no session until later (401)', async (next_step, times) => {
    vi.mocked(fetchSettings).mockClear()
    await montar({ ...ESTADO, tracker_configured: times > 0, tmdb_configured: times > 0, next_step })
    expect(fetchSettings).toHaveBeenCalledTimes(times)
  })

  it('«Continuar» en proveedores guarda el orden y apunta el paso en el servidor, para que recargar retome en Imágenes', async () => {
    await montar({ ...ESTADO, tracker_configured: true, tmdb_configured: true, next_step: 'providers' })
    expect(titulo()).toContain('Proveedores de vídeo')
    await pulsar(boton('Continuar')!)
    expect(updateSettings).toHaveBeenCalledWith({ provider_priority_order: expect.arrayContaining(['MAX']) })
    expect(setupProviders).toHaveBeenCalledTimes(1)
    // El orden se guarda antes de apuntar el paso.
    expect(vi.mocked(updateSettings).mock.invocationCallOrder[0]).toBeLessThan(vi.mocked(setupProviders).mock.invocationCallOrder[0])
    expect(titulo()).toContain('Imágenes')
  })

  it('«Continuar» before the saved order arrives does not write the built-in one over it', async () => {
    vi.mocked(updateSettings).mockClear()
    vi.mocked(fetchSettings).mockReturnValueOnce(new Promise(() => {}))
    await montar({ ...ESTADO, tracker_configured: true, tmdb_configured: true, next_step: 'providers' })
    await pulsar(boton('Continuar')!)
    expect(updateSettings).not.toHaveBeenCalled()
    expect(titulo()).toContain('Imágenes')
  })

  it('si el servidor no apunta el paso de proveedores, se queda en él con el error', async () => {
    vi.mocked(setupProviders).mockRejectedValueOnce(new Error('No se pudo guardar el paso'))
    await montar({ ...ESTADO, tracker_configured: true, tmdb_configured: true, next_step: 'providers' })
    await pulsar(boton('Continuar')!)
    expect(titulo()).toContain('Proveedores de vídeo')
    expect(alertas().join(' ')).toContain('No se pudo guardar el paso')
  })
})
