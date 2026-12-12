// The main menu's entry of the section you are already in. A section with views of its own under its address goes back
// to its start: Configuración opens one area per page (/settings/<area>) and its entry returns to the overview. That
// loses nothing (unsaved edits stay in the page, which is still mounted), so it doesn't ask before. The page follows
// the address through `popstate`, like Back. Any other section keeps ignoring a click on itself.
const CON_INICIO = new Set(['settings'])

/** Takes `page` back to its start if it is the open section and is not there yet; says whether it did. */
export function volverAlInicioDeSeccion(page: string): boolean {
  const [actual] = window.location.pathname.replace(/^\/+/, '').split('/')
  if (!CON_INICIO.has(page) || actual !== page || window.location.pathname === `/${page}`) return false
  window.history.pushState({}, '', `/${page}`)
  window.dispatchEvent(new PopStateEvent('popstate'))
  return true
}
