// @vitest-environment jsdom
// Instancias: editar dice qué se edita y no pierde el foco; el botón de añadir no cambia de significado.
// The app's tsconfig has no Node types; the tests run in Node under Vitest (as in themeTokens.test.ts).
// @ts-expect-error -- see above
import { readFileSync } from 'node:fs'
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { InstanceSafeResponse, SyncResponse } from '../../types/api'

vi.mock('../../api/instances', () => ({
  getInstances: vi.fn(), addInstance: vi.fn(), updateInstance: vi.fn(), testInstance: vi.fn(),
  syncInstance: vi.fn(), deleteInstance: vi.fn(),
  // A folder's «Carpeta de entrada» has its own tests (components/__tests__/IntakeRules.test.tsx): it never loads here.
  getIntakeRules: vi.fn(() => new Promise(() => {})), saveIntakeRules: vi.fn(),
}))
vi.mock('../../api/dashboard', () => ({ getDashboardSummary: vi.fn() }))
vi.mock('../../api/integrationTests', () => ({ testArrConnection: vi.fn() }))
let onEvent: () => unknown = () => {}
vi.mock('../../hooks/useRefrescoPorAvisos', () => ({
  useRefrescoPorAvisos: (_types: string[], reload: () => unknown) => { onEvent = reload },
}))
vi.mock('../../api/scheduledTasks', () => ({ getScheduledTasks: vi.fn() }))

import { addInstance, deleteInstance, getInstances, syncInstance, testInstance, updateInstance } from '../../api/instances'
import { getDashboardSummary } from '../../api/dashboard'
import { getScheduledTasks, type ScheduledTask } from '../../api/scheduledTasks'
import { InstancesPage } from '../InstancesPage'
import { ApiClientError } from '../../api/client'
import { elegir, escribir } from '../../components/__tests__/dom'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const INSTANCIA: InstanceSafeResponse = {
  id: 7, type: 'radarr', name: 'Radarr HD', url: 'http://radarr:7878', api_key_masked: 'abcd****', enabled: true,
  is_4k: false, is_anime: false, last_test_status: null, last_test_at: null, created_at: '2026-11-01T10:00:00', updated_at: null,
}

/** A sync as the server lists it: going on, or how it ended. */
const goingOn = { id: 'r1', running: true, result: null, error: null, finished_at: null }
const synced = (result: SyncResponse) => ({ ...goingOn, running: false, result, finished_at: '2026-12-12T10:00:00+00:00' })
const launched = { status: 'started', run: goingOn }
/** «Sincronizar» answers at once, and from then on the server lists `after`. */
function syncThenList(after: InstanceSafeResponse) {
  vi.mocked(syncInstance).mockImplementation(async () => {
    vi.mocked(getInstances).mockResolvedValue([after])
    return launched
  })
}

let raiz: Root
let contenedor: HTMLDivElement

async function esperar() {
  await act(async () => { await new Promise(r => setTimeout(r, 0)) })
}
// Lo que el componente deja para el siguiente fotograma (mover el foco).
async function fotograma() {
  await act(async () => { await new Promise(r => requestAnimationFrame(() => r(null))) })
}

async function montar(onNavigate?: (page: string) => void) {
  contenedor = document.createElement('div')
  document.body.appendChild(contenedor)
  raiz = createRoot(contenedor)
  await act(async () => { raiz.render(<InstancesPage onNavigate={onNavigate} />) })
  await esperar()
}

function boton(texto: string): HTMLButtonElement {
  const b = [...contenedor.querySelectorAll('button')].find(x => x.textContent?.trim() === texto)
  if (!b) throw new Error(`No hay botón «${texto}»`)
  return b
}

async function pulsar(el: HTMLElement) {
  await act(async () => { el.dispatchEvent(new MouseEvent('click', { bubbles: true })) })
  await esperar()
}

beforeEach(() => {
  vi.mocked(getInstances).mockResolvedValue([structuredClone(INSTANCIA)])
  vi.mocked(getDashboardSummary).mockResolvedValue({ instancias_caidas: [] } as unknown as Awaited<ReturnType<typeof getDashboardSummary>>)
  vi.mocked(getScheduledTasks).mockResolvedValue([])
  window.history.replaceState(null, '', '/instances')
})

afterEach(async () => {
  await act(async () => { raiz.unmount() })
  contenedor.remove()
  vi.clearAllMocks()
})

