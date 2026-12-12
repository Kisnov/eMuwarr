// @vitest-environment jsdom
/**
 * The poster card on its own: artwork that failed and comes back with a new URL, and what the Spanish badge says.
 */
import { act, useState } from 'react'
import { afterEach, describe, expect, it } from 'vitest'
import type { LibraryItemResponse } from '../../types/api'
import { PosterCard } from '../PosterCard'
import { desmontar, montar } from './dom'

afterEach(desmontar)

const item = (parcial: Partial<LibraryItemResponse> = {}) =>
  ({ id: 1, item_type: 'movie', title: 'Alien', local_status: 'Disponible', ...parcial }) as LibraryItemResponse

const nada = () => {}

/** Mounts a card and returns a way to render it again with another item (same component, as a sync does). */
async function tarjeta(it: LibraryItemResponse) {
  let poner: (x: LibraryItemResponse) => void = nada
  function Caja() {
    const [actual, setActual] = useState(it)
    poner = setActual
    return <PosterCard item={actual} onSelect={nada} />
  }
  await montar(<Caja />)
  return async (x: LibraryItemResponse) => { await act(async () => { poner(x) }) }
}

describe('PosterCard', () => {
  it('a sync that brings a new artwork URL tries it again after the old one failed', async () => {
    const cambiar = await tarjeta(item({ poster_url: '/vieja.jpg' }))
    await act(async () => { document.querySelector('img')!.dispatchEvent(new Event('error')) })
    expect(document.querySelector('img')).toBeNull()
    expect(document.querySelector('.bib-tarjeta-sin-img')).not.toBeNull()

    await cambiar(item({ poster_url: null }))
    await cambiar(item({ poster_url: '/nueva.jpg' }))
    expect(document.querySelector('img')).not.toBeNull()
    expect(document.querySelector('.bib-tarjeta')!.classList.contains('bib-tarjeta-sin-poster')).toBe(false)
  })

  it('an artwork that failed is tried again when it goes away and comes back with the same URL', async () => {
    const cambiar = await tarjeta(item({ poster_url: '/poster.jpg' }))
    await act(async () => { document.querySelector('img')!.dispatchEvent(new Event('error')) })
    expect(document.querySelector('img')).toBeNull()

    await cambiar(item({ poster_url: null }))
    await cambiar(item({ poster_url: '/poster.jpg' }))
    expect(document.querySelector('img')).not.toBeNull()
  })

  it('the Spanish badge only says «solo» when the other side was read and has none', async () => {
    const cambiar = await tarjeta(item({ has_spanish_audio: 1, has_spanish_subs: null }))
    const badge = () => [...document.querySelectorAll('.badge')].find(b => b.textContent?.startsWith('ES '))!
    expect(badge().getAttribute('title')).toBe('Castellano en el audio')

    await cambiar(item({ has_spanish_audio: 1, has_spanish_subs: 0 }))
    expect(badge().getAttribute('title')).toBe('Castellano solo en el audio')

    await cambiar(item({ has_spanish_audio: null, has_spanish_subs: 1 }))
    expect(badge().getAttribute('title')).toBe('Castellano en los subtítulos')

    await cambiar(item({ has_spanish_audio: 0, has_spanish_subs: 1 }))
    expect(badge().getAttribute('title')).toBe('Castellano solo en los subtítulos')
  })
})
