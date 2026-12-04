import { useRef, useLayoutEffect, useState } from 'react'
import { useTooltip } from './Tooltip'
import { medir } from '../utils/uiScale'
import { t } from '../i18n'

// Binary-searches the LARGEST font size in [min,max] that makes `el`'s own
// text content fit on one line within `el`'s current width — mutates
// el.style.fontSize as it measures (that's how it's measured) and returns the
// chosen size, or null when not even `min` fits. Pure w.r.t. everything except
// that one element's style.
function measureFitSize(el: HTMLElement, min: number, max: number): number | null {
  // Por medir() y no getBoundingClientRect(): el ancho disponible se compara
  // contra scrollWidth y contra tamaños de fuente en px, que NO llevan el zoom
  // del body encima. Mezclarlos daría una letra más pequeña cuanto más se
  // aleje la escala del 100%. Ver utils/uiScale.
  const avail = medir(el).width
  if (avail <= 0) return max
  // 1px safety margin: `scrollWidth` is an integer (rounded) layout
  // measurement, but the browser's actual sub-pixel glyph paint can come out
  // a hair wider than that rounded value — a font size that measures as
  // "exactly touching" the boundary can then clip at paint time.
  const target = avail - 1
  // `el` is normally `width: 100%` (fills its parent) — with that in force,
  // `scrollWidth` can never read BELOW the box's own width, only above it
  // once content genuinely overflows. That makes "does it fit at this size"
  // unanswerable whenever it truly does fit: scrollWidth just reports back
  // the box's full width instead of the shorter natural text width, so the
  // comparison below was always false and the result always collapsed to
  // `min` (confirmed live: a string measuring 717px fit fine in an 809px
  // box, yet the old code still returned `min` for it). Switching to
  // `width: max-content` for the duration of the measurement lets the box
  // size itself to the text instead, so `scrollWidth` becomes the text's
  // real natural width at each candidate size — then it's restored after.
  const prevWidth = el.style.width
  el.style.width = 'max-content'
  el.style.whiteSpace = 'nowrap'
  el.style.fontSize = `${max}px`
  if (el.scrollWidth <= target) { el.style.width = prevWidth; return max } // fits at max → keep it big
  el.style.fontSize = `${min}px`
  if (el.scrollWidth > target) { el.style.width = prevWidth; return null }
  // Measure each candidate (scrollWidth) rather than estimate from a ratio:
  // monospace glyph advances don't scale perfectly linearly, so an estimate
  // can overflow by a sub-pixel and get clipped. Measuring guarantees the
  // final size shows the whole string, no "…".
  let lo = min, hi = max
  for (let i = 0; i < 18; i++) {
    const mid = (lo + hi) / 2
    el.style.fontSize = `${mid}px`
    if (el.scrollWidth <= target) lo = mid
    else hi = mid
  }
  el.style.fontSize = `${lo}px`
  el.style.width = prevWidth
  return lo
}

// Con el tamaño que cabe en una línea; si ni `min` cabe (el móvil), el texto se parte en líneas a `max` en vez de
// encogerse hasta no leerse.
function aplicarTamano(el: HTMLElement, size: number | null, max: number): number {
  el.style.whiteSpace = size == null ? 'normal' : 'nowrap'
  el.style.overflowWrap = size == null ? 'anywhere' : ''
  el.style.fontSize = `${size ?? max}px`
  return size ?? max
}

const textStyle: React.CSSProperties = {
  // overflowX:auto (not hidden+ellipsis): if even `min` doesn't fully
  // eliminate overflow, the leftover scrolls into view instead of being
  // silently clipped behind a "…".
  fontFamily: 'var(--font-mono)', whiteSpace: 'nowrap', overflowX: 'auto', overflowY: 'hidden', width: '100%', minWidth: 0,
}