describe('Instancias', () => {
  it('one panel with a row per instance; the address leads the data line under the name', async () => {
    vi.mocked(getInstances).mockResolvedValue([structuredClone(INSTANCIA), { ...structuredClone(INSTANCIA), id: 99, name: 'Otra' }])
    await montar()
    const lista = contenedor.querySelector('ul.inst-lista.placeholder-card')!
    expect([...lista.querySelectorAll(':scope > li.inst-tarjeta .inst-titulo')].map(h => h.textContent)).toEqual([INSTANCIA.name, 'Otra'])
    const url = lista.querySelector('.inst-datos > .inst-datos__url')!
    expect(url.querySelector('dt')!.textContent).toBe('URL')
    expect(url.querySelector('dd.instance-card-url')!.textContent).toBe(INSTANCIA.url)
  })

  it('«Editar» enseña qué instancia se edita, lleva el foco al primer campo y «Cancelar» lo devuelve a «Editar»', async () => {
    await montar()
    await pulsar(contenedor.querySelector<HTMLButtonElement>('button[aria-label="Editar Radarr HD"]')!)
    await fotograma()
    expect(contenedor.querySelector('.inst-titulo-edicion')?.textContent).toBe('Editar «Radarr HD»')
    const nombre = contenedor.querySelector<HTMLInputElement>('#inst-edicion-7 input')!
    expect(nombre.value).toBe('Radarr HD')
    expect(document.activeElement).toBe(nombre)
    expect(nombre.labels?.[0]?.textContent).toContain('máx. 15')
    // Un solo principal a la vista: con la edición abierta, el de la cabecera se apaga como en el alta.
    expect(boton('+ Añadir instancia').disabled).toBe(true)
    await pulsar(boton('Cancelar'))
    await fotograma()
    expect(document.activeElement).toBe(contenedor.querySelector('button[aria-label="Editar Radarr HD"]'))
    expect(boton('+ Añadir instancia').disabled).toBe(false)
  })

  it('el botón de la cabecera no se convierte en «Cancelar»: se desactiva y el formulario lleva su propio «Cancelar»', async () => {
    await montar()
    const anadir = boton('+ Añadir instancia')
    await pulsar(anadir)
    await fotograma()
    expect(anadir.textContent).toBe('+ Añadir instancia')
    expect(anadir.disabled).toBe(true)
    expect(anadir.getAttribute('aria-expanded')).toBe('true')
    expect(contenedor.querySelector('#inst-nueva')!.contains(document.activeElement)).toBe(true)
    await pulsar(boton('Cancelar'))
    await fotograma()
    expect(contenedor.querySelector('#inst-nueva')).toBeNull()
    expect(anadir.disabled).toBe(false)
    expect(document.activeElement).toBe(anadir)
  })

  it('abierto desde el estado vacío, «Cancelar» devuelve el foco a ese botón y no al de la cabecera', async () => {
    vi.mocked(getInstances).mockResolvedValue([])
    await montar()
    const delVacio = contenedor.querySelector<HTMLButtonElement>('.empty-state button, [class*="empty"] button')!
    expect(delVacio.textContent).toBe('+ Añadir instancia')
    await act(async () => { delVacio.focus() })
    await pulsar(delVacio)
    await fotograma()
    await pulsar(boton('Cancelar'))
    await fotograma()
    expect(document.activeElement).toBe(delVacio)
  })
})

// El control de un Campo: su etiqueta apunta a él con `for`. null si no está.
function control<T extends HTMLElement = HTMLInputElement>(etiqueta: string): T | null {
  const label = [...contenedor.querySelectorAll('label')].find(l => l.textContent?.trim().startsWith(etiqueta))
  return ((label && document.getElementById(label.htmlFor)) ?? null) as T | null
}
const botonSiHay = (texto: string) => [...contenedor.querySelectorAll('button')].find(x => x.textContent?.trim() === texto)

const CARPETA: InstanceSafeResponse = {
  ...INSTANCIA, id: 8, type: 'carpeta', name: 'Manual', url: '/data/torrents/manual', api_key_masked: '',
}

