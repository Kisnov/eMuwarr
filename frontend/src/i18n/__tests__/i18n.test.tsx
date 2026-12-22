// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { CA_PARTS } from '../ca'
import { EN_PARTS } from '../en'

const SOURCES = import.meta.glob<string>(['../../**/*.{ts,tsx}', '!../../**/__tests__/**', '!../../i18n/**'], {
  query: '?raw', import: 'default', eager: true,
})

type Call = { file: string; key: string | null }

function unescape(s: string): string {
  return s.replace(/\\(u\{[0-9a-fA-F]+\}|u[0-9a-fA-F]{4}|.)/g, (_, e: string) => {
    if (e.startsWith('u')) return String.fromCodePoint(parseInt(e.replace(/[u{}]/g, ''), 16))
    return ({ n: '\n', t: '\t' } as Record<string, string>)[e] ?? e
  })
}

// Every `t(` / `tj(` call; `key` is null when the first argument is not a plain string literal.
function calls(file: string, src: string): Call[] {
  const found: Call[] = []
  const re = /(?<![\w.$])tj?\(\s*/g
  for (let m = re.exec(src); m; m = re.exec(src)) {
    let i = m.index + m[0].length
    const quote = src[i]
    let key: string | null = null
    if (quote === "'" || quote === '"' || quote === '`') {
      let j = i + 1
      while (j < src.length && src[j] !== quote) j += src[j] === '\\' ? 2 : 1
      const raw = src.slice(i + 1, j)
      i = j + 1
      while (/\s/.test(src[i])) i++
      if ((src[i] === ',' || src[i] === ')') && !(quote === '`' && raw.includes('${'))) key = unescape(raw)
    }
    found.push({ file, key })
  }
  return found
}

// Comment lines are left out, so a commented-out t('…') doesn't count as a use.
const code = (src: string) => src.split('\n').filter(l => !/^\s*(\/\/|\/?\*)/.test(l)).join('\n')
const ALL = Object.entries(SOURCES).flatMap(([file, src]) => calls(file, code(src)))

describe('English dictionary', () => {
  it('every t() and tj() takes a string literal', () => {
    expect(ALL.filter(c => c.key === null).map(c => c.file)).toEqual([])
  })

  it('every key has an English entry', () => {
    const en = Object.assign({}, ...Object.values(EN_PARTS)) as Record<string, string>
    const missing = [...new Set(ALL.map(c => c.key!).filter(k => !(k in en)))]
    expect(missing).toEqual([])
  })

  it('every entry is still used', () => {
    const used = new Set(ALL.map(c => c.key))
    const stale = Object.values(EN_PARTS).flatMap(Object.keys).filter(k => !used.has(k))
    expect(stale).toEqual([])
  })

  it('a key shared by two areas has the same English in both', () => {
    const first: Record<string, string> = {}
    const clashes = Object.values(EN_PARTS).flatMap(Object.entries).filter(([es, en]) => (first[es] ??= en) !== en)
    expect(clashes).toEqual([])
  })

  it('English keeps the same placeholders', () => {
    const names = (s: string) => (s.match(/\{\w+\}/g) ?? []).sort().join()
    const wrong = Object.values(EN_PARTS).flatMap(Object.entries).filter(([es, en]) => names(es) !== names(en))
    expect(wrong).toEqual([])
  })
})

describe('Catalan dictionary', () => {
  it('mirrors English area by area, key by key', () => {
    expect(Object.keys(CA_PARTS).sort()).toEqual(Object.keys(EN_PARTS).sort())
    const diff = Object.entries(EN_PARTS).flatMap(([area, en]) => {
      const ca = CA_PARTS[area] ?? {}
      return [...Object.keys(en).filter(k => !(k in ca)), ...Object.keys(ca).filter(k => !(k in en))].map(k => `${area}: ${k}`)
    })
    expect(diff).toEqual([])
  })

  it('a key shared by two areas has the same Catalan in both', () => {
    const first: Record<string, string> = {}
    const clashes = Object.values(CA_PARTS).flatMap(Object.entries).filter(([es, ca]) => (first[es] ??= ca) !== ca)
    expect(clashes).toEqual([])
  })

  it('Catalan has no stray backslash the Spanish lacks', () => {
    const wrong = Object.values(CA_PARTS).flatMap(Object.entries).filter(([es, ca]) => ca.includes('\\') && !es.includes('\\'))
    expect(wrong).toEqual([])
  })

  it('Catalan keeps the same placeholders and is never empty', () => {
    const names = (s: string) => (s.match(/\{\w+\}/g) ?? []).sort().join()
    const wrong = Object.values(CA_PARTS).flatMap(Object.entries).filter(([es, ca]) => names(es) !== names(ca) || !ca.trim())
    expect(wrong).toEqual([])
  })
})

describe('t()', () => {
  afterEach(() => {
    localStorage.clear()
    vi.doUnmock('../en')
    vi.doUnmock('../ca')
    vi.resetModules()
  })

  it('Spanish by default: the key itself, with placeholders filled', async () => {
    const { t, language, locale } = await import('..')
    expect(language()).toBe('es')
    expect(locale()).toBe('es-ES')
    expect(t('Hola {nombre}', { nombre: 'Ana' })).toBe('Hola Ana')
    expect(t('Hola {nombre}')).toBe('Hola {nombre}')
    expect(t('Subida|estado')).toBe('Subida')
  })

  it('tj() puts elements in the sentence', async () => {
    const { tj } = await import('..')
    const { renderToStaticMarkup } = await import('react-dom/server')
    expect(renderToStaticMarkup(tj('Pulsa {boton} y sigue', { boton: <b>Guardar</b> }))).toBe('Pulsa <b>Guardar</b> y sigue')
  })

  it('English from the cached setting, falling back to Spanish', async () => {
    localStorage.setItem('emuwarr.language', 'en')
    const { t, locale } = await import('..')
    const [es, en] = Object.entries(Object.assign({}, ...Object.values(EN_PARTS)) as Record<string, string>)[0]
    expect(t(es)).toBe(en)
    expect(t('Sin traducir')).toBe('Sin traducir')
    expect(locale()).toBe('en-GB')
  })

  it('Catalan from the cached setting, with its own locale', async () => {
    localStorage.setItem('emuwarr.language', 'ca')
    const { t, language, locale } = await import('..')
    const [es, ca] = Object.entries(Object.assign({}, ...Object.values(CA_PARTS)) as Record<string, string>)[0]
    expect(language()).toBe('ca')
    expect(t(es)).toBe(ca)
    expect(t('Sin traducir')).toBe('Sin traducir')
    expect(locale()).toBe('ca-ES')
  })

  it('a different server language asks for a reload once', async () => {
    const { adoptLanguage } = await import('..')
    expect(adoptLanguage('es')).toBe(false)
    expect(adoptLanguage(undefined)).toBe(false)
    expect(adoptLanguage('fr')).toBe(false)
    expect(adoptLanguage('en')).toBe(true)
    expect(localStorage.getItem('emuwarr.language')).toBe('en')
    expect(adoptLanguage('ca')).toBe(true)
    expect(localStorage.getItem('emuwarr.language')).toBe('ca')
  })

  it.each([
    ['es', 'Guardar'],
    ['en', 'Save'],
    ['ca', 'Desa'],
  ] as const)('loads only the dictionary needed for %s', async (preferred, label) => {
    localStorage.setItem('emuwarr.language', preferred)
    const english = vi.fn(() => ({ EN: { Guardar: 'Save' } }))
    const catalan = vi.fn(() => ({ CA: { Guardar: 'Desa' } }))
    vi.doMock('../en', english)
    vi.doMock('../ca', catalan)

    const { t } = await import('..')
    expect(t('Guardar')).toBe(label)
    expect(english).toHaveBeenCalledTimes(preferred === 'en' ? 1 : 0)
    expect(catalan).toHaveBeenCalledTimes(preferred === 'ca' ? 1 : 0)
  })

  it('uses Spanish if the selected dictionary fails without reloading in a loop', async () => {
    localStorage.setItem('emuwarr.language', 'ca')
    vi.doMock('../ca', () => { throw new Error('chunk unavailable') })

    const { adoptLanguage, language, locale, t } = await import('..')
    expect(language()).toBe('es')
    expect(locale()).toBe('es-ES')
    expect(t('Guardar')).toBe('Guardar')
    expect(adoptLanguage('ca')).toBe(false)
    expect(adoptLanguage('en')).toBe(true)
    expect(localStorage.getItem('emuwarr.language')).toBe('en')
  })
})
