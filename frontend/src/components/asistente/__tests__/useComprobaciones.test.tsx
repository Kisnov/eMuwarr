// @vitest-environment jsdom
/** The single-item checks when no tracker is ticked: nothing is asked and nothing old is shown as valid. */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'

vi.mock('../../../api/uploads', () => ({
  runUploadChecks: vi.fn(async () => ({ ready: true, complete: true, checks: [] })),
  getUploadChecksProgress: vi.fn(async () => ({ checks: [] })),
}))
vi.mock('../../../api/eventos', () => ({ seguirProgreso: vi.fn(() => () => {}) }))
vi.mock('../../../api/seasonPack', () => ({ getSeasonPlanProgress: vi.fn() }))

import { runUploadChecks } from '../../../api/uploads'
import { useComprobaciones, useComprobacionesTanda } from '../useComprobaciones'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

type Hook = ReturnType<typeof useComprobaciones>
const sinProveedor: Parameters<typeof useComprobaciones>[1] = new Map()
let raiz: Root | null = null
let actual: Hook

function Sonda({ destinos }: { destinos: string }) {
  actual = useComprobaciones(7, sinProveedor, 'emu', destinos)
  return null
}
function render(destinos: string) {
  if (!raiz) raiz = createRoot(document.createElement('div'))
  act(() => { raiz!.render(<Sonda destinos={destinos} />) })
}

describe('useComprobaciones with no tracker ticked', () => {
  beforeEach(() => vi.mocked(runUploadChecks).mockClear())
  afterEach(() => { act(() => raiz?.unmount()); raiz = null })

  it('asks no tracker, not even on a manual re-check', async () => {
    render('')
    await act(async () => { await actual.runChecks() })
    expect(runUploadChecks).not.toHaveBeenCalled()
    expect(actual.checks).toBeNull()
    expect(actual.checksLoading).toBe(false)
  })

  it('drops what was checked for the old set when the last one is unticked', async () => {
    render('emu')
    await act(async () => { await actual.runChecks() })
    expect(actual.checks?.ready).toBe(true)
    render('')
    expect(actual.checks).toBeNull()
    expect(actual.checksError).toBeNull()
  })
})

type Tanda = ReturnType<typeof useComprobacionesTanda>
let tanda: Tanda
const cola = [1, 2]
function SondaTanda({ destinos }: { destinos: string }) {
  tanda = useComprobacionesTanda({ step: 2, batchQueue: cola, batchPhase: 'idle', proveedorElegido: sinProveedor, destinos })
  return null
}

describe('useComprobacionesTanda with no tracker ticked', () => {
  beforeEach(() => vi.mocked(runUploadChecks).mockClear())
  afterEach(() => { act(() => raiz?.unmount()); raiz = null })

  it('drops the old environment, so nothing reads as ready, and asks no tracker', async () => {
    raiz = createRoot(document.createElement('div'))
    await act(async () => { raiz!.render(<SondaTanda destinos="emu" />) })
    expect(tanda.mergedChecksFor(1)?.ready).toBe(true)
    vi.mocked(runUploadChecks).mockClear()
    await act(async () => { raiz!.render(<SondaTanda destinos="" />) })
    expect(tanda.batchEnvChecks).toBeNull()
    expect(tanda.mergedChecksFor(1)).toBeNull()
    expect(runUploadChecks).not.toHaveBeenCalled()
  })
})
