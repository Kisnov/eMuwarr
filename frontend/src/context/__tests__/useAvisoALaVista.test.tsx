// @vitest-environment jsdom
/**
 * A notice that reloads a whole list (the instance watch ends a task every few minutes) only does it while its section
 * is on screen; hidden, the section reloads once when it is seen again.
 */
import { act } from 'react'
import { afterEach, describe, expect, it, vi } from 'vitest'

vi.mock('../../api/eventos', () => ({ suscribirse: vi.fn(() => () => {}) }))

import { suscribirse } from '../../api/eventos'
import { SyncContext } from '../SyncContext'
import { SeccionVisible, useAvisoALaVista } from '../SeccionVisible'
import { desmontar, montar, repintar } from '../../components/__tests__/dom'

const hacer = vi.fn()

function Lista() {
  useAvisoALaVista('tarea-terminada', hacer)
  return null
}

function Seccion({ visible }: { visible: boolean }) {
  return (
    <SyncContext.Provider value={{ lastInvalidatedAt: 0 } as never}>
      <SeccionVisible visible={visible}><Lista /></SeccionVisible>
    </SyncContext.Provider>
  )
}

async function avisar(tipo: string) {
  await act(async () => {
    for (const [t, cb] of vi.mocked(suscribirse).mock.calls) if (t === tipo) (cb as () => void)()
  })
}

afterEach(async () => {
  await desmontar()
  hacer.mockReset()
  vi.mocked(suscribirse).mockClear()
})

describe('useAvisoALaVista', () => {
  it('runs at once while the section is on screen', async () => {
    await montar(<Seccion visible />)
    await avisar('tarea-terminada')
    expect(hacer).toHaveBeenCalledTimes(1)
  })

  it('hidden, waits and runs once when the section is seen again', async () => {
    await montar(<Seccion visible={false} />)
    await avisar('tarea-terminada')
    await avisar('tarea-terminada')
    expect(hacer).not.toHaveBeenCalled()

    await repintar(<Seccion visible />)
    expect(hacer).toHaveBeenCalledTimes(1)

    await repintar(<Seccion visible={false} />)
    await repintar(<Seccion visible />)
    expect(hacer).toHaveBeenCalledTimes(1)  // nothing new arrived meanwhile
  })

  it('ignores other notices', async () => {
    await montar(<Seccion visible />)
    await avisar('sync-terminada')
    expect(hacer).not.toHaveBeenCalled()
  })
})
