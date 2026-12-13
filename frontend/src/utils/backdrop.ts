/**
 * The decorative background behind the app (components/Backdrop.tsx), chosen in Configuración › Interfaz. Two
 * choices, each saved per browser in localStorage like the theme and the interface size (it depends on the device: a
 * weak laptop may want it still) and kept out of the settings backup:
 *
 * The mode:
 * - `animated` (default): it moves, only with CSS transforms and opacity, so the compositor runs it without
 *   repainting the page.
 * - `static`: the same picture, still. «Reduce motion» in the system gives this too, whatever is chosen here.
 * - `off`: the plain background of before.
 *
 * The scene: `geometric` (rings, hexagons and a tiled pattern), `constellations` (a starry sky whose figures light
 * up in turn) or `hyperspace` (stars streaking out of a vanishing point). `auto` (default) is the theme's own:
 * constellations in Espacio, geometric in the rest.
 */
import type { Theme } from './theme'

export const BACKDROPS = ['animated', 'static', 'off'] as const
export type Backdrop = (typeof BACKDROPS)[number]
export const DEFAULT_BACKDROP: Backdrop = 'animated'

export const BACKDROP_SCENES = ['auto', 'geometric', 'constellations', 'hyperspace'] as const
export type BackdropScene = (typeof BACKDROP_SCENES)[number]
export type DrawnScene = Exclude<BackdropScene, 'auto'>
export const DEFAULT_SCENE: BackdropScene = 'auto'

/** The scene actually drawn: `auto` follows the theme. */
export function sceneFor(scene: BackdropScene, theme: Theme): DrawnScene {
  if (scene !== 'auto') return scene
  return theme === 'space' ? 'constellations' : 'geometric'
}

/**
 * One choice kept in localStorage: read once, followed across tabs, and never overwritten by an older stored value
 * when this tab could not save its own.
 */
function preference<T extends string>(key: string, values: readonly T[], fallback: T) {
  const normalize = (value: unknown): T => (values as readonly unknown[]).includes(value) ? (value as T) : fallback

  // What this browser has saved, or null when storage can't be read.
  const readSaved = (): T | null => {
    try {
      return normalize(window.localStorage.getItem(key))
    } catch {
      return null
    }
  }
  const saved = (): T => readSaved() ?? fallback

  let current: T | null = null
  // True once a choice could not be written: storage then holds an older value that must not undo this session's.
  let unsaved = false
  const listeners = new Set<(value: T) => void>()

  const set = (value: T) => {
    current = value
    for (const listener of listeners) listener(value)
  }

  const onStorage = (e: StorageEvent) => {
    if (e.key !== key && e.key !== null) return
    // Another tab wrote a newer choice: it wins over one this tab could not save.
    unsaved = false
    set(saved())
  }

  return {
    normalize,
    saved,
    current(): T {
      if (current === null) current = saved()
      return current
    },
    /** The latest choice, read from storage (another tab's included), unless this tab's own could not be saved. */
    latest(): T {
      if (unsaved && current !== null) return current
      return readSaved() ?? current ?? fallback
    },
    /** Calls back whenever the choice changes, here or in another tab of this browser. Returns how to stop. */
    onChange(listener: (value: T) => void): () => void {
      if (listeners.size === 0) window.addEventListener('storage', onStorage)
      listeners.add(listener)
      // A change saved in another tab while nobody was listening (logged out, say) was missed: catch up now.
      // Without storage, the choice made in this session stays.
      const stored = unsaved ? null : readSaved()
      if (stored !== null && stored !== current) set(stored)
      return () => {
        listeners.delete(listener)
        if (listeners.size === 0) window.removeEventListener('storage', onStorage)
      }
    },
    /** Applies it and remembers it in this browser. */
    save(value: unknown): T {
      const chosen = normalize(value)
      try {
        window.localStorage.setItem(key, chosen)
        unsaved = false
      } catch {
        // Without storage it lasts for this session only.
        unsaved = true
      }
      set(chosen)
      return chosen
    },
  }
}

const mode = preference<Backdrop>('uploadrr.backdrop', BACKDROPS, DEFAULT_BACKDROP)
const scene = preference<BackdropScene>('uploadrr.backdrop-scene', BACKDROP_SCENES, DEFAULT_SCENE)

export const normalizeBackdrop = mode.normalize
export const savedBackdrop = mode.saved
export const currentBackdrop = () => mode.current()
export const onBackdropChange = mode.onChange

// The last motion chosen (animated or still), kept apart so «Liso» and back to a scene restores it.
const MOTIONS = ['animated', 'static'] as const
const motion = preference<Exclude<Backdrop, 'off'>>('uploadrr.backdrop-motion', MOTIONS, DEFAULT_BACKDROP)
// Nothing renders it, so listen here: a newer choice from another tab then wins over one this tab could not save.
if (typeof window !== 'undefined') motion.onChange(() => {})

/** Applies the mode and remembers it in this browser; a motion is also kept as the one to come back to. */
export function saveBackdrop(value: unknown): Backdrop {
  const before = mode.current()
  const chosen = mode.save(value)
  const kept = chosen !== 'off' ? chosen : before !== 'off' ? before : null
  if (kept !== null) motion.save(kept)
  return chosen
}

/** The motion to restore when a scene is chosen again after «Liso». */
export const lastMotion = (): Exclude<Backdrop, 'off'> => motion.latest()

export const normalizeScene = scene.normalize
export const currentScene = () => scene.current()
export const onSceneChange = scene.onChange
export const saveScene = scene.save
