// @vitest-environment jsdom
/**
 * Objetivos de la cuenta en Estadísticas: lo que enseña, y el editor que guarda la fecha de alta y las metas.
 */
import { act, useState } from 'react'
import { afterEach, beforeEach, describe, expect, it, onTestFinished, vi } from 'vitest'

vi.mock('../../api/estadisticas', () => ({ getObjetivos: vi.fn(), guardarObjetivos: vi.fn() }))

import { getObjetivos, guardarObjetivos } from '../../api/estadisticas'
import type { PuntoCuenta, RitmosCuenta } from '../../types/api'
import { STALLED_MS } from '../../hooks/useAccountGoals'
import { ObjetivosCuenta } from '../ObjetivosCuenta'
import { boton, desmontar, esperar, montar, pulsar, texto } from './dom'

const leer = vi.mocked(getObjetivos)
const guardar = vi.mocked(guardarObjetivos)

const TB = 1024 ** 4
const ultimo: PuntoCuenta = {
  dia: '2026-11-18', ratio: 20, subido_bytes: 100 * TB, bajado_bytes: 5 * TB, bonus: 1000, buffer_bytes: 95 * TB,
  seeding: 770, leeching: 0, hit_and_runs: 2, grupo: 'InsaneUser',
}
const ritmos: RitmosCuenta = { dias: 7, subido_dia: 0.5 * TB, bajado_dia: 0, bonus_hora: 10 }

// Entrar y salir de Estadísticas: `visible` pasa a falso y vuelve a verdadero.
function ConInterruptor() {
  const [visible, setVisible] = useState(true)
  return <><button type="button" onClick={() => setVisible(v => !v)}>alternar</button><ObjetivosCuenta visible={visible} ultimo={ultimo} ritmos={ritmos} /></>
}

function escribir(el: HTMLInputElement | HTMLSelectElement, valor: string) {
  const proto = el instanceof HTMLSelectElement ? HTMLSelectElement.prototype : HTMLInputElement.prototype
  Object.getOwnPropertyDescriptor(proto, 'value')!.set!.call(el, valor)
  el.dispatchEvent(new Event(el instanceof HTMLSelectElement ? 'change' : 'input', { bubbles: true }))
}

beforeEach(() => { leer.mockReset(); guardar.mockReset() })
afterEach(desmontar)

