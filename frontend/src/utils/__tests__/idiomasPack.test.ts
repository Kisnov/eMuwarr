import { describe, expect, it } from 'vitest'
import {
  conIdioma, etiquetaPistaSinIdioma, idiomasDePistas, idiomasDelServidor, idiomasParaServidor, SIN_IDIOMAS,
} from '../idiomasPack'
import { avisoSourceVisible } from '../avisoSource'
import { ajustesDeTemporada } from '../origenProveedor'

describe('idiomasDePistas', () => {
  it('da la posición entre las pistas de audio, en el orden del fichero', () => {
    const pistas = [{ id: 0, type: 'video' }, { id: 1, type: 'audio' }, { id: 2, type: 'subtitles' }, { id: 3, type: 'audio' }]
    expect(idiomasDePistas(pistas, { 3: { language: 'zxx' }, 2: { language: 'spa' } })).toEqual({ 2: 'zxx' })
    expect(idiomasDePistas(pistas, { 1: {} })).toBeUndefined()
    expect(idiomasDePistas(undefined, {})).toBeUndefined()
  })
})

describe('conIdioma', () => {
  it('elige, cambia y quita sin tocar el original', () => {
    const uno = conIdioma(SIN_IDIOMAS, 2, 'spa')
    expect(uno).toEqual({ 2: 'spa' })
    expect(SIN_IDIOMAS).toEqual({})
    expect(conIdioma(uno, 2, 'eng')).toEqual({ 2: 'eng' })
    expect(conIdioma(uno, 2, '')).toEqual({})
  })
})

describe('idiomasParaServidor', () => {
  it('sin nada elegido no manda nada', () => {
    expect(idiomasParaServidor(undefined)).toBeUndefined()
    expect(idiomasParaServidor({})).toBeUndefined()
    expect(idiomasParaServidor({ 1: 'spa' })).toEqual({ 1: 'spa' })
  })
})

describe('idiomasDelServidor', () => {
  it('pasa las claves del JSON a número y descarta lo raro', () => {
    expect(idiomasDelServidor({ '1': 'spa', x: 'eng', '0': 'cat', '3': 7 })).toEqual({ 1: 'spa' })
    expect(idiomasDelServidor(undefined)).toEqual({})
  })
})

describe('etiquetaPistaSinIdioma', () => {
  it('dice qué pista es y en qué capítulos', () => {
    expect(etiquetaPistaSinIdioma(2, 'DD 5.1', [1, 2, 3])).toBe('Pista de audio 2 (DD 5.1), capítulos 1, 2 y 3')
    expect(etiquetaPistaSinIdioma(1, null, [4])).toBe('Pista de audio 1, capítulo 4')
    expect(etiquetaPistaSinIdioma(1, 'AAC 2.0', [])).toBe('Pista de audio 1 (AAC 2.0)')
  })
})

describe('ajustesDeTemporada con idiomas', () => {
  it('los idiomas elegidos viajan a la cola, aunque no haya más ajustes', () => {
    expect(ajustesDeTemporada(undefined, new Map(), 7, { 1: 'spa' })).toEqual({ provider: undefined, idiomas: { 1: 'spa' } })
    expect(ajustesDeTemporada({ tag: 'X' }, new Map(), 7, {})).toEqual({ tag: 'X', provider: undefined })
    expect(ajustesDeTemporada(undefined, new Map(), 7, {})).toBeUndefined()
  })
})

describe('avisoSourceVisible', () => {
  const aviso = 'MediaInfo indica BluRay, pero el nombre del archivo dice WEB-DL.'
  const mi = (from_mediainfo: string | null) => ({ from_mediainfo, aviso: 'mediainfo' as const })
  it('se ve mientras Source no diga lo mismo que MediaInfo', () => {
    expect(avisoSourceVisible(aviso, mi('BluRay'), 'WEB-DL')).toBe(aviso)
    expect(avisoSourceVisible(aviso, mi('BluRay'), 'BluRay')).toBeNull()
    expect(avisoSourceVisible(null, mi('BluRay'), 'WEB-DL')).toBeNull()
    expect(avisoSourceVisible(aviso, mi(null), 'WEB-DL')).toBe(aviso)
    expect(avisoSourceVisible(aviso, null, 'WEB-DL')).toBe(aviso)
  })

  it('the encode notice stays while Source says an untouched copy, whatever MediaInfo estimates', () => {
    const encode = 'El nombre del archivo dice BDRemux, pero el vídeo lleva los parámetros de x264: …'
    const c = { from_mediainfo: 'BDRemux', aviso: 'encode' as const }
    expect(avisoSourceVisible(encode, c, 'BDRemux')).toBe(encode)
    expect(avisoSourceVisible(encode, c, 'Full BluRay')).toBe(encode)
    expect(avisoSourceVisible(encode, c, 'BluRay')).toBeNull()
    expect(avisoSourceVisible(encode, c, null)).toBeNull()
  })
})
