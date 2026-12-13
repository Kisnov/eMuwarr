// @vitest-environment jsdom
/**
 * The background: it follows the choice saved in this browser (also from another tab), stays out of the
 * accessibility tree, and pauses its animation while the tab is hidden.
 */
import { act } from 'react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { Backdrop } from '../Backdrop'
import {
  saveBackdrop, normalizeBackdrop, currentBackdrop, DEFAULT_BACKDROP, BACKDROPS, saveScene, normalizeScene, sceneFor,
  lastMotion,
} from '../../utils/backdrop'
import { applyTheme } from '../../utils/theme'
import { desmontar, montar } from './dom'

const layer = () => document.querySelector<HTMLElement>('.backdrop')

function setHidden(hidden: boolean) {
  Object.defineProperty(document, 'hidden', { configurable: true, get: () => hidden })
  document.dispatchEvent(new Event('visibilitychange'))
}

beforeEach(() => {
  window.localStorage.clear()
  saveBackdrop(DEFAULT_BACKDROP)
  saveScene('auto')
  applyTheme('hud')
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

describe('lastMotion', () => {
  it('keeps «Quieto» through «Liso», so a scene chosen again stays still', () => {
    saveBackdrop('static')
    saveBackdrop('off')
    expect(lastMotion()).toBe('static')
    saveBackdrop('animated')
    saveBackdrop('off')
    expect(lastMotion()).toBe('animated')
    expect(window.localStorage.getItem('uploadrr.backdrop-motion')).toBe('animated')
  })

  it('keeps this session\'s motion when storage refuses to save it', () => {
    const setItem = vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => { throw new Error('full') })
    try {
      saveBackdrop('static')
      saveBackdrop('off')
      expect(lastMotion()).toBe('static')
    } finally {
      setItem.mockRestore()
    }
  })

  it('lets another tab\'s later motion win over one this tab could not save', () => {
    const setItem = vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => { throw new Error('full') })
    try {
      saveBackdrop('static')
    } finally {
      setItem.mockRestore()
    }
    window.localStorage.setItem('uploadrr.backdrop-motion', 'animated')
    window.dispatchEvent(new StorageEvent('storage', { key: 'uploadrr.backdrop-motion', newValue: 'animated' }))
    expect(lastMotion()).toBe('animated')
  })
})

describe('scenes', () => {
  it('auto draws the theme\'s own: constellations in Espacio, geometric elsewhere', () => {
    expect(sceneFor('auto', 'space')).toBe('constellations')
    expect(sceneFor('auto', 'hud')).toBe('geometric')
    expect(sceneFor('hyperspace', 'space')).toBe('hyperspace')
    expect(normalizeScene('warp')).toBe('auto')
  })

  it('follows the theme and the chosen scene at once', async () => {
    await montar(<Backdrop />)
    expect(layer()?.dataset.scene).toBe('geometric')
    await act(async () => { applyTheme('space') })
    expect(layer()?.dataset.scene).toBe('constellations')
    expect(layer()?.querySelectorAll('.backdrop__figure').length).toBe(5)
    await act(async () => { saveScene('hyperspace') })
    expect(layer()?.dataset.scene).toBe('hyperspace')
    expect(layer()?.querySelectorAll('.backdrop__streak').length).toBeGreaterThan(40)
    expect(window.localStorage.getItem('uploadrr.backdrop-scene')).toBe('hyperspace')
  })
})

describe('Backdrop', () => {
  it('is drawn by default, hidden from screen readers and animated', async () => {
    await montar(<Backdrop />)
    expect(layer()?.getAttribute('aria-hidden')).toBe('true')
    expect(layer()?.dataset.mode).toBe('animated')
    expect(layer()?.querySelectorAll('.backdrop__shape').length).toBeGreaterThan(3)
  })

  it('follows the setting at once: still, then plain removes it', async () => {
    await montar(<Backdrop />)
    await act(async () => { saveBackdrop('static') })
    expect(layer()?.dataset.mode).toBe('static')
    await act(async () => { saveBackdrop('off') })
    expect(layer()).toBeNull()
    expect(window.localStorage.getItem('uploadrr.backdrop')).toBe('off')
  })

  it('follows a choice saved in another tab', async () => {
    await montar(<Backdrop />)
    window.localStorage.setItem('uploadrr.backdrop', 'off')
    await act(async () => { window.dispatchEvent(new StorageEvent('storage', { key: 'uploadrr.backdrop' })) })
    expect(layer()).toBeNull()
    expect(currentBackdrop()).toBe('off')
  })

  it('picks up a choice another tab saved while nothing was listening', async () => {
    window.localStorage.setItem('uploadrr.backdrop', 'static')
    await montar(<Backdrop />)
    expect(layer()?.dataset.mode).toBe('static')
  })

  it('keeps a choice it could not save over the older one still in storage', async () => {
    const write = vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => { throw new Error('quota') })
    try {
      saveBackdrop('off')
      await montar(<Backdrop />)
      expect(layer()).toBeNull()
    } finally {
      write.mockRestore()
    }
  })

  it('pauses while the tab is hidden', async () => {
    await montar(<Backdrop />)
    expect(layer()?.hasAttribute('data-paused')).toBe(false)
    await act(async () => { setHidden(true) })
    expect(layer()?.hasAttribute('data-paused')).toBe(true)
    await act(async () => { setHidden(false) })
    expect(layer()?.hasAttribute('data-paused')).toBe(false)
  })
})
