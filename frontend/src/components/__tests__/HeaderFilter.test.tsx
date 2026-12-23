// @vitest-environment jsdom
/**
 * El menú de filtro de columna se cierra al tocar fuera. Lo hace con `pointerdown`, no con `mousedown`: en iOS
 * tocar fuera no genera eventos de ratón, así que con `mousedown` el menú se quedaba abierto.
 */
import { act, useState } from 'react'
import { afterEach, describe, expect, it } from 'vitest'

import { HeaderFilter } from '../HeaderFilter'
import { desmontar, montar, pulsar } from './dom'

// El tooltip mide el texto con un Range, que jsdom no sabe medir.
Range.prototype.getClientRects = () => [] as unknown as DOMRectList

const OPCIONES = [{ value: '', label: 'Todos' }, { value: 'a', label: 'Alfa' }, { value: 'b', label: 'Beta' }]

function Arnes() {
  const [valor, setValor] = useState<string[]>([])
  return (
    <>
      <HeaderFilter label="Estado" value={valor} options={OPCIONES} onChange={setValor} />
      <p id="fuera">Fuera</p>
      <button id="otro">Otro</button>
    </>
  )
}

const menu = () => document.querySelector('[role="dialog"]')
const disparar = (el: Element, tipo: string) =>
  act(async () => { el.dispatchEvent(new Event(tipo, { bubbles: true })) })

async function abrir() {
  await montar(<Arnes />)
  await pulsar(document.querySelector('.hf-trigger') ?? undefined)
  expect(menu()).not.toBeNull()
}

describe('HeaderFilter', () => {
  afterEach(desmontar)

  it('se cierra con un toque fuera (pointerdown)', async () => {
    await abrir()
    await disparar(document.getElementById('fuera')!, 'pointerdown')
    expect(menu()).toBeNull()
  })

  it('no se cierra con un toque dentro del menú', async () => {
    await abrir()
    await disparar(menu()!, 'pointerdown')
    expect(menu()).not.toBeNull()
  })

  it('«Desmarcar todo» sin nada marcado se apaga en vez de salir resaltada', async () => {
    await abrir()
    const desmarcar = () => [...menu()!.querySelectorAll('button')].find(b => b.textContent === 'Desmarcar todo')!
    expect(desmarcar().disabled).toBe(true)
    expect(desmarcar().classList.contains('selected')).toBe(false)
    await pulsar(menu()!.querySelector<HTMLInputElement>('input[type="checkbox"]') ?? undefined)
    expect(desmarcar().disabled).toBe(false)
    expect(desmarcar().classList.contains('selected')).toBe(false)
  })

  it('al abrirse, el foco va al primer control que se puede usar, no a «Desmarcar todo» deshabilitado', async () => {
    await abrir()
    const activo = document.activeElement as HTMLElement | null
    expect(activo && menu()!.contains(activo)).toBe(true)
    expect((activo as HTMLButtonElement).disabled ?? false).toBe(false)
  })

  it('ya no escucha mousedown: lo cierra el pointerdown que lo precede', async () => {
    await abrir()
    await disparar(document.getElementById('fuera')!, 'mousedown')
    expect(menu()).not.toBeNull()
  })
  it('Tab tras el último control lo cierra y devuelve el foco a la cabecera; Mayús+Tab antes del primero también', async () => {
    await abrir()
    const controles = () => [...menu()!.querySelectorAll<HTMLElement>('input:not(:disabled), button:not(:disabled)')]
    const ultimo = controles().slice(-1)[0]
    ultimo.focus()
    const tab = new KeyboardEvent('keydown', { key: 'Tab', bubbles: true, cancelable: true })
    await act(async () => { ultimo.dispatchEvent(tab) })
    expect(tab.defaultPrevented).toBe(true)
    expect(menu()).toBeNull()
    expect(document.activeElement).toBe(document.querySelector('.hf-trigger'))

    await pulsar(document.querySelector('.hf-trigger') ?? undefined)
    const primero = controles()[0]
    expect(document.activeElement).toBe(primero)
    await act(async () => { primero.dispatchEvent(new KeyboardEvent('keydown', { key: 'Tab', shiftKey: true, bubbles: true, cancelable: true })) })
    expect(menu()).toBeNull()
    expect(document.activeElement).toBe(document.querySelector('.hf-trigger'))
  })

  it('Tab entre controles del menú no lo cierra', async () => {
    await abrir()
    const primero = document.activeElement as HTMLElement
    const tab = new KeyboardEvent('keydown', { key: 'Tab', bubbles: true, cancelable: true })
    await act(async () => { primero.dispatchEvent(tab) })
    expect(tab.defaultPrevented).toBe(false)
    expect(menu()).not.toBeNull()
  })

  it('si el foco se va a otro control fuera del menú, se cierra', async () => {
    await abrir()
    await act(async () => { document.getElementById('otro')!.focus() })
    expect(menu()).toBeNull()
  })
})
