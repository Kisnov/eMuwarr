// @vitest-environment jsdom
// Tareas: un cambio de horario o de opción, que se guarda solo, confirma que se ha guardado; y una tarea que falla
// por algo que se arregla en otra pantalla lleva a esa pantalla.
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { ScheduledTask } from '../../api/scheduledTasks'

vi.mock('../../api/scheduledTasks', () => ({
  getScheduledTasks: vi.fn(), updateScheduledTaskSchedule: vi.fn(), updateScheduledTaskOptions: vi.fn(),
  runScheduledTaskNow: vi.fn(), getScheduledTaskLogs: vi.fn(),
}))
// Whether Tareas is the section on screen (it stays mounted, hidden, under the others).
const section = vi.hoisted(() => ({ visible: true }))
vi.mock('../../context/SeccionVisible', async importOriginal => ({
  ...await importOriginal<typeof import('../../context/SeccionVisible')>(),
  useSeccionVisible: () => section.visible,
}))
let recargarPorAviso: () => unknown = () => {}
let avisosEscuchados: string[] = []
vi.mock('../../hooks/useRefrescoPorAvisos', () => ({
  useRefrescoPorAvisos: (avisos: string[], recargar: () => unknown) => { avisosEscuchados = avisos; recargarPorAviso = recargar },
}))

import { getScheduledTasks, getScheduledTaskLogs, runScheduledTaskNow, updateScheduledTaskSchedule, updateScheduledTaskOptions } from '../../api/scheduledTasks'
import { TasksPage } from '../TasksPage'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const TAREA: ScheduledTask = {
  task_key: 'sync-emu-requests', name: 'Sincronizar peticiones', description: 'Descarga las peticiones de eMuwarez.',
  interval_minutes: 60, min_interval_minutes: 60, run_at: null, timezone: 'Europe/Madrid',
  opciones: [{ clave: 'dias', etiqueta: 'Días que se conservan', valor: 7, minimo: 1, maximo: 30, nota: '' }],
  manual_allowed: false, enabled: true, last_run_at: null, last_status: 'failed',
  last_summary: 'Ningún tracker con peticiones tiene su API key en Configuración', next_run_at: null,
}

/** A run by hand as the server lists it: going on, or how it ended. */
const goingOn = { id: 'r1', running: true, result: null, error: null, finished_at: null }
const ended = (summary: string, status = 'success') =>
  ({ ...goingOn, running: false, result: { status, summary }, finished_at: '2026-12-12T10:00:00+00:00' })
const launched = { status: 'started', run: goingOn }
/** «Ejecutar ahora» answers at once, and from then on the server lists `after`. */
function runThenList(after: ScheduledTask[]) {
  vi.mocked(runScheduledTaskNow).mockImplementation(async () => {
    vi.mocked(getScheduledTasks).mockResolvedValue(after)
    return launched
  })
}

let raiz: Root
let contenedor: HTMLDivElement

async function esperar() {
  await act(async () => { await new Promise(r => setTimeout(r, 0)) })
}

async function montar(onNavigate?: (p: string) => void) {
  contenedor = document.createElement('div')
  document.body.appendChild(contenedor)
  raiz = createRoot(contenedor)
  await act(async () => { raiz.render(<TasksPage onNavigate={onNavigate} />) })
  await esperar()
}

const texto = () => contenedor.textContent ?? ''

beforeEach(() => {
  vi.mocked(getScheduledTasks).mockResolvedValue([structuredClone(TAREA)])
  vi.mocked(updateScheduledTaskSchedule).mockResolvedValue(undefined as unknown as Awaited<ReturnType<typeof updateScheduledTaskSchedule>>)
  vi.mocked(updateScheduledTaskOptions).mockResolvedValue(undefined as unknown as Awaited<ReturnType<typeof updateScheduledTaskOptions>>)
  // The open task's panel reads its last runs.
  vi.mocked(getScheduledTaskLogs).mockResolvedValue({ task_key: 'sync-emu-requests', logs: [] })
})

afterEach(async () => {
  section.visible = true
  await act(async () => { raiz.unmount() })
  contenedor.remove()
  vi.clearAllMocks()
  vi.useRealTimers()
  window.history.replaceState(null, '', '/')
})

