// @vitest-environment jsdom
// The provider order picker: a provider list that fails to load says so, with a retry, instead of the «Añadir
// proveedor» button just missing.
import { afterEach, describe, expect, it, vi } from 'vitest'

vi.mock('../../api/nomenclature', () => ({ getEmuProviders: vi.fn() }))

import { getEmuProviders } from '../../api/nomenclature'
import { ProviderPriorityPicker } from '../ProviderPriorityPicker'
import { boton, desmontar, esperar, montar, pulsar, texto } from './dom'

// El tooltip mide el texto con un Range, que jsdom no sabe medir.
Range.prototype.getClientRects = () => [] as unknown as DOMRectList

afterEach(async () => { await desmontar(); vi.clearAllMocks() })

describe('ProviderPriorityPicker', () => {
  it('a failed provider list shows an error with a retry; the retry brings «Añadir proveedor»', async () => {
    vi.mocked(getEmuProviders)
      .mockRejectedValueOnce(new Error('red'))
      .mockResolvedValue({ providers: [{ code: 'NF', name: 'Netflix', domain: 'netflix.com' }] } as never)
    await montar(<ProviderPriorityPicker order={[]} onChange={vi.fn()} linkIcons={false} />)
    await esperar(() => document.querySelector('[role="alert"]'))
    expect(texto()).toContain('No se pudo cargar la lista de proveedores.')

    await pulsar(boton('Reintentar'))
    await esperar(() => texto().includes('+ Añadir proveedor (1)'))
    expect(document.querySelector('[role="alert"]')).toBeNull()
    // The button left with the error: the focus stays on the picker, not the page.
    expect(document.activeElement).toBe(document.querySelector('.provider-card__body'))
  })
})
