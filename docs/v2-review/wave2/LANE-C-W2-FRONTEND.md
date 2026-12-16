# Wave 2 · Lane C · Frontend Reliability — verification and status reconciliation

Date: 2026-12-16. Scope: verification only. No GitHub writes (no push, comment, merge, close or draft change). The checkout at /home/user/language-ai-platform was not switched.
Environment for local runs: cloud sandbox, Node v22.23.5 / npm 10.9.9, Chromium 1243 at /opt/pw-browsers/chromium, @playwright/test 1.58.2, Python 3.12 venv with backend/requirements-core.txt (AI_MODE=mock, personal mode, disposable loopback port, storage inside a scratch worktree). CI uses Node 24.22.3.

## Exact SHAs

| Item | SHA |
|---|---|
| main | `69f5fd48cb995aa35c1bfcc8c5ef20787d9e0232` |
| #110 head (`claude/project-thread-ajlkba`) | `22421d34e2d6018dee8b199e3b7e566335633096` (merge-base with main `5bb2614b`, **44 commits behind**) |
| Scratch merge main + #110 (local only, not pushed) | commit `6762695` (parents 69f5fd4, 22421d3), tree `e6df5ef1c4345f888208a2370ed8472be1e010aa` = `git merge-tree --write-tree` result, **no conflicts** |
| #113 head (`claude/project-thread-j1bdak`) | `96700113e3f35da7af5a327a84c681250c566b4a` (Draft, DO NOT MERGE, behind) |
| Independent review branch | `origin/claude/v2-independent-review` @ `af0a18c2` |

## 1. main baseline @ 69f5fd4

Local (Node 22.23.5, fresh `npm ci`):
- Vitest: **414 passed / 414**, 56 files.
- oxlint: exit 0, no findings.
- `npm run build` (tsc -b + vite build): OK (only the >500 kB chunk warning).
- Browser matrix, chromium-desktop and mobile-chromium (local Chromium): each **11 passed / 1 skipped**, including F1 Speaking 320–1440 px and F4 popover-in-visualViewport.

CI on 69f5fd4: **16/16 check runs success**. Frontend regression (head): 414/414, 56 files, Node 24.22.3. Browser matrix per project (job logs):

| Project | Job | Result | By-design skip |
|---|---|---|---|
| chromium-desktop | 153607827220 | 11 passed / 1 skipped | app-shell.spec.ts:78 touch tap (mobile only) |
| firefox-desktop | 153607829850 | 11 / 1 | app-shell.spec.ts:78 touch tap |
| webkit-desktop | 153607826457 | 11 / 1 | app-shell.spec.ts:78 touch tap |
| mobile-chromium | 153607827268 | 11 / 1 | app-shell.spec.ts:66 window resize (desktop only) |
| mobile-webkit | 153607827103 | 11 / 1 | app-shell.spec.ts:66 window resize |

## 2. #110 status

PR: Draft, open, `mergeable_state: behind`, 9 commits, 27 files. No review threads, no review comments, no formal reviews. Two issue comments, both by the Owner account: the R4 product clarification (2026-12-11 18:44Z) and the implementation note (19:22Z) that ends with "Still open: REAL-MAC / iOS device verification (T6)". The independent review (T6-F1 Low, fixed at 22421d3) lives in #113's report, not on #110.

CI at 22421d3 (run 2026-12-11, base 5bb2614): 16/16 success, including popover repro on all 5 engines. That run predates main's current required set and base, so it is stale for merge purposes.

Scratch merge with main (6762695), re-run locally:
- Vitest **436 / 436**, 59 files; oxlint exit 0; build OK.
- Popover repro chromium: **9 passed / 7 skipped** (mobile-only cases); mobile-chromium: **7 passed / 9 skipped** (desktop-only cases).
- Browser matrix chromium-desktop and mobile-chromium: each **11 passed / 1 skipped** (same by-design skips as main).
- Not run locally: firefox, webkit and mobile-webkit (no engines in the sandbox; must come from CI after an Owner-authorized branch update).

Only one file #110 touches changed on main since its base: `ListeningWorkspace.tsx` (+3/−3 from #114, `wrap-anywhere`/`min-w-0`); it auto-merges.

