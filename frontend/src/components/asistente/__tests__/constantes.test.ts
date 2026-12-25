import { describe, expect, it } from 'vitest'
import { checkInProgressText } from '../constantes'

const hechas = (...ids: string[]) => ids.map(id => ({ id }))
const DESTINOS = [{ id: 'mnv', nombre: 'Milnueve' }, { id: 'emu', nombre: 'eMuwarez' }]

describe('checkInProgressText', () => {
  it('names each destination tracker after the image hosts, in the order they are asked', () => {
    const entorno = hechas('accesible', 'tipo', 'output', 'qbittorrent', 'imghosts')
    expect(checkInProgressText(entorno, false, DESTINOS)).toBe('Comprobando la conexión con Milnueve…')
    expect(checkInProgressText([...entorno, { id: 'tracker_mnv' }], false, DESTINOS)).toBe('Comprobando la conexión con eMuwarez…')
    expect(checkInProgressText([...entorno, { id: 'tracker_mnv' }, { id: 'emuwarez' }], false, DESTINOS))
      .toBe('Finalizando comprobaciones…')
  })

  it('without eMuwarez, the first tracker asked is the first ticked', () => {
    const entorno = hechas('output', 'qbittorrent', 'imghosts')
    expect(checkInProgressText(entorno, false, [{ id: 'mnv', nombre: 'Milnueve' }])).toBe('Comprobando la conexión con Milnueve…')
  })

  it('before the environment, the content', () => {
    expect(checkInProgressText(hechas('accesible'), true)).toBe('Comprobando el pack de temporada…')
    expect(checkInProgressText(hechas('output'), false)).toBe('Comprobando la conexión con qBittorrent…')
  })
})
