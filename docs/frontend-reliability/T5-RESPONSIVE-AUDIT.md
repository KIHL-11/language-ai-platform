# T5 — Responsive Audit (320–1440px)

Status: **REPORT ONLY**. No product code was changed. Findings below are not fixed here and
do not widen the T3/T4 scope (#110).

| Item | Value |
|---|---|
| Base | `main` 5bb2614 + T2 matrix (#109, `claude/project-thread-cffro1` @ cdda6d9) |
| Audit spec | `e2e/matrix/responsive-audit.spec.ts` (runs on all 5 matrix projects; report-only) |
| Evidence | `docs/frontend-reliability/evidence/t5/` (screenshots, raw JSONL, summary) |
| Local engine | Chromium 1243 headless (`chromium-desktop` resized to 320/360/375/390/414/768/1024/1280/1440 × 800, `mobile-chromium` = Pixel 7 412×839) |
| Other engines | Firefox, WebKit, mobile-webkit + CI Chromium: CI run 48853532833 (see Engines) |
| Data | Disposable personal-mode app, `AI_MODE=mock`, synthetic lessons only (see below) |

Status labels: IMPLEMENTED (audit spec) · TESTED (local Chromium + Pixel 7; CI all 5 projects) · not REVIEWED ·
not MERGED · not REAL-MAC VERIFIED.

## Method

The spec seeds two synthetic lessons through the public API of the throwaway app:

- **plain** — ordinary sentences (control);
- **long-token** — a German compound (`Donaudampfschifffahrtsgesellschaftskapitän`) and a long
  URL, i.e. what real German subtitles and pasted transcripts contain.

It also saves every Study candidate so Words & Chunks and Daily Review show real cards.
For 13 views × 9 widths it records: document overflow, the *outermost* overflowing element
(where the width is introduced), inner scroll containers, clipped content, fixed/sticky
chrome, header height, interactive targets under 24px (WCAG 2.5.8) and 44px (HIG), and form
fields under 16px font (iOS focus zoom). It also opens the dictionary popover at each
width and checks it against `visualViewport`.

## Findings

Severity is for a learner on a phone. "Plain" means the finding occurs with ordinary text.

| # | Sev | Page | Finding | Widths (overflow px) | Plain? |
|---|---|---|---|---|---|
| F1 | **Medium** | Speaking (setup) | Form `<select>`s set the column width; the page scrolls sideways | 320: 60 · 360: 20 · 375: 5 (no study items); with long target chunks 320: 273 … 414: 179; Pixel 7: 181; CI mobile-webkit: 407 > 393 | yes |
| F2 | **Medium** | Shadowing workspace | Long tokens widen the Reference / Result sections and the sentence list | 320: 277 · 360: 237 · 375: 222 · 390: 207 · 414: 183; Pixel 7: 186 | no |
| F3 | **Medium** | Listening workspace | Long tokens widen the current-sentence text and Words & Chunks list | 320: 145 · 360: 105 · 375: 90 · 390: 75 · 414: 51; Pixel 7: 53 | no |
| F4 | **Medium** | Listening → dictionary popover (mobile) | F3's overflow inflates the layout viewport, so the popover is placed below the visible screen | Pixel 7: popover top 804 / bottom 935 vs visualViewport height 839 | no |
| F5 | Low | Today | Language filter buttons do not wrap | 320: 11 | yes |
| F6 | Low | All pages (header) | Primary nav wraps to 4–5 rows: header 353px at 320 (44% of an 800px screen), 305 @360, 257 @375/390, 209 @414, 113 @≥768 | – | yes |
| F7 | Low | Listening, Shadowing, Speaking | Touch targets under 24px (see below) | all widths | yes |
| F8 | Low (iOS only, unverified) | Learn | Two `<select>`s use 14px font → iOS Safari zooms on focus | all widths | yes |

No horizontal overflow at any width from 320 to 1440 in: Learn, Listening home, Shadowing home,
Daily Review (summary and review session), My Library, Words & Chunks; Today from 360;
Speaking from 390 only when there are no long target chunks. Nothing overflows at ≥768.

### F1 Speaking setup — root cause

`SpeakingPage.tsx:223-228`: the setup `<section className="grid … sm:grid-cols-2">` holds
`<label>Text<select>…</select></label>` items. Below `sm` the single track is `1fr`
(= `minmax(auto, 1fr)`), so a grid item's min-content width wins. The Provider `<select>`'s
min-content width is its longest option, "OpenAI Realtime — optional paid provider" (336px),
and nothing constrains the select (`w-full` / `max-w-full` / `min-w-0`). Every label in the
grid becomes 336px. With saved target chunks, `SpeakingPage.tsx:232` (Target preview
`<li><label>`) adds unwrapped chunk text (549px with the URL sample). This is the same overflow
the T2 matrix reported on `mobile-webkit` (page width 407 > viewport 393).
Evidence: `evidence/t5/speaking-320.png`.

### F2 Shadowing workspace — root cause

`ShadowingWorkspace.tsx:151`: `grid gap-6 lg:grid-cols-[1fr_1fr]` — below `lg` the implicit
track is `minmax(auto, 1fr)` and the sections have no `min-w-0`, so one unbreakable word sets
the section width (469px). The sentence list `ShadowingWorkspace.tsx:210`
(`grid sm:grid-cols-2`, button text) has the same pattern (li 577px with the URL).
No `overflow-wrap` is applied to transcript text anywhere in the workspace.
Evidence: `evidence/t5/shadowing-long-token-390.png`.

### F3 Listening workspace — root cause

`ListeningWorkspace.tsx:363-364` already uses `minmax(0, …)` and `min-w-0`, so the grid is
correct. The overflow comes from the text itself: the current sentence
(`ListeningWorkspace.tsx:395`, `text-xl`) and the Words & Chunks list items render
`ClickableText` tokens as inline `<button>`s with no `overflow-wrap: anywhere` /
`break-words`, so a 46-character compound is 429px wide. The transcript `<ol>`
(`max-h-[75vh] overflow-y-auto`) contains its own overflow but becomes a horizontal scroller
too (scrollWidth 501 > clientWidth 288 at 320).
Evidence: `evidence/t5/listening-long-token-390.png`.

### F4 Popover below the screen on mobile (interaction with #110)

On Pixel 7 with F3's overflow, Chromium widens the layout viewport to fit the page:
`innerWidth × innerHeight` = 466 × 949 while `visualViewport` = 412 × 839. The popover is
positioned and height-limited with `window.innerWidth/innerHeight`
(`DictionaryPanel.tsx:68, 136`), so it lands at top 804 / bottom 935 — almost entirely below
the visible area, and over the anchor word. The visualViewport handling is already in the
T4 scope of #110; T5 only adds that **removing F3's overflow removes this trigger**, and that
#110's regression tests should include a long-token sentence on a mobile project.
Evidence: `evidence/t5/mobile-chromium-popover-below-viewport.png`.

Separately, while the Listening workspace's smooth auto-follow scroll is still running, a
click on a word opens and then immediately closes the popover. That is the T1 bug (#110);
the audit waits for scroll to settle before opening the popover so it does not re-measure it.

### F5 Today filter

`TodayPage.tsx:69`: `flex gap-2` without `flex-wrap`; "All languages / English / German"
needs 331px. Evidence: `evidence/t5/today-320.png`.

### F6 Header height

`App.tsx:72`: 8 nav buttons in `flex flex-wrap justify-end` next to the brand. Not sticky, so
it scrolls away, but every page opens with 26–44% of a phone screen taken by navigation.
Evidence: `evidence/t5/header-nav-320.png`. Design decision, not a bug.

### F7 Touch targets under 24px (WCAG 2.5.8)

Inline dictionary words (`Look up …`, e.g. "of" 16–20 × 24–28) are inline text, which 2.5.8
exempts. Not exempt:

- Listening: "Back to Listening" 116×20, "Practice Sync Shadowing" 172×20, transcript seek
  timestamps ("0:00") 27×16.
- Shadowing: "Back to Shadowing" 129×20.
- Speaking: the five setup `<select>`s are 22px high; checkbox 13×13.

Header nav buttons are 40px high (below the 44px HIG target, above 24px).

### F8 iOS focus zoom (needs a real device)

`LessonGenerator` has two `<select>`s at 14px. iOS Safari zooms the page when a field under
16px gets focus. Playwright WebKit does not reproduce this; it needs REAL-MAC / iPhone
verification in T6.

## Scroll containers

Only one inner scroll container exists on the audited pages: the Listening transcript
`<ol>` (`max-h-[75vh] overflow-y-auto`). No nested scroll traps were found elsewhere. It has
no `overscroll-behavior`, so scrolling past its end chains to the page (informational; this
also produces the document scroll events the T1 popover bug reacts to). The dictionary
popover is the only fixed element; there is no sticky chrome.

## Engines

CI run [48853532833](https://github.com/KIHL-11/language-ai-platform/actions/runs/48853532833)
on 2719832 (ubuntu-24.04; Linux fonts, so pixel values differ from the local run). Raw data:
`evidence/t5/ci-run-48853532833-audit.jsonl`, summary `…-summary.txt`. Document overflow in px:

| Project | F1 Speaking | F2 Shadowing (long) | F3 Listening (long) | F4 popover vs visualViewport | F5 Today @320 |
|---|---|---|---|---|---|
| chromium-desktop | 320–414: 225 → 131 | 320–414: 229 → 135 | 320–414: 110 → 16 | inside | 2 |
| firefox-desktop | 320–390: 81 → 11 | 320–414: 186 → 92 | 320–414: 177 → 83 | inside | 23 |
| webkit-desktop | 320–414: 307 → 213 | 320–414: 311 → 217 | 320–414: 177 → 83 | inside | 23 |
| mobile-chromium (Pixel 7, 412) | 133 | 137 | 19 | **below screen** (bottom 864 > 839) | – |
| mobile-webkit (iPhone 15, 393) | 234 | 238 | 104 | inside (bottom 647) | – |

- F1, F2, F3 reproduce on **all five projects**; nothing overflows at ≥ 768 on any engine.
- F4 reproduces only on mobile-chromium: Chromium enlarges the layout viewport to fit the
  overflowing page, Playwright WebKit does not. Real iOS Safari behaviour needs a device (T6).
- The T5 audit tests passed on all 5 projects (report-only). The `mobile-webkit` job is red
  only because of the existing `app-shell.spec.ts` overflow smoke from #109, which fails on
  Speaking — that is F1, not a regression from this PR.

Playwright WebKit is not Safari. Nothing here is REAL-MAC VERIFIED.

## Suggested follow-up (not done here; needs Owner go-ahead)

One small, root-cause fix task, separate from #110:

1. Transcript text: `overflow-wrap: anywhere` on `ClickableText` containers (fixes F2, F3,
   and removes F4's trigger).
2. Grid items: `min-w-0` on ShadowingWorkspace sections / sentence list items and on the
   Speaking setup labels, `w-full max-w-full` on the Speaking selects (F1, F2).
3. `flex-wrap` on the Today filter (F5).
4. Then promote the document-overflow measurements in this spec to hard assertions.

F6–F8 are design/accessibility choices for the Owner.

## Reproduce

```bash
npm --prefix frontend ci && npm --prefix frontend run build
cd backend && AI_MODE=mock LANGUAGE_AI_DEPLOYMENT_MODE=personal python -m uvicorn app:app --host 127.0.0.1 --port 8765 &
cd e2e && npm ci
E2E_MATRIX_DISPOSABLE=yes E2E_MATRIX_BASE_URL=http://127.0.0.1:8765/ \
  npx playwright test --config playwright.matrix.config.ts matrix/responsive-audit.spec.ts --project=chromium-desktop
python3 docs/frontend-reliability/evidence/t5/summarize.py <file with the [t5-audit] JSON lines, prefix removed>
```
