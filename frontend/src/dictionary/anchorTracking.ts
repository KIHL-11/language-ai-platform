import type { VisibleViewport } from './popoverPosition'


/** Delay used to detect the end of a scroll where the `scrollend` event is unavailable. */
export const SCROLL_SETTLE_FALLBACK_MS = 150
/** Safety net where `scrollend` is supported but an engine does not deliver it as expected. */
export const SCROLL_SETTLE_SAFETY_MS = 400

const CLIPS = new Set(['auto', 'scroll', 'hidden', 'clip'])

/**
 * Whether at least half of the anchor is visible: inside the visible viewport and not clipped
 * by any scrolling/clipping ancestor (e.g. the transcript list).
 *
 * An anchor without a layout box (0x0, e.g. in jsdom) cannot be judged and is treated as visible;
 * a detached anchor is handled separately by the caller via `isConnected`.
 */
export function isAnchorVisible(anchor: Element, visible: VisibleViewport): boolean {
  const rect = anchor.getBoundingClientRect()
  if (rect.width === 0 && rect.height === 0) return true
  let top = Math.max(rect.top, visible.top)
  let bottom = Math.min(rect.bottom, visible.top + visible.height)
  let left = Math.max(rect.left, visible.left)
  let right = Math.min(rect.right, visible.left + visible.width)
  for (
    let element = anchor.parentElement;
    element && element !== document.body && element !== document.documentElement;
    element = element.parentElement
  ) {
    const style = getComputedStyle(element)
    const clipsY = CLIPS.has(style.overflowY)
    const clipsX = CLIPS.has(style.overflowX)
    if (!clipsX && !clipsY) continue
    const box = element.getBoundingClientRect()
    if (clipsY) {
      top = Math.max(top, box.top)
      bottom = Math.min(bottom, box.bottom)
    }
    if (clipsX) {
      left = Math.max(left, box.left)
      right = Math.min(right, box.right)
    }
  }
  return bottom - top >= Math.max(1, rect.height / 2) && right - left >= Math.max(1, Math.min(rect.width / 2, 8))
}

export function supportsScrollEnd(): boolean {
  return typeof window !== 'undefined' && 'onscrollend' in window
}

interface ScrollLifecycleHandlers {
  /** Scrolls whose target this returns true for are ignored (e.g. scrolling inside the popover). */
  ignore: (target: EventTarget | null) => boolean
  onScroll: () => void
  onSettled: () => void
}

/**
 * Observe every scroll on the page (capture phase, any scroll container, user or programmatic)
 * and report when scrolling has settled: when every container that scrolled has fired `scrollend`
 * (where supported), or after a quiet period without `scroll` events. The quiet period is the only
 * signal where `scrollend` is unsupported, and a safety net where an engine skips a `scrollend`
 * or dispatches the viewport's `scrollend` to a different target than its `scroll`.
 */
export function observeScrollLifecycle({ ignore, onScroll, onSettled }: ScrollLifecycleHandlers): () => void {
  const nativeScrollEnd = supportsScrollEnd()
  const quietPeriod = nativeScrollEnd ? SCROLL_SETTLE_SAFETY_MS : SCROLL_SETTLE_FALLBACK_MS
  let quietTimer: number | undefined
  // Several containers can scroll at once (scrollIntoView scrolls every scrollable ancestor).
  const scrolling = new Set<EventTarget>()
  // The viewport may report through window, document or the root element: one key for all of them.
  const key = (target: EventTarget | null): EventTarget | null =>
    !(target instanceof Element) || target === document.documentElement || target === document.scrollingElement
      ? document
      : target
  const settle = () => {
    window.clearTimeout(quietTimer)
    quietTimer = undefined
    scrolling.clear()
    onSettled()
  }
  const handleScroll = (event: Event) => {
    if (ignore(event.target)) return
    onScroll()
    const target = key(event.target)
    if (target) scrolling.add(target)
    window.clearTimeout(quietTimer)
    quietTimer = window.setTimeout(settle, quietPeriod)
  }
  const handleScrollEnd = (event: Event) => {
    if (ignore(event.target)) return
    const target = key(event.target)
    if (target) scrolling.delete(target)
    if (scrolling.size === 0 && quietTimer !== undefined) settle()
  }
  document.addEventListener('scroll', handleScroll, { capture: true, passive: true })
  if (nativeScrollEnd) {
    document.addEventListener('scrollend', handleScrollEnd, { capture: true, passive: true })
    window.addEventListener('scrollend', handleScrollEnd, { passive: true })
  }
  return () => {
    window.clearTimeout(quietTimer)
    document.removeEventListener('scroll', handleScroll, { capture: true })
    if (nativeScrollEnd) {
      document.removeEventListener('scrollend', handleScrollEnd, { capture: true })
      window.removeEventListener('scrollend', handleScrollEnd)
    }
  }
}