### Real-device acceptance requirements (from T6-REAL-DEVICE-ACCEPTANCE.md on #113 and the #110 report)

No real-device evidence exists anywhere: no `evidence/t6-real-device/` directory on #110, #113 or main, and no Owner comment with screenshots or versions. Playwright WebKit / mobile-webkit passes count as TESTED, not VERIFIED.

| ID | Requirement | Evidence | Status |
|---|---|---|---|
| Pre | Fresh clone, `git rev-parse HEAD` screenshot equal to the HEAD under test, Safari / iOS version, `'onscrollend' in window` value | none | NOT VERIFIED |
| M1 | Mac Safari: click "harbour", popover does not cover the word, focus on Close | none (Playwright only) | NOT VERIFIED |
| M2 | Auto-follow: popover stays open and follows while the word is visible, closes only after it scrolls out and scrolling stops | none | NOT VERIFIED |
| M3 | Small trackpad scroll keeps the popover attached | none | NOT VERIFIED |
| M4 | Scrolling the word out closes after scrollend, focus back on the word | none | NOT VERIFIED |
| M5 | ~500 px window height: larger side chosen, content scrolls, word uncovered | none | NOT VERIFIED |
| M6 | Narrowing to <640 px switches to a bottom sheet inside the viewport | none | NOT VERIFIED |
| M7 | Esc closes, focus to the word | none | NOT VERIFIED |
| M8 | T6-F1: out-and-back in one gesture never leaves focus on `<body>` | none | NOT VERIFIED |
| I1 | iPhone Safari: tap a visible word, sheet opens, no scroll | none | NOT VERIFIED |
| I2 | Tap a word the sheet would cover: minimal scroll, word (and sentence) above the sheet | none | NOT VERIFIED |
| I3 | Auto-follow paused while the sheet is open, no jump on close, resumes on the next sentence | none | NOT VERIFIED |
| I4 | User scrolling wins over automatic positioning | none | NOT VERIFIED |
| I5 | Toolbar collapse/expand: sheet stays at the visible bottom | none | NOT VERIFIED |
| I6 | Pinch zoom: sheet inside the zoomed visualViewport | none | NOT VERIFIED |
| I7 | Rotation to landscape: word uncovered or safe close | none | NOT VERIFIED |
| I8 | Short landscape viewport: sentence shown inside the sheet | none | NOT VERIFIED |
| I9 | `?longToken=1`: sheet stays on screen | none | NOT VERIFIED |
| I10 | Sheet stays out of the notch / home-indicator safe area | none | NOT VERIFIED |
| Soft keyboard | Real visualViewport keyboard behaviour (covered only by jsdom models) | none | NOT VERIFIED |
| #114 T7-R1 (advisory) | Narrow-screen visual check that ordinary words in Listening are not broken mid-word | none | NOT VERIFIED |

