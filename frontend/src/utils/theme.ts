/**
 * Colour theme of the interface, chosen in Configuración › Otros › Esta interfaz.
 *
 * Every colour lives in CSS custom properties (`globals.css` :root and the HUD tokens in `hud-theme.css`). A theme
 * is a block in `styles/themes.css` that redefines those properties under `:root[data-theme="<id>"]`, so switching
 * it is just setting that attribute: no component knows which theme is on. The default, `hud`, sets no attribute
 * at all and is exactly the original look.
 *
 * Like the interface size (`uiScale.ts`), it is saved per browser in localStorage, not on the server: it depends
 * on the screen and the person in front of it, and it stays out of the settings backup.
 */

export const THEMES = [
  'hud', 'graphite', 'high-contrast', 'oled', 'terminal', 'cinema', 'neon', 'amber', 'slate', 'space', 'lavender',
  'coffee', 'light',
] as const
export type Theme = (typeof THEMES)[number]
export const DEFAULT_THEME: Theme = 'hud'

const KEY = 'uploadrr.theme'

/** The given value if it is a known theme, otherwise the default. */
export function normalizeTheme(value: unknown): Theme {
  return (THEMES as readonly unknown[]).includes(value) ? (value as Theme) : DEFAULT_THEME
}

export function savedTheme(): Theme {
  try {
    return normalizeTheme(window.localStorage.getItem(KEY))
  } catch {
    // Storage blocked (private mode, a strict browser): start with the default rather than not start.
    return DEFAULT_THEME
  }
}

let current: Theme = DEFAULT_THEME
const listeners = new Set<(theme: Theme) => void>()

/** Calls back whenever the theme changes, here or in another tab of this browser. Returns how to stop. */
export function onThemeChange(listener: (theme: Theme) => void): () => void {
  listeners.add(listener)
  return () => { listeners.delete(listener) }
}

/** The theme applied right now. */
export function currentTheme(): Theme {
  return current
}

/** Applies it to the page without saving it. */
export function applyTheme(value: unknown): Theme {
  current = normalizeTheme(value)
  const root = document.documentElement
  if (current === DEFAULT_THEME) root.removeAttribute('data-theme')
  else root.setAttribute('data-theme', current)
  // The phone's status bar takes the page's own background, or it stays dark over the light theme.
  const background = getComputedStyle(root).getPropertyValue('--bg-base').trim()
  if (background) document.querySelector('meta[name="theme-color"]')?.setAttribute('content', background)
  for (const listener of listeners) listener(current)
  return current
}

/** Applies it and remembers it in this browser. */
export function saveTheme(value: unknown): Theme {
  const applied = applyTheme(value)
  try {
    window.localStorage.setItem(KEY, applied)
  } catch {
    // Without storage the theme lasts for this session only, which beats breaking the setting.
  }
  return applied
}

function onStorage(e: StorageEvent) {
  // Another tab saved a theme: follow it, so two open tabs never show (and later save) different ones.
  if (e.key === KEY || e.key === null) applyTheme(savedTheme())
}

/** Called once at startup (main.tsx), before the first render, so the first paint already has the right colours. */
export function initTheme(): Theme {
  window.removeEventListener('storage', onStorage)
  window.addEventListener('storage', onStorage)
  return applyTheme(savedTheme())
}
