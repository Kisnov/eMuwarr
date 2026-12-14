import { useCallback, useEffect, useRef, useState } from 'react'
import { getObjetivos } from '../api/estadisticas'
import type { ObjetivosCuenta } from '../utils/objetivos'

// Your eMuwarez goals and sign-up date, read each time the section is shown (`visible`). Estadísticas keeps them at
// page level, so switching to another tracker and back doesn't read them again: the goals paint with the account's
// figures instead of a request later, and the charts under them stay where they were.
export interface AccountGoals {
  data: ObjetivosCuenta | null
  setData: (d: ObjetivosCuenta) => void
  loadFailed: boolean
  retry: () => void
  // Every save bumps it: a read that left before a save and lands after it doesn't overwrite what was saved.
  generation: { current: number }
}

export const STALLED_MS = 30_000

export function useAccountGoals(visible: boolean): AccountGoals {
  const [data, setData] = useState<ObjetivosCuenta | null>(null)
  const [loadFailed, setLoadFailed] = useState(false)
  const [attempt, setAttempt] = useState(0)
  const generation = useRef(0)

  useEffect(() => {
    if (!visible) return
    let current = true
    const gen = generation.current
    const valid = () => current && gen === generation.current
    // A read that never answers (a stalled connection) is reported like a failed one after STALLED_MS, so the panel
    // offers its retry instead of «Cargando…» for ever; a late answer still lands.
    const stalled = window.setTimeout(() => { if (valid()) setLoadFailed(true) }, STALLED_MS)
    getObjetivos().then(
      d => { if (valid()) { setData(d); setLoadFailed(false) } },
      () => { if (valid()) setLoadFailed(true) },
    ).finally(() => window.clearTimeout(stalled))
    return () => { current = false; window.clearTimeout(stalled) }
  }, [visible, attempt])

  const retry = useCallback(() => setAttempt(n => n + 1), [])
  // What a save confirmed is current: a read that failed or stalled before it no longer says otherwise.
  const saved = useCallback((d: ObjetivosCuenta) => { setData(d); setLoadFailed(false) }, [])
  return { data, setData: saved, loadFailed, retry, generation }
}
