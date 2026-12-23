import { afterEach, describe, expect, it, vi } from 'vitest'

vi.mock('../client', () => ({ api: { post: vi.fn() } }))

import { api } from '../client'
import { syncInstance } from '../instances'

afterEach(() => { vi.clearAllMocks() })

describe('syncInstance', () => {
  it('sends the confirmed count and, for a manual folder, which videos it was shown', () => {
    void syncInstance(9)
    void syncInstance(9, { held: 0, heldSet: 'a1b2' })
    void syncInstance(7, { held: 99, heldSet: null })
    void syncInstance(9, { held: 3, heldSet: 'a1b2' })
    expect(vi.mocked(api.post).mock.calls.map(([ruta]) => ruta)).toEqual([
      '/instances/9/sync',
      '/instances/9/sync',
      '/instances/7/sync?accepted_removals=99',
      '/instances/9/sync?accepted_removals=3&accepted_set=a1b2',
    ])
  })
})
