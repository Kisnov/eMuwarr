// @vitest-environment jsdom
import { describe, it, expect, beforeEach } from 'vitest'
import {
  THEMES, DEFAULT_THEME, normalizeTheme, applyTheme, saveTheme, savedTheme, currentTheme, initTheme,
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

  it('is remembered in this browser and restored at startup', () => {
    saveTheme('graphite')
    applyTheme('hud')
    expect(savedTheme()).toBe('graphite')
    expect(initTheme()).toBe('graphite')
    expect(document.documentElement.getAttribute('data-theme')).toBe('graphite')
  })

  it('an unknown stored value starts with the original', () => {
    window.localStorage.setItem('uploadrr.theme', 'neon')
    expect(initTheme()).toBe(DEFAULT_THEME)
  })
})
