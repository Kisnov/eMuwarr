import type { ExternalAlsoUploadResponse, ExternalDestination, ExternalPick, ExternalUpload, ExternalUploadState } from '../api/uploads'
import { t } from '../i18n'

// Whether a destination could take it: offered as is, or offered after a look (`review`).
export const canGo = (state: string) => state === 'possible' || state === 'review'

// One row's identity, the same across reads of the report.
export const rowKey = (r: { source: string; torrent_id: number }) => `${r.source}:${r.torrent_id}`

// One copy: an upload and the tracker it would go to. What is ticked is a set of these.
export const copyKey = (r: { source: string; torrent_id: number }, tracker: string) => `${rowKey(r)}>${tracker}`

// Where a row can go; with `target`, only there.
export const offersOf = (r: ExternalUpload, target = ''): ExternalDestination[] => (
  r.state === 'ready' ? r.destinations.filter(d => canGo(d.state) && (!target || d.tracker === target)) : [])

// What a row's own checkbox ticks: the destinations without doubts or, when every one needs a look, those (the row is
// looked at one by one then: «Marcar todas» never ticks them).
export function rowCopies(r: ExternalUpload, target = ''): string[] {
  const offers = offersOf(r, target)
  const clear = offers.filter(d => d.state === 'possible')
  return (clear.length ? clear : offers).map(d => copyKey(r, d.tracker))
}

export const isClear = (r: ExternalUpload, target = '') => offersOf(r, target).some(d => d.state === 'possible')

// The rows whose upload name or library title has every word.
export function searchRows(rows: readonly ExternalUpload[], search: string): ExternalUpload[] {
  const words = search.trim().toLocaleLowerCase().split(/\s+/).filter(Boolean)
  if (!words.length) return [...rows]
  return rows.filter(r => {
    const text = `${r.name} ${r.item_title ?? ''}`.toLocaleLowerCase()
    return words.every(w => text.includes(w))
  })
}

// The ticks that still hold with a new reading: the upload is still matched to the same thing and the copy still
// offered, without any doubt that wasn't on screen when it was ticked.
export function keepTicks(ticked: ReadonlySet<string>, before: readonly ExternalUpload[], now: readonly ExternalUpload[]): Set<string> {
  const states = (rows: readonly ExternalUpload[]) => new Map(rows.flatMap(r => (
    offersOf(r).map(d => [copyKey(r, d.tracker), { ...d, match: r.match }]))))
  const old = states(before)
  const current = states(now)
  return new Set([...ticked].filter(k => {
    const was = old.get(k)
    const d = current.get(k)
    return d && was?.match === d.match && (d.doubts ?? []).every(x => was?.doubts?.includes(x))
  }))
}

// Why the ones that can't go can't, in the order they are listed. `nowhere` splits by what stands in the way.
export type BlockedGroup = 'no_target' | 'rules' | 'movie_folder' | 'taken' | Exclude<ExternalUploadState, 'ready' | 'nowhere'>
export const BLOCKED_GROUPS: readonly BlockedGroup[] = [
  'no_target', 'no_torrent', 'incomplete', 'unreachable', 'no_item', 'ambiguous', 'movie_folder', 'rules', 'taken']

// `targets`: the trackers there is a key for.
export function blockedGroup(r: ExternalUpload, targets: readonly { id: string }[]): BlockedGroup | null {
  if (r.state === 'ready') return null
  if (r.state !== 'nowhere') return r.state
  if (r.destinations.length === 0) return targets.some(x => x.id !== r.source) ? 'movie_folder' : 'no_target'
  return r.destinations.some(d => d.state === 'refused') ? 'rules' : 'taken'
}

// The requests that send `ticked`, of at most `size` uploads: each upload with its own trackers and what was on screen.
export function planRequests(rows: readonly ExternalUpload[], ticked: ReadonlySet<string>, size: number): ExternalPick[][] {
  const picks = rows.flatMap((r): ExternalPick[] => {
    const offers = offersOf(r).filter(d => ticked.has(copyKey(r, d.tracker)))
    return offers.length ? [{
      source: r.source, torrent_id: r.torrent_id, match: r.match ?? '',
      trackers: Object.fromEntries(offers.map(d => [d.tracker, d.doubts ?? []])),
    }] : []
  })
  return Array.from({ length: Math.ceil(picks.length / size) }, (_, i) => picks.slice(i * size, (i + 1) * size))
}

// The sum of several requests of one selection, all in the first one's batch.
export const addUp = (a: ExternalAlsoUploadResponse | null, b: ExternalAlsoUploadResponse): ExternalAlsoUploadResponse => (a ? {
  lote_id: a.lote_id ?? b.lote_id, encolados: a.encolados + b.encolados, saltados: a.saltados + b.saltados,
  resultados: [...a.resultados, ...b.resultados],
} : b)

// The copies not queued by reason: [reason, [key of the upload, tracker] of each].
export function skippedByReason(r: ExternalAlsoUploadResponse): [string, [string, string][]][] {
  const byReason = new Map<string, [string, string][]>()
  for (const x of r.resultados) {
    if (x.status === 'queued') continue
    const reason = x.motivo ?? t('No se pudo encolar.')
    byReason.set(reason, [...(byReason.get(reason) ?? []), [rowKey(x), x.tracker]])
  }
  return [...byReason.entries()]
}
