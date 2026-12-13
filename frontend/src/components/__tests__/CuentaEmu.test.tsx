// @vitest-environment jsdom
/**
 * Tus cuentas del Panel llevan solo «Mis subidas»: Mensajes y Notificaciones ya están en la barra superior (y en el cajón
 * del móvil). Cada tracker sale con su logo y su nombre escrito al lado, in one table row per tracker (labels once,
 * figures in aligned columns); a user every tracker shares is said once, in the header.
 */
import { act } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import type { EmuPerfil } from '../../types/api'

const PERFIL: EmuPerfil = {
  configured: true, username: 'Kisnov', group: 'Uploader', uploaded: '1.23 TiB', downloaded: '412.8 GiB',
  ratio: '3.05', buffer: '2.6 TiB', seeding: 148, leeching: 0, seedbonus: 125430, hit_and_runs: 2,
  updated_at: null, error: null,
}
const NOBS: EmuPerfil = { ...PERFIL, tracker: 'nobs', nombre: 'N.O.B.S', url: 'https://nobs.rawsmoke.net', username: 'Gabi', hit_and_runs: 0 }
const contexto = vi.hoisted(() => ({ perfil: null as EmuPerfil | null, ocultarNombre: false }))

vi.mock('../../context/PerfilEmuContext', () => ({
  tapar: (n: string) => '*'.repeat(Math.max(4, n.length)),
  usePerfilEmu: () => ({
    perfil: contexto.perfil,
    actualizar: async () => {},
    ocultarNombre: contexto.ocultarNombre,
    setOcultarNombre: () => {},
  }),
}))

import { CuentaEmu, Cuentas } from '../CuentaEmu'
import { desmontar, montar } from './dom'

const cuentas = () => [...document.querySelectorAll('.cuenta-emu')]

describe('CuentaEmu', () => {
  afterEach(desmontar)
  beforeEach(() => { contexto.perfil = PERFIL; contexto.ocultarNombre = false })

  it('enseña las cifras y un único enlace, «Mis subidas»', async () => {
    await montar(<CuentaEmu />)
    const enlaces = [...document.querySelectorAll('.cuenta-emu-enlace')]
    expect(enlaces).toHaveLength(1)
    expect(enlaces[0].textContent).toContain('Mis subidas')
    expect(enlaces[0].getAttribute('href')).toContain('/users/Kisnov/uploads')
    expect(document.body.textContent).not.toContain('Mensajes')
    expect(document.body.textContent).not.toContain('Notificaciones')
    expect(document.body.textContent).toContain('Ratio')
  })

  it('sin nada que enseñar de eMuwarez, la de otro tracker sale igual', async () => {
    contexto.perfil = { ...PERFIL, username: null, error: null, otros: [NOBS] }
    await montar(<CuentaEmu />)
    expect(cuentas().map(f => f.getAttribute('aria-label'))).toEqual(['Tu cuenta en N.O.B.S'])
  })
})