Status: IMPLEMENTED yes · TESTED (CI five engines at 22421d3 on old base; Chromium locally on main merge) · REVIEWED yes (T6, #113 report) · REAL-MAC / REAL-IOS VERIFIED **no** · MERGED no.

## 3. #113 audit summary

#113 is a combined candidate built on main 5bb2614 from #109 `cdda6d9`, #110 `22421d3`, #111 `648ec94`, #112 `e7b4e31`, #114 `c246f03`, plus T6 probes (`e2e/repro/t6-review.repro.spec.ts`) and the reports. CI at `45eb241`: 22/22 success; commits after that are docs only. One issue comment (f557f50 red checks explained: P3 = T6-F1, mobile-webkit = Speaking overflow F1). No review threads or reviews.

Audit in `docs/frontend-reliability/FRONTEND-RELIABILITY-FINAL-INTEGRATION-REPORT.md` (T6 independent reviewer):
- Probes P1 (listener cleanup), P2a/P2b (no-scrollend fallback), P3 (focus over hide/reappear), P4 (no idle render/scroll loop): all pass on applicable engines at 45eb241.
- Findings:
  - **T6-F1** Low, #110: focus fell to `<body>` after a transient hide in Chromium/Firefox. **Fixed in #110 @22421d3**; P3 passes.
  - **T6-F2** Low, #109/#112: running the matrix locally writes synthetic lessons into the app's `backend/storage`; the guard checks only loopback and port. Not blocking; mitigated by a fresh-clone rule. **Still open on main** (matrix config unchanged).
  - **T6-N1** Info: merging #109 without #114 leaves mobile-webkit red. **Moot**: #109, #112 and #114 are all merged and main's mobile-webkit is green.
  - **T7-R1** Info, #114: `wrap-anywhere` might break ordinary words in shrink-to-fit containers. Reviewed as acceptable; narrow-screen visual check advised. **Still advisory**.
- Ready gate: #110 BLOCKED only on real-device acceptance; the others READY.

Superseded by main:
- #109 (merged, head 89f0b08), #111 (merged, 648ec94), #112 (merged, head 70e7fd2), #114 (merged, head dc415e8 → merge 7f6b1d5). The heads that were merged differ from the ones #113 combined, except #111, so #113's 22/22 CI is no longer evidence for anything on main.
- The merge order in §5 is done except step 5 (#110).
- What is still relevant from #113: the T6 review of #110's code at 22421d3, the T6 probe file (not on #110 or main), and the real-device guide. The guide pins SHA 22421d3 and says a HEAD change invalidates evidence.

Independent review branch (`claude/v2-independent-review` docs/v2-review): it records #113 only as the V2-02 link ("接 #110 / #113 — 需要真机证据", 15-UNIFIED-ROADMAP.md), Lane A V2-01 evidence for #114 (real Mac/iPhone NOT VERIFIED, V2-02 scope), and the Wave 2 checkpoint with Lane C read-only. There is no separate audit of #113 there.

## 4. Do the previously reported issues reproduce on latest main?

| Issue | Method on main 69f5fd4 | Result |
|---|---|---|
| Speaking overflow (V2-01 / T5 F1) | Matrix F1 hard assertion, chromium-desktop + mobile-chromium locally; CI all 5 projects | **Does not reproduce** (fixed by #114). |
| F4 long-token popover inside visualViewport | Matrix F4 | Passes on main. |
| Dictionary popover R1 (auto-follow closes the popover), R2/R3 (clamp covers the word), R4 (sheet covers the word), R5/R6 (visualViewport) | #110's repro tests (byte-identical copies of the 7 test/harness files at 22421d3) applied to main code in a scratch worktree, without the fix | **Reproduce.** Vitest repro: 9 failed / 9. Popover repro e2e chromium: 7 failed / 2 passed / 7 skipped. mobile-chromium: 5 failed / 2 passed / 9 skipped. |
| scrollend / clamp (T3/T4) | Same suites | **Reproduce on main** (no fix is merged). |

Caveat: some of the main-side failures assert behaviour #110 adds rather than an original defect. Examples: the `currentVisibleViewport is not a function` TypeError, the T6-F1 focus probe, and the `data-context-fallback` attribute. The core defects R1–R4 still fail with geometric and visibility assertions. No fixes were made.

## 5. Recommended next step for the Owner

1. Authorize an update of #110 onto current main (merge main into `claude/project-thread-ajlkba`). The merge is clean (tree e6df5ef). CI then gives the five required checks, the 5-project browser matrix and the 5-engine popover repro on the new HEAD. Do this before real-device testing, because the guide invalidates evidence on any HEAD change.
2. On the new #110 HEAD, run T6-REAL-DEVICE-ACCEPTANCE.md with the SHA replaced: Mac Safari M1–M8 and iPhone Safari I1–I10. Use a fresh clone and the Vite harness only, with no backend and no real data. Record the Safari/iOS version and `'onscrollend' in window`. Also do the T7-R1 narrow-screen glance.
3. Archive the evidence under `docs/frontend-reliability/evidence/t6-real-device/`. Only then mark REAL-MAC / REAL-IOS VERIFIED, and only then decide on merging #110.
4. Optionally port the T6 probe file from #113 into #110 so the review probes stay with the fix. #113 itself stays unmerged and can be closed by the Owner once #110 lands.
5. T6-F2 (matrix storage guard) is a low-priority follow-up, out of scope here.

## Cleanup

The wt-c2-main, wt-c2-110 and wt-c2-repro worktrees were removed. The local uvicorn servers were stopped. The scratch venv `lane-c-venv` was deleted.
