// @vitest-environment jsdom
// Each theme preview paints with its own theme's tokens through data-theme-preview (themes.css), with no inline style:
// no colour is written twice and the page keeps to its tokens and classes.
import { afterEach, describe, expect, it, vi } from 'vitest'
import { ThemePicker } from '../ThemePicker'
import { THEMES } from '../../../../utils/theme'
import { desmontar, montar } from '../../../../components/__tests__/dom'

afterEach(desmontar)

describe('ThemePicker', () => {
  it('gives every theme a tile scoped to that theme, with no inline style anywhere', async () => {
    await montar(<ThemePicker theme="graphite" onChoose={vi.fn()} label={id => id} />)
    const tiles = [...document.querySelectorAll<HTMLElement>('.aj-tema')]
    expect(tiles.map(tile => tile.querySelector<HTMLElement>('[data-theme-preview]')?.dataset.themePreview)).toEqual([...THEMES])
    expect(document.querySelectorAll('[style]')).toHaveLength(0)
    // The chosen one is the radio that is checked, and its tile says so.
    expect(document.querySelector<HTMLInputElement>('input[value="graphite"]')!.checked).toBe(true)
    expect(document.querySelector('.aj-tema--elegido input')?.getAttribute('value')).toBe('graphite')
  })
})
