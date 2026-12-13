import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { medir } from '../utils/uiScale'

// Footer height to reserve the first time rows have to be left out, before the lane has shown its footer once.
export const FOOT_RESERVE = 40
// Below this a row counts as fitting: the sums are fractional and a row that fits exactly mustn't be cut by a rounding
// error in the last digit.
const EPSILON = 0.05

/**
 * A lane's geometry in one unit: unscaled CSS pixels with their fractions (rects divided by the UI size, see uiScale's
 * `medir`). Offset sizes are rounded one by one, so at a UI size of 150 % the same row measured two ways differs by a
 * pixel, and a floor and a fit check that disagree by one flip a row forever.
 * `chrome`: the lane's height around its body and footer (header, borders, padding). `feet`: its footer pieces now;
 * `clipFeet`: those of them marked `data-foot="clip"`, there only because rows are left out.
 * `bottom(row)`: where that row ends in the body, with the body's bottom padding.
 */
export function laneGeometry(lane: HTMLElement, body: HTMLElement) {
  const laneBox = medir(lane)
  const bodyBox = medir(body)
  const pieces = [...lane.querySelectorAll<HTMLElement>(':scope > [data-foot]')]
  const feet = pieces.reduce((sum, el) => sum + medir(el).height, 0)
  // Footer pieces there only because rows are left out («Ver todas»): they go once every row fits.
  const clipFeet = pieces.filter(el => el.dataset.foot === 'clip').reduce((sum, el) => sum + medir(el).height, 0)
  const padEnd = parseFloat(getComputedStyle(body).paddingBottom) || 0
  return {
    chrome: laneBox.height - bodyBox.height - feet,
    feet,
    clipFeet,
    bottom: (row: HTMLElement) => medir(row).bottom - bodyBox.top + padEnd,
  }
}

// The rows of the box: every `data-row` that isn't nested inside another one (a row inside a row goes with it).
export function topRows(box: HTMLElement): HTMLElement[] {
  return [...box.querySelectorAll<HTMLElement>('[data-row]')].filter(el => {
    const outer = el.parentElement?.closest('[data-row]')
    return !outer || !box.contains(outer)
  })
}

const FOCUSABLE = 'a[href], button:not([disabled]), input:not([disabled]), summary, [tabindex]:not([tabindex="-1"])'
// The element itself when it takes the focus, else the first inside it that does.
const focusableIn = (el: HTMLElement) => (el.matches(FOCUSABLE) ? el : el.querySelector<HTMLElement>(FOCUSABLE))

const signature = (rows: HTMLElement[]) => rows.map(el => `${el.dataset.row ?? ''}:${el.dataset.key ?? ''}`).join('|')

/**
 * A lane that never shows half a row and leaves no gap under its last one. `room` is how tall the whole lane (header,
 * body and footer) may be. Every row marked `data-row` inside `bodyRef` that doesn't fit whole in it, and every one after
 * it, gets `data-clipped` (CSS hides it with `display: none`: it takes no space, can't be focused and isn't read), so
 * the lane ends on its last whole row and the footer sits right under it. A `data-row="heading"` left last on view, with
 * nothing of its own under it, goes as well.
 * The lane's footer pieces carry `data-foot` (`"clip"` for one shown only because rows are left out, like «Ver todas»);
 * while none is on view, the room for one is kept free when rows are cut.
 * Returns the `data-row` values of the clipped rows, in order, so the footer can say what's left out.
 * `room` null: nothing is clipped. Expanded (`expanded`), the last result is kept, so the footer that offers to fold
 * the lane back doesn't vanish for a render while the lane is measured again (it would take the focus with it); not
 * measured (no room yet, the page hidden), it is cleared, so the footer doesn't count rows that are on view.
 * Without layout (jsdom) nothing is clipped.
 * Measured only when `room` changes, when the rows change (their `data-row` and `data-key`), when the lane changes size
 * and once the web fonts are in: not on every render.
 */