describe('ObjetivosCuenta', () => {
  it('sin nada guardado invita a añadir objetivos', async () => {
    leer.mockResolvedValue({ fecha_alta: null, objetivos: [] })
    await montar(<ObjetivosCuenta visible ultimo={ultimo} ritmos={ritmos} />)
    await esperar(() => boton('Añadir objetivos'))
    expect(texto()).toContain('Ponte una meta')
  })

  it('enseña antigüedad, progreso y cuándo se llega', async () => {
    leer.mockResolvedValue({ fecha_alta: '2026-02-20', objetivos: [{ tipo: 'subido', valor: 150 }, { tipo: 'seeding', valor: 500 }] })
    await montar(<ObjetivosCuenta visible ultimo={ultimo} ritmos={ritmos} />)
    await esperar(() => document.querySelector('.est-objetivos-lista li'))
    expect(texto()).toContain('Antigüedad:')
    const filas = [...document.querySelectorAll('.est-objetivos-lista li')].map(li => li.textContent)
    expect(filas[0]).toContain('100,00 TB / 150,00 TB')
    expect(filas[0]).toContain('≈ 3 meses')
    expect(filas[1]).toContain('Cumplido')
    const barras = [...document.querySelectorAll('[role="progressbar"]')].map(b => b.getAttribute('aria-valuenow'))
    expect(barras).toEqual(['67', '100'])
  })

  it('el editor guarda la fecha de alta y un objetivo nuevo', async () => {
    leer.mockResolvedValue({ fecha_alta: null, objetivos: [] })
    guardar.mockImplementation(async d => d)
    await montar(<ObjetivosCuenta visible ultimo={ultimo} ritmos={ritmos} />)
    await pulsar(await esperar(() => boton('Añadir objetivos')))
    await act(async () => { escribir(document.querySelector<HTMLInputElement>('input[type="date"]')!, '2026-02-20') })
    await pulsar(boton('Añadir objetivo')!)
    await act(async () => {
      escribir(document.querySelector<HTMLSelectElement>('select[aria-label="Tipo de objetivo"]')!, 'ratio')
    })
    await act(async () => { escribir(document.querySelector<HTMLInputElement>('input[type="number"]')!, '25') })
    await pulsar(boton('Guardar')!)
    expect(guardar).toHaveBeenCalledWith({ fecha_alta: '2026-02-20', objetivos: [{ tipo: 'ratio', valor: 25 }] })
    await esperar(() => document.querySelector('.est-objetivos-lista li'))
    expect(texto()).toContain('Ratio')
  })

  it('«Editar» moves focus to the first field, and «Cancelar» or «Guardar» brings it back to «Editar»', async () => {
    leer.mockResolvedValue({ fecha_alta: '2026-02-20', objetivos: [{ tipo: 'ratio', valor: 25 }] })
    guardar.mockImplementation(async d => d)
    await montar(<ObjetivosCuenta visible ultimo={ultimo} ritmos={ritmos} />)
    await pulsar(await esperar(() => boton('Editar')))
    expect(document.activeElement).toBe(document.querySelector('input[type="date"]'))
    await pulsar(boton('Cancelar')!)
    expect(document.activeElement).toBe(boton('Editar'))

    await pulsar(boton('Editar')!)
    expect(document.activeElement).toBe(document.querySelector('input[type="date"]'))
    await pulsar(boton('Guardar')!)
    await esperar(() => boton('Editar'))
    expect(guardar).toHaveBeenCalled()
    expect(document.activeElement).toBe(boton('Editar'))
  })

  it('the account age sits on the heading line, beside «Editar»', async () => {
    leer.mockResolvedValue({ fecha_alta: '2026-02-20', objetivos: [{ tipo: 'ratio', valor: 25 }] })
    await montar(<ObjetivosCuenta visible ultimo={ultimo} ritmos={ritmos} />)
    await esperar(() => boton('Editar'))
    const cab = document.querySelector('.est-objetivos-cab')!
    expect(cab.querySelector('h3')!.textContent).toBe('Objetivos')
    expect(cab.textContent).toContain('Antigüedad:')
  })

  it('si el servidor lo rechaza, lo dice y sigue en el editor', async () => {
    leer.mockResolvedValue({ fecha_alta: null, objetivos: [{ tipo: 'bonus', valor: 5000 }] })
    guardar.mockRejectedValueOnce(new Error('422'))
    await montar(<ObjetivosCuenta visible ultimo={ultimo} ritmos={ritmos} />)
    await pulsar(await esperar(() => boton('Editar')))
    await pulsar(boton('Guardar')!)
    await esperar(() => document.querySelector('[role="alert"]'))
    expect(boton('Cancelar')).toBeTruthy()
  })

  it('si no se pueden cargar, lo dice y deja reintentar', async () => {
    leer.mockRejectedValueOnce(new Error('503'))
    await montar(<ObjetivosCuenta visible ultimo={ultimo} ritmos={ritmos} />)
    await esperar(() => texto().includes('No se pudieron cargar tus objetivos'))
    leer.mockResolvedValueOnce({ fecha_alta: null, objetivos: [] })
    await pulsar(boton('Reintentar'))
    await esperar(() => boton('Añadir objetivos'))
    expect(texto()).not.toContain('No se pudieron cargar')
  })

  it('cambiar el tipo no rehace la fila (no se pierde el foco)', async () => {
    leer.mockResolvedValue({ fecha_alta: null, objetivos: [{ tipo: 'subido', valor: 150 }] })
    await montar(<ObjetivosCuenta visible ultimo={ultimo} ritmos={ritmos} />)
    await pulsar(await esperar(() => boton('Editar')))
    const antes = document.querySelector<HTMLSelectElement>('select[aria-label="Tipo de objetivo"]')!
    await act(async () => { escribir(antes, 'ratio') })
    expect(document.querySelector('select[aria-label="Tipo de objetivo"]')).toBe(antes)
    expect(antes.value).toBe('ratio')
  })

  it('mientras guarda no se puede tocar el formulario', async () => {
    leer.mockResolvedValue({ fecha_alta: null, objetivos: [{ tipo: 'bonus', valor: 5000 }] })
    let terminar: (d: Awaited<ReturnType<typeof guardarObjetivos>>) => void = () => {}
    guardar.mockReturnValueOnce(new Promise(r => { terminar = r }))
    await montar(<ObjetivosCuenta visible ultimo={ultimo} ritmos={ritmos} />)
    await pulsar(await esperar(() => boton('Editar')))
    await pulsar(boton('Guardar')!)
    expect(document.querySelector<HTMLFieldSetElement>('fieldset')!.disabled).toBe(true)
    await act(async () => { terminar({ fecha_alta: null, objetivos: [{ tipo: 'bonus', valor: 5000 }] }) })
    expect(document.querySelector('fieldset')).toBeNull()
  })

  it('sin cifra actual la barra no anuncia un 0 %', async () => {
    leer.mockResolvedValue({ fecha_alta: null, objetivos: [{ tipo: 'bonus', valor: 5000 }] })
    await montar(<ObjetivosCuenta visible ultimo={{ ...ultimo, bonus: null }} ritmos={ritmos} />)
    await esperar(() => document.querySelector('[role="progressbar"]'))
    expect(document.querySelector('[role="progressbar"]')!.hasAttribute('aria-valuenow')).toBe(false)
  })

  it('si el redondeo iguala la cifra y la meta sin estar cumplida, enseña más decimales', async () => {
    leer.mockResolvedValue({ fecha_alta: null, objetivos: [{ tipo: 'ratio', valor: 1.234 }] })
    await montar(<ObjetivosCuenta visible ultimo={{ ...ultimo, ratio: 1.231 }} ritmos={ritmos} />)
    await esperar(() => document.querySelector('.est-objetivo-cifras'))
    expect(document.querySelector('.est-objetivo-cifras')!.textContent).toContain('1,231 / 1,234')
  })

  it('añade los decimales que hagan falta: 1 TB menos 1 MiB no es 1 TB', async () => {
    leer.mockResolvedValue({ fecha_alta: null, objetivos: [{ tipo: 'subido', valor: 1 }] })
    await montar(<ObjetivosCuenta visible ultimo={{ ...ultimo, subido_bytes: TB - 1024 ** 2 }} ritmos={ritmos} />)
    await esperar(() => document.querySelector('.est-objetivo-cifras'))
    const [actual, meta] = document.querySelector('.est-objetivo-cifras')!.textContent!.split(' · ')[0].split(' / ')
    expect(actual).not.toBe(meta)
  })

  it('una lectura que sale antes de guardar y llega después no pisa lo guardado', async () => {
    let entregar: (d: Awaited<ReturnType<typeof getObjetivos>>) => void = () => {}
    leer.mockResolvedValueOnce({ fecha_alta: null, objetivos: [] })
    guardar.mockImplementation(async d => d)
    await montar(<ConInterruptor />)
    await pulsar(await esperar(() => boton('Añadir objetivos')))
    // Salir y volver a entrar lanza otra lectura, que se queda colgada.
    leer.mockReturnValueOnce(new Promise(r => { entregar = r }))
    await pulsar(boton('alternar'))
    await pulsar(boton('alternar'))
    await pulsar(boton('Añadir objetivo')!)
    await act(async () => { escribir(document.querySelector<HTMLInputElement>('input[type="number"]')!, '150') })
    await pulsar(boton('Guardar')!)
    await act(async () => { entregar({ fecha_alta: null, objetivos: [] }) })
    expect(texto()).toContain('Subido')
    expect(boton('Editar')).toBeTruthy()
  })

  it('un «Reintentar» pulsado mientras se guarda no pisa lo guardado', async () => {
    leer.mockResolvedValueOnce({ fecha_alta: null, objetivos: [{ tipo: 'bonus', valor: 5000 }] })
    await montar(<ConInterruptor />)
    await pulsar(await esperar(() => boton('Editar')))
    // La vuelta a la sección falla: sale «Reintentar» con el editor abierto.
    leer.mockRejectedValueOnce(new Error('503'))
    await pulsar(boton('alternar'))
    await pulsar(boton('alternar'))
    await esperar(() => boton('Reintentar'))
    let terminarGuardado: (d: Awaited<ReturnType<typeof guardarObjetivos>>) => void = () => {}
    guardar.mockReturnValueOnce(new Promise(r => { terminarGuardado = r }))
    await pulsar(boton('Guardar')!)
    let entregar: (d: Awaited<ReturnType<typeof getObjetivos>>) => void = () => {}
    leer.mockReturnValueOnce(new Promise(r => { entregar = r }))
    await pulsar(boton('Reintentar'))
    await act(async () => { terminarGuardado({ fecha_alta: null, objetivos: [{ tipo: 'ratio', valor: 3 }] }) })
    await act(async () => { entregar({ fecha_alta: null, objetivos: [{ tipo: 'bonus', valor: 5000 }] }) })
    expect(texto()).toContain('Ratio')
    expect(texto()).not.toContain('Bonus')
  })
  it('with no figure or no pace yet there is no «Sin fecha a este ritmo»: no date at all, only the figures', async () => {
    // The account's age is measured against today: pinned, so the 12-month goal isn't reached when the calendar gets there.
    vi.useFakeTimers({ toFake: ['Date'] })
    vi.setSystemTime(new Date('2026-12-13T12:00:00Z'))
    onTestFinished(() => { vi.useRealTimers() })
    const metas = { fecha_alta: '2026-02-20', objetivos: [{ tipo: 'subido' as const, valor: 150 }, { tipo: 'antiguedad' as const, valor: 12 }] }
    // No snapshots (or a failed history): no last reading, no pace.
    leer.mockResolvedValue(metas)
    await montar(<ObjetivosCuenta visible ultimo={undefined} ritmos={null} />)
    await esperar(() => document.querySelector('.est-objetivos-lista li'))
    let filas = [...document.querySelectorAll('.est-objetivos-lista li')].map(li => li.textContent)
    // The figures, and nothing after them (no « · » date).
    expect(filas[0]).toMatch(/^Subido— \/ 150,00\sTB$/)
    // The account's age needs no pace: its date stays.
    expect(filas[1]).toMatch(/≈/)
    await desmontar()

    // One snapshot: a reading, but every pace still null.
    await montar(<ObjetivosCuenta visible ultimo={ultimo} ritmos={{ dias: 7, subido_dia: null, bajado_dia: null, bonus_hora: null }} />)
    await esperar(() => document.querySelector('.est-objetivos-lista li'))
    filas = [...document.querySelectorAll('.est-objetivos-lista li')].map(li => li.textContent)
    expect(filas[0]).toMatch(/^Subido100,00\sTB \/ 150,00\sTB$/)
    expect(texto()).not.toContain('Sin fecha a este ritmo')
    await desmontar()

    // With a pace that never gets there, it still says so.
    leer.mockResolvedValue({ fecha_alta: null, objetivos: [{ tipo: 'subido', valor: 150 }] })
    await montar(<ObjetivosCuenta visible ultimo={ultimo} ritmos={{ ...ritmos, subido_dia: 0 }} />)
    await esperar(() => document.querySelector('.est-objetivos-lista li'))
    expect(texto()).toContain('Sin fecha a este ritmo')
  })

  it('the ratio has no «Sin fecha a este ritmo» without today\'s uploaded and downloaded totals to project from', async () => {
    leer.mockResolvedValue({ fecha_alta: null, objetivos: [{ tipo: 'ratio', valor: 25 }] })
    // A pace that never gets there: with the totals it says so…
    await montar(<ObjetivosCuenta visible ultimo={ultimo} ritmos={{ ...ritmos, subido_dia: 0 }} />)
    await esperar(() => document.querySelector('.est-objetivos-lista li'))
    expect(texto()).toContain('Sin fecha a este ritmo')
    await desmontar()
    // …without them nothing can be projected, so nothing is said.
    await montar(<ObjetivosCuenta visible ultimo={{ ...ultimo, subido_bytes: null }} ritmos={{ ...ritmos, subido_dia: 0 }} />)
    await esperar(() => document.querySelector('.est-objetivos-lista li'))
    expect(texto()).not.toContain('Sin fecha a este ritmo')
  })

  it('a goals read that never answers is reported as failed, with its retry, instead of loading for ever', async () => {
    leer.mockReturnValue(new Promise(() => {}))
    const stalled: (() => void)[] = []
    const realSetTimeout = window.setTimeout
    const spy = vi.spyOn(window, 'setTimeout').mockImplementation(((fn: () => void, ms?: number, ...rest: unknown[]) => {
      if (ms === STALLED_MS) { stalled.push(fn); return 0 }
      return realSetTimeout(fn, ms, ...rest)
    }) as unknown as typeof window.setTimeout)
    try {
      await montar(<ObjetivosCuenta visible ultimo={ultimo} ritmos={ritmos} />)
      expect(texto()).toContain('Cargando…')
      expect(stalled).toHaveLength(1)
      await act(async () => { stalled[0]() })
      expect(texto()).toContain('No se pudieron cargar tus objetivos.')
      expect(boton('Reintentar')).toBeTruthy()
    } finally {
      spy.mockRestore()
    }
  })

  it('a save clears the failure of a read that came before it', async () => {
    leer.mockResolvedValueOnce({ fecha_alta: '2026-02-20', objetivos: [{ tipo: 'ratio', valor: 25 }] })
    leer.mockRejectedValueOnce(new Error('caído'))
    guardar.mockImplementation(async d => d)
    await montar(<ConInterruptor />)
    await esperar(() => document.querySelector('.est-objetivos-lista li'))
    await pulsar(boton('alternar')!)
    await pulsar(boton('alternar')!)
    await esperar(() => texto().includes('se enseñan los de la última vez'))
    await pulsar(boton('Editar')!)
    await pulsar(boton('Guardar')!)
    await esperar(() => !document.querySelector('.est-objetivos-form'))
    expect(texto()).not.toContain('No se pudieron cargar tus objetivos')
  })

  it('each goal is judged by its own pace: an upload pace says nothing about the bonus or the ratio, and seeding has none', async () => {
    leer.mockResolvedValue({ fecha_alta: null, objetivos: [{ tipo: 'bonus', valor: 5000 }, { tipo: 'ratio', valor: 25 }, { tipo: 'seeding', valor: 900 }] })
    await montar(<ObjetivosCuenta visible ultimo={ultimo} ritmos={{ dias: 7, subido_dia: 0.5 * TB, bajado_dia: null, bonus_hora: null }} />)
    await esperar(() => document.querySelector('.est-objetivos-lista li'))
    expect(texto()).not.toContain('Sin fecha a este ritmo')
  })

  it('while the first read is out the panel says it is loading, not an empty box', async () => {
    let deliver: (d: Awaited<ReturnType<typeof getObjetivos>>) => void = () => {}
    leer.mockReturnValueOnce(new Promise(r => { deliver = r }))
    await montar(<ObjetivosCuenta visible ultimo={ultimo} ritmos={ritmos} />)
    expect(document.querySelector('.est-objetivos [role="status"]')?.textContent).toBe('Cargando…')
    await act(async () => { deliver({ fecha_alta: null, objetivos: [{ tipo: 'subido', valor: 150 }] }) })
    expect(texto()).not.toContain('Cargando…')
    expect(texto()).toContain('Subido')
  })

  it('after «Quitar», focus goes to the next goal\'s type, else the previous one\'s, else «Añadir objetivo»', async () => {
    leer.mockResolvedValue({ fecha_alta: null, objetivos: [{ tipo: 'subido', valor: 150 }, { tipo: 'ratio', valor: 25 }, { tipo: 'seeding', valor: 900 }] })
    await montar(<ObjetivosCuenta visible ultimo={ultimo} ritmos={ritmos} />)
    await pulsar(await esperar(() => boton('Editar')))
    const quitar = (nombre: string) => document.querySelector(`button[aria-label="Quitar el objetivo de ${nombre}"]`)!
    const focused = () => (document.activeElement as HTMLSelectElement | null)?.value

    await pulsar(quitar('Ratio'))   // the middle one: the next takes focus
    expect(document.activeElement!.tagName).toBe('SELECT')
    expect(focused()).toBe('seeding')
    await pulsar(quitar('Seeding'))   // the last one: the previous takes it
    expect(document.activeElement!.tagName).toBe('SELECT')
    expect(focused()).toBe('subido')
    await pulsar(quitar('Subido'))   // none left
    expect(document.activeElement).toBe(boton('Añadir objetivo'))
  })

  it('Escape inside the editor is «Cancelar»: it closes, keeps what was saved and gives focus back to «Editar»', async () => {
    leer.mockResolvedValue({ fecha_alta: null, objetivos: [{ tipo: 'ratio', valor: 25 }] })
    await montar(<ObjetivosCuenta visible ultimo={ultimo} ritmos={ritmos} />)
    await pulsar(await esperar(() => boton('Editar')))
    const cifra = document.querySelector<HTMLInputElement>('input[type="number"]')!
    await act(async () => { escribir(cifra, '30') })
    await act(async () => { cifra.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true })) })
    expect(document.querySelector('form')).toBeNull()
    expect(document.activeElement).toBe(boton('Editar'))
    expect(texto()).toContain('/ 25,00')
    expect(guardar).not.toHaveBeenCalled()
  })
})
