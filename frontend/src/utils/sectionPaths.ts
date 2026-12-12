// The addresses of a section with views of its own under it: Configuración opens one area per address
// (/settings/<area>).

// The main menu's entry of the section you are already in. Such a section goes back to its start: Configuración's
// entry returns to the overview from an area. That loses nothing (unsaved edits stay in the page, which is still
// mounted), so it doesn't ask before. The page follows the address through `popstate`, like Back. Any other section
// keeps ignoring a click on itself.
const WITH_START = new Set(['settings'])

/** Takes `page` back to its start if it is the open section and is not there yet; says whether it did. */
export function returnToSectionStart(page: string): boolean {
  const [current] = window.location.pathname.replace(/^\/+/, '').split('/')
  if (!WITH_START.has(page) || current !== page || window.location.pathname === `/${page}`) return false
  window.history.pushState({}, '', `/${page}`)
  window.dispatchEvent(new PopStateEvent('popstate'))
  return true
}

// Where each such section is now, as the section itself says: by the time Back's `popstate` arrives the address has
// already changed, so the shell can't read it there.
const currentPaths = new Map<string, () => string>()

/** A section says where it is now (`/settings/tmdb`); returns the function that takes that back. The last one wins. */
export function registerSectionPath(page: string, path: () => string): () => void {
  currentPaths.set(page, path)
  return () => { if (currentPaths.get(page) === path) currentPaths.delete(page) }
}

/** The full address `page` is at now: what it registered, or just `/<page>`. */
export function sectionPath(page: string): string {
  return currentPaths.get(page)?.() ?? `/${page}`
}

/** Back or Forward left `page` while it has unsaved changes: puts its address back, sub-path included, before asking.
 *  With only `/<page>`, Configuración would follow it to the overview and the open area would be lost. */
export function restoreSectionPath(page: string): void {
  window.history.pushState({}, '', sectionPath(page))
}
