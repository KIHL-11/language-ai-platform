# T3/T4 + R4 — Scrollend, Layout Clamp and Mobile Sheet fix (IMPLEMENTATION-REPORT)

Branch `claude/project-thread-ajlkba` · Draft PR #110 · base `main` 5bb2614 · repro `9d66a3e` · fix `c2fcbc3` → `7ff8b92` → `0327d29` → `814e1d5`.
Repro and before-fix evidence: [T1-POPOVER-REPRO.md](T1-POPOVER-REPRO.md).

## Defined behaviour

| Situation | Behaviour |
|---|---|
| Any scroll (user or programmatic, e.g. Listening auto-follow) while the word stays visible | Popover stays open and follows its word (repositioned once per frame). |
| Scroll moves the word out of view | Popover is hidden while scrolling; when scrolling settles it closes and focus returns to the word (`preventScroll`). |
| Scroll end detection | `scrollend` (feature-detected) once every container that scrolled has ended (window/document/root treated as one viewport); 400 ms quiet-period safety net; where `scrollend` is unsupported, 150 ms quiet period. |
| Viewport resize (rotation, keyboard, window) | Treated like scrolling: hide while the word is out of view, decide 150 ms after resizing stops. |
| Resize / rotation / keyboard leaves the word out of view | Closes safely, focus returns to the word. |
| Desktop placement | Side with more room; `max-height` limited to that side's room (content scrolls) — never slides over the word. |
| Visible area | `window.visualViewport` (soft keyboard, pinch-zoom, toolbars; offsets clamped into the layout viewport) for placement, sheet pinning and visibility. Covers T5 finding F4 (long token widening the layout viewport). |
| Mobile (≤ 640px) | Always a bottom sheet (≤ 60% of the visible height, pinned above the keyboard, `env(safe-area-inset-*)`). |
| Mobile sheet would cover the word (R4, Owner decision 2026-12-11) | Minimal instant scroll of the word's own scroll containers (innermost first, then page) so the whole sentence (when it fits; else word ± one line) sits above the sheet. A container never scrolls the word outside its own visible box; the remainder goes to the page. |
| Word already visible | No scroll. |
| User scrolls (wheel / touchmove / scroll keys) | User wins: no further automatic reveal until the viewport geometry changes (rotation, keyboard, resize). |
| Auto-follow vs sheet | While the sheet is open, Listening auto-follow pauses. Closing adds no scroll jump; auto-follow resumes on the next sentence change. Playback, position, progress and SRS are untouched. Desktop popover keeps auto-follow. |
| Tiny viewport (word and sheet cannot both fit) | The sheet shows the source sentence with the word highlighted (`data-context-fallback`). |
| Word scrolls out and back within one scroll (T6-F1) | Popover reappears; if focus was inside it before hiding and the browser moved it to `<body>`, focus returns to the Close button (`preventScroll`). |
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

## Results

Local (authoring sandbox: Linux, Node 22, Playwright 1.58.2, Chromium only) at `814e1d5`:
Vitest **435 / 435** (59 files) · oxlint clean · `npm run build` OK (harness not in `dist`) ·
E2E Chromium 8/8 + Mobile Chromium 7/7.

CI at `814e1d5` (GitHub Actions, ubuntu-24.04):

| Check | Result |
|---|---|
| 5 required checks (Browser E2E gate, Backup/restore drill, Backend+tenant (merge), Frontend regression (merge), collection) | all success |
| Popover repro — chromium | success (8 passed) |
| Popover repro — firefox | success (8 passed) |
| Popover repro — webkit | success (8 passed) |
| Popover repro — mobile-chromium | success (7 passed) |
| Popover repro — mobile-webkit | success (7 passed) |

Before-fix control (same spec against main's product code, local Chromium + Mobile Chromium): 10 failed,
4 passed (guards that also hold on main: scroll-out closes, breakpoint crossing, already-visible no-scroll,
rotation).

Cross-engine issues found and fixed during CI: Firefox did not close after the word scrolled out of view
(viewport `scrollend` target mismatch → keyed viewport targets + safety net); Mobile WebKit closed the sheet
after the reveal because the transcript list had scrolled the word above its own visible top (→ per-container cap).

The desktop auto-follow test is skipped on mobile projects (the sheet pauses auto-follow by design); the
R4 auto-follow test covers mobile.

After-fix screenshots: [`evidence/t3t4-after/`](evidence/t3t4-after/).

## Risks / open items

- Playwright WebKit is not Safari: iOS/macOS Safari behaviour (scrollend, visualViewport with a real keyboard, safe areas) still needs **REAL-MAC / iOS VERIFIED** (T6).
- `visualViewport` keyboard behaviour is covered by jsdom models only; needs **REAL-MAC / iOS VERIFIED** (T6).
- Space is also the Listening play/pause shortcut; pressing it counts as user scrolling and only disables the automatic reveal (harmless).

## Status

IMPLEMENTED: yes · TESTED: Chromium, Firefox, WebKit, Mobile Chromium, Mobile WebKit (CI) · REVIEWED: no (T6) · MERGED: no · REAL-MAC VERIFIED: no.
