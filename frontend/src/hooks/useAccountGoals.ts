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
    getObjetivos().then(
      d => { if (valid()) { setData(d); setLoadFailed(false) } },
      () => { if (valid()) setLoadFailed(true) },
    )
    return () => { current = false }
  }, [visible, attempt])

  const retry = useCallback(() => setAttempt(n => n + 1), [])
  return { data, setData, loadFailed, retry, generation }
}
