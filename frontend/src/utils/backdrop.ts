/**
 * The geometric background behind the app (components/GeometricBackdrop.tsx), chosen in Configuración › Interfaz.
 *
 * - `animated` (default): the shapes drift and turn slowly, only with CSS transforms and opacity, so the compositor
 *   runs it without repainting the page.
 * - `static`: the same picture, still. «Reduce motion» in the system gives this too, whatever is chosen here.
 * - `off`: the plain background of before.
 *
 * Like the theme and the interface size, it is saved per browser in localStorage: it depends on the device (a weak
 * laptop may want it still) and stays out of the settings backup.
 */

export const BACKDROPS = ['animated', 'static', 'off'] as const
export type Backdrop = (typeof BACKDROPS)[number]
export const DEFAULT_BACKDROP: Backdrop = 'animated'

const KEY = 'uploadrr.backdrop'

export function normalizeBackdrop(value: unknown): Backdrop {
  return (BACKDROPS as readonly unknown[]).includes(value) ? (value as Backdrop) : DEFAULT_BACKDROP
}

/** What this browser has saved, or null when storage can't be read. */
function readSaved(): Backdrop | null {
  try {
    return normalizeBackdrop(window.localStorage.getItem(KEY))
  } catch {
    return null
  }
}

export function savedBackdrop(): Backdrop {
  return readSaved() ?? DEFAULT_BACKDROP
}

let current: Backdrop | null = null
// True once a choice could not be written: storage then holds an older value that must not undo this session's.
let unsaved = false
const listeners = new Set<(backdrop: Backdrop) => void>()

/** The background chosen right now (read from storage the first time). */
export function currentBackdrop(): Backdrop {
  if (current === null) current = savedBackdrop()
  return current
}

/** Calls back whenever the choice changes, here or in another tab of this browser. Returns how to stop. */
export function onBackdropChange(listener: (backdrop: Backdrop) => void): () => void {
  if (listeners.size === 0) window.addEventListener('storage', onStorage)
  listeners.add(listener)
  // A change saved in another tab while nobody was listening (logged out, say) was missed: catch up now. Without
  // storage, the choice made in this session stays.
  const saved = unsaved ? null : readSaved()
  if (saved !== null && saved !== current) set(saved)
  return () => {
    listeners.delete(listener)
    if (listeners.size === 0) window.removeEventListener('storage', onStorage)
  }
}

function set(value: Backdrop) {
  current = value
  for (const listener of listeners) listener(value)
}

/** Applies it and remembers it in this browser. */
export function saveBackdrop(value: unknown): Backdrop {
  const chosen = normalizeBackdrop(value)
  try {
    window.localStorage.setItem(KEY, chosen)
    unsaved = false
  } catch {
    unsaved = true
    // Without storage it lasts for this session only.
  }
  set(chosen)
  return chosen
}

function onStorage(e: StorageEvent) {
  if (e.key !== KEY && e.key !== null) return
  // Another tab wrote a newer choice: it wins over one this tab could not save.
  unsaved = false
  set(savedBackdrop())
}