describe('Carpeta manual', () => {
  it('en el alta pide nombre y ruta, sin URL, API key, 4K ni Anime, y la envía sin clave', async () => {
    vi.mocked(addInstance).mockResolvedValue({ ok: true, message: 'creada' })
    await montar()
    await pulsar(boton('+ Añadir instancia'))
    await elegir(control<HTMLSelectElement>('Tipo')!, 'carpeta')
    expect(control('URL')).toBeNull()
    expect(control('API key')).toBeNull()
    const alta = contenedor.querySelector('#inst-nueva')!
    expect(alta.textContent).not.toContain('4K')
    // Una ruta sin guardar no se puede probar: se comprueba al añadirla.
    expect(alta.textContent).not.toContain('Probar conexión')
    const ruta = control('Ruta de la carpeta')!
    expect(ruta.placeholder).toBe('/data/torrents/manual')
    expect(ruta.classList.contains('inst-ruta')).toBe(true)
    expect(ruta.parentElement!.textContent).toContain('mismo disco que la carpeta de subidas')

    await escribir(control('Nombre')!, 'Manual')
    await escribir(ruta, 'data/torrents/manual')
    await pulsar(boton('Añadir'))
    expect(contenedor.textContent).toContain('La ruta tiene que ser absoluta: empieza por /.')
    expect(addInstance).not.toHaveBeenCalled()

    await escribir(ruta, ' /data/torrents/manual ')
    await pulsar(boton('Añadir'))
    expect(addInstance).toHaveBeenCalledWith({
      type: 'carpeta', name: 'Manual', url: '/data/torrents/manual', api_key: '', is_4k: false, is_anime: false,
    })
  })

  it('volver de carpeta a Radarr vacía la ruta y devuelve la URL y la API key', async () => {
    await montar()
    await pulsar(boton('+ Añadir instancia'))
    await elegir(control<HTMLSelectElement>('Tipo')!, 'carpeta')
    await escribir(control('Ruta de la carpeta')!, '/data/manual')
    await elegir(control<HTMLSelectElement>('Tipo')!, 'radarr')
    expect(control('URL')!.value).toBe('')
    expect(control('API key')).not.toBeNull()
    expect(control('Ruta de la carpeta')).toBeNull()
  })

  it('su tarjeta enseña la ruta y no la clave, y sus botones comprueban y escanean la carpeta', async () => {
    vi.mocked(getInstances).mockResolvedValue([structuredClone(CARPETA)])
    vi.mocked(testInstance).mockResolvedValue({
      ok: true, instance_id: 8, instance_name: 'Manual', version: null, username: null, error: null, message: '12 vídeos en la carpeta',
    })
    syncThenList({ ...structuredClone(CARPETA), sync_run: synced({
      imported: 12, missing: 0, errors: [], message: "Carpeta 'Manual' escaneada: 12 vídeos, 3 por identificar en TMDb",
    }) })
    await montar()
    const tarjeta = contenedor.querySelector('.inst-tarjeta')!
    expect(tarjeta.querySelector('.instance-card-url')!.textContent).toBe('/data/torrents/manual')
    // The path leads the data line under the name, named for a screen reader.
    expect(tarjeta.querySelector('.inst-datos > .inst-datos__url dt')!.textContent).toBe('Ruta de la carpeta')
    // A long path is capped so the date still fits beside it.
    expect(readFileSync('src/styles/tareas-instancias.css', 'utf8')).toMatch(/\.inst-datos > \.inst-datos__url \{[^}]*max-width: min\(100%, 40ch\)/)
    expect(tarjeta.textContent).not.toContain('API key')
    expect(botonSiHay('Probar conexión')).toBeUndefined()
    expect(botonSiHay('Sincronizar')).toBeUndefined()
    await pulsar(boton('Comprobar carpeta'))
    expect(testInstance).toHaveBeenCalledWith(8)
    // Beside the list the result shows once, in the panel; the row keeps only its health pill.
    const panel = () => contenedor.querySelector('.inst-panel')!
    expect(panel().textContent).toContain('12 vídeos en la carpeta')
    expect(tarjeta.textContent).not.toContain('12 vídeos en la carpeta')
    await pulsar(boton('Escanear'))
    expect(syncInstance).toHaveBeenCalledWith(8, undefined)
    expect(panel().textContent).toContain('12 vídeos, 3 por identificar en TMDb')
    expect(tarjeta.textContent).not.toContain('por identificar en TMDb')
  })

  it('lo que conviene mirar de la carpeta sale como aviso, no en verde', async () => {
    vi.mocked(getInstances).mockResolvedValue([structuredClone(CARPETA)])
    vi.mocked(testInstance).mockResolvedValue({
      ok: true, instance_id: 8, instance_name: 'Manual', version: null, username: null, error: null,
      message: '12 vídeos en la carpeta', warning: 'La carpeta está fuera de las rutas permitidas para subir (Ajustes)',
    })
    await montar()
    await pulsar(boton('Comprobar carpeta'))
    const panel = contenedor.querySelector('.inst-panel')!
    expect(panel.textContent).toContain('12 vídeos en la carpeta. La carpeta está fuera de las rutas permitidas')
    expect(panel.querySelector('.inst-resultado--aviso')).not.toBeNull()
  })

  it('si la carpeta no se puede leer lo dice tal cual', async () => {
    vi.mocked(getInstances).mockResolvedValue([structuredClone(CARPETA)])
    vi.mocked(testInstance).mockResolvedValue({
      ok: false, instance_id: 8, instance_name: 'Manual', version: null, username: null,
      error: 'No existe o no se puede leer la carpeta /data/torrents/manual dentro del contenedor',
    })
    await montar()
    await pulsar(boton('Comprobar carpeta'))
    expect(contenedor.querySelector('.inst-resultado--error')!.textContent)
      .toBe('No existe o no se puede leer la carpeta /data/torrents/manual dentro del contenedor')
  })

  it('al editarla cambia la ruta, sin campo de clave ni prueba de conexión', async () => {
    vi.mocked(getInstances).mockResolvedValue([structuredClone(CARPETA)])
    vi.mocked(updateInstance).mockResolvedValue({ ...CARPETA, url: '/data/otra' })
    await montar()
    await pulsar(contenedor.querySelector<HTMLButtonElement>('button[aria-label="Editar Manual"]')!)
    expect(control('API key')).toBeNull()
    expect(botonSiHay('Probar conexión')).toBeUndefined()
    const ruta = control('Ruta de la carpeta')!
    expect(ruta.value).toBe('/data/torrents/manual')
    await escribir(ruta, 'otra')
    await pulsar(boton('Guardar cambios'))
    expect(contenedor.textContent).toContain('La ruta tiene que ser absoluta: empieza por /.')
    expect(updateInstance).not.toHaveBeenCalled()
    await escribir(ruta, '/data/otra')
    await pulsar(boton('Guardar cambios'))
    expect(updateInstance).toHaveBeenCalledWith(8, expect.objectContaining({ url: '/data/otra', api_key: undefined }))
  })
})

