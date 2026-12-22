// What was typed in the wizard's Resumen for one item (its description, a tracker's own one, the trailer and the
// ticked trackers): closing the wizard and opening it again for the same item brings it back, until it is queued.
// Kept in the tab (sessionStorage), like the wizard session itself (asistenteSesion.ts).

export interface BorradorSubida {
  descripcion: string
  descripcionPorTracker: Record<string, string>
  signedDescriptions?: string[]
  trailer: string
  // null: not touched, the wizard picks its usual ones.
  trackers: string[] | null
  // Some of the chosen trackers were already queued: `trackers` are the ones still to upload, and they win even over
  // a request's tracker (that one is done).
  pendientes?: boolean
}

const PREFIJO = 'emuwarr.borradorSubida.'

const esTextos = (v: unknown): v is Record<string, string> =>
  !!v && typeof v === 'object' && !Array.isArray(v) && Object.values(v).every(x => typeof x === 'string')

export function leerBorrador(id: number): BorradorSubida | null {
  try {
    const dato: unknown = JSON.parse(sessionStorage.getItem(PREFIJO + id) ?? 'null')
    if (!dato || typeof dato !== 'object') return null
    const d = dato as Record<string, unknown>
    if (typeof d.descripcion !== 'string' || typeof d.trailer !== 'string' || !esTextos(d.descripcionPorTracker)) return null
    const trackers = Array.isArray(d.trackers) && d.trackers.every(x => typeof x === 'string') ? d.trackers as string[] : null
    return { descripcion: d.descripcion, descripcionPorTracker: d.descripcionPorTracker, trailer: d.trailer, trackers,
             signedDescriptions: Array.isArray(d.signedDescriptions) ? d.signedDescriptions.filter(x => typeof x === 'string') : [],
             pendientes: d.pendientes === true }
  } catch {
    return null
  }
}

/** False when the browser refused to store it (no storage, quota): then it is not kept. */
export function guardarBorrador(id: number, borrador: BorradorSubida): boolean {
  try { sessionStorage.setItem(PREFIJO + id, JSON.stringify(borrador)); return true } catch { return false }
}

export function olvidarBorrador(id: number): void {
  try { sessionStorage.removeItem(PREFIJO + id) } catch { /* nothing to remove */ }
}

/** Whether this tab keeps any draft: closing the tab loses them (sessionStorage), so it warns first. */
export function hayBorradores(): boolean {
  try {
    for (let i = 0; i < sessionStorage.length; i++) if (sessionStorage.key(i)?.startsWith(PREFIJO)) return true
  } catch { /* without storage there are none */ }
  return false
}