// Monospace one-liner (torrent name / internal title / expected name) that
// shrinks its font JUST ENOUGH to fit the whole string on one line — filling
// the box, never smaller than needed — down to `min`px. If the string already
// fits at `max`, it stays at `max` (e.g. a short title keeps full size).
//
// `showSizeControls` adds a small −/+/↺ next to the text so a size that still
// looks wrong after the automatic fit can be dialed in by hand.
export function FitText({
  text, max = 13, min = 8, showSizeControls = false,
}: { text: string; max?: number; min?: number; showSizeControls?: boolean }) {
  const ref = useRef<HTMLDivElement>(null)
  const autoSizeRef = useRef(max)
  const [manualSize, setManualSize] = useState<number | null>(null)

  useLayoutEffect(() => {
    const el = ref.current
    if (!el) return
    if (manualSize != null) {
      el.style.fontSize = `${manualSize}px`
      return
    }
    // Guard on the measured width: setting the font changes el's HEIGHT, which
    // re-fires the ResizeObserver — but the available WIDTH is unchanged, so we
    // skip and avoid an infinite measure→resize loop. Sub-pixel jitter
    // (<0.5px) between two reads of the same settled layout is "unchanged".
    let lastAvail = -1
    const fit = () => {
      const avail = medir(el).width
      if (avail <= 0 || Math.abs(avail - lastAvail) < 0.5) return
      lastAvail = avail
      autoSizeRef.current = aplicarTamano(el, measureFitSize(el, min, max), max)
    }
    // No synchronous fit() here: right after mount, sibling content in the
    // same modal (other fields, async sections) can still be settling its own
    // layout, so a measurement taken THIS early can read a container width
    // that's temporarily too generous — briefly showing an oversized font
    // that then visibly shrinks once a later check corrects it (seen live: a
    // torrent name flashing 13px before settling at its real fitted size).
    // Waiting one frame (rAF) for the first real measurement avoids that.
    const raf = requestAnimationFrame(fit)
    const timers = [50, 150, 300].map(ms => window.setTimeout(fit, ms))
    const ro = new ResizeObserver(fit)
    ro.observe(el)
    let cancelled = false
    if (document.fonts?.ready) document.fonts.ready.then(() => { if (!cancelled) { lastAvail = -1; fit() } })
    return () => {
      cancelled = true
      cancelAnimationFrame(raf)
      timers.forEach(clearTimeout)
      ro.disconnect()
    }
  }, [text, max, min, manualSize])

  const textNode = <div ref={ref} style={textStyle}>{text}</div>

  if (!showSizeControls) return textNode

  return (
    <div className="menores-fit-envoltorio">
      {textNode}
      <SizeControls value={manualSize} auto={autoSizeRef.current} onChange={setManualSize} />
    </div>
  )
}

export interface FitTextPairItem {
  label: React.ReactNode
  text: string
  labelStyle?: React.CSSProperties
}

