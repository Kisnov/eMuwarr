// @vitest-environment jsdom
// The resource meters ask the server every few seconds only while the browser tab is shown.
import { act } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('../../api/system', () => ({ getSystemStats: vi.fn() }))

import { getSystemStats, type SystemStats } from '../../api/system'
import { SystemStatusPanel } from '../SystemStatusPanel'
import { desmontar, montar } from './dom'

const stats: SystemStats = {
  cpu_percent: 1, cpu_name: 'CPU', ram_percent: 1, ram_used_gb: 1, ram_total_gb: 2, disk_path: '/data',
  disk_used_gb: 1, disk_total_gb: 2, disk_percent: 50, net_down_bps: 0, net_up_bps: 0, gpu: null,
}

let estado: DocumentVisibilityState = 'visible'
async function cambiarVisibilidad(nuevo: DocumentVisibilityState) {
  estado = nuevo
  await act(async () => { document.dispatchEvent(new Event('visibilitychange')) })
}
async function pasar(ms: number) {
  await act(async () => { await vi.advanceTimersByTimeAsync(ms) })
}
const pedidas = () => vi.mocked(getSystemStats).mock.calls.length

beforeEach(() => {
  vi.useFakeTimers()
  estado = 'visible'
  Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => estado })
  vi.mocked(getSystemStats).mockReset()
  vi.mocked(getSystemStats).mockResolvedValue(stats)
})
afterEach(async () => {
  await desmontar()
  vi.useRealTimers()
})

describe('SystemStatusPanel polling', () => {
  it('asks every few seconds while the tab is shown', async () => {
    await montar(<SystemStatusPanel />)
    expect(pedidas()).toBe(1)
    await pasar(4000)
    expect(pedidas()).toBe(2)
  })

  it('stops while the tab is hidden and asks at once when it is shown again', async () => {
    await montar(<SystemStatusPanel />)
    await cambiarVisibilidad('hidden')
    await pasar(60_000)
    expect(pedidas()).toBe(1)

    await cambiarVisibilidad('visible')
    expect(pedidas()).toBe(2)
    await pasar(4000)
    expect(pedidas()).toBe(3)
  })

  it('a tab hidden from the start asks nothing until it is shown', async () => {
    estado = 'hidden'
    await montar(<SystemStatusPanel />)
    await pasar(20_000)
    expect(pedidas()).toBe(0)
    await cambiarVisibilidad('visible')
    expect(pedidas()).toBe(1)
  })

  it('showing the tab while a request is in flight does not start a second loop', async () => {
    let soltar: (s: SystemStats) => void = () => {}
    vi.mocked(getSystemStats).mockImplementationOnce(() => new Promise(r => { soltar = r }))
    await montar(<SystemStatusPanel />)
    await cambiarVisibilidad('hidden')
    await cambiarVisibilidad('visible')
    expect(pedidas()).toBe(1)
    await act(async () => { soltar(stats) })
    await pasar(4000)
    expect(pedidas()).toBe(2)
  })
})