const SHEET_GAP = 8
const VISIBLE_EDGE = 12

function canScrollY(element: Element): boolean {
  const overflowY = getComputedStyle(element).overflowY
  return (overflowY === 'auto' || overflowY === 'scroll') && element.scrollHeight > element.clientHeight
}

function scrollElementBy(element: Element, delta: number): number {
  const max = element.scrollHeight - element.clientHeight
  const before = element.scrollTop
  const target = Math.min(Math.max(0, before + delta), Math.max(0, max))
  if (target === before) return 0
  // Instant on purpose: a deterministic one-shot reveal cannot race other smooth scrolls.
  if (typeof element.scrollTo === 'function') element.scrollTo({ top: target, behavior: 'instant' })
  else element.scrollTop = target
  return element.scrollTop - before
}

/**
 * Scroll the anchor's scroll containers (innermost first, then the page) by `delta` px.
 * A container only scrolls as far as keeps the band [anchor.top - above, anchor.bottom + below]
 * inside its own visible box; the rest is passed on to the next container out.
 */
function scrollAncestorsBy(anchor: Element, delta: number, above: number, below: number) {
  let remaining = delta
  for (let element = anchor.parentElement; element && Math.abs(remaining) >= 1; element = element.parentElement) {
    if (element === document.body || element === document.documentElement) break
    if (!canScrollY(element)) continue
    const box = element.getBoundingClientRect()
    const word = anchor.getBoundingClientRect()
    const step = remaining > 0
      ? Math.min(remaining, Math.max(0, word.top - above - box.top))
      : Math.max(remaining, Math.min(0, word.bottom + below - box.bottom))
    remaining -= scrollElementBy(element, step)
  }
  const page = document.scrollingElement
  if (page && Math.abs(remaining) >= 1) remaining -= scrollElementBy(page, remaining)
}

export type SheetRevealResult = 'visible' | 'scrolled' | 'fallback'

/**
 * Make the tapped word visible above the mobile bottom sheet with the smallest scroll of its own
 * scroll containers: the whole sentence (`context`) when it fits above the sheet, otherwise the word
 * plus one line of context. Does nothing when that is already visible.
 * Returns 'fallback' when the visible area above the sheet cannot hold the word (tiny viewport,
 * or the containers cannot scroll far enough); the sheet then shows the sentence itself.
 */
export function revealAnchorAboveSheet(
  anchor: Element,
  sheetTop: number,
  visible: VisibleViewport,
  context?: Element | null,
): SheetRevealResult {
  const limitTop = visible.top + VISIBLE_EDGE
  const limitBottom = sheetTop - SHEET_GAP
  const initial = anchor.getBoundingClientRect()
  if (initial.width === 0 && initial.height === 0) return 'visible'
  const room = limitBottom - limitTop
  if (room < initial.height) return 'fallback'
  // Target band relative to the word: the sentence box when it fits, else word +/- one line.
  const line = Math.min(initial.height, (room - initial.height) / 2)
  let above = line
  let below = line
  const sentence = context?.getBoundingClientRect()
  if (sentence && sentence.height > 0 && sentence.height <= room &&
      sentence.top <= initial.top && sentence.bottom >= initial.bottom) {
    above = initial.top - sentence.top
    below = sentence.bottom - initial.bottom
  }
  const fits = (rect: DOMRect) => rect.top - above >= limitTop - 0.5 && rect.bottom + below <= limitBottom + 0.5
  if (fits(initial)) return 'visible'
  const delta = initial.bottom + below > limitBottom
    ? initial.bottom + below - limitBottom
    : initial.top - above - limitTop
  scrollAncestorsBy(anchor, delta, above, below)
  const after = anchor.getBoundingClientRect()
  const onScreen = after.top >= limitTop - 0.5 && after.bottom <= limitBottom + 0.5
  return onScreen && isAnchorVisible(anchor, visible) ? 'scrolled' : 'fallback'
}