describe('Cuentas', () => {
  afterEach(desmontar)
  beforeEach(() => { contexto.ocultarNombre = false })

  it('con varios trackers, una fila de la tabla por tracker con su logo, sus cifras y su «Mis subidas»', async () => {
    await montar(<Cuentas cuentas={[PERFIL, NOBS]} />)
    expect(document.querySelectorAll('.cuentas-tabla tbody tr')).toHaveLength(2)
    // The labels go once, in the header; each figure carries its own for the stacked phone layout.
    expect(document.querySelectorAll('.cuentas-tabla thead th')).toHaveLength(10)
    expect(cuentas()[0].querySelector('td[data-etiqueta="Ratio"]')!.textContent).toBe('3,05')
    expect(cuentas().map(f => f.getAttribute('aria-label'))).toEqual(['Tu cuenta en eMuwarez', 'Tu cuenta en N.O.B.S'])
    // Each row names its tracker in text beside the logo (the logo itself is decoration then) and its own user.
    expect(cuentas().map(f => f.querySelector('.cuenta-emu-tracker')!.textContent)).toEqual(['eMuwarez', 'N.O.B.S'])
    expect(cuentas().map(f => f.querySelector('img')!.getAttribute('alt'))).toEqual(['', ''])
    expect(cuentas().map(f => f.querySelector('.cuenta-emu-nombre')!.textContent)).toEqual(['Kisnov', 'Gabi'])
    expect(document.querySelector('.cuentas-tabla-usuario')).toBeNull()
    expect(cuentas()[1].querySelector('.cuenta-emu-enlace')!.getAttribute('href')).toBe('https://nobs.rawsmoke.net/users/Gabi/uploads')
    // Each «Mis subidas» link is named after its tracker, so a list of links tells them apart.
    expect(cuentas().map(f => f.querySelector('.cuenta-emu-enlace-texto')!.textContent)).toEqual(['Mis subidas en eMuwarez', 'Mis subidas en N.O.B.S'])
    expect(cuentas()[0].textContent).toContain('1,23 TiB')
    expect(cuentas()[0].querySelector('.es-aviso')!.textContent).toContain('2')
    expect(cuentas()[1].querySelector('.es-aviso')).toBeNull()
  })

  it('pinta las cuentas que recibe, sean cuantas sean', async () => {
    const seis = Array.from({ length: 6 }, (_, i) => ({ ...NOBS, tracker: `t${i}`, nombre: `T${i}` }))
    await montar(<Cuentas cuentas={seis} />)
    expect(cuentas()).toHaveLength(6)
  })

  it('con un solo tracker, una fila de tabla', async () => {
    await montar(<Cuentas cuentas={[PERFIL]} />)
    expect(document.querySelectorAll('.cuentas-tabla tbody tr')).toHaveLength(1)
    expect(document.querySelector('.cuentas-tarjetas')).toBeNull()
  })

  it.each([1, 2])('con el usuario oculto lo tapa (%i trackers)', async n => {
    contexto.ocultarNombre = true
    await montar(<Cuentas cuentas={[PERFIL, NOBS].slice(0, n)} />)
    expect(document.body.textContent).not.toContain('Kisnov')
    expect(document.querySelector('.cuenta-emu-nombre')!.textContent).toBe('******')
    expect(document.body.textContent).not.toContain('Gabi')
  })

  it.each([1, 2])('sin leer aún, enseña el error con el logo del tracker (%i trackers)', async n => {
    const conError = { ...NOBS, username: null, ratio: null, error: 'La clave no vale' }
    await montar(<Cuentas cuentas={n === 1 ? [conError] : [conError, { ...PERFIL, username: null, error: 'Otra' }]} />)
    expect(document.querySelector('.cuenta-emu-error')!.textContent).toContain('La clave no vale')
    expect(document.querySelector('.cuenta-emu .cuenta-emu-tracker')!.textContent).toBe('N.O.B.S')
    expect(document.querySelector('.cuenta-emu-enlace')).toBeNull()
  })

  it('con el mismo usuario en todos, lo dice una vez en la cabecera y cada fila nombra su tracker', async () => {
    const MNV = { ...NOBS, tracker: 'mnv', nombre: 'Milnueve', url: 'https://milnueve.neocities.org', username: 'Kisnov' }
    await montar(<Cuentas cuentas={[PERFIL, { ...NOBS, username: 'Kisnov' }, MNV]} />)
    const cabecera = document.querySelector('.cuentas-tabla thead .cuentas-tabla-usuario')!
    expect(cabecera.textContent).toContain('Kisnov')
    // A screen reader hears it once, in the caption, not as part of the «Cuenta» column header.
    expect(cabecera.getAttribute('aria-hidden')).toBe('true')
    expect(document.querySelector('.cuentas-tabla caption')!.textContent).toContain('Usuario: Kisnov')
    expect(cuentas().map(f => f.textContent!.includes('Kisnov'))).toEqual([false, false, false])
    expect(cuentas().map(f => f.querySelector('.cuenta-emu-tracker')!.textContent)).toEqual(['eMuwarez', 'N.O.B.S', 'Milnueve'])
    // Each row's link still leads to that tracker's profile.
    expect(cuentas()[2].querySelector('a.cuenta-emu-usuario')!.getAttribute('href')).toBe('https://milnueve.neocities.org/users/Kisnov')
  })

  it('con el mismo usuario en todos y el nombre oculto, lo tapa también en la cabecera', async () => {
    contexto.ocultarNombre = true
    await montar(<Cuentas cuentas={[PERFIL, { ...NOBS, username: 'Kisnov' }]} />)
    expect(document.body.textContent).not.toContain('Kisnov')
    expect(document.querySelector('thead .cuentas-tabla-usuario .cuenta-emu-nombre')!.textContent).toBe('******')
  })
})

describe('an account\'s refresh', () => {
  afterEach(desmontar)

  it('mounted again (the window crossed the phone width), its cooldown goes on', async () => {
    const cuenta = { ...PERFIL, tracker: 'remount-test', nombre: 'Remount' }
    await montar(<Cuentas cuentas={[cuenta]} />)
    const refrescar = () => document.querySelector<HTMLButtonElement>('button[aria-label="Actualizar tu cuenta de Remount"]')!
    await act(async () => { refrescar().click() })
    expect(refrescar().disabled).toBe(true)
    await desmontar()
    await montar(<Cuentas cuentas={[cuenta]} />)
    expect(refrescar().disabled).toBe(true)
  })
})
