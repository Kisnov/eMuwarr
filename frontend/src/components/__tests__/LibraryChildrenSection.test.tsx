// @vitest-environment jsdom
// The seasons (or episodes) table of an item's page: a read that fails says so, with a retry, instead of «Sin temporadas».
import { act } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { SyncContext } from '../../context/SyncContext'
import type { LibraryItemResponse } from '../../types/api'

vi.mock('../../api/library', () => ({ getLibrary: vi.fn() }))

import { getLibrary } from '../../api/library'
import { LibraryChildrenSection } from '../LibraryChildrenSection'
import { boton, desmontar, diferida, esperar, montar, pulsar, repintar, texto } from './dom'

// El tooltip mide el texto con un Range, que jsdom no sabe medir.
Range.prototype.getClientRects = () => [] as unknown as DOMRectList

afterEach(async () => { await desmontar(); vi.clearAllMocks() })

const temporada = { id: 11, item_type: 'season', title: 'Temporada 1', season_number: 1, parent_id: 1 } as LibraryItemResponse

describe('LibraryChildrenSection', () => {
  it('a failed read shows an error with a retry, not an empty table; the retry loads it', async () => {
    vi.mocked(getLibrary).mockRejectedValueOnce(new Error('red')).mockResolvedValue({ items: [temporada], total: 1 } as never)
    await montar(<LibraryChildrenSection parentId={1} childType="season" title="Temporadas" instances={[]} onSelect={vi.fn()} onAction={vi.fn()} />)
    await esperar(() => document.querySelector('[role="alert"]'))
    expect(texto()).toContain('No se pudo cargar')
    expect(texto()).not.toContain('Sin temporadas')

    await pulsar(boton('Reintentar'))
    await esperar(() => texto().includes('Temporada 1'))
    expect(document.querySelector('[role="alert"]')).toBeNull()
    // The button left with the error: the focus stays in the section, on its title.
    expect(document.activeElement).toBe(document.querySelector('h2.hijos-nombre'))
  })

  // The section inside the sync context, so a test can say «the library changed» (a new `lastInvalidatedAt`).
  const conSync = (lastInvalidatedAt: number) => (
    <SyncContext.Provider value={{ lastInvalidatedAt } as never}>
      <LibraryChildrenSection parentId={1} childType="season" title="Temporadas" instances={[]} onSelect={vi.fn()} onAction={vi.fn()} />
    </SyncContext.Provider>
  )

  it('a refresh that overtakes the first read and fails shows the error with its retry, not «Sin temporadas»', async () => {
    const primera = diferida<never>()
    vi.mocked(getLibrary)
      .mockImplementationOnce(() => primera.promesa)
      .mockRejectedValueOnce(new Error('red'))
      .mockResolvedValue({ items: [temporada], total: 1 } as never)
    await montar(conSync(0))
    expect(texto()).toContain('Cargando…')
    await repintar(conSync(1))
    // The first read answers late: it gave way to the newer one, which failed.
    await act(async () => { primera.resolver({ items: [temporada], total: 1 } as never) })
    await esperar(() => document.querySelector('[role="alert"]'))
    expect(texto()).not.toContain('Sin temporadas')
    expect(texto()).not.toContain('Temporada 1')
    await pulsar(boton('Reintentar'))
    await esperar(() => texto().includes('Temporada 1'))
  })

  it('a refresh that fails after the list arrived keeps the list, with no error', async () => {
    vi.mocked(getLibrary)
      .mockResolvedValueOnce({ items: [temporada], total: 1 } as never)
      .mockRejectedValueOnce(new Error('red'))
    await montar(conSync(0))
    await esperar(() => texto().includes('Temporada 1'))
    await repintar(conSync(1))
    await act(async () => { await new Promise(r => setTimeout(r, 0)) })
    expect(vi.mocked(getLibrary)).toHaveBeenCalledTimes(2)
    expect(document.querySelector('[role="alert"]')).toBeNull()
    expect(texto()).toContain('Temporada 1')
  })

  it('an empty answer still reads «Sin temporadas»', async () => {
    vi.mocked(getLibrary).mockResolvedValue({ items: [], total: 0 } as never)
    await montar(<LibraryChildrenSection parentId={1} childType="season" title="Temporadas" instances={[]} onSelect={vi.fn()} onAction={vi.fn()} />)
    await esperar(() => texto().includes('Sin temporadas'))
  })
})
