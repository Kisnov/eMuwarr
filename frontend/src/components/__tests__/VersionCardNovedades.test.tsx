// @vitest-environment jsdom
// Diagnóstico's version card: what a newer published version brings, and the permanent «Ver novedades» history.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('../../api/maintenance', () => ({ getVersionInfo: vi.fn(), getNovedades: vi.fn() }))

import { getNovedades, getVersionInfo } from '../../api/maintenance'
import { VersionCard } from '../../pages/ajustes/diagnostico/VersionCard'
import { boton, desmontar, diferida, esperar, montar, pulsar, texto } from './dom'

beforeEach(() => {
  vi.mocked(getVersionInfo).mockResolvedValue({
    version: '2.9.0', estado: 'hay_novedad',
    ultima: { version: '2.10.0', novedades: [{ titulo: 'Carpeta de entrada', detalle: 'Prepara lo nuevo.' }] },
  })
  vi.mocked(getNovedades).mockResolvedValue({
    version: '2.9.0', versiones: [{ version: '2.9.0', entradas: [{ titulo: 'Servidor MCP', detalle: 'Pregúntale a una IA.' }] }],
  })
})
afterEach(desmontar)

describe('VersionCard novedades', () => {
  it('lists what the newer published version brings', async () => {
    await montar(<VersionCard />)
    await esperar(() => texto().includes('La versión 2.10.0 trae:'))
    expect(texto()).toContain('Carpeta de entrada')
  })

  it('opens the whole history on demand, asking for all of it', async () => {
    await montar(<VersionCard />)
    await esperar(() => boton('Ver novedades'))
    await pulsar(boton('Ver novedades'))
    await esperar(() => texto().includes('Servidor MCP'))
    expect(getNovedades).toHaveBeenCalledWith(true)
    expect(texto()).toContain('Novedades de la versión 2.9.0')
  })

  it('ignores a second click while the history is still loading', async () => {
    const respuesta = diferida<Awaited<ReturnType<typeof getNovedades>>>()
    vi.mocked(getNovedades).mockReset().mockReturnValue(respuesta.promesa)
    await montar(<VersionCard />)
    await esperar(() => boton('Ver novedades'))
    await pulsar(boton('Ver novedades'))
    expect(boton('Ver novedades')!.disabled).toBe(true)
    await pulsar(boton('Ver novedades'))
    expect(getNovedades).toHaveBeenCalledTimes(1)
  })

  it('says so when the history fails, even if the version itself could not be read', async () => {
    vi.mocked(getVersionInfo).mockRejectedValue(new Error('sin red'))
    vi.mocked(getNovedades).mockReset().mockRejectedValue(new Error('x'))
    await montar(<VersionCard />)
    await esperar(() => boton('Ver novedades'))
    await pulsar(boton('Ver novedades'))
    await esperar(() => texto().includes('No se pudieron cargar las novedades.'))
  })
})
