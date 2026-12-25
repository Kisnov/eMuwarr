// @vitest-environment jsdom
import { describe, it, expect, beforeEach } from 'vitest'
import {
  THEMES, DEFAULT_THEME, normalizeTheme, onThemeChange, applyTheme, saveTheme, savedTheme, currentTheme, initTheme,
} from '../theme'

describe('normalizeTheme', () => {
  it('lets the known themes through', () => {
    for (const id of THEMES) expect(normalizeTheme(id)).toBe(id)
  })

  it('falls back to the original look for anything else', () => {
    // A value edited by hand in localStorage, or one a later version removed, must not leave the page unstyled.
    for (const v of [null, undefined, '', 'dark', 42, {}]) expect(normalizeTheme(v)).toBe(DEFAULT_THEME)
  })
})

describe('applying a theme', () => {
  beforeEach(() => {
    window.localStorage.clear()
    applyTheme(DEFAULT_THEME)
  })

  it('the default sets no attribute, so the page is exactly the original', () => {
    applyTheme('graphite')
    applyTheme('hud')
    expect(document.documentElement.hasAttribute('data-theme')).toBe(false)
    expect(currentTheme()).toBe('hud')
  })

  it('another theme goes on <html> as data-theme', () => {
    expect(applyTheme('high-contrast')).toBe('high-contrast')
    expect(document.documentElement.getAttribute('data-theme')).toBe('high-contrast')
  })

  it("paints the phone's status bar with the theme's own background", () => {
    document.head.innerHTML = '<meta name="theme-color" content="#0a0d14"><style>[data-theme="light"] { --bg-base: #f4f5fa }</style>'
    applyTheme('light')
    expect(document.querySelector('meta[name="theme-color"]')?.getAttribute('content')).toBe('#f4f5fa')
    document.head.innerHTML = ''
  })

  it('is remembered in this browser and restored at startup', () => {
    saveTheme('graphite')
    applyTheme('hud')
    expect(savedTheme()).toBe('graphite')
    expect(initTheme()).toBe('graphite')
    expect(document.documentElement.getAttribute('data-theme')).toBe('graphite')
  })

  it('an unknown stored value starts with the original', () => {
    window.localStorage.setItem('uploadrr.theme', 'vaporwave')
    expect(initTheme()).toBe(DEFAULT_THEME)
  })

  it('follows a theme saved in another tab and tells whoever listens', () => {
    initTheme()
    const seen: string[] = []
    const stop = onThemeChange(t => seen.push(t))
    window.localStorage.setItem('uploadrr.theme', 'high-contrast')
    window.dispatchEvent(new StorageEvent('storage', { key: 'uploadrr.theme' }))
    expect(document.documentElement.getAttribute('data-theme')).toBe('high-contrast')
    expect(seen).toEqual(['high-contrast'])
    stop()
    window.dispatchEvent(new StorageEvent('storage', { key: 'uploadrr.theme' }))
    expect(seen).toEqual(['high-contrast'])
  })
})
