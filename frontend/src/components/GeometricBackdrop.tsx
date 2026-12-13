import { useEffect, useState } from 'react'
import { currentBackdrop, onBackdropChange, type Backdrop } from '../utils/backdrop'

/**
 * Decorative layer behind the whole app: a faint tiled pattern, two soft glows and a few line shapes (rings,
 * hexagons, a triangle, a diamond) that drift and turn slowly. It fills the empty space around the content so the
 * page doesn't read flat. All colours come from the theme tokens, so every theme paints it in its own accent;
 * styles/backdrop.css has the per-theme pattern and hides it in Alto contraste.
 *
 * Cheap on purpose: every moving piece is its own element animated only with `transform`/`opacity` (compositor
 * work, no repaint), the pattern and glows never move, the animation stops while the tab is hidden, and «reduce
 * motion» or the «static» choice leave it still. It never takes the pointer and screen readers skip it.
 */
export function GeometricBackdrop() {
  const [mode, setMode] = useState<Backdrop>(currentBackdrop)
  const [hidden, setHidden] = useState(() => typeof document !== 'undefined' && document.hidden)

  useEffect(() => onBackdropChange(setMode), [])
  useEffect(() => {
    const update = () => setHidden(document.hidden)
    document.addEventListener('visibilitychange', update)
    update() // the tab may have changed between the first render and this listener
    return () => document.removeEventListener('visibilitychange', update)
  }, [])

  if (mode === 'off') return null
  return (
    <div className="backdrop" data-mode={mode} data-paused={hidden || undefined} aria-hidden="true">
      <div className="backdrop__pattern" />
      <div className="backdrop__glow backdrop__glow--a" />
      <div className="backdrop__glow backdrop__glow--b" />
      <span className="backdrop__shape backdrop__shape--ring-a">
        <svg viewBox="0 0 200 200">
          <circle cx="100" cy="100" r="98" />
          <circle cx="100" cy="100" r="86" strokeDasharray="2 6" />
          <circle cx="100" cy="100" r="70" strokeDasharray="40 14 4 14" />
          <path d="M100 2v10M100 188v10M2 100h10M188 100h10" />
        </svg>
      </span>
      <span className="backdrop__shape backdrop__shape--ring-b">
        <svg viewBox="0 0 200 200">
          <circle cx="100" cy="100" r="98" strokeDasharray="60 20" />
          <circle cx="100" cy="100" r="80" />
          <path d="M100 20v14M100 166v14M20 100h14M166 100h14" />
        </svg>
      </span>
      <span className="backdrop__shape backdrop__shape--hex-a">
        <svg viewBox="0 0 100 100">
          <path d="M50 3 91 26.5v47L50 97 9 73.5v-47z" />
          <path d="M50 20 76 35v30L50 80 24 65V35z" className="backdrop__fill" />
        </svg>
      </span>
      <span className="backdrop__shape backdrop__shape--hex-b">
        <svg viewBox="0 0 100 100"><path d="M50 3 91 26.5v47L50 97 9 73.5v-47z" /></svg>
      </span>
      <span className="backdrop__shape backdrop__shape--tri">
        <svg viewBox="0 0 100 100"><path d="M50 6 95 88H5z" /><path d="M50 40 70 76H30z" className="backdrop__fill" /></svg>
      </span>
      <span className="backdrop__shape backdrop__shape--diamond">
        <svg viewBox="0 0 100 100"><path d="M50 4 96 50 50 96 4 50z" /></svg>
      </span>
      {[1, 2, 3, 4, 5].map(n => <span key={n} className={`backdrop__node backdrop__node--${n}`} />)}
      <span className="backdrop__scan" />
    </div>
  )
}