export function useWholeRows(
  laneRef: React.RefObject<HTMLElement | null>,
  bodyRef: React.RefObject<HTMLElement | null>,
  room: number | null,
  expanded = false,
): string[] {
  const [clipped, setClipped] = useState<string[]>([])
  const lastKey = useRef('')
  const roomRef = useRef(room)
  roomRef.current = room
  const expandedRef = useRef(expanded)
  expandedRef.current = expanded
  const footHeight = useRef(FOOT_RESERVE)

  const measure = useCallback(() => {
    const lane = laneRef.current
    const box = bodyRef.current
    if (!lane || !box) return
    const rows = topRows(box)
    rows.forEach(el => el.removeAttribute('data-clipped'))
    const limit = roomRef.current
    if (limit == null) {
      // Expanded, the last result stays (see above); with nothing to measure against, nothing is cut any more.
      if (!expandedRef.current && lastKey.current !== '') {
        lastKey.current = ''
        setClipped([])
      }
      return
    }
    const out = rows.map(() => false)
    if (lane.offsetHeight > 0) {
      const { chrome, feet, clipFeet, bottom } = laneGeometry(lane, box)
      if (feet > 0) footHeight.current = feet
      // What the body may measure: the room minus the header and the footer as they are now (one pixel is kept aside so
      // a lane that rounds up doesn't make the page scroll by one).
      const allowed = limit - chrome - feet - 1 + EPSILON
      // Every row fits once the footer that is only there for the rows left out goes too.
      const fitsAll = rows.length === 0 || bottom(rows[rows.length - 1]) <= allowed + clipFeet
      if (!fitsAll) {
        // A footer that isn't there yet will be once something is cut: its room comes off too.
        const forRows = allowed - (feet > 0 ? 0 : footHeight.current)
        let cut = false
        rows.forEach((el, i) => {
          if (!cut && bottom(el) > forRows) cut = true
          out[i] = cut
        })
        // A heading with none of its rows on view goes with them.
        for (let i = 0; i < out.length - 1; i++) {
          if (rows[i].dataset.row === 'heading' && out[i + 1]) out[i] = true
        }
      }
    }
    // A row about to be hidden with the focus in it would drop the focus to the page: it goes to the nearest row on view
    // above that can take it (a row may be the link itself, or hold none), else to the lane's footer.
    const focused = rows.findIndex(el => el.contains(document.activeElement))
    rows.forEach((el, i) => el.toggleAttribute('data-clipped', out[i]))
    if (focused >= 0 && out[focused]) {
      const shown = rows.filter((_, i) => !out[i]).reverse()
      const target = shown.map(focusableIn).find(Boolean)
        ?? [...lane.querySelectorAll<HTMLElement>(':scope > [data-foot]')].map(focusableIn).find(Boolean)
      target?.focus()
    }
    const names = rows.filter((_, i) => out[i]).map(el => el.dataset.row ?? '')
    const key = names.join('|')
    if (key !== lastKey.current) {
      lastKey.current = key
      setClipped(names)
    }
  }, [laneRef, bodyRef])

  // Rows or room changed since the last measure? Reading the rows' attributes is cheap; only then is layout read.
  const seen = useRef<{ rows: string; room: number | null } | null>(null)
  useLayoutEffect(() => {
    const box = bodyRef.current
    if (!box) return
    const now = { rows: signature(topRows(box)), room }
    if (seen.current && seen.current.rows === now.rows && seen.current.room === now.room) return
    seen.current = now
    measure()
  })

  // The lane changing size (a row on view grows, the window narrows, its header wraps) and the web fonts arriving.
  useEffect(() => {
    const lane = laneRef.current
    let live = true
    document.fonts?.ready.then(() => { if (live) measure() }).catch(() => { /* no fonts API */ })
    if (!lane || typeof ResizeObserver === 'undefined') return () => { live = false }
    const observer = new ResizeObserver(() => measure())
    observer.observe(lane)
    return () => { live = false; observer.disconnect() }
  }, [laneRef, measure])

  return clipped
}
