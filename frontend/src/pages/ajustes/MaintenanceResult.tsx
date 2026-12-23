import { timeAgo } from '../../utils/format'
import type { BackgroundRun } from '../../types/api'

/** How the last run of an operation ended and when. Always mounted, so a new result is announced. */
export function MaintenanceResult<T extends { ok: boolean; message?: string; error?: string }>({ run, text }: {
  run: BackgroundRun<T> | null
  /** What a run that went well says; its own message if missing. */
  text?: (result: T) => string
}) {
  const result = run?.running ? null : run?.result
  const line = !run || run.running ? null
    : result?.ok ? (text?.(result) ?? `✓ ${result.message}`)
      : `✗ ${run.error || result?.error || result?.message}`
  return (
    <p role="status" className={`aj-m-0 ${line && !result?.ok ? 'aj-err-13' : 'aj-sec-13'}`}>
      {line}{line && run?.finished_at && ` · ${timeAgo(run.finished_at)}`}
    </p>
  )
}
