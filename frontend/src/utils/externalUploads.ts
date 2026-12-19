import type { ExternalAlsoUploadResponse, ExternalUpload, ExternalUploadState } from '../api/uploads'
import { t } from '../i18n'

// The row states in the order the report lists them (services/external_uploads.py::_ORDER).
export const STATES: readonly ExternalUploadState[] = ['ready', 'nowhere', 'no_item', 'unreachable', 'incomplete', 'ambiguous', 'no_torrent']

// Whether a destination could take it: offered as is, or offered after a look (`review`).
export const canGo = (state: string) => state === 'possible' || state === 'review'

export function countByState(rows: readonly ExternalUpload[]): Record<ExternalUploadState, number> {
  const counts = Object.fromEntries(STATES.map(s => [s, 0])) as Record<ExternalUploadState, number>
  for (const r of rows) counts[r.state] += 1
  return counts
}

// The rows a search (name or library title), a state and a target («can go to») leave.
export function filterRows(rows: readonly ExternalUpload[], search: string, state: string, target: string): ExternalUpload[] {
  const words = search.trim().toLocaleLowerCase().split(/\s+/).filter(Boolean)
  return rows.filter(r => {
    if (state && r.state !== state) return false
    if (target && !r.destinations.some(d => d.tracker === target && canGo(d.state))) return false
    if (!words.length) return true
    const text = `${r.name} ${r.item_title ?? ''}`.toLocaleLowerCase()
    return words.every(w => text.includes(w))
  })
}

// One row's identity, the same across reads of the report.
export const rowKey = (r: { source: string; torrent_id: number }) => `${r.source}:${r.torrent_id}`

// Whether the row could go to one of `targets`; `review` when one of them needs a look first. Such a row is marked one
// by one, never by «Marcar todas»: marking it sends it to every one of `targets` it could go to, that one included.
export function goesTo(r: ExternalUpload, targets: ReadonlySet<string>): 'yes' | 'review' | null {
  const open = r.state === 'ready' ? r.destinations.filter(d => targets.has(d.tracker) && canGo(d.state)) : []
  if (!open.length) return null
  return open.some(d => d.state === 'review') ? 'review' : 'yes'
}

// The sum of several requests of one selection, all in the first one's batch.
export const addUp = (a: ExternalAlsoUploadResponse | null, b: ExternalAlsoUploadResponse): ExternalAlsoUploadResponse => (a ? {
  lote_id: a.lote_id ?? b.lote_id, encolados: a.encolados + b.encolados, saltados: a.saltados + b.saltados,
  resultados: [...a.resultados, ...b.resultados],
} : b)

// The skipped pairs by reason: [reason, keys of their uploads].
export function skippedByReason(r: ExternalAlsoUploadResponse): [string, string[]][] {
  const byReason = new Map<string, string[]>()
  for (const x of r.resultados) {
    if (x.status === 'queued') continue
    const reason = x.motivo ?? t('No se pudo encolar.')
    byReason.set(reason, [...new Set([...(byReason.get(reason) ?? []), rowKey(x)])])
  }
  return [...byReason.entries()]
}