describe('List and panel', () => {
  const SECOND: InstanceSafeResponse = { ...INSTANCIA, id: 9, name: 'Sonarr', type: 'sonarr', url: 'http://sonarr:8989' }
  const ago = (min: number) => new Date(Date.now() - min * 60_000).toISOString()
  const REASON = '192.168.1.50:8989 rechaza la conexión: ¿está encendido y en ese puerto?'

  it('opens the first instance that does not respond, and a row click opens another one in the address', async () => {
    vi.mocked(getInstances).mockResolvedValue([structuredClone(INSTANCIA), { ...structuredClone(SECOND), item_count: 42 }])
    vi.mocked(getDashboardSummary).mockResolvedValue({
      instancias_caidas: [{ id: 9, nombre: 'Sonarr', tipo: 'sonarr', ultima_sincronizacion: null }],
    } as unknown as Awaited<ReturnType<typeof getDashboardSummary>>)
    await montar()
    await esperar()
    expect(contenedor.querySelector('.inst-panel__name')!.textContent).toBe('Sonarr')
    expect(contenedor.querySelector('[data-instance="9"]')!.getAttribute('aria-current')).toBe('true')
    expect(contenedor.querySelector('.inst-facts')!.textContent).toContain('42 series')

    await pulsar(contenedor.querySelector<HTMLButtonElement>('[data-instance="7"]')!)
    expect(contenedor.querySelector('.inst-panel__name')!.textContent).toBe('Radarr HD')
    expect(window.location.pathname).toBe('/instances/7')
  })

  it('counts the titles with their noun, singular at one', async () => {
    vi.mocked(getInstances).mockResolvedValue([
      { ...structuredClone(INSTANCIA), item_count: 1 }, { ...structuredClone(SECOND), item_count: 1 },
      { ...structuredClone(CARPETA), item_count: 1 },
    ])
    await montar()
    const counts = [...contenedor.querySelectorAll('.inst-datos__count dd')].map(d => d.textContent)
    expect(counts).toEqual(['1 película', '1 serie', '1 título'])
  })

  it('a failed sync newer than a passed test: red row with its reason, counted, opened first, said when jumped to', async () => {
    vi.mocked(getInstances).mockResolvedValue([
      { ...structuredClone(INSTANCIA), last_test_status: 'ok', last_test_at: ago(60) },
      { ...structuredClone(SECOND), last_test_status: 'ok', last_test_at: ago(60),
        last_sync: { at: ago(5), imported: 0, missing: 0, error: REASON } },
    ])
    await montar()
    await esperar()
    const row = contenedor.querySelector('[data-instance-row="9"]')!
    expect(row.classList.contains('inst-row--error')).toBe(true)
    expect(row.querySelector('.inst-estado')!.textContent).toBe('Error al sincronizar')
    const reason = row.querySelector<HTMLElement>('.inst-row__reason')!
    expect(reason.title).toBe(`Última sincronización: ${REASON}`)
    expect(contenedor.querySelector('[data-instance-row="7"] .inst-row__reason')).toBeNull()
    // Opened first; the panel's pill says the same and its status line gives the whole reason in red.
    expect(contenedor.querySelector('.inst-panel__name')!.textContent).toBe('Sonarr')
    expect(contenedor.querySelector('.inst-panel__title-row .inst-estado--error')!.textContent).toBe('Error al sincronizar')
    expect(contenedor.querySelector('.inst-status .inst-status__reason--error')!.textContent).toBe(REASON)

    await pulsar(contenedor.querySelector<HTMLButtonElement>('[data-instance="7"]')!)
    const pill = boton('1 con error')
    await pulsar(pill)
    expect(contenedor.querySelector('.inst-panel__name')!.textContent).toBe('Sonarr')
    expect([...contenedor.querySelectorAll('.solo-lector[role="status"]')].map(x => x.textContent)).toContain('Abierta: Sonarr')
  })

  it('a partial sync is a warning, not counted as an error', async () => {
    vi.mocked(getInstances).mockResolvedValue([
      { ...structuredClone(INSTANCIA), last_sync: { at: ago(5), imported: 40, missing: 1, error: 'timeout en la página 3', partial: true } },
    ])
    await montar()
    expect(contenedor.querySelector('.inst-row .inst-estado--aviso')!.textContent).toBe('Sincronizada con errores')
    expect(contenedor.querySelector('.inst-row__reason--aviso')).not.toBeNull()
    expect(botonSiHay('1 con error')).toBeUndefined()
    expect(contenedor.querySelector('.inst-status')!.textContent).toContain('40 importados, 1 no disponible')
  })

  it('the arrow keys move along the list and open the instance they land on', async () => {
    vi.mocked(getInstances).mockResolvedValue([structuredClone(INSTANCIA), structuredClone(SECOND)])
    await montar()
    const first = contenedor.querySelector<HTMLButtonElement>('[data-instance="7"]')!
    expect(first.tabIndex).toBe(0)
    expect(contenedor.querySelector<HTMLButtonElement>('[data-instance="9"]')!.tabIndex).toBe(-1)
    await act(async () => { first.focus() })
    await act(async () => { first.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowDown', bubbles: true })) })
    expect(document.activeElement).toBe(contenedor.querySelector('[data-instance="9"]'))
    expect(contenedor.querySelector('.inst-panel__name')!.textContent).toBe('Sonarr')
  })

  it('Tab from the open row reaches the panel before «Ver en Tareas»', async () => {
    vi.mocked(getScheduledTasks).mockResolvedValue([
      { task_key: 'sync-library', name: 'Sincronizar bibliotecas', enabled: true, interval_minutes: 30, run_at: null,
        last_status: 'completed', last_summary: 'ok', last_run_at: ago(3), description: '' } as unknown as ScheduledTask,
    ])
    await montar(() => {})
    await esperar()
    const row = contenedor.querySelector('[data-instance="7"]')!
    const probar = boton('Probar conexión')
    const link = [...contenedor.querySelectorAll('a')].find(a => a.textContent === 'Ver en Tareas')!
    expect(row.compareDocumentPosition(probar) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    expect(probar.compareDocumentPosition(link) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    expect(contenedor.querySelector('.inst-panel')!.compareDocumentPosition(link) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  })

  it('Probar keeps the focus while it runs and after, and a second press does nothing', async () => {
    let finish: (v: Awaited<ReturnType<typeof testInstance>>) => void = () => {}
    vi.mocked(testInstance).mockImplementation(() => new Promise(r => { finish = r }))
    await montar()
    const probar = boton('Probar conexión')
    await act(async () => { probar.focus() })
    await pulsar(probar)
    const busy = boton('Probando…')
    expect(busy.getAttribute('aria-disabled')).toBe('true')
    expect(busy.disabled).toBe(false)
    expect(document.activeElement).toBe(busy)
    await pulsar(busy)
    expect(testInstance).toHaveBeenCalledTimes(1)
    await act(async () => { finish({ ok: true, instance_id: 7, instance_name: 'Radarr HD', version: '5.0', username: null, error: null }) })
    await esperar()
    const after = boton('Probar conexión')
    expect(after.hasAttribute('aria-disabled')).toBe(false)
    expect(document.activeElement).toBe(after)
  })

  it('Sincronizar keeps the focus while it runs', async () => {
    let finish: (v: Awaited<ReturnType<typeof syncInstance>>) => void = () => {}
    vi.mocked(syncInstance).mockImplementation(() => new Promise(r => { finish = r }))
    await montar()
    const sync = boton('Sincronizar')
    await act(async () => { sync.focus() })
    await pulsar(sync)
    expect(document.activeElement?.textContent).toBe('Sincronizando…')
    expect(document.activeElement?.getAttribute('aria-disabled')).toBe('true')
    vi.mocked(getInstances).mockResolvedValue([
      { ...structuredClone(INSTANCIA), sync_run: synced({ imported: 1, missing: 1, errors: [], message: '' }) },
    ])
    await act(async () => { finish(launched) })
    await esperar()
    expect(document.activeElement).toBe(boton('Sincronizar'))
    expect(contenedor.querySelector('.inst-resultado--ok')!.textContent).toBe('Sincronizada: 1 importado, 1 no disponible')
  })

  it('a sync that outlasts its request stays running until the event, and its result shows', async () => {
    syncThenList({ ...structuredClone(INSTANCIA), sync_run: goingOn })
    await montar()
    await pulsar(boton('Sincronizar'))
    expect(boton('Sincronizando…').getAttribute('aria-disabled')).toBe('true')
    vi.mocked(getInstances).mockResolvedValue([
      { ...structuredClone(INSTANCIA), sync_run: synced({ imported: 1, missing: 0, errors: [], message: '' }) },
    ])
    await act(async () => { onEvent() })
    await esperar()
    expect(boton('Sincronizar').hasAttribute('aria-disabled')).toBe(false)
    expect(contenedor.querySelector('.inst-resultado--ok')!.textContent).toBe('Sincronizada: 1 importado')
  })

  it('a read that lands before the server answers does not end the sync being asked for', async () => {
    let answer: (v: typeof launched) => void = () => {}
    vi.mocked(syncInstance).mockReturnValue(new Promise(r => { answer = r }))
    await montar()
    await pulsar(boton('Sincronizar'))
    // The run is already in the list, and then over, while the request is still on its way.
    for (const run of [goingOn, synced({ imported: 9, missing: 0, errors: [], message: '' })]) {
      vi.mocked(getInstances).mockResolvedValue([{ ...structuredClone(INSTANCIA), sync_run: run }])
      await act(async () => { onEvent() })
      await esperar()
      expect(boton('Sincronizando…').getAttribute('aria-disabled')).toBe('true')
    }
    await act(async () => { answer(launched) })
    await esperar()
    expect(boton('Sincronizar').hasAttribute('aria-disabled')).toBe(false)
    expect(contenedor.querySelector('.inst-resultado--ok')!.textContent).toBe('Sincronizada: 9 importados')
  })

  it('a sync found running when the page opens shows it, and then the error that ended it', async () => {
    vi.mocked(getInstances).mockResolvedValue([{ ...structuredClone(INSTANCIA), sync_run: goingOn }])
    await montar()
    await pulsar(boton('Sincronizando…'))
    expect(syncInstance).not.toHaveBeenCalled()
    vi.mocked(getInstances).mockResolvedValue([
      { ...structuredClone(INSTANCIA), sync_run: { ...goingOn, running: false, error: 'Error en sync: Radarr no responde' } },
    ])
    await act(async () => { onEvent() })
    await esperar()
    expect(contenedor.querySelector('.inst-resultado--error')!.textContent).toBe('Error en sync: Radarr no responde')
    boton('Sincronizar')
  })

  it('a sync cut short by a restart of the server says so', async () => {
    syncThenList({ ...structuredClone(INSTANCIA), sync_run: null })
    await montar()
    await pulsar(boton('Sincronizar'))
    expect(contenedor.querySelector('.inst-resultado--error')!.textContent).toBe('El servidor se reinició antes de que terminara.')
    boton('Sincronizar')
  })

  it('«Eliminar instancia» is named by its own text', async () => {
    await montar()
    const del = boton('Eliminar instancia')
    expect(del.hasAttribute('aria-label')).toBe(false)
    expect(contenedor.querySelectorAll('.inst-delete')).toHaveLength(1)
  })

  it('Escape closes the edit form and the add form', async () => {
    await montar()
    await pulsar(contenedor.querySelector<HTMLButtonElement>('button[aria-label="Editar Radarr HD"]')!)
    await fotograma()
    const name = contenedor.querySelector<HTMLInputElement>('#inst-edicion-7 input')!
    await act(async () => { name.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true })) })
    await fotograma()
    expect(contenedor.querySelector('#inst-edicion-7')).toBeNull()
    expect(document.activeElement).toBe(contenedor.querySelector('button[aria-label="Editar Radarr HD"]'))

    await pulsar(boton('+ Añadir instancia'))
    await fotograma()
    await act(async () => { document.activeElement!.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true })) })
    await fotograma()
    expect(contenedor.querySelector('#inst-nueva')).toBeNull()
    expect(document.activeElement).toBe(boton('+ Añadir instancia'))
  })

  it('with no instances, the empty state holds the one add button', async () => {
    vi.mocked(getInstances).mockResolvedValue([])
    await montar()
    expect([...contenedor.querySelectorAll('button')].filter(b => b.textContent === '+ Añadir instancia')).toHaveLength(1)
    expect(contenedor.querySelector('.page-header')!.textContent).not.toContain('+ Añadir instancia')
  })

  it('a partial sync says so as a warning, with the server\'s message, not a green success', async () => {
    syncThenList({ ...structuredClone(INSTANCIA), sync_run: synced({
      imported: 40, missing: 1, errors: ['timeout en la página 3'],
      message: "Instancia 'Radarr HD' sincronizada con errores: timeout en la página 3",
    }) })
    await montar()
    await pulsar(boton('Sincronizar'))
    expect(contenedor.querySelector('.inst-resultado--ok')).toBeNull()
    expect(contenedor.querySelector('.inst-resultado--aviso')!.textContent)
      .toBe("Instancia 'Radarr HD' sincronizada con errores: timeout en la página 3")
    // Without a message from the server, its own words with the counts.
    syncThenList({ ...structuredClone(INSTANCIA), sync_run: synced({ imported: 40, missing: 0, errors: ['x'], message: '' }) })
    await pulsar(boton('Sincronizar'))
    expect(contenedor.querySelector('.inst-resultado--aviso')!.textContent).toBe('Sincronizada con errores: 40 importados')
  })

  it('titles held back are removed only after a confirmation, with the count that was shown', async () => {
    const held = { at: ago(5), imported: 1, missing: 0, error: 'Radarr «Radarr HD» ya no lista 99 de los 100 títulos', partial: true, held: 99 }
    vi.mocked(getInstances).mockResolvedValue([{ ...structuredClone(INSTANCIA), last_sync: held }])
    vi.mocked(syncInstance).mockResolvedValue(launched)
    await montar()
    await pulsar(boton('Quitar 99 títulos'))
    const dialog = () => document.querySelector<HTMLElement>('[role="dialog"]')
    const inDialog = (text: string) => [...dialog()!.querySelectorAll('button')].find(b => b.textContent === text)!
    expect(dialog()!.textContent).toContain('Quitar 99 títulos de «Radarr HD»')
    await pulsar(inDialog('Cancelar'))
    expect(dialog()).toBeNull()
    expect(syncInstance).not.toHaveBeenCalled()

    await pulsar(boton('Quitar 99 títulos'))
    vi.mocked(getInstances).mockResolvedValue([{
      ...structuredClone(INSTANCIA), last_sync: { ...held, error: null, partial: false, held: 0 },
      sync_run: synced({ imported: 1, missing: 0, errors: [], message: '' }),
    }])
    await pulsar(inDialog('Quitar 99 títulos'))
    await fotograma()
    expect(syncInstance).toHaveBeenCalledExactlyOnceWith(INSTANCIA.id, { held: 99, heldSet: null })
    expect(dialog()).toBeNull()
    expect(botonSiHay('Quitar 99 títulos')).toBeUndefined()
    expect(document.activeElement).toBe(boton('Sincronizar'))
  })

  it('a manual folder holds back videos, not titles, and removes them with the count that was shown', async () => {
    const folder: InstanceSafeResponse = { ...structuredClone(INSTANCIA), id: 9, type: 'carpeta', name: 'Manual', url: '/media/manual' }
    const held = { at: ago(5), imported: 0, missing: 3, error: 'No se ve ningún vídeo en la carpeta «Manual»', partial: true, held: 3, held_set: 'conjunto-a' }
    vi.mocked(getInstances).mockResolvedValue([{ ...folder, last_sync: held }])
    vi.mocked(syncInstance).mockResolvedValue(launched)
    await montar()
    expect(botonSiHay('Quitar 3 títulos')).toBeUndefined()
    await pulsar(boton('Quitar 3 vídeos'))
    const dialog = document.querySelector<HTMLElement>('[role="dialog"]')!
    expect(dialog.textContent).toContain('Quitar 3 vídeos de «Manual»')
    expect(dialog.textContent).toContain('Se vuelve a escanear la carpeta')
    await pulsar([...dialog.querySelectorAll('button')].find(b => b.textContent === 'Quitar 3 vídeos')!)
    await fotograma()
    expect(syncInstance).toHaveBeenCalledExactlyOnceWith(9, { held: 3, heldSet: 'conjunto-a' })
  })

  it('a run of another tab that ends while the removal is being asked for does not pass as its result', async () => {
    const held = { at: ago(5), imported: 1, missing: 0, error: 'Faltan títulos', partial: true, held: 99 }
    const inst = { ...structuredClone(INSTANCIA), last_sync: held }
    vi.mocked(getInstances).mockResolvedValue([inst])
    let answer: (v: typeof launched) => void = () => {}
    vi.mocked(syncInstance).mockReturnValue(new Promise(r => { answer = r }))
    await montar()
    await pulsar(boton('Quitar 99 títulos'))
    const relist = async (run: InstanceSafeResponse['sync_run']) => {
      vi.mocked(getInstances).mockResolvedValue([{ ...inst, sync_run: run }])
      await act(async () => { onEvent() })
      await esperar()
    }
    await relist(goingOn)
    await pulsar([...document.querySelectorAll<HTMLButtonElement>('[role="dialog"] button')].find(b => b.textContent === 'Quitar 99 títulos')!)
    await fotograma()
    await relist(synced({ imported: 9, missing: 0, errors: [], message: '' }))
    expect(boton('Sincronizando…').getAttribute('aria-disabled')).toBe('true')
    expect(contenedor.querySelector('.inst-resultado--ok')).toBeNull()
    vi.mocked(getInstances).mockResolvedValue([{ ...inst, sync_run: synced({ imported: 1, missing: 0, errors: [], message: '' }) }])
    await act(async () => { answer(launched) })
    await esperar()
    expect(contenedor.querySelector('.inst-resultado--ok')!.textContent).toBe('Sincronizada: 1 importado')
  })

  it('confirms the videos the dialog showed, not others the list brought behind it, and shows the refusal', async () => {
    const folder: InstanceSafeResponse = { ...structuredClone(INSTANCIA), id: 9, type: 'carpeta', name: 'Manual', url: '/media/manual' }
    const held = { at: ago(5), imported: 2, missing: 1, error: '1 vídeo(s) no se ven', partial: true, held: 1, held_set: 'conjunto-a' }
    vi.mocked(getInstances).mockResolvedValue([{ ...folder, last_sync: held }])
    await montar()
    await pulsar(boton('Quitar 1 vídeos'))
    // Another scan held one other video while the dialog was open: same count, another set.
    const now = { ...folder, last_sync: { ...held, at: ago(1), held_set: 'conjunto-b' } }
    vi.mocked(getInstances).mockResolvedValue([now])
    await act(async () => { onEvent() })
    await fotograma()
    syncThenList({ ...now, sync_run: synced({ imported: 2, missing: 1, errors: ['otros'], message: 'Vuelve a confirmarlo' }) })
    const inDialog = () => [...document.querySelector<HTMLElement>('[role="dialog"]')!.querySelectorAll('button')].find(b => b.textContent === 'Quitar 1 vídeos')!
    await pulsar(inDialog())
    await fotograma()
    expect(syncInstance).toHaveBeenCalledExactlyOnceWith(9, { held: 1, heldSet: 'conjunto-a' })
    expect(contenedor.querySelector('.inst-resultado--aviso')!.textContent).toBe('Vuelve a confirmarlo')
    // Asked again, it confirms the ones shown now.
    await pulsar(boton('Quitar 1 vídeos'))
    await pulsar(inDialog())
    expect(syncInstance).toHaveBeenLastCalledWith(9, { held: 1, heldSet: 'conjunto-b' })
  })

  it('a save that fails keeps the focus on «Guardar cambios», and Escape still closes the form', async () => {
    let fail: (e: unknown) => void = () => {}
    vi.mocked(updateInstance).mockImplementation(() => new Promise((_, rej) => { fail = rej }))
    await montar()
    await pulsar(contenedor.querySelector<HTMLButtonElement>('button[aria-label="Editar Radarr HD"]')!)
    await fotograma()
    const save = boton('Guardar cambios')
    await act(async () => { save.focus() })
    await pulsar(save)
    const busy = boton('Guardando…')
    expect(busy.disabled).toBe(false)
    expect(busy.getAttribute('aria-disabled')).toBe('true')
    expect(document.activeElement).toBe(busy)
    await pulsar(busy)
    expect(updateInstance).toHaveBeenCalledTimes(1)
    await act(async () => { fail(new ApiClientError('La URL no responde', 400, null)) })
    await esperar()
    expect(contenedor.querySelector('.inst-error-edicion')!.textContent).toBe('La URL no responde')
    expect(document.activeElement).toBe(boton('Guardar cambios'))
    await act(async () => { document.activeElement!.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true })) })
    await fotograma()
    expect(contenedor.querySelector('#inst-edicion-7')).toBeNull()
  })

  it('an add that fails keeps the focus on «Añadir», and its «Cancelar» waits while it runs', async () => {
    let fail: (e: unknown) => void = () => {}
    vi.mocked(addInstance).mockImplementation(() => new Promise((_, rej) => { fail = rej }))
    await montar()
    await pulsar(boton('+ Añadir instancia'))
    await fotograma()
    const form = contenedor.querySelector('#inst-nueva')!
    await escribir(form.querySelectorAll('input')[0], 'Nuevo')
    await escribir(form.querySelectorAll('input')[1], 'http://radarr2:7878')
    await escribir(form.querySelectorAll('input')[2], 'clave')
    const add = boton('Añadir')
    await act(async () => { add.focus() })
    await act(async () => { add.form!.requestSubmit(add) })
    await esperar()
    expect(document.activeElement).toBe(add)
    expect(add.getAttribute('aria-disabled')).toBe('true')
    await pulsar(boton('Cancelar'))
    expect(contenedor.querySelector('#inst-nueva')).not.toBeNull()
    await act(async () => { fail(new ApiClientError('Ya existe una instancia con ese nombre', 400, null)) })
    await esperar()
    expect(document.activeElement).toBe(add)
    expect(add.hasAttribute('aria-disabled')).toBe(false)
    expect(contenedor.querySelector('#inst-nueva [role="alert"]')!.textContent).toBe('Ya existe una instancia con ese nombre')
  })

  it('on a narrow screen «N con error» moves the focus to the row it opens', async () => {
    const real = window.matchMedia
    window.matchMedia = ((q: string) => ({
      matches: q.includes('max-width: 900px'), media: q, addEventListener() {}, removeEventListener() {},
    })) as unknown as typeof window.matchMedia
    try {
      vi.mocked(getInstances).mockResolvedValue([
        structuredClone(INSTANCIA),
        { ...structuredClone(SECOND), last_sync: { at: ago(5), imported: 0, missing: 0, error: REASON } },
      ])
      await montar()
      await pulsar(boton('1 con error'))
      await fotograma()
      expect(document.activeElement).toBe(contenedor.querySelector('[data-instance="9"]'))
      expect(document.activeElement!.getAttribute('aria-expanded')).toBe('true')
    } finally {
      window.matchMedia = real
    }
  })

  it('a folder\'s status line says its last scan, and «Sin datos aún» before the first one', async () => {
    vi.mocked(getInstances).mockResolvedValue([structuredClone(CARPETA)])
    await montar()
    const status = contenedor.querySelector('.inst-status')!
    expect(status.textContent).toContain('Último escaneo')
    expect(status.textContent).not.toContain('Última sincronización')
    expect(status.textContent).toContain('Sin datos aún')
  })

  it('the checks\' last-run line carries its full text as a tooltip', async () => {
    const summary = '148 elementos importados, 14 no disponibles (2 instancias con error)'
    vi.mocked(getScheduledTasks).mockResolvedValue([
      { task_key: 'sync-library', name: 'Sincronizar bibliotecas', enabled: true, interval_minutes: 30, run_at: null,
        last_status: 'completed', last_summary: summary, last_run_at: ago(3), description: '' } as unknown as ScheduledTask,
    ])
    await montar()
    await esperar()
    expect(contenedor.querySelector<HTMLElement>('.inst-auto__line')!.title).toBe(summary)
  })

  it('after a delete, focus goes to the row that opens in its place', async () => {
    vi.mocked(getInstances).mockResolvedValue([structuredClone(INSTANCIA), structuredClone(SECOND)])
    vi.mocked(deleteInstance).mockResolvedValue({ ok: true, message: '' })
    await montar()
    await pulsar(boton('Eliminar instancia'))
    vi.mocked(getInstances).mockResolvedValue([structuredClone(SECOND)])
    await pulsar(document.querySelector<HTMLButtonElement>('.inst-modal-acciones .btn-danger')!)
    await fotograma()
    expect(deleteInstance).toHaveBeenCalledWith(7)
    expect(document.activeElement).toBe(contenedor.querySelector('[data-instance="9"]'))
    // The delete itself is said too, not only the row focus lands on.
    expect([...contenedor.querySelectorAll('.solo-lector[role="status"]')].map(x => x.textContent)).toContain('Eliminada: Radarr HD')
  })
})
