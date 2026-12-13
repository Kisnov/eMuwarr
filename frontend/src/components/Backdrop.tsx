import { useEffect, useState, type CSSProperties } from 'react'
import {
  currentBackdrop, currentScene, onBackdropChange, onSceneChange, sceneFor,
  type Backdrop as BackdropMode, type BackdropScene, type DrawnScene,
} from '../utils/backdrop'
import { currentTheme, onThemeChange, type Theme } from '../utils/theme'

/**
 * Decorative layer behind the whole app. It fills the empty space around the content so the page doesn't read flat,
 * in one of three scenes (utils/backdrop.ts):
 * - geometric: a faint tiled pattern, two soft glows and line shapes (rings, hexagons, a triangle, a diamond) that
 *   drift and turn slowly;
 * - constellations: a still starry sky that drifts, stars that twinkle, figures that light up one after another and
 *   now and then a shooting star;
 * - hyperspace: stars streaking out of a vanishing point to the right of the content, and rings flying past.
 * Colours come from the theme tokens; styles/backdrop.css has the rest and hides it in Alto contraste.
 *
 * Cheap on purpose: every moving piece is its own element animated only with `transform`/`opacity` (compositor
 * work, no repaint), what is painted (pattern, sky, glows) never changes, the animation stops while the tab is
 * hidden, and «reduce motion» or the «static» choice leave it still. It never takes the pointer and screen readers
 * skip it.
 */
export function Backdrop() {
  const [mode, setMode] = useState<BackdropMode>(currentBackdrop)
  const [scene, setScene] = useState<BackdropScene>(currentScene)
  const [theme, setTheme] = useState<Theme>(currentTheme)
  const [hidden, setHidden] = useState(() => typeof document !== 'undefined' && document.hidden)

  useEffect(() => onBackdropChange(setMode), [])
  useEffect(() => onSceneChange(setScene), [])
  useEffect(() => onThemeChange(setTheme), [])
  useEffect(() => {
    const update = () => setHidden(document.hidden)
    document.addEventListener('visibilitychange', update)
    update() // the tab may have changed between the first render and this listener
    return () => document.removeEventListener('visibilitychange', update)
  }, [])

  if (mode === 'off') return null
  const drawn: DrawnScene = sceneFor(scene, theme)
  return (
    <div className="backdrop" data-mode={mode} data-scene={drawn} data-paused={hidden || undefined} aria-hidden="true">
      {drawn === 'geometric' && <Geometric />}
      {drawn === 'constellations' && <Constellations />}
      {drawn === 'hyperspace' && <Hyperspace />}
    </div>
  )
}

function Geometric() {
  return (
    <>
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
    </>
  )
}

// A fixed pseudo-random sequence, so the sky is the same on every load and in every test.
function seeded(seed: number): () => number {
  let a = seed
  return () => {
    a = (a + 0x6d2b79f5) | 0
    let t = Math.imul(a ^ (a >>> 15), 1 | a)
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296
  }
}

type Star = { x: number; y: number; r: number; o: number }

const SKY: { white: Star[]; tinted: Star[] } = (() => {
  const rnd = seeded(7)
  const white: Star[] = []
  const tinted: Star[] = []
  for (let i = 0; i < 280; i++) {
    const big = rnd() < 0.08
    const star = {
      x: Math.round(rnd() * 1600), y: Math.round(rnd() * 1000),
      r: +(big ? 1.3 + rnd() * 0.9 : 0.4 + rnd() * 0.8).toFixed(2), o: +(0.25 + rnd() * 0.65).toFixed(2),
    }
    ;(rnd() < 0.18 ? tinted : white).push(star)
  }
  return { white, tinted }
})()

const TWINKLES: CSSProperties[] = (() => {
  const rnd = seeded(11)
  return Array.from({ length: 18 }, () => ({
    // Mostly right of the content and below it, where the page is empty.
    '--x': `${(30 + rnd() * 68).toFixed(1)}%`, '--y': `${(8 + rnd() * 88).toFixed(1)}%`,
    '--t': `${(3 + rnd() * 4).toFixed(1)}s`, '--d': `${(-rnd() * 7).toFixed(1)}s`,
  }) as CSSProperties)
})()

