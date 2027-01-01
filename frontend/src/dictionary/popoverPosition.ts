import type { CSSProperties } from 'react'


const POPOVER_WIDTH = 340
const VIEWPORT_EDGE = 12
const ANCHOR_GAP = 8
const NARROW_VIEWPORT = 640
const BOTTOM_SHEET_MAX_WIDTH = 360
// Before the panel has been measured, assume a typical rendered height.
const ESTIMATED_HEIGHT = 420
// Below this the panel is not usable; only reachable in degenerate (< ~250px tall) viewports.
const MIN_USABLE_HEIGHT = 96
// The mobile sheet takes at most this share of the visible height, leaving the rest for the word.
const SHEET_MAX_SHARE = 0.6
const MIN_SHEET_HEIGHT = 120

export interface DictionaryPopoverPosition {
  placement: 'above' | 'below' | 'sheet'
  style: CSSProperties
}

/**
 * The visible part of the page, in layout-viewport (position: fixed) coordinates.
 * On mobile this is `window.visualViewport` (soft keyboard, pinch-zoom, Safari toolbars);
 * without it, it is the whole layout viewport.
 */
export interface VisibleViewport {
  top: number
  left: number
  width: number
  height: number
}

type AnchorRect = Pick<DOMRect, 'top' | 'right' | 'bottom' | 'left'>

/**
 * Place the dictionary popover next to its anchor word without ever covering it.
 *
 * The popover is placed on the side with more room and its max-height is limited to that
 * room (its content scrolls), instead of sliding it back over the anchor to keep it on screen.
 */
export function calculateDictionaryPopoverPosition(
  anchor: AnchorRect,
  popoverHeight: number,
  viewportWidth: number,
  viewportHeight: number,
  visible: VisibleViewport = { top: 0, left: 0, width: viewportWidth, height: viewportHeight },
): DictionaryPopoverPosition {
  const visibleTop = visible.top
  const visibleBottom = visible.top + visible.height
  const visibleLeft = visible.left
  const visibleRight = visible.left + visible.width
  const roomBelow = visibleBottom - anchor.bottom - ANCHOR_GAP - VIEWPORT_EDGE
  const roomAbove = anchor.top - visibleTop - ANCHOR_GAP - VIEWPORT_EDGE
  const wanted = Math.min(popoverHeight || ESTIMATED_HEIGHT, visible.height - VIEWPORT_EDGE * 2)

  if (viewportWidth <= NARROW_VIEWPORT) {
    // Mobile: always a bottom sheet, pinned to the bottom of the *visible* viewport (above the soft
    // keyboard) and inside the safe area. It keeps the upper part of the screen free so the
    // tapped word can be revealed above it (see revealAnchorAboveSheet).
    const horizontalInset = Math.max(VIEWPORT_EDGE, (visible.width - BOTTOM_SHEET_MAX_WIDTH) / 2)
    const maxHeight = Math.min(
      visible.height - VIEWPORT_EDGE * 2,
      Math.max(MIN_SHEET_HEIGHT, Math.round(visible.height * SHEET_MAX_SHARE)),
    )
    return {
      placement: 'sheet',
      style: {
        position: 'fixed',
        left: visibleLeft + horizontalInset,
        right: viewportWidth - visibleRight + horizontalInset,
        bottom: viewportHeight - visibleBottom + VIEWPORT_EDGE,
        maxHeight,
        marginLeft: 'env(safe-area-inset-left, 0px)',
        marginRight: 'env(safe-area-inset-right, 0px)',
        marginBottom: 'env(safe-area-inset-bottom, 0px)',
      },
    }
  }

  const width = Math.min(POPOVER_WIDTH, visible.width - VIEWPORT_EDGE * 2)
  const placement = roomBelow >= wanted || roomBelow >= roomAbove ? 'below' : 'above'
  const maxHeight = Math.max(MIN_USABLE_HEIGHT, placement === 'below' ? roomBelow : roomAbove)
  const height = Math.min(wanted, maxHeight)
  const left = Math.min(
    Math.max(visibleLeft + VIEWPORT_EDGE, anchor.left),
    visibleRight - width - VIEWPORT_EDGE,
  )
  const top = placement === 'below'
    ? anchor.bottom + ANCHOR_GAP
    : anchor.top - ANCHOR_GAP - height
  return {
    placement,
    style: { position: 'fixed', top, left, width, maxHeight },
  }
}

/** The visible viewport in layout coordinates, from `window.visualViewport` when available. */
export function currentVisibleViewport(): VisibleViewport {
  const visual = window.visualViewport
  if (!visual) return { top: 0, left: 0, width: window.innerWidth, height: window.innerHeight }
  // The visual viewport always lies inside the layout viewport. Some engines (seen in mobile
  // WebKit after programmatic page scrolls) transiently report offsets outside that range;
  // clamp them so a visible word is never judged off-screen.
  const clamp = (value: number, max: number) => Math.min(Math.max(0, value), Math.max(0, max))
  return {
    top: clamp(visual.offsetTop, window.innerHeight - visual.height),
    left: clamp(visual.offsetLeft, window.innerWidth - visual.width),
    width: visual.width,
    height: visual.height,
  }
}