describe('Tareas', () => {
  it('cambiar el intervalo confirma «Horario guardado» y la confirmación se va sola', async () => {
    await montar()
    const select = contenedor.querySelector<HTMLSelectElement>('select[id$="-intervalo"]')!
    vi.useFakeTimers()
    await act(async () => {
      Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value')!.set!.call(select, '90')
      select.dispatchEvent(new Event('change', { bubbles: true }))
    })
    await act(async () => { await vi.advanceTimersByTimeAsync(0) })
    expect(updateScheduledTaskSchedule).toHaveBeenCalledWith('sync-emu-requests', { interval_minutes: 90 })
    expect(texto()).toContain('✓ Horario guardado')
    await act(async () => { await vi.advanceTimersByTimeAsync(3100) })
    expect(texto()).not.toContain('✓ Horario guardado')
  })

  it('el intervalo enseña el que tiene la tarea aunque no esté en la lista, y se puede volver a semanal', async () => {
    vi.mocked(getScheduledTasks).mockResolvedValue([
      { ...structuredClone(TAREA), task_key: 'vigilar-instancias', interval_minutes: 5, min_interval_minutes: 5 },
      { ...structuredClone(TAREA), task_key: 'sync-emu-catalog-full', interval_minutes: 1440, min_interval_minutes: 1440 },
    ])
    await montar()
    // Only the open task's panel is on screen: the first one that failed, then the other one, picked in the list.
    const intervalo = () => contenedor.querySelector<HTMLSelectElement>('select[id$="-intervalo"]')!
    expect(intervalo().value).toBe('5')
    expect(intervalo().selectedOptions[0].textContent).toBe('5 min')
    await act(async () => { contenedor.querySelector<HTMLButtonElement>('button[data-task="sync-emu-catalog-full"]')!.click() })
    await esperar()
    const catalogo = intervalo()
    expect([...catalogo.options].map(o => o.value)).toEqual(['1440', '10080', '43200'])
    await act(async () => {
      Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value')!.set!.call(catalogo, '10080')
      catalogo.dispatchEvent(new Event('change', { bubbles: true }))
    })
    await esperar()
    expect(updateScheduledTaskSchedule).toHaveBeenCalledWith('sync-emu-catalog-full', { interval_minutes: 10080 })
  })

  it('una opción guardada al salir del campo dice «Guardado»', async () => {
    await montar()
    const campo = contenedor.querySelector<HTMLInputElement>('input[type="number"]')!
    await act(async () => {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(campo, '10')
      campo.dispatchEvent(new Event('input', { bubbles: true }))
    })
    await act(async () => { campo.dispatchEvent(new FocusEvent('focusout', { bubbles: true })) })
    await esperar()
    expect(updateScheduledTaskOptions).toHaveBeenCalledWith('sync-emu-requests', { dias: 10 })
    expect(texto()).toContain('✓ Guardado')
  })

  it('si falla por la clave de un tracker, enlaza a Configuración', async () => {
    const navegar = vi.fn()
    await montar(navegar)
    const enlace = [...contenedor.querySelectorAll('a')].find(a => a.textContent?.includes('Revisar tus trackers en Configuración'))!
    expect(enlace.getAttribute('href')).toBe('/settings')
    await act(async () => { enlace.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true, button: 0 })) })
    expect(navegar).toHaveBeenCalledWith('settings')
  })

  it('«Ver logs» de una tarea sin historial lo dice y enseña su última ejecución', async () => {
    vi.mocked(getScheduledTaskLogs).mockResolvedValue({
      task_key: 'sync-emu-requests', sin_historial: true,
      logs: [{ id: 0, name: 'sync-emu-requests', status: 'completed', started_at: '2026-11-19T14:55:00+00:00',
        finished_at: '2026-11-19T14:55:00+00:00', summary: '2 instancias responden', details: null }],
    })
    await montar()
    const boton = [...contenedor.querySelectorAll('button')].find(b => b.textContent === 'Ver logs')!
    await act(async () => { boton.click() })
    await esperar()
    const cuerpo = document.body.textContent ?? ''
    expect(cuerpo).toContain('no guarda historial')
    expect(cuerpo).toContain('2 instancias responden')
    expect(cuerpo).not.toContain('Sin ejecuciones registradas todavía')
  })

  it('un refresco en segundo plano que falla deja las tarjetas que ya se veían', async () => {
    await montar()
    vi.mocked(getScheduledTasks).mockRejectedValue(new Error('503'))
    await act(async () => { await recargarPorAviso() })
    expect(texto()).toContain('Sincronizar peticiones')
    expect(texto()).not.toContain('Error al cargar las tareas automáticas')
  })

  it('una tarea que va bien no enseña el enlace', async () => {
    vi.mocked(getScheduledTasks).mockResolvedValue([{ ...structuredClone(TAREA), last_status: 'success', last_summary: 'OK' }])
    await montar(vi.fn())
    expect(contenedor.querySelector('a.tareas-arreglo')).toBeNull()
  })
})