// Figures drawn in a 100×100 box: their stars and the lines between them (indexes into the stars).
const FIGURES: { stars: [number, number][]; lines: [number, number][] }[] = [
  // Cassiopeia
  { stars: [[2, 40], [24, 82], [46, 46], [70, 88], [98, 30]], lines: [[0, 1], [1, 2], [2, 3], [3, 4]] },
  // The Plough
  {
    stars: [[2, 22], [20, 30], [36, 40], [52, 52], [54, 86], [88, 92], [96, 58]],
    lines: [[0, 1], [1, 2], [2, 3], [3, 4], [4, 5], [5, 6], [6, 3]],
  },
  // Orion
  {
    stars: [[22, 4], [80, 10], [42, 46], [51, 49], [60, 52], [16, 96], [86, 92]],
    lines: [[0, 1], [0, 2], [1, 4], [2, 3], [3, 4], [2, 5], [4, 6]],
  },
  // Cygnus
  { stars: [[50, 2], [50, 40], [50, 98], [4, 30], [96, 48]], lines: [[0, 1], [1, 2], [3, 1], [1, 4]] },
  // Lyra
  { stars: [[50, 4], [36, 40], [68, 44], [30, 92], [62, 96]], lines: [[0, 1], [0, 2], [1, 2], [1, 3], [3, 4], [4, 2]] },
]

function Constellations() {
  return (
    <>
      <div className="backdrop__glow backdrop__glow--a" />
      <div className="backdrop__glow backdrop__glow--b" />
      <svg className="backdrop__sky" viewBox="0 0 1600 1000" preserveAspectRatio="xMidYMid slice">
        <g className="backdrop__sky-white">
          {SKY.white.map((s, i) => <circle key={i} cx={s.x} cy={s.y} r={s.r} opacity={s.o} />)}
        </g>
        <g className="backdrop__sky-tinted">
          {SKY.tinted.map((s, i) => <circle key={i} cx={s.x} cy={s.y} r={s.r} opacity={s.o} />)}
        </g>
      </svg>
      {TWINKLES.map((style, i) => <span key={i} className="backdrop__twinkle" style={style} />)}
      {FIGURES.map((figure, n) => (
        <span key={n} className={`backdrop__figure backdrop__figure--${n + 1}`}>
          <svg viewBox="-4 -4 108 108">
            {figure.lines.map(([a, b], i) => (
              <line key={i} x1={figure.stars[a][0]} y1={figure.stars[a][1]} x2={figure.stars[b][0]} y2={figure.stars[b][1]} />
            ))}
            {figure.stars.map(([x, y], i) => <circle key={i} cx={x} cy={y} r="2.2" />)}
          </svg>
        </span>
      ))}
      <span className="backdrop__meteor backdrop__meteor--1"><span /></span>
      <span className="backdrop__meteor backdrop__meteor--2"><span /></span>
    </>
  )
}

const STREAKS: { ray: CSSProperties; streak: CSSProperties; tinted: boolean }[] = (() => {
  const rnd = seeded(23)
  return Array.from({ length: 56 }, (_, i) => ({
    ray: { '--a': `${(i * 6.43 + rnd() * 5).toFixed(1)}deg` } as CSSProperties,
    streak: {
      '--t': `${(1.8 + rnd() * 2.2).toFixed(2)}s`, '--d': `${(-rnd() * 4).toFixed(2)}s`,
      '--p': (0.15 + rnd() * 0.8).toFixed(2),
    } as CSSProperties,
    tinted: rnd() < 0.3,
  }))
})()

function Hyperspace() {
  return (
    <>
      <div className="backdrop__glow backdrop__glow--warp" />
      <div className="backdrop__warp">
        {[1, 2, 3].map(n => <span key={n} className={`backdrop__tunnel backdrop__tunnel--${n}`} />)}
        {STREAKS.map((s, i) => (
          <span key={i} className="backdrop__ray" style={s.ray}>
            <span className={s.tinted ? 'backdrop__streak backdrop__streak--tinted' : 'backdrop__streak'} style={s.streak} />
          </span>
        ))}
      </div>
    </>
  )
}
