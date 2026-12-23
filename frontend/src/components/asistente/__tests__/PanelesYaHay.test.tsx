// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { PanelesYaHay } from '../ResumenSubida'

const item = (id: string) => ({ id, tracker: id, esEmu: false, yaHay: { estado: 'cargando' as const } })

describe('PanelesYaHay (frontend)', () => {
  beforeEach(() => { vi.useFakeTimers(); (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true })
  afterEach(() => vi.useRealTimers())

  it('animates a newly added panel and keeps a removed one until its exit ends', async () => {
    const caja = document.createElement('div')
    const raiz = createRoot(caja)
    const pintar = (ids: string[]) => act(async () => { raiz.render(<PanelesYaHay items={ids.map(item)} />) })
    await pintar(['a'])
    expect(caja.querySelector('.asist-yahay-entra')).toBeNull()
    await pintar(['a', 'b'])
    expect(caja.querySelectorAll('.asist-yahay-entra')).toHaveLength(1)
    const nodoB = caja.querySelectorAll('.asist-yahay-envoltorio')[1]
    await pintar(['a'])
    expect(caja.querySelectorAll('.asist-yahay-sale')).toHaveLength(1)
    // The very same DOM node shrinks: it is not remounted already collapsed.
    expect(caja.querySelectorAll('.asist-yahay-envoltorio')[1]).toBe(nodoB)
    await act(async () => { vi.advanceTimersByTime(300) })
    expect(caja.querySelectorAll('.asist-yahay-envoltorio')).toHaveLength(1)
    await act(async () => { raiz.unmount() })
  })
})
