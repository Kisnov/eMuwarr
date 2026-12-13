import { useCallback, useEffect, useState } from 'react'
import { medir } from '../utils/uiScale'
import { FOOT_RESERVE, laneGeometry, topRows } from './useWholeRows'

// Lanes one under the other (a narrow Panel): each may be this tall (three to five rows), and the page scrolls.
export const STACKED_ROOM = 640
// Side by side, the lanes never get less than what each lane marked `data-min-rows` needs for that many whole rows:
// a low window scrolls the Panel rather than leave a list with one or two. This is the floor only until a lane has
// been laid out.
export const MIN_ROOM = 340
// Changes of the room this small are kept out (see `measure`).
const HYSTERESIS = 1
// When the floor is only this much more than the window has, the lanes' grid gives it from its bottom margin (the gap
// to the figures under it) instead of the Panel scrolling by a pixel or two. Applied as `--lane-squeeze` on the grid.
export const SQUEEZE = 4

// The last footer each lane showed: a lane whose rows all fit has none, and the floor asks for the one it will show.
const lastFoot = new WeakMap<HTMLElement, number>()

/**
 * How tall `lane` must be to show its first `data-min-rows` rows whole, with its header and footer: measured from the
 * lane itself, so it follows the rows' real height at this width (a larger UI scale, a late font, a header that
 * wraps). The same whichever rows are left out now: those first rows are put back on view for the measure (and left
 * out again before anything is painted), so a floor taken with the third row cut can't differ from one taken with it
 * on view, and a row can't come and go forever on a pixel of rounding. One unit with useWholeRows (`laneGeometry`), and
 * the pixel it keeps aside. Null for a lane that isn't laid out (jsdom, hidden) or has no rows: it asks for nothing.
 */
export function laneFloor(lane: HTMLElement): number | null {
  const want = Number(lane.dataset.minRows) || 0
  const body = lane.querySelector<HTMLElement>('.panel-carril-cuerpo')
  if (!want || !body || !lane.offsetHeight) return null
  const rows = topRows(body)
  if (rows.length === 0) return null
  const take = Math.min(want, rows.length)
  const first = rows.slice(0, take)
  const hidden = first.filter(el => el.hasAttribute('data-clipped'))
  hidden.forEach(el => el.removeAttribute('data-clipped'))
  try {
    const last = first[take - 1]
    if (!last.offsetHeight) return null
    const { chrome, feet, bottom } = laneGeometry(lane, body)
    if (feet > 0) lastFoot.set(lane, feet)
    // More rows than the floor shows: the footer that says so will be there, even if it isn't yet.
    const foot = feet > 0 ? feet : rows.length > take ? lastFoot.get(lane) ?? FOOT_RESERVE : 0
    return Math.ceil(chrome + bottom(last) + foot) + 1
  } finally {
    hidden.forEach(el => el.setAttribute('data-clipped', ''))
  }
}

/**
 * How tall the Panel's lanes may be so the whole Panel fits its window: the page's own height minus everything in it
 * that isn't the lanes' grid (header, accounts, notices, figures and their margins). Each lane then ends on its last
 * whole row within that (see useWholeRows), and what's left over goes under the page's last block, not inside a card.
 * Re-measured when the page or any block in it changes size (a notice arriving, the window resizing) and once the web
 * fonts are in. `page` and `grid` are the elements themselves (callback refs: the page mounts once its data is in).
 * Null until measured, and without layout (jsdom).
 */
export function useLaneRoom(page: HTMLElement | null, grid: HTMLElement | null): number | null {
  const [room, setRoom] = useState<number | null>(null)

  const measure = useCallback(() => {
    const squeeze = (px: number) => { if (grid) grid.style.setProperty('--lane-squeeze', `${px}px`) }
    if (!page || !grid || !page.clientHeight) { setRoom(null); return }
    if (getComputedStyle(grid).gridTemplateColumns.trim().split(/\s+/).length < 2) { squeeze(0); setRoom(STACKED_ROOM); return }
    const style = getComputedStyle(page)
    // The squeeze given now comes back into the sum: the margin is measured as the stylesheet sets it, or giving it
    // would make room and take the reason for it away.
    const given = parseFloat(grid.style.getPropertyValue('--lane-squeeze')) || 0
    let used = (parseFloat(style.paddingTop) || 0) + (parseFloat(style.paddingBottom) || 0)
    for (const el of page.children) {
      const s = getComputedStyle(el)
      if (s.position === 'absolute' || s.position === 'fixed' || s.display === 'none') continue
      used += (parseFloat(s.marginTop) || 0) + (parseFloat(s.marginBottom) || 0) + (el === grid ? given : 0)
      // In the page's own unit: clientHeight is unscaled, a rect is scaled by the UI size (see uiScale's `medir`).
      if (el !== grid) used += medir(el).height
    }
    const floors = [...grid.querySelectorAll<HTMLElement>('[data-min-rows]')].map(laneFloor).filter((n): n is number => n != null)
    const floor = floors.length ? Math.max(...floors) : MIN_ROOM
    const free = page.clientHeight - used
    const next = Math.max(floor, Math.floor(free))
    // At the floor a lane is at most `floor - 1` tall (useWholeRows keeps a pixel aside).
    const over = Math.ceil(floor - 1 - free)
    squeeze(over > 0 && over <= SQUEEZE ? over : 0)
    // A pixel either way is rounding, not room: keep what there is, so a row can't come and go on it (never below the
    // floor, though). One pixel more than measured is safe: useWholeRows keeps one aside.
    setRoom(prev => prev != null && prev >= floor && Math.abs(next - prev) <= HYSTERESIS ? prev : next)
  }, [page, grid])

  useEffect(() => {
    let live = true
    document.fonts?.ready.then(() => { if (live) measure() }).catch(() => { /* no fonts API */ })
    if (!page || typeof ResizeObserver === 'undefined') {
      measure()
      return () => { live = false }
    }
    // The page and every block in it; blocks come and go (the notices, an error line), so the set follows them.
    const observed = new Set<Element>()
    const resize = new ResizeObserver(() => measure())
    const follow = () => {
      const now = new Set<Element>([page, ...page.children])
      for (const el of observed) if (!now.has(el)) { resize.unobserve(el); observed.delete(el) }
      for (const el of now) if (!observed.has(el)) { resize.observe(el); observed.add(el) }
    }
    follow()
    const children = new MutationObserver(() => { follow(); measure() })
    children.observe(page, { childList: true })
    return () => { live = false; resize.disconnect(); children.disconnect() }
  }, [page, measure])

  return room
}
