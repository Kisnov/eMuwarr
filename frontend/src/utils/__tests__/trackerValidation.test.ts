import { describe, expect, it } from 'vitest'
import { validateSummary } from '../trackerValidation'

const tracker = { id: 'test', nombre: 'Test' }
const names = { ...tracker, validation: { name_fields: ['year', 'resolution', 'season'] } }
const movie = { ...tracker, validation: { min_screens: 2, max_screens: 6, movie_trailer: true } }
const trailer = 'https://youtu.be/abcdefghijk'

describe('validateSummary', () => {
  it('recognises the Other resolution in a generated name', () => {
    expect(validateSummary(names, 'Film (2024) Other WEB-DL AMZN [GRP]', '', 'movie', '').name).toEqual([])
    expect(validateSummary(names, 'The Other Guys 2010 WEB-DL [GRP]', '', 'movie', '').name)
      .toEqual(['No se reconoce la resolución.'])
  })

  it('does not count a numeric title as the release year', () => {
    expect(validateSummary(names, 'Blade Runner 2049 1080p', '', 'movie', '', 'Blade Runner 2049').name)
      .toEqual(['No se reconoce el año.'])
    expect(validateSummary(names, 'Blade Runner 2049 2017 1080p', '', 'movie', '', 'Blade Runner 2049').name).toEqual([])
    expect(validateSummary(names, 'Blade.Runner.2049.1080p.WEB-DL-GRUPO', '', 'movie', '', 'Blade Runner 2049').name)
      .toEqual(['No se reconoce el año.'])
    expect(validateSummary(names, '1923 S01E01 1080p WEB-DL-GRUPO', '', 'episode', '').name).toEqual(['No se reconoce el año.'])
    expect(validateSummary(names, '1923 S01E01 2022 1080p WEB-DL-GRUPO', '', 'episode', '').name).toEqual([])
  })

  it('only checks declared rules, including when both screen limits are zero', () => {
    for (const target of [tracker, { ...tracker, validation: { min_screens: 0, max_screens: 0 } }]) {
      expect(validateSummary(target, null, '# USE: as-is', 'movie', '')).toEqual({ name: [], description: [], trailerOk: false })
    }
  })

  it('waits for the actual name, including when Uploadrr will replace the preview', () => {
    expect(validateSummary(names, undefined, '', 'season', '').name).toEqual(['Nombre pendiente.'])
    expect(validateSummary({ ...names, nombre_propio: true }, 'Film', '', 'movie', '').name)
      .toEqual(['Uploadrr generará el nombre al subir.'])
  })

  it('distinguishes movies, packs and individual episodes', () => {
    expect(validateSummary(names, 'Film (2024) 2160p 4K UHD', '', 'movie', '').name).toEqual([])
    expect(validateSummary(names, 'Series 2021 S01 1080i', '', 'season', '').name).toEqual([])
    expect(validateSummary(names, 'Series 2021 S00E123 720p', '', 'episode', '').name).toEqual([])
    expect(validateSummary(names, 'Series S01', '', 'episode', '').name).toEqual([
      'No se reconoce el año.', 'No se reconoce la resolución.', 'No se reconoce el capítulo (S01E01).',
    ])
    expect(validateSummary(names, 'Series 2021 720p', '', 'season', '').name).toEqual(['No se reconoce la temporada (S01).'])
  })

  it('leaves automatic captures and trailer lookup pending', () => {
    expect(validateSummary(movie, '', '', 'movie', '').description).toEqual([
      'Comprueba las capturas al subir (entre 2 y 6).', 'Tráiler de la película pendiente.',
    ])
    expect(validateSummary(movie, '', '# USE: as-is\r\n # USE: FULL', 'movie', trailer).description)
      .toEqual(['Comprueba las capturas al subir (entre 2 y 6).', 'Enlace indicado. Comprueba que Uploadrr añada el tráiler.'])
  })

  it.each(['as-is', 'signature-only', 'logo+disc'])('honours the last marker %s even with a trailer link', marker => {
    const text = '# USE: full\n[img]a[/img]\n# USE: ' + marker
    expect(validateSummary(movie, '', text, 'movie', trailer).description).toEqual([
      'El marcador desactiva las capturas automáticas.', 'No se ven suficientes capturas en el BBCode (mínimo 2).',
      'El marcador desactiva el tráiler automático.',
    ])
  })

  it('recognises manual embeds but cannot tell screenshots from other images', () => {
    const text = '# USE: as-is\n[img]a[/img][url=b][IMG=400]b[/IMG][/url]\n[youtube]abcdefghijk[/youtube]'
    expect(validateSummary(movie, '', text, 'movie', '').trailerOk).toBe(true)
    expect(validateSummary(movie, '', text, 'movie', '').description).toEqual([
      'El marcador desactiva las capturas automáticas.', 'Comprueba las capturas al subir (entre 2 y 6).',
    ])
  })

  it('uses the requested automatic parts and only requires trailers on movies', () => {
    expect(validateSummary(movie, '', '# USE: screens+signature', 'episode', '').description)
      .toEqual(['Comprueba las capturas al subir (entre 2 y 6).'])
    expect(validateSummary(movie, '', '# USE: trailer', 'movie', trailer).description)
      .toEqual(['El marcador desactiva las capturas automáticas.', 'No se ven suficientes capturas en el BBCode (mínimo 2).', 'Enlace indicado. Comprueba que Uploadrr añada el tráiler.'])
  })

  it('reports manual checks and one-sided limits', () => {
    const validation = { min_screens: 3, english_description: true, synopsis: true }
    expect(validateSummary({ ...tracker, validation }, '', '', 'movie', '').description).toEqual([
      'Comprueba las capturas al subir (mínimo 3).', 'Comprueba que la descripción esté en inglés.',
      'Comprueba que la descripción incluya una sinopsis.',
    ])
    expect(validateSummary({ ...tracker, validation: { max_screens: 6 } }, '', '', 'movie', '').description)
      .toEqual(['Comprueba las capturas al subir (máximo 6).'])
  })
})
