// @vitest-environment jsdom
/**
 * The sections mounted in the background after start are the cheap ones: Biblioteca (the whole library, tens of MB of
 * JSON) and Peticiones load only when they are opened.
 */
import { describe, expect, it } from 'vitest'
import { ORDEN_DE_PREPARADO } from '../AppShell'

describe('AppShell background preparing', () => {
  it('never mounts Biblioteca or Peticiones before they are opened', () => {
    expect(ORDEN_DE_PREPARADO).not.toContain('library')
    expect(ORDEN_DE_PREPARADO).not.toContain('requests')
  })

  it('still prepares the cheap sections', () => {
    expect(ORDEN_DE_PREPARADO).toEqual(expect.arrayContaining(['uploads', 'dashboard', 'tasks', 'settings']))
  })
})
