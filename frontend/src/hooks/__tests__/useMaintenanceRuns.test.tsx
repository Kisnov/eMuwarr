// @vitest-environment jsdom
// The backup, integrity check and VACUUM the server goes on with after the request that starts them: what a card shows
// while one runs, when it ends and when the page couldn't hear that it did.
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { MaintenanceRuns } from '../../api/maintenance'

const channel = vi.hoisted(() => ({
  live: true,
  watchers: new Set<(live: boolean, first: boolean) => void>(),
  listeners: new Map<string, () => void>(),
}))
vi.mock('../../api/eventos', () => ({
  canalVivo: () => channel.live,
  observarCanal: (cb: (live: boolean, first: boolean) => void) => {
    channel.watchers.add(cb)
    return () => { channel.watchers.delete(cb) }
  },
  suscribirse: (type: string, cb: () => void) => {
    channel.listeners.set(type, cb)
    return () => { channel.listeners.delete(type) }
  },
}))
vi.mock('../../api/maintenance', () => ({ getMaintenanceRuns: vi.fn() }))

import { getMaintenanceRuns } from '../../api/maintenance'
import { useMaintenanceRuns } from '../useMaintenanceRuns'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const NONE: MaintenanceRuns = { backup: null, integrity_check: null, vacuum: null }
const going = { id: 'r1', running: true, result: null, error: null, finished_at: null }
const done = { ...going, running: false, result: { ok: true, archive_name: 'copia.tar.gz' }, finished_at: '2026-12-12T10:00:00+00:00' }

let root: Root | null = null
let hook: ReturnType<typeof useMaintenanceRuns>
const onFinished = vi.fn()
function Card() {
  hook = useMaintenanceRuns(onFinished)
  return null
}
const settle = () => act(async () => { await vi.advanceTimersByTimeAsync(500) })
async function mount() {
  root = createRoot(document.createElement('div'))
  await act(async () => { root!.render(<Card />) })
}
async function unmount() {
  await act(async () => { root?.unmount() })
  root = null
}
const setChannel = (live: boolean) => act(async () => {
  channel.live = live
  for (const cb of channel.watchers) cb(live, false)
})

beforeEach(() => {
  vi.useFakeTimers()
  channel.live = true
  vi.mocked(getMaintenanceRuns).mockResolvedValue(NONE)
})
afterEach(async () => {
  await unmount()
  vi.clearAllMocks()
  vi.useRealTimers()
})

describe('useMaintenanceRuns', () => {
  it('a started run is running at once, and its event brings the result once', async () => {
    await mount()
    vi.mocked(getMaintenanceRuns).mockResolvedValue({ ...NONE, backup: going })
    await act(async () => { await hook.start('backup', async () => ({ status: 'started', run: going })) })
    expect(hook.runs.backup).toEqual(going)
    expect(onFinished).not.toHaveBeenCalled()

    vi.mocked(getMaintenanceRuns).mockResolvedValue({ ...NONE, backup: done })
    channel.listeners.get('mantenimiento-terminado')!()
    await settle()
    expect(hook.runs.backup).toEqual(done)
    expect(onFinished).toHaveBeenCalledExactlyOnceWith('backup')
  })

  it('survives leaving the page: it is running on return, and one that ended meanwhile shows its result', async () => {
    vi.mocked(getMaintenanceRuns).mockResolvedValue({ ...NONE, backup: going })
    await mount()
    expect(hook.runs.backup).toEqual(going)
    await unmount()
    vi.mocked(getMaintenanceRuns).mockResolvedValue({ ...NONE, backup: done })
    await mount()
    expect(hook.runs.backup).toEqual(done)
    expect(onFinished).not.toHaveBeenCalled()
  })

  it('reads again when the channel comes back, in case it ended while it was down', async () => {
    vi.mocked(getMaintenanceRuns).mockResolvedValue({ ...NONE, vacuum: going })
    await mount()
    await setChannel(false)
    vi.mocked(getMaintenanceRuns).mockResolvedValue({ ...NONE, vacuum: { ...going, running: false, error: 'Disco lleno' } })
    await setChannel(true)
    expect(hook.runs.vacuum?.error).toBe('Disco lleno')
    expect(onFinished).toHaveBeenCalledExactlyOnceWith('vacuum')
  })

  it('a read asked for before the run started does not end it', async () => {
    let answerOld: (r: MaintenanceRuns) => void = () => {}
    vi.mocked(getMaintenanceRuns).mockImplementationOnce(() => new Promise(r => { answerOld = r }))
    await mount()
    vi.mocked(getMaintenanceRuns).mockReturnValue(new Promise(() => {}))
    await act(async () => { await hook.start('backup', async () => ({ status: 'started', run: going })) })
    await act(async () => { answerOld(NONE) })
    expect(hook.runs.backup).toEqual(going)
    expect(onFinished).not.toHaveBeenCalled()
  })

  it('a run the server no longer knows was cut short by a restart, and that stays said', async () => {
    vi.mocked(getMaintenanceRuns).mockResolvedValue({ ...NONE, backup: going })
    await mount()
    vi.mocked(getMaintenanceRuns).mockResolvedValue(NONE)
    channel.listeners.get('mantenimiento-terminado')!()
    await settle()
    channel.listeners.get('mantenimiento-terminado')!()
    await settle()
    expect(hook.runs.backup).toMatchObject({ running: false, error: 'El servidor se reinició antes de que terminara.' })
    expect(onFinished).toHaveBeenCalledTimes(1)
  })

  it('a start that is refused throws, and shows the run that was in the way', async () => {
    await mount()
    vi.mocked(getMaintenanceRuns).mockResolvedValue({ ...NONE, vacuum: going })
    await act(async () => {
      await expect(hook.start('backup', () => Promise.reject(new Error('Ya hay una')))).rejects.toThrow('Ya hay una')
    })
    expect(hook.runs).toEqual({ ...NONE, vacuum: going })
  })
})
