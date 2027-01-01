// T1 reproduction tests (Frontend Reliability, Layout-Clamp and Scrollend Remediation).
// These encode the EXPECTED behaviour and are intentionally RED on main 5bb2614.
// They must not be weakened to pass; the T3/T4 fix branch is expected to turn them green.
import { describe, expect, it } from 'vitest'

import { calculateDictionaryPopoverPosition, currentVisibleViewport } from './popoverPosition'

interface Rect { top: number; bottom: number; left: number; right: number }

function popoverRect(
  anchor: Rect,
  popoverHeight: number,
  viewportWidth: number,
  viewportHeight: number,
): Rect & { placement: string } {
  const { placement, style } = calculateDictionaryPopoverPosition(anchor, popoverHeight, viewportWidth, viewportHeight)
  const maxHeight = Number(style.maxHeight)
  const height = Math.min(popoverHeight, maxHeight)
  const top = Number(style.top)
  const left = Number(style.left)
  return { placement, top, bottom: top + height, left, right: left + Number(style.width) }
}

function overlapsVertically(a: Rect, b: Rect) {
  return a.top < b.bottom && b.top < a.bottom
}

describe('T1 repro: dictionary popover layout clamp', () => {
  // Desktop-width viewport (> 640px narrow breakpoint), short height (e.g. laptop with
  // devtools / browser chrome, or landscape tablet). Anchor word sits slightly below the middle.
  const viewportWidth = 1024
  const viewportHeight = 500

  it('does not cover the clicked word when clamped in "below" placement', () => {
    const anchor = { top: 230, bottom: 254, left: 400, right: 460 }
    const rect = popoverRect(anchor, 420, viewportWidth, viewportHeight)
    expect(rect.placement).toBe('below')
    // main: top = min(262, 500 - 420 - 12) = 68 -> popover spans 68..488 over the word at 230..254
    expect(overlapsVertically(rect, anchor)).toBe(false)
  })

  it('does not cover the clicked word when clamped in "above" placement', () => {
    const anchor = { top: 300, bottom: 324, left: 400, right: 460 }
    const rect = popoverRect(anchor, 420, viewportWidth, viewportHeight)
    expect(rect.placement).toBe('above')
    // main: top = max(12, 300 - 8 - 420) = 12 -> popover spans 12..432 over the word at 300..324
    expect(overlapsVertically(rect, anchor)).toBe(false)
  })

  it('keeps the anchor visible across a resize sweep of short desktop viewports', () => {
    const covered: string[] = []
    for (let height = 360; height <= 900; height += 20) {
      for (const ratio of [0.3, 0.45, 0.55, 0.7]) {
        const top = Math.round(height * ratio)
        const anchor = { top, bottom: top + 24, left: 300, right: 360 }
        const rect = popoverRect(anchor, 420, viewportWidth, height)
        const insideViewport = rect.top >= 0 && rect.bottom <= height
        if (overlapsVertically(rect, anchor) || !insideViewport) covered.push(`${viewportWidth}x${height}@${top}`)
      }
    }
    expect(covered).toEqual([])
  })
})

describe('currentVisibleViewport', () => {
  it('clamps visual-viewport offsets into the layout viewport', () => {
    const original = Object.getOwnPropertyDescriptor(window, 'visualViewport')
    Object.defineProperty(window, 'visualViewport', {
      configurable: true,
      value: { offsetTop: 987, offsetLeft: -5, width: window.innerWidth, height: window.innerHeight - 100 },
    })
    try {
      expect(currentVisibleViewport()).toEqual({
        top: 100, left: 0, width: window.innerWidth, height: window.innerHeight - 100,
      })
    } finally {
      if (original) Object.defineProperty(window, 'visualViewport', original)
      else delete (window as unknown as Record<string, unknown>).visualViewport
    }
  })
})
