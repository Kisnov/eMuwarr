// @vitest-environment jsdom
// The theme previews read each theme's colours from the stylesheets, so no colour is written twice.
import { afterEach, describe, expect, it } from 'vitest'
import { leerTemas } from '../SelectorTema'
import { DEFAULT_THEME, THEMES } from '../../../../utils/theme'

let hoja: HTMLStyleElement | null = null

function ponerCss(css: string) {
  hoja = document.createElement('style')
  hoja.textContent = css
  document.head.appendChild(hoja)
}

afterEach(() => { hoja?.remove(); hoja = null })

describe('leerTemas', () => {
  it('gives every theme the base tokens and its own on top, and the default theme only the base', () => {
    ponerCss(`
      :root { --bg-base: #010203; --hud-cyan: #00ffff; --text-primary: #eeeeee; }
      :root[data-theme="graphite"] { --bg-base: #222222; --hud-cyan: #aaaaaa; }
      :root[data-theme="${DEFAULT_THEME}"] { --bg-base: #999999; }
    `)
    const temas = leerTemas()
    expect(Object.keys(temas).sort()).toEqual([...THEMES].sort())
    expect(temas[DEFAULT_THEME]['--bg-base']).toBe('#010203')
    expect(temas.graphite).toMatchObject({ '--bg-base': '#222222', '--hud-cyan': '#aaaaaa', '--text-primary': '#eeeeee' })
  })

  it('skips values that point at another token, unknown themes and other selectors', () => {
    ponerCss(`
      :root { --bg-base: #010203; --hud-line: var(--hud-cyan); }
      :root[data-theme="no-existe"] { --bg-base: #ff0000; }
      .otra-cosa { --bg-base: #00ff00; }
    `)
    const temas = leerTemas()
    expect(temas[DEFAULT_THEME]['--hud-line']).toBeUndefined()
    expect(Object.values(temas).every(v => v['--bg-base'] === '#010203')).toBe(true)
    expect(temas).not.toHaveProperty('no-existe')
  })
})
