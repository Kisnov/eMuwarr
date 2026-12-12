// @vitest-environment jsdom
// The main menu's entry of the open section takes Configuración back to its overview from inside an area, and the
// shell puts back the full address of a section that Back or Forward tried to leave.
import { afterEach, describe, expect, it, vi } from 'vitest'
import { registerSectionPath, restoreSectionPath, returnToSectionStart, sectionPath } from '../sectionPaths'

afterEach(() => { window.history.replaceState({}, '', '/') })

describe('returnToSectionStart', () => {
  it('from an area of Configuración, goes back to its overview and tells the page through popstate', () => {
    window.history.replaceState({}, '', '/settings/tmdb')
    const listener = vi.fn()
    window.addEventListener('popstate', listener)
    expect(returnToSectionStart('settings')).toBe(true)
    window.removeEventListener('popstate', listener)
    expect(window.location.pathname).toBe('/settings')
    expect(listener).toHaveBeenCalledTimes(1)
  })

  it('does nothing on the overview itself, from another section, or for a section without views of its own', () => {
    window.history.replaceState({}, '', '/settings')
    expect(returnToSectionStart('settings')).toBe(false)
    window.history.replaceState({}, '', '/library/12')
    expect(returnToSectionStart('settings')).toBe(false)
    expect(returnToSectionStart('library')).toBe(false)
    expect(window.location.pathname).toBe('/library/12')
  })
})

describe('sectionPath', () => {
  it('is what the section registered, and /<page> without one or once it is taken back', () => {
    expect(sectionPath('settings')).toBe('/settings')
    const unregister = registerSectionPath('settings', () => '/settings/tmdb')
    expect(sectionPath('settings')).toBe('/settings/tmdb')
    // Taking back an older registration leaves the newer one.
    const newer = registerSectionPath('settings', () => '/settings/backup')
    unregister()
    expect(sectionPath('settings')).toBe('/settings/backup')
    newer()
    expect(sectionPath('settings')).toBe('/settings')
  })

  it('restoreSectionPath puts back the full address, sub-path included', () => {
    const unregister = registerSectionPath('settings', () => '/settings/qbittorrent')
    window.history.replaceState({}, '', '/library')
    restoreSectionPath('settings')
    expect(window.location.pathname).toBe('/settings/qbittorrent')
    unregister()
    restoreSectionPath('library')
    expect(window.location.pathname).toBe('/library')
  })
})
