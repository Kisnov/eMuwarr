// @vitest-environment jsdom
/**
 * The tour's «Configuración» step has to find its target whether Configuración shows its overview or any of its
 * areas (/settings/<area>): the `data-tour` hangs from the page's frame, not from an area. This pins it down, with the
 * content replaced by a stand-in (only the frame matters here).
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('../../api/maintenance', () => ({ getMaintenanceStatus: vi.fn(() => Promise.resolve({})) }))
vi.mock('../../pages/ajustes/ConfigTab', () => ({
  ConfigTab: ({ area }: { area: string | null }) => <div data-open-area={area ?? ''}>configuración</div>,
  validArea: (id: string | undefined) => id || null,
  trackerAsked: () => null,
}))

import { SettingsPage } from '../../pages/SettingsPage'
import { TOUR_STEPS } from '../../tour/steps'
import { desmontar, montar } from './dom'

beforeEach(() => { localStorage.clear() })
afterEach(async () => { await desmontar(); window.history.replaceState({}, '', '/') })

describe('paso «Configuración» del tour', () => {
  const paso = TOUR_STEPS.find(s => s.tab === 'settings')!

  it('el paso apunta a la sección Configuración', () => {
    expect(paso).toBeDefined()
    expect(paso.selector).toContain('settings-content')
  })

  it.each(['/settings', '/settings/notificaciones', '/settings/diagnostico', '/settings/backup'])('its target exists at %s', async (path) => {
    window.history.replaceState({}, '', path)
    await montar(<SettingsPage />)
    expect(document.querySelector('[data-open-area]')?.getAttribute('data-open-area')).toBe(path.split('/')[2] ?? '')
    expect(document.querySelector(paso.selector)).not.toBeNull()
  })
})
