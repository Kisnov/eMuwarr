// @vitest-environment jsdom
// The main menu's entry of the open section takes Configuración back to its overview from inside an area.
import { afterEach, describe, expect, it, vi } from 'vitest'
import { volverAlInicioDeSeccion } from '../inicioDeSeccion'

afterEach(() => { window.history.replaceState({}, '', '/') })

describe('volverAlInicioDeSeccion', () => {
  it('from an area of Configuración, goes back to its overview and tells the page through popstate', () => {
    window.history.replaceState({}, '', '/settings/tmdb')
    const oido = vi.fn()
    window.addEventListener('popstate', oido)
    expect(volverAlInicioDeSeccion('settings')).toBe(true)
    window.removeEventListener('popstate', oido)
    expect(window.location.pathname).toBe('/settings')
    expect(oido).toHaveBeenCalledTimes(1)
  })

  it('does nothing on the overview itself, from another section, or for a section without views of its own', () => {
    window.history.replaceState({}, '', '/settings')
    expect(volverAlInicioDeSeccion('settings')).toBe(false)
    window.history.replaceState({}, '', '/library/12')
    expect(volverAlInicioDeSeccion('settings')).toBe(false)
    expect(volverAlInicioDeSeccion('library')).toBe(false)
    expect(window.location.pathname).toBe('/library/12')
  })
})
