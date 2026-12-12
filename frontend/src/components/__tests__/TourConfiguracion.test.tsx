// @vitest-environment jsdom
/**
 * El paso «Configuración» del tour tiene que encontrar su objetivo esté Configuración en su vista general o en
 * cualquiera de sus áreas (/settings/<área>): el `data-tour` cuelga del marco de la página, no de un área. Esto lo
 * fija, con el contenido sustituido por una maqueta (aquí solo importa el marco).
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

vi.mock('../../api/maintenance', () => ({ getMaintenanceStatus: vi.fn(() => Promise.resolve({})) }))
vi.mock('../../pages/ajustes/ConfigTab', () => ({
  ConfigTab: ({ area }: { area: string | null }) => <div data-area-abierta={area ?? ''}>configuración</div>,
  areaValida: (id: string | undefined) => id || null,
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

  it.each(['/settings', '/settings/notificaciones', '/settings/diagnostico', '/settings/backup'])('su objetivo existe en %s', async (ruta) => {
    window.history.replaceState({}, '', ruta)
    await montar(<SettingsPage />)
    expect(document.querySelector('[data-area-abierta]')?.getAttribute('data-area-abierta')).toBe(ruta.split('/')[2] ?? '')
    expect(document.querySelector(paso.selector)).not.toBeNull()
  })
})
