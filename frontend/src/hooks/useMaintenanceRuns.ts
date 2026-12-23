import { useCallback, useEffect, useRef, useState } from 'react'
import { getMaintenanceRuns, type MaintenanceRuns } from '../api/maintenance'
import { useRefrescoPorAvisos } from './useRefrescoPorAvisos'
import { t } from '../i18n'
import type { BackgroundRun, RunStarted } from '../types/api'

type Operation = keyof MaintenanceRuns
const OPERATIONS: Operation[] = ['backup', 'integrity_check', 'vacuum']
const NONE: MaintenanceRuns = { backup: null, integrity_check: null, vacuum: null }

// The server forgets its runs when it restarts: one that was running and is no longer there was cut short.
const LOST_ID = 'lost'
const lostRun = (): BackgroundRun<never> => ({
  id: LOST_ID, running: false, result: null, error: t('El servidor se reinició antes de que terminara.'), finished_at: null,
})

/**
 * The last backup, integrity check and VACUUM as the server has them, so a card shows one that is running, or how it
 * ended, also after leaving the page or reloading it. They are read again on `mantenimiento-terminado` and when the
 * event channel comes back. `onFinished` is called for each one seen running that has ended.
 */
export function useMaintenanceRuns(onFinished: (operation: Operation) => void) {
  const [runs, setRuns] = useState<MaintenanceRuns>(NONE)
  const onFinishedRef = useRef(onFinished)
  onFinishedRef.current = onFinished
  const shown = useRef(runs)
  // Each read's number and the newest one applied: a read that lands after a newer one is dropped.
  const asked = useRef(0)
  const applied = useRef(0)

  const show = useCallback((next: MaintenanceRuns) => {
    shown.current = next
    setRuns(next)
  }, [])

  const load = useCallback(async () => {
    const read = ++asked.current
    let answer: MaintenanceRuns
    try {
      answer = await getMaintenanceRuns()
    } catch {
      return  // what was there stays; the next event or the channel's return asks again
    }
    if (read < applied.current) return
    applied.current = read
    const before = shown.current
    const next = { ...answer }
    for (const op of OPERATIONS) {
      if (!next[op] && (before[op]?.running || before[op]?.id === LOST_ID)) next[op] = lostRun()
    }
    show(next)
    for (const op of OPERATIONS) {
      if (before[op]?.running && !next[op]?.running) onFinishedRef.current(op)
    }
  }, [show])

  useEffect(() => { void load() }, [load])
  // No timer: the event or the channel's return says when to read.
  useRefrescoPorAvisos(['mantenimiento-terminado'], () => { void load() }, { cadaSinCanal: 60_000, activo: false })

  /** Launches one and follows it. Throws what the launch throws (a 409 with another one going). */
  const start = useCallback(async <K extends Operation>(op: K, launch: () => Promise<RunStarted<unknown>>) => {
    try {
      const { run } = await launch()
      applied.current = ++asked.current  // a read asked for before it knows nothing of it
      show({ ...shown.current, [op]: run })
    } finally {
      void load()  // it may have ended already, or be the other one that refused this
    }
  }, [load, show])

  return { runs, start }
}
