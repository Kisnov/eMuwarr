import { describe, expect, it } from 'vitest'
import { validateSummary } from '../trackerValidation'

const tracker = { id: 'test', nombre: 'Test' }
const names = { ...tracker, validation: { name_fields: ['year', 'resolution', 'season'] } }
const movie = { ...tracker, validation: { min_screens: 2, max_screens: 6, movie_trailer: true } }
const trailer = 'https://youtu.be/abcdefghijk'
const nameProblems = (name: string, type = 'movie', title?: string) => validateSummary(names, name, '', type, '', title).problems

describe('validateSummary', () => {
  it('recognises the Other resolution in a generated name', () => {
    expect(nameProblems('Film (2024) Other WEB-DL AMZN [GRP]')).toEqual([])
    expect(nameProblems('The Other Guys 2010 WEB-DL [GRP]')).toEqual(['No se reconoce la resolución.'])
  })

  it('does not count a numeric title as the release year', () => {
    const noYear = ['No se reconoce el año.']
    expect(nameProblems('Blade Runner 2049 1080p', 'movie', 'Blade Runner 2049')).toEqual(noYear)
    expect(nameProblems('Blade Runner 2049 2017 1080p', 'movie', 'Blade Runner 2049')).toEqual([])
    expect(nameProblems('Blade.Runner.2049.1080p.WEB-DL-GRUPO', 'movie', 'Blade Runner 2049')).toEqual(noYear)
    expect(nameProblems('Blade Runner 2049: The Final Cut 1080p', 'movie', 'Blade Runner 2049')).toEqual(noYear)
    expect(nameProblems('Blade Runner 2049 (2017) 1080p', 'movie', 'Blade Runner')).toEqual([])
    expect(nameProblems('1923 S01E01 1080p WEB-DL-GRUPO', 'episode')).toEqual(noYear)
    expect(nameProblems('1923 S01E01 2022 1080p WEB-DL-GRUPO', 'episode')).toEqual([])
  })

  it('reads a name written with underscores', () => {
    expect(nameProblems('Dune_2021_1080p')).toEqual([])
  })

  it('has nothing to say without declared rules, whoever writes the name', () => {
    const nothing = { problems: [], checks: [], passed: [] }
    for (const target of [tracker, { ...tracker, nombre_propio: true, validation: { name_fields: [], min_screens: 0, max_screens: 0 } }]) {
      expect(validateSummary(target, 'Film', '# USE: as-is', 'movie', '')).toEqual(nothing)
    }
  })

  it('waits for the actual name, including when Uploadrr will replace the preview', () => {
    expect(validateSummary(names, undefined, '', 'season', '')).toEqual({ problems: [], checks: ['Nombre pendiente.'], passed: [] })
    expect(validateSummary({ ...names, nombre_propio: true }, 'Film', '', 'movie', ''))
      .toEqual({ problems: [], checks: ['Uploadrr generará el nombre al subir.'], passed: [] })
  })

  it('distinguishes movies, packs and individual episodes', () => {
    expect(validateSummary(names, 'Film (2024) 2160p 4K UHD', '', 'movie', ''))
      .toEqual({ problems: [], checks: [], passed: ['Nombre sin avisos.'] })
    expect(nameProblems('Series 2021 S01 1080i', 'season')).toEqual([])
    expect(nameProblems('Series 2021 S00E123 720p', 'episode')).toEqual([])
    expect(nameProblems('Series 2021 S01E01E02 720p', 'episode')).toEqual([])
    expect(nameProblems('Series S01', 'episode')).toEqual([
      'No se reconoce el año.', 'No se reconoce la resolución.', 'No se reconoce el capítulo (S01E01).',
    ])
    expect(nameProblems('Series 2021 720p', 'season')).toEqual(['No se reconoce la temporada (S01).'])
  })

  it('leaves automatic captures and trailer lookup pending when their number is unknown', () => {
    const pending = ['Comprueba las capturas al subir (entre 2 y 6).', 'Tráiler de la película pendiente.']
    expect(validateSummary(movie, '', '', 'movie', '')).toEqual({ problems: [], checks: pending, passed: [] })
    expect(validateSummary({ ...movie, capturas: null }, '', '', 'movie', '').checks).toEqual(pending)
    expect(validateSummary(movie, '', '# USE: as-is\r\n # USE: FULL', 'movie', trailer).checks)
      .toEqual(['Comprueba las capturas al subir (entre 2 y 6).', 'Enlace indicado. Comprueba que Uploadrr añada el tráiler.'])
  })

  it('compares the automatic captures plus the ones in the text with the limits', () => {
    const screens = (capturas: number, text = '', type = 'movie', capturas_por_capitulo = false) =>
      validateSummary({ ...tracker, capturas, capturas_por_capitulo, validation: { min_screens: 3, max_screens: 6 } }, '', text, type, '')
    expect(screens(3)).toEqual({ problems: [], checks: [], passed: ['Capturas previstas: 3.'] })
    expect(screens(2).problems).toEqual(['Capturas: 2 de 3 como mínimo.'])
    const unknown = { problems: [], checks: ['Comprueba las capturas al subir (entre 3 y 6).'], passed: [] }
    const image = '[img=300]https://a.test/1.png[/img]'
    const duplicate = '[IMG]https://a.test/1.png[/IMG]'
    expect(screens(2, image + duplicate)).toEqual(unknown)
    expect(screens(1, image + duplicate).problems).toEqual(['Capturas: 2 de 3 como mínimo.'])
    expect(screens(8).problems).toEqual(['Capturas: 8, más del máximo de 6.'])
    expect(screens(7, image)).toEqual(unknown)
    expect(screens(8, image).problems).toEqual(['Capturas: 7, más del máximo de 6.'])
    const sharedPreview = '[img]https://a.test/preview.png[/img]'
    const linked = `[url=https://a.test/a.png]${sharedPreview}[/url][url=https://a.test/b.png]${sharedPreview}[/url]`
    expect(screens(8, linked)).toEqual(unknown)
    // The bare addresses of a comparison become images when the description is written.
    expect(screens(1, '[comparison=A,B]\nhttps://a.test/1.png https://a.test/2.png\n[/comparison]')).toEqual(unknown)
    expect(screens(0, '[comparison=A,B]https://a.test/1.png,https://a.test/2.png,https://a.test/3.png[/comparison]').problems)
      .toEqual(['Capturas: 2 de 3 como mínimo.'])
    expect(screens(0, '[comparison=A,B]https://a.test/still.png?id=1,https://a.test/still.png?id=2#full[/comparison]').problems)
      .toEqual(['Capturas: 2 de 3 como mínimo.'])
    expect(screens(1, 'https://a.test/1.png https://a.test/2.png').problems).toEqual(['Capturas: 1 de 3 como mínimo.'])
    // An image in the text may be a logo.
    expect(screens(6, '[img]https://a.test/logo.png[/img]').problems).toEqual([])
    // A pack has its main ones, plus those of every episode only with the setting on.
    expect(screens(4, '', 'season').passed).toEqual(['Capturas previstas: 4.'])
    expect(screens(2, '', 'season').problems).toEqual(['Capturas: 2 de 3 como mínimo.'])
    expect(screens(2, '', 'season', true)).toEqual(unknown)
    expect(screens(4, '', 'season', true)).toEqual(unknown)
    expect(screens(8, '', 'season', true).problems).toEqual(['Capturas: 8, más del máximo de 6.'])
    expect(screens(2, '', 'episode', true).problems).toEqual(['Capturas: 2 de 3 como mínimo.'])
  })

  it('only counts images rendered outside literal blocks', () => {
    const target = { ...tracker, capturas: 3, validation: { min_screens: 4 } }
    const image = '[img]https://a.test/still.png[/img]'
    const comparison = '[comparison=A,B]https://a.test/a.png https://a.test/b.jpg[/comparison]'
    for (const body of [
      `[code]\n${image}\n[/code]`, `[pre]${comparison}[/pre]`, `[NoParse=text]${image}`,
      '[img]relative.png[/img]',
    ]) {
      expect(validateSummary(target, '', body, 'movie', '')).toEqual({
        problems: ['Capturas: 3 de 4 como mínimo.'], checks: [], passed: [],
      })
    }
    expect(validateSummary(target, '', `[CODE]example[/CODE]${image}`, 'movie', '')).toEqual({
      problems: [], checks: ['Comprueba las capturas al subir (mínimo 4).'], passed: [],
    })
  })

  it('counts complete comparison URLs when the filename is in a query', () => {
    const target = { ...tracker, capturas: 0, validation: { min_screens: 3 } }
    const first = 'https://a.test/render?file=frame.png'
    const second = 'https://a.test/render?file=https://b.test/frame.png'
    const body = `[comparison=A,B]${first} ${second}[/comparison][img]${second}[/img]`
    expect(validateSummary(target, '', body, 'movie', '').problems).toEqual(['Capturas: 2 de 3 como mínimo.'])
  })

  it.each(['as-is', 'signature-only', 'logo+disc'])('honours the last marker %s even with a trailer link', marker => {
    const text = '# USE: full\n[img]https://a.test/a.png[/img]\n# USE: ' + marker
    expect(validateSummary({ ...movie, capturas: 4 }, '', text, 'movie', trailer).problems).toEqual([
      'El marcador desactiva las capturas automáticas.', 'Capturas: 1 de 2 como mínimo.',
      'El marcador desactiva el tráiler automático.',
    ])
  })

  it('recognises manual embeds but cannot tell screenshots from other images', () => {
    const text = '# USE: as-is\n[img]https://a.test/a.png[/img][url=https://a.test/b.png][IMG=400]https://a.test/thumb.png[/IMG][/url]\n[youtube]abcdefghijk[/youtube]'
    expect(validateSummary(movie, '', text, 'movie', '')).toEqual({
      problems: [], passed: ['Tráiler indicado.'],
      checks: ['El marcador desactiva las capturas automáticas.', 'Comprueba las capturas al subir (entre 2 y 6).'],
    })
  })

  it('uses the requested automatic parts and only requires trailers on movies', () => {
    expect(validateSummary(movie, '', '# USE: screens+signature', 'episode', '').checks)
      .toEqual(['Comprueba las capturas al subir (entre 2 y 6).'])
    expect(validateSummary(movie, '', '# USE: trailer', 'movie', trailer)).toEqual({
      problems: ['El marcador desactiva las capturas automáticas.', 'Capturas: 0 de 2 como mínimo.'],
      checks: ['Enlace indicado. Comprueba que Uploadrr añada el tráiler.'], passed: [],
    })
  })

  it('reports manual checks and one-sided limits', () => {
    const validation = { min_screens: 3, english_description: true, synopsis: true }
    expect(validateSummary({ ...tracker, validation }, '', 'A film about sand.', 'movie', '').checks).toEqual([
      'Comprueba las capturas al subir (mínimo 3).', 'Comprueba que la descripción esté en inglés.',
      'Comprueba que la descripción incluya una sinopsis.',
    ])
    expect(validateSummary({ ...tracker, validation: { max_screens: 6 } }, '', '', 'movie', '').checks)
      .toEqual(['Comprueba las capturas al subir (máximo 6).'])
  })

  it('says a synopsis is missing when the description has no words of its own', () => {
    const target = { ...tracker, validation: { synopsis: true } }
    for (const text of ['', '# USE: full', '[center][img]https://a.test/1.png[/img][/center]\n[youtube]abcdefghijk[/youtube]']) {
      expect(validateSummary(target, '', text, 'movie', '')).toEqual({ problems: ['Falta la sinopsis en la descripción.'], checks: [], passed: [] })
    }
  })
})
