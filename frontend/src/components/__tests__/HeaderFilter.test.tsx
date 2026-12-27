// @vitest-environment jsdom
/**
 * El menú de filtro de columna se cierra al tocar fuera: con el ratón en el `pointerdown`, y con el dedo al acabar el
 * toque (`click`), para que deslizar la página no lo cierre.
 */
import { act, useState } from 'react'
import { afterEach, describe, expect, it } from 'vitest'

import { HeaderFilter } from '../HeaderFilter'
import { desmontar, esperar, montar, pulsar } from './dom'

// El tooltip mide el texto con un Range, que jsdom no sabe medir.
Range.prototype.getClientRects = () => [] as unknown as DOMRectList
// jsdom has no layout and hides every [popover]: without these UI SDK takes the menu's controls for hidden and never
// focuses one.
Element.prototype.checkVisibility = () => true
document.head.append(Object.assign(document.createElement('style'), { textContent: '[popover] { display: block !important }' }))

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
  await esperar(() => menu()?.contains(document.activeElement))
}

describe('HeaderFilter', () => {
  afterEach(desmontar)

  it('se cierra con una pulsación fuera (pointerdown)', async () => {
    await abrir()
    await disparar(document.getElementById('fuera')!, 'pointerdown')
    expect(menu()).toBeNull()
  })

  it('con el dedo se cierra al acabar el toque fuera, no al empezarlo', async () => {
    await abrir()
    const fuera = document.getElementById('fuera')!
    const dedo = (tipo: string) => act(async () => {
      fuera.dispatchEvent(new PointerEvent(tipo, { bubbles: true, cancelable: true, pointerType: 'touch' }))
    })
    await dedo('pointerdown')
    expect(menu()).not.toBeNull()
    await dedo('pointerup')
    await dedo('click')
    await esperar(() => menu() === null)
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
  it('Tab tras el último control lo cierra y sigue por la página, detrás de la cabecera', async () => {
    await abrir()
    const ultimo = [...menu()!.querySelectorAll<HTMLElement>('input:not(:disabled), button:not(:disabled)')].slice(-1)[0]
    await act(async () => { ultimo.focus() })
    const tab = new KeyboardEvent('keydown', { key: 'Tab', bubbles: true, cancelable: true })
    await act(async () => { ultimo.dispatchEvent(tab) })
    expect(tab.defaultPrevented).toBe(true)
    await esperar(() => menu() === null)
    expect(document.activeElement).toBe(document.getElementById('otro'))
  })

  it('Mayús+Tab antes del primer control devuelve el foco a la cabecera', async () => {
    await abrir()
    const primero = document.activeElement as HTMLElement
    await act(async () => { primero.dispatchEvent(new KeyboardEvent('keydown', { key: 'Tab', shiftKey: true, bubbles: true, cancelable: true })) })
    expect(document.activeElement).toBe(document.querySelector('.hf-trigger'))
    expect(menu()).not.toBeNull()
  })

  it('Escape lo cierra y devuelve el foco a la cabecera', async () => {
    await abrir()
    await act(async () => { document.activeElement!.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true })) })
    await esperar(() => menu() === null)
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
