# T1 — Dictionary Popover reproduction (before fix)

Baseline: `main` @ `5bb2614b1b92d42dbccd9c25d3066154dc84b820`. Scope: failing tests + evidence only.
All tests below encode the **expected** behaviour and are **red on main by design**.

## How to run

```bash
# Unit / component (jsdom)
cd frontend && npx vitest run src/dictionary/popoverPosition.repro.test.ts src/components/DictionaryPanel.repro.test.tsx

# Real browsers (local Vite harness, no backend / account / learning data)
cd e2e && npm ci && npx playwright install chromium firefox webkit
cd repro && npx playwright test -c playwright.repro.config.ts            # all 5 projects
# sandbox without browser downloads: PW_CHROMIUM_EXECUTABLE=/path/to/chromium ... --project=chromium --project=mobile-chromium
```

Harness: `frontend/harness/popover-repro.html` mounts the real `ListeningWorkspace` + `DictionaryPanel`
with a fake media clock (`window.__repro.setTime`) and an in-page fetch stub. It is not referenced by
`index.html`, so `vite build` does not ship it. CI: `.github/workflows/frontend-popover-repro.yml`
(non-required, one job per project, uploads screenshots/traces).

## Results on main 5bb2614 (this sandbox: Linux, Playwright 1.58.2, Chromium only)

| # | Defect | Test | Chromium | Mobile Chromium (Pixel 7) | Firefox / WebKit / Mobile WebKit |
|---|---|---|---|---|---|
| R1 | Auto-follow `scrollIntoView({behavior:'smooth'})` closes an open popover whose word is **still visible** | `auto-follow programmatic scroll` (e2e) + jsdom `keeps a transcript-word popover open…` | FAIL (reproduced) | FAIL (reproduced) | CI workflow (not runnable here: browser download hosts blocked) |
| R2 | Clamp makes the popover **cover the clicked word** (desktop, short viewport) | e2e `1024x500`, `1280x560`; unit `below`/`above`/resize sweep (79 of 112 sweep cases covered or out of view) | FAIL (reproduced) | n/a | CI workflow |
| R3 | Window height shrink → popover re-clamped **over** the word | e2e `shrinking the window height…` | FAIL (reproduced) | n/a | CI workflow |
| R4 | Mobile bottom sheet covers the tapped word in the lower half of the screen | e2e `mobile bottom sheet` | n/a | FAIL (reproduced) — confirmed UX defect (Owner, 2026-12-11) | CI workflow |
| R5 | Sheet ignores `visualViewport` (soft keyboard) — bottom edge at 832px in a 400px visible area | jsdom `keeps the narrow bottom sheet above an open soft keyboard` | FAIL (jsdom model) | — | needs REAL-MAC / iOS device |
| R6 | Panel does not react to `visualViewport` `resize` (only `window.resize`) | jsdom `repositions when only the visual viewport resizes` | FAIL (jsdom model) | — | needs device |
| OK | Crossing the 640px breakpoint while open → sheet, inside viewport, no horizontal overflow, and back | e2e `crossing the narrow breakpoint…` | PASS | n/a | CI workflow |

Root-cause confirmation for R1 (control experiment): the jsdom test passes when the stubbed
`scrollIntoView` emits **no** `scroll` event and fails when it emits one, so the close is caused solely by
`DictionaryPanel`'s capture-phase `document` `scroll` listener (`closeFromScroll`). The e2e test asserts as
preconditions that the transcript `<ol>` actually scrolled, that a `scroll` event fired on it, and that the
clicked word is still inside the transcript box and viewport before asserting the popover is open.

Root cause for R2/R3: `calculateDictionaryPopoverPosition` clamps `top` into the viewport
(`min(anchor.bottom+8, vh-h-12)` / `max(12, anchor.top-8-h)`) instead of limiting the popover's height to
the room on the chosen side, so whenever neither side fits the full height the popover slides over the anchor.

Geometry captured (Chromium): 1024x500 — anchor y=230..254, panel y=29..488 (placement `below`);
Pixel 7 — anchor y=486..510, sheet y=368..827.

Evidence screenshots: [`evidence/t1-before/`](evidence/t1-before/)

- `autofollow-chromium-1-open.png` → `autofollow-chromium-2-closed.png`: popover open on sentence 2, playback advances to sentence 5, transcript auto-scrolls, the word stays visible, the popover is gone.
- `clamp-1024x500-chromium.png`: popover covers the clicked “harbour” in sentence 3.
- `resize-1280x520-chromium.png`, `sheet-pixel7.png`.

## Additional observations (not asserted, for T3/T4)

- Words in the "current sentence" card are re-rendered when the sentence changes, so a popover anchored there
  closes via the `!anchor.isConnected` path (independent of scroll). Likely acceptable; listed for review.
- `MutationObserver(document.body, { subtree: true })` recomputes position on every DOM change (the 200ms
  playback clock re-renders), a performance/jitter risk.

## Status

IMPLEMENTED: see [T3-T4-IMPLEMENTATION-REPORT.md](T3-T4-IMPLEMENTATION-REPORT.md) (fix commits on the same branch). R4 confirmed as a UX defect by the Owner on 2026-12-11.
REVIEWED: no · MERGED: no · REAL-MAC VERIFIED: no.
