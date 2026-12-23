// @vitest-environment jsdom
// The seasons (or episodes) table of an item's page: a read that fails says so, with a retry, instead of «Sin temporadas».
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { LibraryItemResponse } from '../../types/api'

vi.mock('../../api/library', () => ({ getLibrary: vi.fn() }))

import { getLibrary } from '../../api/library'
import { LibraryChildrenSection } from '../LibraryChildrenSection'
import { boton, desmontar, esperar, montar, pulsar, texto } from './dom'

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

  it('an empty answer still reads «Sin temporadas»', async () => {
    vi.mocked(getLibrary).mockResolvedValue({ items: [], total: 0 } as never)
    await montar(<LibraryChildrenSection parentId={1} childType="season" title="Temporadas" instances={[]} onSelect={vi.fn()} onAction={vi.fn()} />)
    await esperar(() => texto().includes('Sin temporadas'))
  })
})