describe('Tareas: the list and the open task\'s panel', () => {
  const fila = (name: string) => [...contenedor.querySelectorAll('li.task-list__item')]
    .find(li => li.querySelector('.task-list__name')?.textContent === name)!
  const rowButton = (name: string) => fila(name).querySelector<HTMLButtonElement>('.task-list__select')!
  const rowRunButton = (name: string) => fila(name).querySelector<HTMLButtonElement>('.task-list__run')
  const datos = (li: Element) => ({
    linea: li.querySelector('.task-list__line')!.textContent,
    error: li.querySelector('.task-list__line--error') !== null,
    cuando: li.querySelector('.task-list__cadence')!.textContent,
    selected: li.querySelector('.task-list__select')!.getAttribute('aria-current') === 'true',
  })
  const panel = () => contenedor.querySelector<HTMLElement>('section.task-panel')!
  const panelName = () => panel().querySelector('.task-panel__name')!.textContent
  const pick = async (name: string) => {
    await act(async () => { rowButton(name).click() })
    await esperar()
  }
  const press = async (el: HTMLElement, key: string) => {
    await act(async () => { el.dispatchEvent(new KeyboardEvent('keydown', { key, bubbles: true })) })
  }
  const healthy = { ...structuredClone(TAREA), task_key: 'sync-libraries', name: 'Sincronizar bibliotecas', last_status: 'success',
    last_summary: '3 elementos importados', run_at: '03:00', interval_minutes: 1440 }

  it('the first task that failed is open, with its error on its row and in the panel; another one opens on click', async () => {
    vi.mocked(getScheduledTasks).mockResolvedValue([
      healthy,
      structuredClone(TAREA),
      { ...structuredClone(TAREA), task_key: 'leer-cuenta', name: 'Leer tu cuenta', last_status: null, last_summary: null,
        enabled: false },
    ])
    await montar(vi.fn())
    expect(datos(fila('Sincronizar peticiones'))).toEqual({
      linea: 'Ningún tracker con peticiones tiene su API key en Configuración', error: true, cuando: 'Cada 1h', selected: true,
    })
    expect(panelName()).toBe('Sincronizar peticiones')
    expect(panel().querySelector('.task-panel__line--error')!.textContent).toBe('Ningún tracker con peticiones tiene su API key en Configuración')
    expect(panel().textContent).toContain('Revisar tus trackers en Configuración')
    expect(datos(fila('Sincronizar bibliotecas'))).toEqual({
      linea: '3 elementos importados', error: false, cuando: 'Cada día a las 03:00', selected: false,
    })
    // Never ran: the row says what the task does instead.
    expect(datos(fila('Leer tu cuenta'))).toMatchObject({ linea: TAREA.description, cuando: 'Desactivada', selected: false })

    await pick('Sincronizar bibliotecas')
    expect(datos(fila('Sincronizar bibliotecas')).selected).toBe(true)
    expect(datos(fila('Sincronizar peticiones')).selected).toBe(false)
    expect(panelName()).toBe('Sincronizar bibliotecas')
    // The address keeps the open task.
    expect(window.location.pathname).toBe('/tasks/sync-libraries')
  })

  it('the address opens its task, even when another one failed', async () => {
    window.history.replaceState(null, '', '/tasks/sync-libraries')
    vi.mocked(getScheduledTasks).mockResolvedValue([structuredClone(TAREA), healthy])
    await montar()
    expect(panelName()).toBe('Sincronizar bibliotecas')
  })

  it('a refresh that brings a new failure opens it until the user picks a task; a disabled task that failed is not an error', async () => {
    const account = { ...healthy, task_key: 'leer-cuenta-emu', name: 'Leer tu cuenta', last_summary: 'Ratio 4.13' }
    const disabledTask = { ...structuredClone(TAREA), task_key: 'backup-config', name: 'Copia de seguridad', enabled: false }
    vi.mocked(getScheduledTasks).mockResolvedValue([account, healthy, disabledTask])
    await montar()
    expect(panelName()).toBe('Leer tu cuenta')
    expect(datos(fila('Copia de seguridad')).error).toBe(false)

    const failedTask = { ...healthy, last_status: 'failed', last_summary: 'Radarr no responde' }
    vi.mocked(getScheduledTasks).mockResolvedValue([account, failedTask, disabledTask])
    await act(async () => { await recargarPorAviso() })
    expect(datos(fila('Sincronizar bibliotecas'))).toMatchObject({ linea: 'Radarr no responde', error: true, selected: true })
    expect(panelName()).toBe('Sincronizar bibliotecas')

    // Once the user picks a task, a failure elsewhere doesn't take the panel away from it.
    await pick('Leer tu cuenta')
    vi.mocked(getScheduledTasks).mockResolvedValue([account, { ...failedTask, last_summary: 'Sigue sin responder' }, disabledTask])
    await act(async () => { await recargarPorAviso() })
    expect(panelName()).toBe('Leer tu cuenta')
    expect(datos(fila('Sincronizar bibliotecas'))).toMatchObject({ linea: 'Sigue sin responder', error: true })
  })

  it('the list is one Tab stop: the open row and its run button take Tab, the arrow keys move and open', async () => {
    const runnable = { ...structuredClone(TAREA), manual_allowed: true }
    vi.mocked(getScheduledTasks).mockResolvedValue([{ ...healthy, manual_allowed: true }, runnable])
    await montar()
    const list = contenedor.querySelector<HTMLElement>('ul.task-list')!
    expect(list.getAttribute('aria-label')).toBe('Tareas programadas')
    expect(document.getElementById(list.getAttribute('aria-describedby')!)!.textContent).toContain('flechas')
    // The open (failed) task holds the Tab stop; the other row and its run button are reached by the arrows or the
    // pointer.
    expect(rowButton('Sincronizar peticiones').tabIndex).toBe(0)
    expect(rowRunButton('Sincronizar peticiones')!.tabIndex).toBe(0)
    expect(rowButton('Sincronizar bibliotecas').tabIndex).toBe(-1)
    expect(rowRunButton('Sincronizar bibliotecas')!.tabIndex).toBe(-1)
    // The row's name is the task's name; its state and last result describe it.
    expect(rowButton('Sincronizar peticiones').getAttribute('aria-labelledby'))
      .toBe(fila('Sincronizar peticiones').querySelector('.task-list__name')!.id)

    rowButton('Sincronizar peticiones').focus()
    await press(rowButton('Sincronizar peticiones'), 'ArrowUp')
    await esperar()
    expect(panelName()).toBe('Sincronizar bibliotecas')
    expect(document.activeElement).toBe(rowButton('Sincronizar bibliotecas'))
    expect(rowButton('Sincronizar bibliotecas').tabIndex).toBe(0)
    expect(rowRunButton('Sincronizar bibliotecas')!.tabIndex).toBe(0)
    expect(rowButton('Sincronizar peticiones').tabIndex).toBe(-1)
    expect(rowRunButton('Sincronizar peticiones')!.tabIndex).toBe(-1)

    await press(rowButton('Sincronizar bibliotecas'), 'End')
    await esperar()
    expect(panelName()).toBe('Sincronizar peticiones')
    expect(document.activeElement).toBe(rowButton('Sincronizar peticiones'))
  })

  it('the panel lists the last runs and what the last one noted, its ERROR lines apart; a completed run is plain text', async () => {
    vi.mocked(getScheduledTaskLogs).mockResolvedValue({
      task_key: 'sync-emu-requests',
      logs: [
        { id: 2, name: 'sync-emu-requests', status: 'failed', started_at: '2026-12-14T06:04:00Z', finished_at: '2026-12-14T06:04:00Z',
          summary: 'Radarr no responde', details: 'carpeta:Rips: 4 importados\nERROR — radarr:Radarr: rechaza la conexión' },
        { id: 1, name: 'sync-emu-requests', status: 'completed', started_at: '2026-12-13T06:04:00Z', finished_at: '2026-12-13T06:04:09Z',
          summary: '12 peticiones leídas', details: null },
      ],
    })
    await montar()
    expect(getScheduledTaskLogs).toHaveBeenCalledWith('sync-emu-requests', 12)
    const runItems = [...panel().querySelectorAll('.task-runs__item')]
    expect(runItems.map(li => li.querySelector('.task-runs__summary')!.textContent)).toEqual(['Radarr no responde', '12 peticiones leídas'])
    // The failed run carries the pill; the completed one is the dot and the word. A run that took no time says «—».
    expect(runItems[0].querySelector('.tareas-estado--error')).not.toBeNull()
    expect(runItems[1].querySelector('.tareas-estado')).toBeNull()
    expect(runItems[1].querySelector('.task-runs__ok')!.textContent).toBe('Completado')
    expect(runItems[0].querySelector('.task-runs__length')!.textContent).toBe('—')
    expect(runItems[1].querySelector('.task-runs__length')!.textContent).toBe('9 s')
    const detailLines = [...panel().querySelectorAll('.task-details__lines li')]
    expect(detailLines.map(li => li.className)).toEqual(['', 'task-details__error'])
    expect(detailLines.map(li => li.textContent)).toEqual(['carpeta:Rips: 4 importados', 'ERROR — radarr:Radarr: rechaza la conexión'])
  })

  it('the last runs are read once the selection rests, and kept until a push event or a run', async () => {
    const other = { ...healthy, task_key: 'leer-cuenta-emu', name: 'Leer tu cuenta' }
    vi.mocked(getScheduledTasks).mockResolvedValue([healthy, structuredClone(TAREA), other])
    await montar()
    // The first open task is read at once.
    expect(vi.mocked(getScheduledTaskLogs).mock.calls.map(c => c[0])).toEqual(['sync-emu-requests'])

    vi.useFakeTimers()
    rowButton('Sincronizar peticiones').focus()
    await press(rowButton('Sincronizar peticiones'), 'ArrowUp')
    await act(async () => { await vi.advanceTimersByTimeAsync(100) })
    await press(rowButton('Sincronizar bibliotecas'), 'End')
    await act(async () => { await vi.advanceTimersByTimeAsync(100) })
    // Passing over a row doesn't read it.
    expect(vi.mocked(getScheduledTaskLogs).mock.calls.map(c => c[0])).toEqual(['sync-emu-requests'])
    await act(async () => { await vi.advanceTimersByTimeAsync(300) })
    expect(vi.mocked(getScheduledTaskLogs).mock.calls.map(c => c[0])).toEqual(['sync-emu-requests', 'leer-cuenta-emu'])

    // Back on a task already read: no new request.
    await press(rowButton('Leer tu cuenta'), 'ArrowUp')
    await press(rowButton('Sincronizar peticiones'), 'ArrowDown')
    await act(async () => { await vi.advanceTimersByTimeAsync(400) })
    await press(rowButton('Leer tu cuenta'), 'ArrowUp')
    await act(async () => { await vi.advanceTimersByTimeAsync(400) })
    expect(vi.mocked(getScheduledTaskLogs)).toHaveBeenCalledTimes(2)

    // A push event reads the open one again.
    await act(async () => { await recargarPorAviso() })
    await act(async () => { await vi.advanceTimersByTimeAsync(0) })
    expect(vi.mocked(getScheduledTaskLogs)).toHaveBeenCalledTimes(3)
    expect(vi.mocked(getScheduledTaskLogs).mock.calls[2][0]).toBe('sync-emu-requests')
  })

  it('«Ejecutar ahora» keeps keyboard focus while the task runs, and a second press does nothing', async () => {
    const tarea = { ...structuredClone(TAREA), manual_allowed: true }
    vi.mocked(getScheduledTasks).mockResolvedValue([tarea])
    let finish: (v: Awaited<ReturnType<typeof runScheduledTaskNow>>) => void = () => {}
    vi.mocked(runScheduledTaskNow).mockImplementation(() => new Promise(r => { finish = r }))
    await montar()
    const ejecutar = panel().querySelector<HTMLButtonElement>('.task-panel__run')!
    ejecutar.focus()
    await act(async () => { ejecutar.click() })
    expect(ejecutar.textContent).toBe('Ejecutando…')
    expect(ejecutar.getAttribute('aria-disabled')).toBe('true')
    expect(ejecutar.disabled).toBe(false)
    expect(document.activeElement).toBe(ejecutar)
    // The row says it runs too, and its own button is busy.
    expect(fila('Sincronizar peticiones').querySelector('.tareas-estado')!.textContent).toBe('Ejecutando')
    const rowRun = rowRunButton('Sincronizar peticiones')!
    expect(rowRun.getAttribute('aria-label')).toBe('Ejecutando: Sincronizar peticiones')
    expect(rowRun.getAttribute('aria-disabled')).toBe('true')
    await act(async () => { ejecutar.click(); rowRun.click() })
    expect(runScheduledTaskNow).toHaveBeenCalledTimes(1)

    vi.mocked(getScheduledTasks).mockResolvedValue([{ ...tarea, manual_run: ended('12 peticiones leídas') }])
    await act(async () => { finish(launched) })
    await esperar()
    expect(ejecutar.getAttribute('aria-disabled')).toBeNull()
    expect(ejecutar.textContent).toBe('Ejecutar ahora')
    expect(document.activeElement).toBe(ejecutar)
  })

  it('each row runs its own task without opening it', async () => {
    const tarea = { ...structuredClone(TAREA), manual_allowed: true }
    const runnableHealthy = { ...healthy, manual_allowed: true }
    const notManual = { ...healthy, task_key: 'leer-cuenta-emu', name: 'Leer tu cuenta', manual_allowed: false }
    vi.mocked(getScheduledTasks).mockResolvedValue([runnableHealthy, tarea, notManual])
    runThenList([{ ...runnableHealthy, manual_run: ended('5 elementos importados') }, tarea, notManual])
    await montar()
    // A task that can't be run by hand has no button on its row.
    expect(rowRunButton('Leer tu cuenta')).toBeNull()
    const rowRun = rowRunButton('Sincronizar bibliotecas')!
    expect(rowRun.getAttribute('aria-label')).toBe('Ejecutar ahora: Sincronizar bibliotecas')
    expect(rowRun.closest('.task-list__select')).toBeNull()
    await act(async () => { rowRun.click() })
    await esperar()
    expect(runScheduledTaskNow).toHaveBeenCalledWith('sync-libraries')
    expect(panelName()).toBe('Sincronizar peticiones')
    expect(datos(fila('Sincronizar bibliotecas'))).toMatchObject({ linea: '5 elementos importados', error: false })
  })

  it('«N con error» opens the next task that failed, round the list', async () => {
    const second = { ...structuredClone(TAREA), task_key: 'leer-mis-subidas-emu', name: 'Leer tus subidas' }
    vi.mocked(getScheduledTasks).mockResolvedValue([healthy, structuredClone(TAREA), { ...healthy, task_key: 'x', name: 'Otra' }, second])
    await montar()
    const nextFailed = contenedor.querySelector<HTMLButtonElement>('.task-summary__next-failed')!
    expect(nextFailed.textContent).toContain('2 con error')
    expect(nextFailed.closest('[role="status"]')).not.toBeNull()
    expect(panelName()).toBe('Sincronizar peticiones')
    await act(async () => { nextFailed.click() })
    await esperar()
    expect(panelName()).toBe('Leer tus subidas')
    await act(async () => { nextFailed.click() })
    await esperar()
    expect(panelName()).toBe('Sincronizar peticiones')
  })

  it('«Ejecutar ahora» puts its result on the row until a later run of the task replaces it', async () => {
    const tarea = { ...structuredClone(TAREA), manual_allowed: true, last_run_at: '2026-12-12T10:00:00Z' }
    vi.mocked(getScheduledTasks).mockResolvedValue([tarea, healthy])
    runThenList([{ ...tarea, manual_run: ended('12 peticiones leídas') }, healthy])
    await montar()
    const ejecutar = panel().querySelector<HTMLButtonElement>('.task-panel__run')!
    await act(async () => { ejecutar.click() })
    await esperar()
    expect(datos(fila('Sincronizar peticiones'))).toMatchObject({ linea: '12 peticiones leídas', error: false })
    // It stays on the row while another task is open.
    await pick('Sincronizar bibliotecas')
    expect(datos(fila('Sincronizar peticiones'))).toMatchObject({ linea: '12 peticiones leídas', error: false })

    // A later scheduled run that failed: the row shows it, not the older runnableHealthy result.
    const despues = new Date(Date.now() + 60_000).toISOString()
    vi.mocked(getScheduledTasks).mockResolvedValue([{ ...tarea, last_run_at: despues, last_status: 'failed', last_summary: 'Tiempo de espera agotado' }, healthy])
    await act(async () => { await recargarPorAviso() })
    expect(datos(fila('Sincronizar peticiones'))).toMatchObject({ linea: 'Tiempo de espera agotado', error: true })
  })

  it('on a narrow screen the panel opens under its row, and the row closes it again', async () => {
    const original = window.matchMedia
    window.matchMedia = ((q: string) => ({ matches: q === '(max-width: 900px)', media: q,
      addEventListener: () => {}, removeEventListener: () => {} })) as unknown as typeof window.matchMedia
    try {
      vi.mocked(getScheduledTasks).mockResolvedValue([{ ...healthy, manual_allowed: true }, { ...structuredClone(TAREA), manual_allowed: true }])
      await montar()
      const openRow = rowButton('Sincronizar peticiones')
      expect(openRow.getAttribute('aria-expanded')).toBe('true')
      expect(fila('Sincronizar peticiones').querySelector('section.task-panel')).not.toBeNull()
      expect(contenedor.querySelectorAll('section.task-panel')).toHaveLength(1)
      // The open row's panel carries «Ejecutar ahora»; a closed row keeps its own.
      expect(rowRunButton('Sincronizar peticiones')).toBeNull()
      expect(fila('Sincronizar peticiones').querySelector('.task-panel__row-actions .task-panel__run')).not.toBeNull()
      expect(rowRunButton('Sincronizar bibliotecas')).not.toBeNull()
      // The arrows move the Tab stop without opening.
      openRow.focus()
      await press(openRow, 'ArrowUp')
      expect(document.activeElement).toBe(rowButton('Sincronizar bibliotecas'))
      expect(rowButton('Sincronizar bibliotecas').tabIndex).toBe(0)
      expect(openRow.getAttribute('aria-expanded')).toBe('true')
      await act(async () => { openRow.click() })
      expect(openRow.getAttribute('aria-expanded')).toBe('false')
      expect(contenedor.querySelector('section.task-panel')).toBeNull()
    } finally {
      window.matchMedia = original
    }
  })

  describe('the panel stays on the task on screen when it recovers', () => {
    const failing = () => ({ ...structuredClone(TAREA), manual_allowed: true, last_run_at: '2026-12-12T10:00:00Z' })
    const uploads = () => ({ ...failing(), task_key: 'leer-mis-subidas-emu', name: 'Leer tus subidas', last_summary: 'Tracker caído' })
    // The run succeeds, and the reload that follows reports the task as completed.
    const runFixes = () => runThenList([
      healthy, { ...failing(), last_status: 'success', last_summary: '12 peticiones leídas', manual_run: ended('12 peticiones leídas') },
      uploads(),
    ])

    it('after «Ejecutar ahora» in the panel: same task, its result, focus on the button', async () => {
      vi.mocked(getScheduledTasks).mockResolvedValue([healthy, failing(), uploads()])
      runFixes()
      await montar()
      expect(panelName()).toBe('Sincronizar peticiones')
      const run = panel().querySelector<HTMLButtonElement>('.task-panel__run')!
      run.focus()
      await act(async () => { run.click() })
      await esperar()
      expect(getScheduledTasks).toHaveBeenCalledTimes(2)
      expect(panelName()).toBe('Sincronizar peticiones')
      expect(panel().querySelector('.task-panel__line')!.textContent).toBe('12 peticiones leídas')
      expect(panel().querySelector('.task-panel__line--error')).toBeNull()
      expect(document.activeElement).toBe(run)
      expect(run.isConnected).toBe(true)
      expect(window.location.pathname).toBe('/tasks/sync-emu-requests')
    })

    it('after the row\'s ▷: same task in the panel, focus on the row\'s button', async () => {
      vi.mocked(getScheduledTasks).mockResolvedValue([healthy, failing(), uploads()])
      runFixes()
      await montar()
      const rowRun = rowRunButton('Sincronizar peticiones')!
      rowRun.focus()
      await act(async () => { rowRun.click() })
      await esperar()
      expect(panelName()).toBe('Sincronizar peticiones')
      expect(panel().querySelector('.task-panel__line')!.textContent).toBe('12 peticiones leídas')
      expect(document.activeElement).toBe(rowRun)
    })

    it('after a push event that reports the shown task fixed', async () => {
      vi.mocked(getScheduledTasks).mockResolvedValue([healthy, failing(), uploads()])
      await montar()
      expect(panelName()).toBe('Sincronizar peticiones')
      vi.mocked(getScheduledTasks).mockResolvedValue([
        healthy, { ...failing(), last_status: 'success', last_summary: '3 peticiones leídas' }, uploads(),
      ])
      await act(async () => { await recargarPorAviso() })
      await esperar()
      expect(panelName()).toBe('Sincronizar peticiones')
      expect(panel().querySelector('.task-panel__line')!.textContent).toBe('3 peticiones leídas')
      // Pinned: a later refresh doesn't move it either.
      await act(async () => { await recargarPorAviso() })
      expect(panelName()).toBe('Sincronizar peticiones')
    })
  })

  it('focus inside the panel keeps its task there when a push brings a failure higher in the list', async () => {
    const failing = { ...structuredClone(TAREA), manual_allowed: true }
    vi.mocked(getScheduledTasks).mockResolvedValue([healthy, failing])
    await montar()
    expect(panelName()).toBe('Sincronizar peticiones')
    const logs = [...panel().querySelectorAll<HTMLButtonElement>('button')].find(b => b.textContent === 'Ver logs')!
    act(() => { logs.focus() })
    vi.mocked(getScheduledTasks).mockResolvedValue([
      { ...healthy, last_status: 'failed', last_summary: 'Radarr no responde' }, failing,
    ])
    await act(async () => { await recargarPorAviso() })
    await esperar()
    expect(panelName()).toBe('Sincronizar peticiones')
    expect(document.activeElement).toBe(logs)
    expect(window.location.pathname).toBe('/tasks/sync-emu-requests')
  })

  it('saving a schedule keeps the focus on its select and ignores changes until the save answers', async () => {
    let answer: () => void = () => {}
    vi.mocked(updateScheduledTaskSchedule).mockImplementation(() => new Promise(resolve => {
      answer = () => resolve(undefined as unknown as Awaited<ReturnType<typeof updateScheduledTaskSchedule>>)
    }))
    await montar()
    const select = contenedor.querySelector<HTMLSelectElement>('select[id$="-intervalo"]')!
    const change = (value: string) => {
      Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value')!.set!.call(select, value)
      select.dispatchEvent(new Event('change', { bubbles: true }))
    }
    act(() => { select.focus() })
    await act(async () => { change('90') })
    expect(select.disabled).toBe(false)
    expect(select.getAttribute('aria-disabled')).toBe('true')
    expect(document.activeElement).toBe(select)
    await act(async () => { change('120') })
    expect(updateScheduledTaskSchedule).toHaveBeenCalledTimes(1)
    expect(select.value).toBe('90')
    await act(async () => { answer() })
    expect(select.getAttribute('aria-disabled')).toBeNull()
    expect(document.activeElement).toBe(select)
  })

  it('a task that recovers while Tareas is hidden leaves the address alone, and names it once Tareas shows', async () => {
    const failing = { ...structuredClone(TAREA), manual_allowed: true }
    vi.mocked(getScheduledTasks).mockResolvedValue([healthy, failing])
    await montar()
    window.history.replaceState(null, '', '/library/42')
    section.visible = false
    await act(async () => { raiz.render(<TasksPage />) })
    vi.mocked(getScheduledTasks).mockResolvedValue([healthy, { ...failing, last_status: 'success', last_summary: 'Bien' }])
    await act(async () => { await recargarPorAviso() })
    await esperar()
    expect(window.location.pathname).toBe('/library/42')
    window.history.replaceState(null, '', '/tasks')
    section.visible = true
    await act(async () => { raiz.render(<TasksPage />) })
    expect(panelName()).toBe('Sincronizar peticiones')
    expect(window.location.pathname).toBe('/tasks/sync-emu-requests')
  })

  it('an address naming a task that no longer exists falls back to /tasks, and the shown task still pins', async () => {
    window.history.replaceState(null, '', '/tasks/gone-task')
    vi.mocked(getScheduledTasks).mockResolvedValue([healthy, { ...structuredClone(TAREA), manual_allowed: true }])
    await montar()
    expect(panelName()).toBe('Sincronizar peticiones')
    expect(window.location.pathname).toBe('/tasks')
    act(() => { panel().querySelector<HTMLButtonElement>('button')!.focus() })
    expect(window.location.pathname).toBe('/tasks/sync-emu-requests')
  })

  it('a task running in the server (the scheduler, another client) is busy and counted as running', async () => {
    vi.mocked(getScheduledTasks).mockResolvedValue([{ ...healthy, manual_allowed: true, running: true }])
    await montar()
    expect(rowRunButton('Sincronizar bibliotecas')!.getAttribute('aria-disabled')).toBe('true')
    expect(panel().querySelector('.task-panel__run')!.textContent).toBe('Ejecutando…')
    expect(texto()).toContain('1 en curso')
  })

  it('a run started here is counted as running at once, before the list is read again', async () => {
    vi.mocked(getScheduledTasks).mockResolvedValue([{ ...healthy, manual_allowed: true }])
    vi.mocked(runScheduledTaskNow).mockReturnValue(new Promise(() => {}))
    await montar()
    expect(texto()).not.toContain('en curso')
    await act(async () => { rowRunButton('Sincronizar bibliotecas')!.click() })
    expect(texto()).toContain('1 en curso')
  })

  describe('a run that outlasts its request', () => {
    const runnable = () => ({ ...healthy, manual_allowed: true })
    const row = () => datos(fila('Sincronizar bibliotecas'))
    const busy = () => rowRunButton('Sincronizar bibliotecas')!.getAttribute('aria-disabled')

    it('stays running after the request answers, and the event brings its result', async () => {
      vi.mocked(getScheduledTasks).mockResolvedValue([runnable()])
      runThenList([{ ...runnable(), running: true, manual_run: goingOn }])
      await montar()
      await act(async () => { rowRunButton('Sincronizar bibliotecas')!.click() })
      await esperar()
      expect(busy()).toBe('true')
      expect(avisosEscuchados).toContain('tarea-terminada')

      vi.mocked(getScheduledTasks).mockResolvedValue([{ ...runnable(), manual_run: ended('5 elementos importados') }])
      await act(async () => { await recargarPorAviso() })
      expect(busy()).toBeNull()
      expect(row()).toMatchObject({ linea: '5 elementos importados', error: false })
    })

    it('one found running when the page opens shows how it ended too', async () => {
      vi.mocked(getScheduledTasks).mockResolvedValue([{ ...runnable(), running: true, manual_run: goingOn }])
      await montar()
      expect(busy()).toBe('true')
      vi.mocked(getScheduledTasks).mockResolvedValue([{ ...runnable(), manual_run: ended('Radarr no responde', 'failed') }])
      await act(async () => { await recargarPorAviso() })
      expect(busy()).toBeNull()
      expect(row()).toMatchObject({ linea: 'Radarr no responde', error: true })
    })

    it('an error that cut it short is shown, and so is a server that restarted meanwhile', async () => {
      vi.mocked(getScheduledTasks).mockResolvedValue([runnable()])
      runThenList([{ ...runnable(), manual_run: { ...goingOn, running: false, error: 'Disco lleno' } }])
      await montar()
      await act(async () => { rowRunButton('Sincronizar bibliotecas')!.click() })
      await esperar()
      expect(row()).toMatchObject({ linea: 'Disco lleno', error: true })

      runThenList([{ ...runnable(), manual_run: null }])
      await act(async () => { rowRunButton('Sincronizar bibliotecas')!.click() })
      await esperar()
      expect(busy()).toBeNull()
      expect(row()).toMatchObject({ linea: 'El servidor se reinició antes de que terminara.', error: true })
    })
  })

  describe('a run by hand and a later run of the same task', () => {
    const at = (last_run_at: string) => ({ ...structuredClone(TAREA), manual_allowed: true, last_run_at })
    const row = () => datos(fila('Sincronizar peticiones'))
    const runNow = async () => {
      await act(async () => { rowRunButton('Sincronizar peticiones')!.click() })
      await esperar()
    }

    it('its result read late does not hide the scheduled run that failed after it', async () => {
      vi.mocked(getScheduledTasks).mockResolvedValue([at('2026-12-12T09:00:00+00:00')])
      runThenList([{ ...at('2026-12-12T10:05:00+00:00'), last_summary: 'Tiempo de espera agotado',
        manual_run: ended('12 peticiones leídas') }])
      await montar()
      await runNow()
      expect(row()).toMatchObject({ linea: 'Tiempo de espera agotado', error: true })
    })

    it('forgotten in a restart after the task noted its end, the task\'s own line says how it went', async () => {
      vi.mocked(getScheduledTasks).mockResolvedValue([at('2026-12-12T09:00:00+00:00')])
      runThenList([{ ...at('2026-12-12T10:05:00+00:00'), last_status: 'completed', last_summary: '12 peticiones leídas',
        manual_run: null }])
      await montar()
      await runNow()
      expect(row()).toMatchObject({ linea: '12 peticiones leídas', error: false })
    })
  })

  it('an older read of the list that answers last does not replace a newer one', async () => {
    const answers: ((v: ScheduledTask[]) => void)[] = []
    vi.mocked(getScheduledTasks).mockResolvedValueOnce([healthy, structuredClone(TAREA)])
    await montar()
    vi.mocked(getScheduledTasks).mockImplementation(() => new Promise(r => { answers.push(r) }))
    await act(async () => { recargarPorAviso(); recargarPorAviso() })
    expect(answers).toHaveLength(2)
    await act(async () => { answers[1]([healthy, { ...structuredClone(TAREA), last_summary: 'nuevo' }]) })
    await act(async () => { answers[0]([healthy, { ...structuredClone(TAREA), last_summary: 'viejo' }]) })
    expect(panel().querySelector('.task-panel__line')!.textContent).toBe('nuevo')
  })

  it('a malformed task address opens the list', async () => {
    window.history.replaceState(null, '', '/tasks/%E0%A4%A')
    vi.mocked(getScheduledTasks).mockResolvedValue([healthy, structuredClone(TAREA)])
    await montar()
    expect(panelName()).toBe('Sincronizar peticiones')
    expect(window.location.pathname).toBe('/tasks')
  })

  it('an address naming a task when the server lists none falls back to /tasks', async () => {
    window.history.replaceState(null, '', '/tasks/gone-task')
    vi.mocked(getScheduledTasks).mockResolvedValue([])
    await montar()
    expect(window.location.pathname).toBe('/tasks')
  })

  it('a failed read of the last runs says so, over the runs read before too, and «Reintentar» reads them again', async () => {
    vi.mocked(getScheduledTasks).mockResolvedValue([structuredClone(TAREA)])
    vi.mocked(getScheduledTaskLogs).mockRejectedValueOnce(new Error('Sin conexión'))
    await montar()
    const retry = () => [...panel().querySelectorAll<HTMLButtonElement>('.task-runs button')].find(b => b.textContent === 'Reintentar')
    expect(panel().querySelector('.task-runs [role="alert"]')!.textContent).toContain('Sin conexión')
    vi.mocked(getScheduledTaskLogs).mockResolvedValueOnce({ task_key: 'sync-emu-requests', logs: [
      { id: 1, name: 'sync-emu-requests', status: 'completed', started_at: '2026-12-13T06:04:00Z', finished_at: '2026-12-13T06:04:09Z', summary: 'bien', details: null },
    ] })
    await act(async () => { retry()!.click() })
    await esperar()
    expect(panel().querySelector('.task-runs [role="alert"]')).toBeNull()
    expect(panel().querySelector('.task-runs__summary')!.textContent).toBe('bien')
    // A later failure keeps those runs on screen and says the refresh failed.
    vi.mocked(getScheduledTaskLogs).mockRejectedValueOnce(new Error('Sin conexión'))
    await act(async () => { retry() ?? recargarPorAviso() })
    await esperar()
    expect(panel().querySelector('.task-runs [role="alert"]')!.textContent).toContain('No se pudo actualizar el historial: Sin conexión')
    expect(panel().querySelector('.task-runs__summary')!.textContent).toBe('bien')
  })

  it('a task the server reports as running offers no second run, on its row or in its panel', async () => {
    vi.mocked(getScheduledTasks).mockResolvedValue([{ ...healthy, manual_allowed: true, last_status: 'running' }])
    await montar()
    const rowRun = rowRunButton('Sincronizar bibliotecas')!
    const run = panel().querySelector<HTMLButtonElement>('.task-panel__run')!
    expect(rowRun.getAttribute('aria-label')).toBe('Ejecutando: Sincronizar bibliotecas')
    expect(rowRun.getAttribute('aria-disabled')).toBe('true')
    expect(rowRun.querySelector('.spinner')).not.toBeNull()
    expect(run.getAttribute('aria-disabled')).toBe('true')
    expect(run.textContent).toBe('Ejecutando…')
    await act(async () => { rowRun.click(); run.click() })
    expect(runScheduledTaskNow).not.toHaveBeenCalled()
  })

  it('each row announces a run\'s result through regions whose role never changes', async () => {
    vi.mocked(getScheduledTasks).mockResolvedValue([{ ...healthy, manual_allowed: true }])
    vi.mocked(runScheduledTaskNow).mockRejectedValue(new Error('Radarr no responde'))
    await montar()
    const regions = () => [...fila('Sincronizar bibliotecas').querySelectorAll(':scope > .solo-lector')]
      .map(el => [el.getAttribute('role'), el.textContent])
    expect(regions()).toEqual([['status', ''], ['alert', '']])
    await act(async () => { rowRunButton('Sincronizar bibliotecas')!.click() })
    await esperar()
    expect(regions()).toEqual([['status', ''], ['alert', 'Radarr no responde']])
  })

  it('on a narrow screen «N con error» brings the opened row to the top, focuses it and says which it opened', async () => {
    const original = window.matchMedia
    window.matchMedia = ((q: string) => ({ matches: q === '(max-width: 900px)', media: q,
      addEventListener: () => {}, removeEventListener: () => {} })) as unknown as typeof window.matchMedia
    const scrolled: { name: string | null; options: unknown }[] = []
    const scrollIntoView = Element.prototype.scrollIntoView
    Element.prototype.scrollIntoView = function (this: Element, options?: unknown) {
      scrolled.push({ name: this.querySelector('.task-list__name')?.textContent ?? null, options })
    } as typeof Element.prototype.scrollIntoView
    try {
      const second = { ...structuredClone(TAREA), task_key: 'leer-mis-subidas-emu', name: 'Leer tus subidas', manual_allowed: true }
      vi.mocked(getScheduledTasks).mockResolvedValue([{ ...healthy, manual_allowed: true }, structuredClone(TAREA), second])
      await montar()
      // One mark on the right edge: a closed row with its ▷ has no chevron; one that can't be run by hand has it.
      expect(fila('Sincronizar bibliotecas').querySelector('.task-list__chevron')).toBeNull()
      expect(fila('Leer tus subidas').querySelector('.task-list__chevron')).toBeNull()
      expect(fila('Sincronizar peticiones').querySelector('.task-list__chevron')).not.toBeNull()
      // The open panel has its own heading under the row.
      expect(fila('Sincronizar peticiones').querySelector('section.task-panel h2')!.textContent).toBe('Sincronizar peticiones')

      const nextFailed = contenedor.querySelector<HTMLButtonElement>('.task-summary__next-failed')!
      await act(async () => { nextFailed.click() })
      await esperar()
      expect(rowButton('Leer tus subidas').getAttribute('aria-expanded')).toBe('true')
      // The panel moved under that row, named after it; the row it left has none.
      expect(fila('Leer tus subidas').querySelector('section.task-panel h2')!.textContent).toBe('Leer tus subidas')
      expect(fila('Sincronizar peticiones').querySelector('section.task-panel')).toBeNull()
      expect(document.activeElement).toBe(rowButton('Leer tus subidas'))
      expect(scrolled[scrolled.length - 1]).toEqual({ name: 'Leer tus subidas', options: { block: 'start' } })
      expect(texto()).toContain('Abierta: Leer tus subidas')
    } finally {
      window.matchMedia = original
      Element.prototype.scrollIntoView = scrollIntoView
    }
  })

  it('a task that starts, here or elsewhere, reads the list again: the start event is one of the page\'s refreshes', async () => {
    await montar()
    expect(avisosEscuchados).toEqual(expect.arrayContaining(['tarea-terminada', 'tarea-empezada', 'tarea-aplazada', 'sync-empezada', 'sync-terminada']))
    vi.mocked(getScheduledTasks).mockResolvedValue([{ ...healthy, manual_allowed: true, running: true }])
    await act(async () => { await recargarPorAviso() })
    expect(texto()).toContain('1 en curso')
  })

  it('a quiet read that fails before any list arrived shows the error: there is nothing on screen to keep', async () => {
    vi.mocked(getScheduledTasks).mockReturnValueOnce(new Promise(() => {})).mockRejectedValueOnce(new Error('503'))
    await montar()
    await act(async () => { await recargarPorAviso() })
    await esperar()
    expect(texto()).toContain('Error al cargar las tareas automáticas')
  })

  it('Back and Forward open the task the address names', async () => {
    vi.mocked(getScheduledTasks).mockResolvedValue([healthy, structuredClone(TAREA)])
    await montar()
    expect(panelName()).toBe('Sincronizar peticiones')
    await act(async () => {
      window.history.pushState(null, '', '/tasks/sync-libraries')
      window.dispatchEvent(new PopStateEvent('popstate'))
    })
    await esperar()
    expect(panelName()).toBe('Sincronizar bibliotecas')
    expect(window.location.pathname).toBe('/tasks/sync-libraries')
    // An address of another section is not Tareas' to follow.
    await act(async () => {
      window.history.pushState(null, '', '/library')
      window.dispatchEvent(new PopStateEvent('popstate'))
    })
    expect(panelName()).toBe('Sincronizar bibliotecas')
  })

  it('an older read of the last runs that answers late does not put older runs back', async () => {
    type Logs = Awaited<ReturnType<typeof getScheduledTaskLogs>>
    const answers: ((v: Logs) => void)[] = []
    vi.mocked(getScheduledTaskLogs).mockImplementation(() => new Promise(r => { answers.push(r) }))
    const run = (summary: string) => ({ task_key: 'sync-emu-requests', logs: [
      { id: 1, name: 'sync-emu-requests', status: 'completed', started_at: '2026-12-13T06:04:00Z', finished_at: '2026-12-13T06:04:09Z', summary, details: null },
    ] })
    await montar()
    await act(async () => { await recargarPorAviso() })
    await esperar()
    expect(answers).toHaveLength(2)
    await act(async () => { answers[1](run('nuevo')) })
    await act(async () => { answers[0](run('viejo')) })
    expect(panel().querySelector('.task-runs__summary')!.textContent).toBe('nuevo')
  })

  it('a schedule save still out keeps its task waiting after opening another task and coming back', async () => {
    let answer: () => void = () => {}
    vi.mocked(updateScheduledTaskSchedule).mockImplementation(() => new Promise(resolve => {
      answer = () => resolve(undefined as unknown as Awaited<ReturnType<typeof updateScheduledTaskSchedule>>)
    }))
    vi.mocked(getScheduledTasks).mockResolvedValue([healthy, structuredClone(TAREA)])
    await montar()
    const select = () => panel().querySelector<HTMLSelectElement>('select[id$="-intervalo"]')!
    const change = (value: string) => {
      Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value')!.set!.call(select(), value)
      select().dispatchEvent(new Event('change', { bubbles: true }))
    }
    await act(async () => { change('90') })
    await pick('Sincronizar bibliotecas')
    await pick('Sincronizar peticiones')
    expect(select().getAttribute('aria-disabled')).toBe('true')
    await act(async () => { change('120') })
    expect(updateScheduledTaskSchedule).toHaveBeenCalledTimes(1)
    await act(async () => { answer() })
    await esperar()
    expect(select().getAttribute('aria-disabled')).toBeNull()
  })

  it('a panel opened again while its save was out shows the saved schedule as soon as the save answers', async () => {
    let answer: (v: ScheduledTask) => void = () => {}
    vi.mocked(updateScheduledTaskSchedule).mockImplementation(() => new Promise(resolve => { answer = resolve }))
    vi.mocked(getScheduledTasks).mockResolvedValue([healthy, structuredClone(TAREA)])
    await montar()
    const select = () => panel().querySelector<HTMLSelectElement>('select[id$="-intervalo"]')!
    await act(async () => {
      Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value')!.set!.call(select(), '90')
      select().dispatchEvent(new Event('change', { bubbles: true }))
    })
    await pick('Sincronizar bibliotecas')
    await pick('Sincronizar peticiones')
    // The list read after the save stays out: the saved schedule comes from the save's own answer.
    vi.mocked(getScheduledTasks).mockReturnValue(new Promise(() => {}))
    await act(async () => { answer({ ...structuredClone(TAREA), interval_minutes: 90 }) })
    await esperar()
    expect(select().getAttribute('aria-disabled')).toBeNull()
    expect(select().value).toBe('90')
  })
})
