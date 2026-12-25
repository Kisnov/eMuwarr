// @vitest-environment jsdom
/** Mensajes y notificaciones del tracker principal llevan delante su logo, no el de la app. */
import { afterEach, describe, expect, it, vi } from 'vitest'

const estado = vi.hoisted(() => ({ perfil: { username: 'Usuario' } as Record<string, unknown> }))
vi.mock('../NotificationBell', () => ({ NotificationBell: () => null }))
vi.mock('../SyncProgressBanner', () => ({ SyncProgressBanner: () => null }))
vi.mock('../../context/PerfilEmuContext', () => ({
  tapar: (n: string) => '*'.repeat(Math.max(4, n.length)),
  usePerfilEmu: () => ({ perfil: estado.perfil, actualizar: async () => {}, ocultarNombre: false, setOcultarNombre: () => {} }),
}))

import { TourProvider } from '../../context/TourContext'
import { Topbar } from '../Topbar'
import { desmontar, montar } from './dom'

afterEach(desmontar)

describe('Topbar', () => {
  it('el grupo de eMuwarez lleva su logo', async () => {
    const menu = { abierto: false, alternar: vi.fn(), botonRef: { current: null }, movil: false }
    await montar(<TourProvider><Topbar user={null} pageTitle="Panel" onLogout={vi.fn()} onBuscar={vi.fn()} menu={menu} /></TourProvider>)
    const logo = document.querySelector('.topbar-emu img')!
    expect(logo.getAttribute('alt')).toBe('eMuwarez')
    expect(logo.getAttribute('src')).toMatch(/emu.*\.png/)
  })

  it('con otro principal, los enlaces y el logo son los de su cuenta; sin saber su usuario, no hay enlaces', async () => {
    const nobs = { tracker: 'nobs', nombre: 'N.O.B.S', url: 'https://nobs.example', username: 'Otro' }
    estado.perfil = { tracker: 'emu', username: 'Usuario', principal: 'nobs', otros: [nobs] }
    const menu = { abierto: false, alternar: vi.fn(), botonRef: { current: null }, movil: false }
    const pintar = () => montar(<TourProvider><Topbar user={null} pageTitle="Panel" onLogout={vi.fn()} onBuscar={vi.fn()} menu={menu} /></TourProvider>)
    await pintar()
    const grupo = document.querySelector('.topbar-emu')!
    expect(grupo.getAttribute('aria-label')).toBe('Tu cuenta en N.O.B.S')
    expect(grupo.querySelector('img')!.getAttribute('alt')).toBe('N.O.B.S')
    expect([...grupo.querySelectorAll('a')].map(a => a.getAttribute('href')))
      .toEqual(['https://nobs.example/users/Otro/conversations', 'https://nobs.example/users/Otro/notifications'])
    await desmontar()
    estado.perfil = { ...estado.perfil, otros: [{ ...nobs, username: null }] }
    await pintar()
    expect(document.querySelector('.topbar-emu')).toBeNull()
  })
})
