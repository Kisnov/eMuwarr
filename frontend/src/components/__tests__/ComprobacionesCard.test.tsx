// @vitest-environment jsdom
// La tarjeta «Comprobaciones» de Configuración → Diagnóstico: lo que devuelve /runtime/diagnostics, fila a fila.
import { afterEach, describe, expect, it, vi } from 'vitest'

vi.mock('../../api/maintenance', () => ({ getDiagnosticoRuntime: vi.fn() }))

import { getDiagnosticoRuntime, type DiagnosticoRuntime } from '../../api/maintenance'
import { ComprobacionesCard } from '../../pages/ajustes/diagnostico/ComprobacionesCard'
import { boton, desmontar, esperar, montar, pulsar, texto } from './dom'

const m = vi.mocked(getDiagnosticoRuntime)

const diagnostico = (checks: DiagnosticoRuntime['checks']): DiagnosticoRuntime => ({
  ok: !checks.some(c => c.status === 'error'), checks, warnings: [], errors: [],
})

const filas = () => [...document.querySelectorAll('tr')].map(tr => [
  tr.cells[0].textContent, tr.cells[1].textContent, tr.cells[1].querySelector('span')?.className,
])

afterEach(async () => {
  await desmontar()
  m.mockReset()
})

describe('ComprobacionesCard', () => {
  it('pone cada comprobación con su nombre, su resultado y el color de su estado', async () => {
    m.mockResolvedValue(diagnostico([
      { name: 'herramienta_ffmpeg', status: 'ok', message: 'ffmpeg 7.1.5', details: {} },
      { name: 'herramienta_mkbrr', status: 'warning', message: 'mkbrr no está instalado: el .torrent se crea con torf, más lento', details: {} },
      { name: 'herramienta_mediainfo', status: 'error', message: 'mediainfo no está instalado', details: {} },
      { name: 'nueva_comprobacion', status: 'unknown', message: 'algo', details: {} },
    ]))
    await montar(<ComprobacionesCard />)
    await esperar(() => document.querySelector('tr'))
    expect(filas()).toEqual([
      ['ffmpeg', '✓ ffmpeg 7.1.5', 'aj-resultado--ok'],
      ['mkbrr', '⚠ mkbrr no está instalado: el .torrent se crea con torf, más lento', 'aj-resultado--aviso'],
      ['mediainfo', '✗ mediainfo no está instalado', 'aj-resultado--error'],
      ['nueva_comprobacion', '? algo', 'aj-resultado--aviso'],
    ])
  })

  it('si falla la petición lo dice y deja reintentar', async () => {
    m.mockRejectedValueOnce(new Error('Error 500'))
    m.mockResolvedValueOnce(diagnostico([{ name: 'dolby_vision', status: 'ok', message: 'Capturas de Dolby Vision perfil 5: libplacebo y Vulkan funcionan', details: {} }]))
    await montar(<ComprobacionesCard />)
    await esperar(() => texto().includes('No se pudieron hacer las comprobaciones: Error 500'))
    await pulsar(boton('Reintentar'))
    await esperar(() => document.querySelector('tr'))
    expect(filas()[0][0]).toBe('Dolby Vision')
    expect(m).toHaveBeenCalledTimes(2)
  })

  it('«Volver a comprobar» repite la petición', async () => {
    m.mockResolvedValue(diagnostico([]))
    await montar(<ComprobacionesCard />)
    await esperar(() => boton('Volver a comprobar') && !boton('Volver a comprobar')!.disabled)
    await pulsar(boton('Volver a comprobar'))
    await esperar(() => m.mock.calls.length === 2)
  })
})
