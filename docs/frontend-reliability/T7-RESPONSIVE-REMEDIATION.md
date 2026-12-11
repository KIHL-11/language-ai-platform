# T7 — Responsive Layout Remediation (F1, F2, F3, F5; F4 joint with #110)

| Item | Value |
|---|---|
| Branch | `claude/project-thread-nhe8mn` |
| Base | #112 `claude/project-thread-3vq41f` @ e7b4e31 (which contains #109 @ cdda6d9) on main 5bb2614 |
| Scope | T5 findings F1, F2, F3, F5; F4 accepted jointly with #110. F6–F8 not touched (deferred by Owner). |
| Regression spec | `e2e/matrix/responsive-layout.spec.ts` (hard assertions, all 5 matrix projects, non-required workflow) |
| Evidence | `docs/frontend-reliability/evidence/t7/` |

Status: IMPLEMENTED · TESTED (local Chromium desktop + Pixel 7; five-engine CI: see PR) · not REVIEWED (T6) · not MERGED · not REAL-MAC VERIFIED.

## Dependency / merge order

This branch is stacked on #112 → #109. Merge order: #109 → #112 → T7 (this PR) → #110, or
merge T7 into the T6 combined candidate (#113). The only file shared with #110 is
`frontend/src/pages/ListeningWorkspace.tsx`; the hunks are disjoint and `git merge` of #110
(5616d97) into this branch is clean (verified locally).

## Root causes and fixes

| # | Root cause (from T5) | Fix | File |
|---|---|---|---|
| F1 | Setup grid below `sm` has one `minmax(auto,1fr)` track; the Provider `<select>`'s min-content (longest option) sets the column; target chunk text does not wrap | Labels `min-w-0`; selects/input `block w-full`; target `<li>` `wrap-anywhere` | `SpeakingPage.tsx` |
| F2 | Grid sections / sentence list items lack `min-w-0`; no `overflow-wrap` on transcript text | Sections and list items `min-w-0`; sections and sentence buttons `wrap-anywhere` | `ShadowingWorkspace.tsx` |
| F3 | `ClickableText` tokens are inline-block `<button>`s; an unbreakable word sets min-content; transcript `<ol>` turns into a horizontal scroller | `ClickableText` root `wrap-anywhere`, word buttons `text-start`; current-sentence box, transcript `<ol>` and candidate text `wrap-anywhere`; candidate text `min-w-0`, Save/Saved `shrink-0` | `ClickableText.tsx`, `ListeningWorkspace.tsx` |
| F5 | Filter row `flex` without wrap | `flex-wrap` | `TodayPage.tsx` |
| F4 | F3's overflow inflates Chromium's layout viewport (innerWidth 465 > visualViewport 412) so the popover is positioned below the screen | Trigger removed by F3; positioning against `visualViewport` is #110's fix. Verified both alone and combined. | — |

Why `overflow-wrap: anywhere` and not `break-word`: only `anywhere` lowers the min-content
width that grid/flex items and inline-block buttons size from. It breaks a word only when the
word cannot fit on a line by itself; ordinary text still wraps at spaces. No `overflow: hidden`,
no timers, no global CSS — the spec asserts `overflow-x: visible` on `html`, `body`, `#root`
and `main`.

## Evidence

Before (e7b4e31, new spec, Chromium 1243): 9 failed / 3 passed —
`evidence/t7/before-5d4771a-parent-e7b4e31-chromium.txt`. Examples: Speaking @320 document
593 > 320; Shadowing long @390 597 > 390; Listening long @390 465 > 390 plus transcript
horizontal scroller; Today @320 331 > 320; Pixel 7 popover top 804 / bottom 935 vs
visualViewport 839, innerWidth 465.

After (this branch, Chromium desktop + Pixel 7, whole `e2e/matrix`): 22 passed, 2 skipped
(device-only tests by design) — `evidence/t7/after-local-chromium.txt`. Screenshots:
`evidence/t7/after-*.png` (compare `evidence/t5/*`).

A first version applied `wrap-anywhere` to the whole Words & Chunks section, which broke
"Saved" one letter per line next to a long chunk (seen in the screenshot review). Fixed in
e8cdedf and guarded by a new single-line assertion that fails on the earlier version.

## Tests (local, cloud sandbox)

| Check | Result |
|---|---|
| Frontend vitest (this branch) | 56 files, 414 tests passed |
| Frontend vitest (this branch + #110 merged) | 59 files, 436 tests passed (at 5d4771a) |
| oxlint | 0 errors |
| `npm run build` (tsc + vite) | pass |
| Matrix chromium-desktop + mobile-chromium (this branch) | 22 passed, 2 skipped |
| Matrix chromium-desktop + mobile-chromium (this branch + #110) | 22 passed, 2 skipped (at 5d4771a) |
| #110 popover repro, chromium + mobile-chromium (combined) | 15 passed, 15 skipped (project-specific by design) |
| Firefox / WebKit / mobile-webkit | sandbox cannot download these engines → CI only (see PR) |

## Risks / not done

- Speaking live/detail views (target list, transcript) have the same unwrapped-text pattern
  but need a live provider session to render; outside F1's setup scope, not changed.
- "Auto-follow ON" button text wraps inside its fixed-height box at ≤ 390px: pre-existing
  (visible in T5 evidence), not an overflow, left for F6/F7 design work.
- Real iOS Safari / Mac Safari behaviour needs REAL-MAC VERIFIED (T6).