// Fits TWO lines to a SHARED font size: whichever line needs to be smaller
// (usually the longer one — e.g. the torrent name has spaces/punctuation the
// dotted internal title doesn't) determines the size for BOTH, so a pair of
// related previews never renders at two subtly different sizes. Each item's
// own natural fit is measured independently, then the smaller of the two
// wins and is applied to both — since the smaller one already guarantees the
// other (which needed less room) fits too. Renders each item's own label
// above its text (so this is a drop-in for "label / value / label / value"),
// with a single shared size-control row at the end.
export function FitTextPair({
  items, max = 13, min = 8, showSizeControls = false,
}: {
  items: [FitTextPairItem, FitTextPairItem]
  max?: number
  min?: number
  showSizeControls?: boolean
}) {
  const refA = useRef<HTMLDivElement>(null)
  const refB = useRef<HTMLDivElement>(null)
  const autoSizeRef = useRef(max)
  const [manualSize, setManualSize] = useState<number | null>(null)
  const textoA = items[0].text
  const textoB = items[1].text

  useLayoutEffect(() => {
    const elA = refA.current
    const elB = refB.current
    if (!elA || !elB) return
    if (manualSize != null) {
      elA.style.fontSize = `${manualSize}px`
      elB.style.fontSize = `${manualSize}px`
      return
    }
    let lastAvailA = -1
    let lastAvailB = -1
    const fit = () => {
      const availA = medir(elA).width
      const availB = medir(elB).width
      if (availA <= 0 || availB <= 0) return
      if (Math.abs(availA - lastAvailA) < 0.5 && Math.abs(availB - lastAvailB) < 0.5) return
      lastAvailA = availA
      lastAvailB = availB
      const sizeA = measureFitSize(elA, min, max)
      const sizeB = measureFitSize(elB, min, max)
      const shared = sizeA == null || sizeB == null ? null : Math.min(sizeA, sizeB)
      aplicarTamano(elA, shared, max)
      autoSizeRef.current = aplicarTamano(elB, shared, max)
    }
    // No synchronous fit() here — see FitText's comment: measuring before
    // sibling layout has settled can read a too-generous width and briefly
    // show an oversized font that then visibly shrinks a beat later.
    const raf = requestAnimationFrame(fit)
    const timers = [50, 150, 300].map(ms => window.setTimeout(fit, ms))
    const ro = new ResizeObserver(fit)
    ro.observe(elA)
    ro.observe(elB)
    let cancelled = false
    if (document.fonts?.ready) document.fonts.ready.then(() => {
      if (!cancelled) { lastAvailA = -1; lastAvailB = -1; fit() }
    })
    return () => {
      cancelled = true
      cancelAnimationFrame(raf)
      timers.forEach(clearTimeout)
      ro.disconnect()
    }
  }, [textoA, textoB, max, min, manualSize])

  return (
    <div className="menores-fit-envoltorio">
      <div style={items[0].labelStyle}>{items[0].label}</div>
      <div ref={refA} style={textStyle}>{items[0].text}</div>
      <div className="menores-fit-segunda-etiqueta" style={items[1].labelStyle}>{items[1].label}</div>
      <div ref={refB} style={textStyle}>{items[1].text}</div>
      {showSizeControls && <SizeControls value={manualSize} auto={autoSizeRef.current} onChange={setManualSize} />}
    </div>
  )
}

function SizeControls({ value, auto, onChange }: {
  value: number | null
  auto: number
  onChange: (updater: (s: number | null) => number | null) => void
}) {
  const decTip = useTooltip(t('Reducir tamaño de letra'))
  const incTip = useTooltip(t('Aumentar tamaño de letra'))
  const resetTip = useTooltip(t('Volver al ajuste automático'))
  return (
    <div className="menores-fit-controles">
      <button
        type="button"
        onClick={() => onChange(s => Math.max(4, Math.round((s ?? auto) - 1)))}
        style={debugBtnStyle}
        {...decTip.triggerProps}
      >−{decTip.tooltipNode}</button>
      <button
        type="button"
        onClick={() => onChange(s => Math.min(40, Math.round((s ?? auto) + 1)))}
        style={debugBtnStyle}
        {...incTip.triggerProps}
      >+{incTip.tooltipNode}</button>
      {value != null && (
        <button type="button" onClick={() => onChange(() => null)} style={debugBtnStyle} {...resetTip.triggerProps}>↺{resetTip.tooltipNode}</button>
      )}
      <span className="menores-fit-valor">
        {value != null ? t('{size}px (manual)', { size: value }) : t('{size}px (auto)', { size: auto.toFixed(1) })}
      </span>
    </div>
  )
}

const debugBtnStyle: React.CSSProperties = {
  fontSize: 11, lineHeight: 1, padding: '2px 6px', borderRadius: 4,
  border: '1px solid var(--border)', background: 'color-mix(in srgb, var(--overlay-light) 4%, transparent)',
  color: 'var(--text-secondary)', cursor: 'pointer',
}
