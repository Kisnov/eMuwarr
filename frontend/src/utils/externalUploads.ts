import type { ExternalUpload, ExternalUploadState } from '../api/uploads'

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
