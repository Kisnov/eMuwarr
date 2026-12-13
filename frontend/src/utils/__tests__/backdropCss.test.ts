// The background's stylesheet keeps its promises: every moving piece has an animation, the animations only
// touch transform and opacity (compositor work, no repaint), and the pause, «static» and reduced-motion rules exist.
// Runs in Node: it reads the stylesheet and the component from disk.
import { describe, it, expect } from 'vitest'
// Vitest empties CSS imports, even with ?raw; the app's tsconfig has no Node types (see themeTokens.test.ts).
// @ts-expect-error -- see above
import { readFileSync } from 'node:fs'

const read = (path: string): string => readFileSync(new URL(path, import.meta.url), 'utf8')
const css = read('../../styles/backdrop.css')
const component = read('../../components/Backdrop.tsx')

function rule(selector: string): string {
  const start = css.indexOf(`${selector} {`)
  if (start < 0) throw new Error(`no rule ${selector}`)
  return css.slice(css.indexOf('{', start) + 1, css.indexOf('}', start))
}

describe('backdrop.css', () => {
  it('every shape the component draws has its own animation', () => {
    const shapes = [...component.matchAll(/backdrop__shape--([\w-]+)/g)].map(m => m[1])
    expect(shapes.length).toBeGreaterThan(3)
    for (const shape of shapes) expect(rule(`.backdrop__shape--${shape}`), shape).toMatch(/animation:\s*backdrop-[\w-]+/)
    const pieces = [
      '.backdrop__glow', '.backdrop__node', '.backdrop__scan', '.backdrop__sky', '.backdrop__twinkle', '.backdrop__figure',
      '.backdrop__meteor > span', '.backdrop__streak', '.backdrop__tunnel',
    ]
    for (const piece of pieces) {
      expect(component, piece).toContain(piece.split(' ')[0].slice(1))
      expect(rule(piece), piece).toMatch(/animation:\s*backdrop-[\w-]+/)
    }
  })

  it('every animation it names is defined, and keyframes only move transform and opacity', () => {
    const used = new Set([...css.matchAll(/animation:\s*(backdrop-[\w-]+)/g)].map(m => m[1]))
    const defined = new Map<string, string>()
    for (const m of css.matchAll(/@keyframes\s+([\w-]+)\s*\{([\s\S]*?)\n\}/g)) defined.set(m[1], m[2])
    for (const name of used) expect(defined.has(name), name).toBe(true)
    for (const [name, body] of defined) {
      const props = [...body.matchAll(/([\w-]+)\s*:/g)].map(m => m[1])
      for (const prop of props) expect(['transform', 'opacity'], `${name}: ${prop}`).toContain(prop)
    }
  })

  it('stops while the tab is hidden, with the «static» choice and with reduced motion', () => {
    expect(rule('.backdrop[data-paused] *,\n.backdrop[data-paused]')).toMatch(/animation-play-state:\s*paused/)
    expect(rule('.backdrop[data-mode="static"] *')).toMatch(/animation:\s*none/)
    expect(css).toMatch(/@media \(prefers-reduced-motion: reduce\)\s*\{\s*\.backdrop \*\s*\{\s*animation:\s*none !important;/)
  })

  it('draws nothing in high contrast and never takes the pointer', () => {
    expect(rule(':root[data-theme="high-contrast"] .backdrop')).toMatch(/display:\s*none/)
    expect(rule('.backdrop')).toMatch(/pointer-events:\s*none/)
  })
})
