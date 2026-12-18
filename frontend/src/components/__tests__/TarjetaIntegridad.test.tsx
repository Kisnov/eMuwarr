// @vitest-environment jsdom
// «Archivo entero» in the library detail page: start the whole-file decode check, follow it, read its result.
import { act } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { LibraryItemResponse } from '../../types/api'
import * as biblioteca from '../../api/library'
import * as eventos from '../../api/eventos'
import { TarjetaIntegridad } from '../TarjetaIntegridad'
import { boton, desmontar, esperar, montar, pulsar, repintar } from './dom'

vi.mock('../../api/library', () => ({
  getDecodeCheck: vi.fn(), startDecodeCheck: vi.fn(), cancelDecodeCheck: vi.fn(),
}))
vi.mock('../../api/eventos', () => ({ seguirProgreso: vi.fn(() => () => {}) }))

const m = <T,>(f: T) => f as unknown as ReturnType<typeof vi.fn>
const item = { id: 5, item_type: 'movie', path: '/m/a.mkv' } as LibraryItemResponse

afterEach(async () => { await desmontar(); vi.clearAllMocks() })

describe('TarjetaIntegridad', () => {
  it('starts a check and follows it while it runs', async () => {
    m(biblioteca.getDecodeCheck).mockResolvedValue({ status: 'idle' })
    m(biblioteca.startDecodeCheck).mockResolvedValue({ status: 'running', percent: 0 })
    await montar(<TarjetaIntegridad item={item} />)
    await pulsar(await esperar(() => boton('Comprobar el archivo entero')))
    expect(biblioteca.startDecodeCheck).toHaveBeenCalledWith(5)
    await esperar(() => document.querySelector('[role="progressbar"]'))
    expect(document.querySelector('.integridad-estado')?.textContent).toBe('Comprobando… 0 %')
    expect(eventos.seguirProgreso).toHaveBeenCalledWith('comprobacion-descodificacion', expect.any(Function),
      expect.any(Function), 3000)
    m(biblioteca.cancelDecodeCheck).mockResolvedValue({ cancelled: true })
    m(biblioteca.getDecodeCheck).mockResolvedValue({ status: 'cancelled', message: 'Comprobación cancelada.' })
    await pulsar(boton('Cancelar'))
    expect(biblioteca.cancelDecodeCheck).toHaveBeenCalledWith(5)
    await esperar(() => document.querySelector('[role="status"]')?.textContent === 'Comprobación cancelada.')
  })

  it('shows the errors of a damaged file', async () => {
    m(biblioteca.getDecodeCheck).mockResolvedValue({
      status: 'errors', message: 'El archivo tiene errores al descodificarse.', error_lines: ['[aac] Invalid data'],
      error_count: 12,
    })
    await montar(<TarjetaIntegridad item={item} />)
    await esperar(() => document.querySelector('[role="status"]')?.textContent
      === 'El archivo tiene errores al descodificarse.')
    expect(document.querySelector('.integridad-errores summary')?.textContent).toBe('12 errores de ffmpeg')
    expect(document.querySelector('.integridad-errores pre')?.textContent).toBe('[aac] Invalid data')
    expect(boton('Volver a comprobar')).toBeTruthy()
  })

  it('drops the answer of a start for an item the page has left', async () => {
    m(biblioteca.getDecodeCheck).mockResolvedValue({ status: 'idle' })
    let answer: (v: unknown) => void = () => {}
    m(biblioteca.startDecodeCheck).mockReturnValue(new Promise(r => { answer = r }))
    await montar(<TarjetaIntegridad item={item} />)
    await pulsar(await esperar(() => boton('Comprobar el archivo entero')))
    await repintar(<TarjetaIntegridad item={{ ...item, id: 6 }} />)
    await act(async () => { answer({ status: 'running', percent: 40 }) })
    await esperar(() => boton('Comprobar el archivo entero'))
    expect(document.querySelector('[role="progressbar"]')).toBeNull()
  })

  it('says why it could not start', async () => {
    m(biblioteca.getDecodeCheck).mockResolvedValue({ status: 'idle' })
    m(biblioteca.startDecodeCheck).mockRejectedValue(new Error('Ya se está comprobando otro archivo.'))
    await montar(<TarjetaIntegridad item={item} />)
    await pulsar(await esperar(() => boton('Comprobar el archivo entero')))
    await esperar(() => document.querySelector('[role="alert"]'))
    expect(document.querySelector('[role="alert"]')?.textContent).toBe('Ya se está comprobando otro archivo.')
  })
})
