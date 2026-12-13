// @vitest-environment jsdom
/**
 * The geometric background: it follows the choice saved in this browser (also from another tab), stays out of the
 * accessibility tree, and pauses its animation while the tab is hidden.
 */
import { act } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { GeometricBackdrop } from '../GeometricBackdrop'
import { saveBackdrop, normalizeBackdrop, currentBackdrop, DEFAULT_BACKDROP, BACKDROPS } from '../../utils/backdrop'
import { desmontar, montar } from './dom'

const layer = () => document.querySelector<HTMLElement>('.backdrop')

function setHidden(hidden: boolean) {
  Object.defineProperty(document, 'hidden', { configurable: true, get: () => hidden })
  document.dispatchEvent(new Event('visibilitychange'))
}

beforeEach(() => {
  window.localStorage.clear()
  saveBackdrop(DEFAULT_BACKDROP)
})
afterEach(async () => {
  setHidden(false)
  await desmontar()
})

describe('normalizeBackdrop', () => {
  it('lets the known choices through and falls back to animated', () => {
    for (const id of BACKDROPS) expect(normalizeBackdrop(id)).toBe(id)
    for (const v of [null, undefined, '', 'video', 3]) expect(normalizeBackdrop(v)).toBe('animated')
  })
})

describe('GeometricBackdrop', () => {
  it('is drawn by default, hidden from screen readers and animated', async () => {
    await montar(<GeometricBackdrop />)
    expect(layer()?.getAttribute('aria-hidden')).toBe('true')
    expect(layer()?.dataset.mode).toBe('animated')
    expect(layer()?.querySelectorAll('.backdrop__shape').length).toBeGreaterThan(3)
  })

  it('follows the setting at once: still, then plain removes it', async () => {
    await montar(<GeometricBackdrop />)
    await act(async () => { saveBackdrop('static') })
    expect(layer()?.dataset.mode).toBe('static')
    await act(async () => { saveBackdrop('off') })
    expect(layer()).toBeNull()
    expect(window.localStorage.getItem('uploadrr.backdrop')).toBe('off')
  })

  it('follows a choice saved in another tab', async () => {
    await montar(<GeometricBackdrop />)
    window.localStorage.setItem('uploadrr.backdrop', 'off')
    await act(async () => { window.dispatchEvent(new StorageEvent('storage', { key: 'uploadrr.backdrop' })) })
    expect(layer()).toBeNull()
    expect(currentBackdrop()).toBe('off')
  })

  it('picks up a choice another tab saved while nothing was listening', async () => {
    window.localStorage.setItem('uploadrr.backdrop', 'static')
    await montar(<GeometricBackdrop />)
    expect(layer()?.dataset.mode).toBe('static')
  })

  it('keeps a choice it could not save over the older one still in storage', async () => {
    const write = vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => { throw new Error('quota') })
    try {
      saveBackdrop('off')
      await montar(<GeometricBackdrop />)
      expect(layer()).toBeNull()
    } finally {
      write.mockRestore()
    }
  })

  it('pauses while the tab is hidden', async () => {
    await montar(<GeometricBackdrop />)
    expect(layer()?.hasAttribute('data-paused')).toBe(false)
    await act(async () => { setHidden(true) })
    expect(layer()?.hasAttribute('data-paused')).toBe(true)
    await act(async () => { setHidden(false) })
    expect(layer()?.hasAttribute('data-paused')).toBe(false)
  })
})
