// Every theme in styles/themes.css is a complete and readable set of colour tokens. Runs in Node, not jsdom: it
// reads the stylesheets from disk.
import { describe, it, expect } from 'vitest'
// Vitest empties CSS imports, even with ?raw, so the stylesheets are read from disk. The app's tsconfig has no Node
// types (nothing in src runs in Node); the tests do, under Vitest.
// @ts-expect-error -- see above
import { readFileSync } from 'node:fs'
import { THEMES, DEFAULT_THEME } from '../theme'

const css = (name: string): string => readFileSync(new URL(`../../styles/${name}`, import.meta.url), 'utf8')
const globalsCss = css('globals.css')
const hudCss = css('hud-theme.css')
const themesCss = css('themes.css')

// ---- the CSS side: every theme a complete, readable set of tokens ----

function block(css: string, selector: string): Record<string, string> {
  const start = css.indexOf(`${selector} {`)
  if (start < 0) throw new Error(`no block ${selector}`)
  const body = css.slice(css.indexOf('{', start) + 1, css.indexOf('}', start))
  const tokens: Record<string, string> = {}
  for (const m of body.replace(/\/\*[\s\S]*?\*\//g, '').matchAll(/(--[\w-]+)\s*:\s*([^;]+);/g)) tokens[m[1]] = m[2].trim()
  return tokens
}

const BASE = { ...block(globalsCss, ':root'), ...block(hudCss, ':root') }
const THEME_TOKENS: Record<string, Record<string, string>> = { hud: BASE }
for (const id of THEMES) if (id !== 'hud') THEME_TOKENS[id] = { ...BASE, ...block(themesCss, `:root[data-theme="${id}"]`) }

function luminance(hex: string): number {
  const h = hex.replace('#', '')
  const full = h.length === 3 ? h.split('').map(c => c + c).join('') : h
  const [r, g, b] = [0, 2, 4].map(i => parseInt(full.slice(i, i + 2), 16) / 255)
    .map(c => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4))
  return 0.2126 * r + 0.7152 * g + 0.0722 * b
}

function contrast(a: string, b: string): number {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x)
  return (hi + 0.05) / (lo + 0.05)
}

describe('themes.css', () => {
  it('has a block for every theme but the default, and none the selector does not offer', () => {
    const declared = [...themesCss.matchAll(/:root\[data-theme="([\w-]+)"\]\s*\{/g)].map(m => m[1])
    expect(new Set(declared)).toEqual(new Set(THEMES.filter(id => id !== DEFAULT_THEME)))
  })

  it('every theme, the original included, also paints its theme-picker tile (data-theme-preview)', () => {
    for (const id of THEMES.filter(t => t !== DEFAULT_THEME)) {
      expect(themesCss, id).toMatch(new RegExp(`\\[data-theme-preview="${id}"\\],\\s*:root\\[data-theme="${id}"\\] \\{`))
    }
    for (const sheet of [globalsCss, hudCss]) expect(sheet).toMatch(/\[data-theme-preview="hud"\],\s*:root \{/)
  })

  it('every theme redefines all the HUD tokens, so none of the original blue leaks into it', () => {
    const hudTokens = Object.keys(block(hudCss, ':root')).filter(k => k.startsWith('--hud-') && k !== '--hud-font'
      && !['--hud-ok', '--hud-warn', '--hud-danger'].includes(k))
    for (const id of THEMES.filter(t => t !== DEFAULT_THEME)) {
      const own = block(themesCss, `:root[data-theme="${id}"]`)
      expect(hudTokens.filter(k => !(k in own)), id).toEqual([])
    }
  })

  it.each(THEMES)('%s keeps text readable on its backgrounds', id => {
    const tk = THEME_TOKENS[id]
    // AA (4.5:1) for every theme; the high-contrast one has to reach AAA (7:1).
    const min = id === 'high-contrast' ? 7 : 4.5
    for (const bg of ['--bg-base', '--bg-surface', '--hud-panel-solid', '--hud-table-solid']) {
      for (const fg of ['--text-primary', '--text-secondary', '--text-muted', '--hud-ice', '--hud-sky']) {
        expect(contrast(tk[fg], tk[bg]), `${id}: ${fg} on ${bg}`).toBeGreaterThanOrEqual(min)
      }
    }
    // Text on the coloured backgrounds that carry white text.
    for (const bg of ['--color-primary', '--color-primary-hover', '--color-alert-strong']) {
      expect(contrast(tk['--text-on-color'], tk[bg]), `${id}: --text-on-color on ${bg}`)
        .toBeGreaterThanOrEqual(id === 'high-contrast' ? 7 : 4.5)
    }
    // The focus ring is a non-text element: 3:1 against the page (WCAG 1.4.11).
    expect(contrast(tk['--color-focus'], tk['--bg-base']), `${id}: focus`).toBeGreaterThanOrEqual(3)
  })
})

describe('high contrast status colours', () => {
  it('every status colour read as text on black reaches 7:1', () => {
    const tk = THEME_TOKENS['high-contrast']
    const status = Object.keys(tk).filter(k => /^--color-[a-z-]+$/.test(k) && !/-(soft|pale)$/.test(k)
      && !['--color-alert-strong', '--color-primary', '--color-primary-hover', '--color-focus'].includes(k))
    expect(status.length).toBeGreaterThan(15)
    for (const k of status) expect(contrast(tk[k], tk['--bg-base']), k).toBeGreaterThanOrEqual(7)
  })
})

describe('light theme status colours', () => {
  it('turns round every shade the dark themes share, and each reads on a badge tinted with it', () => {
    const own = block(themesCss, ':root[data-theme="light"]')
    const shared = Object.keys(BASE).filter(k => /^--(color|overlay|shadow)-/.test(k) && k !== '--color-alert-strong')
    expect(shared.filter(k => !(k in own))).toEqual([])

    const tint = (color: string, page: string) => '#' + [1, 3, 5].map(i => Math.round(
      parseInt(color.slice(i, i + 2), 16) * 0.22 + parseInt(page.slice(i, i + 2), 16) * 0.78).toString(16).padStart(2, '0')).join('')
    const status = shared.filter(k => k.startsWith('--color-') && !/primary|focus/.test(k))
    expect(status.length).toBeGreaterThan(20)
    for (const k of status) expect(contrast(own[k], tint(own[k], own['--bg-base'])), k).toBeGreaterThanOrEqual(4.5)
  })
})
