# T3/T4 + R4 — Scrollend, Layout Clamp and Mobile Sheet fix (IMPLEMENTATION-REPORT)

Branch `claude/project-thread-ajlkba` · Draft PR #110 · base `main` 5bb2614 · repro commit `9d66a3e`.
Repro and before-fix evidence: [T1-POPOVER-REPRO.md](T1-POPOVER-REPRO.md).

## Defined behaviour

| Situation | Behaviour |
|---|---|
| Any scroll (user or programmatic, e.g. Listening auto-follow) while the word stays visible | Popover stays open and follows its word (repositioned once per frame). |
| Scroll moves the word out of view | Popover is hidden while scrolling; when scrolling settles it closes and focus returns to the word (`preventScroll`). |
| Scroll end detection | `scrollend` (feature-detected, tracked per scrolling container) — fallback: 150 ms without `scroll` events. |
| Resize / rotation / keyboard leaves the word out of view | Closes safely, focus returns to the word. |
| Desktop placement | Side with more room; `max-height` limited to that side's room (content scrolls) — never slides over the word. |
| Visible area | `window.visualViewport` (soft keyboard, pinch-zoom, toolbars) for placement, sheet pinning and visibility. |
| Mobile (≤ 640px) | Always a bottom sheet (≤ 60% of the visible height, pinned above the keyboard, `env(safe-area-inset-*)`). |
| Mobile sheet would cover the word (R4, Owner decision 2026-12-11) | Minimal instant scroll of the word's own scroll containers (innermost first, then page) so the word + one line of context sit above the sheet. |
| Word already visible | No scroll. |
| User scrolls (wheel / touchmove / scroll keys) | User wins: no further automatic reveal until the viewport geometry changes (rotation, keyboard, resize). |
| Auto-follow vs sheet | While the sheet is open, Listening auto-follow pauses; it catches up when the sheet closes. Playback, position, progress and SRS are untouched. Desktop popover keeps auto-follow. |
| Tiny viewport (word and sheet cannot both fit) | The sheet shows the source sentence with the word highlighted (`data-context-fallback`). |
| Opening on a partly clipped word | Minimal `scrollIntoView({block:'nearest'})` instead of closing. |
| Body `MutationObserver` | Kept for anchor-removal detection but coalesced to one update per animation frame; state is only set when the position changes. |

## Files

- `frontend/src/dictionary/popoverPosition.ts` — clamp rewrite, visible-viewport input, mobile sheet.
- `frontend/src/dictionary/anchorTracking.ts` (new) — `isAnchorVisible`, `observeScrollLifecycle` (scrollend + fallback), `revealAnchorAboveSheet`.
- `frontend/src/components/DictionaryPanel.tsx` — tracking lifecycle, user-scroll priority, sheet reveal, sentence fallback, `onPlacementChange`.
- `frontend/src/pages/ListeningWorkspace.tsx` — pause auto-follow while the sheet is open.
- Tests: `anchorTracking.test.ts` (new), `DictionaryPanel.repro.test.tsx` (+R4, +clipped-open), `DictionaryPanel.test.tsx` (scroll test updated to the defined behaviour, see below), `e2e/repro/dictionary-popover.repro.spec.ts` (+T3 user scroll, +R4 ×6, resize tests).

Changed existing assertion: `DictionaryPanel.test.tsx` "closes safely when scrolling…" asserted the old
close-on-any-scroll behaviour (the R1 defect). It now asserts: scroll with the word visible → repositions,
no close; word scrolled out → hidden, closes on `scrollend`; anchor removal → closes (unchanged).

## Results (authoring sandbox: Linux, Node 22, Playwright 1.58.2, Chromium only)

| Check | Before (main code, same tests) | After |
|---|---|---|
| Vitest | 6 repro tests failed | **429 / 429 passed** (59 files) |
| oxlint | — | clean |
| `npm run build` | — | OK (harness not in `dist`) |
| E2E Chromium desktop (8 tests) | 6 failed / 2 passed | **8 / 8 passed** |
| E2E Mobile Chromium (Pixel 7, 6 tests) | 5 failed / 1 passed | **6 / 6 passed** |
| E2E Firefox / WebKit / Mobile WebKit | — | pending CI (`Frontend popover repro`, non-required) |

Tests that also pass on main (regression guards, not repro): "scrolling the word out of view closes…",
"crossing the narrow breakpoint…", "an already visible word does not scroll anything",
"rotating to landscape…". The desktop auto-follow test is skipped on mobile projects because the sheet
now pauses auto-follow by design; the R4 auto-follow test covers mobile.

After-fix screenshots: [`evidence/t3t4-after/`](evidence/t3t4-after/).

## Risks / open items

- WebKit/Firefox and iOS Safari: `scrollend` arrived late in Safari; fallback path is unit-tested but needs CI + real device.
- `visualViewport` keyboard behaviour is covered by jsdom models only; needs **REAL-MAC / iOS VERIFIED** (T6).
- If an engine never fires `scrollend` for a scroll it started, a hidden popover stays open-but-hidden until the word is visible again or the user closes it (Escape / outside tap).
- Space is also the Listening play/pause shortcut; pressing it counts as user scrolling and only disables the automatic reveal (harmless).

## Status

IMPLEMENTED: yes · TESTED: Chromium + Mobile Chromium (local); Firefox/WebKit pending CI · REVIEWED: no (T6) · MERGED: no · REAL-MAC VERIFIED: no.
