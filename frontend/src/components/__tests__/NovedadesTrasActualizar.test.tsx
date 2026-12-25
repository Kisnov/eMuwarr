// @vitest-environment jsdom
// «What's new» pop-up: shown only when the server says the update's highlights are pending; closing marks them seen.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('../../api/maintenance', () => ({ getNovedades: vi.fn(), marcarNovedadesVistas: vi.fn() }))

const tour = vi.hoisted(() => ({ active: false }))
vi.mock('../../context/TourContext', () => ({ useTour: () => tour }))

import { getNovedades, marcarNovedadesVistas } from '../../api/maintenance'
import { NovedadesTrasActualizar } from '../NovedadesTrasActualizar'
import { boton, desmontar, esperar, montar, pulsar, repintar, texto } from './dom'

beforeEach(() => {
  tour.active = false
  vi.mocked(marcarNovedadesVistas).mockReset().mockResolvedValue({ ok: true })
})
afterEach(desmontar)

describe('NovedadesTrasActualizar', () => {
  it('shows the highlights and marks them seen when closed', async () => {
    vi.mocked(getNovedades).mockResolvedValue({
      version: '2.9.0', pendiente: true,
      versiones: [{ version: '2.9.0', entradas: [{ titulo: 'Servidor MCP', detalle: 'Pregúntale a una IA.' }] }],
    })
    await montar(<NovedadesTrasActualizar />)
    await esperar(() => texto().includes('Servidor MCP'))
    expect(texto()).toContain('Novedades de la versión 2.9.0')
    await pulsar(boton('Entendido'))
    expect(marcarNovedadesVistas).toHaveBeenCalledTimes(1)
    expect(texto()).not.toContain('Servidor MCP')
  })

  it('offers a star link to the repository that leaves the pop-up unseen', async () => {
    vi.mocked(getNovedades).mockResolvedValue({
      version: '2.9.0', pendiente: true,
      versiones: [{ version: '2.9.0', entradas: [{ titulo: 'Servidor MCP', detalle: 'x' }] }],
    })
    await montar(<NovedadesTrasActualizar />)
    await esperar(() => texto().includes('Servidor MCP'))
    const enlace = document.querySelector<HTMLAnchorElement>('a.novedades-estrella')!
    expect(enlace.href).toBe('https://github.com/Kisnov/eMuwarr')
    expect(enlace.target).toBe('_blank')
    await pulsar(enlace)
    expect(marcarNovedadesVistas).not.toHaveBeenCalled()
    expect(texto()).toContain('Servidor MCP')
  })

  it('waits for the first-run tour to end', async () => {
    tour.active = true
    vi.mocked(getNovedades).mockResolvedValue({
      version: '2.9.0', pendiente: true,
      versiones: [{ version: '2.9.0', entradas: [{ titulo: 'Servidor MCP', detalle: 'x' }] }],
    })
    await montar(<NovedadesTrasActualizar />)
    await new Promise(r => setTimeout(r, 20))
    expect(texto()).not.toContain('Servidor MCP')
    tour.active = false
    await repintar(<NovedadesTrasActualizar />)
    await esperar(() => texto().includes('Servidor MCP'))
  })

  it('shows nothing when nothing is pending', async () => {
    vi.mocked(getNovedades).mockResolvedValue({ version: '2.9.0', pendiente: false, versiones: [] })
    await montar(<NovedadesTrasActualizar />)
    await new Promise(r => setTimeout(r, 20))
    expect(texto()).not.toContain('Novedades')
  })
})
