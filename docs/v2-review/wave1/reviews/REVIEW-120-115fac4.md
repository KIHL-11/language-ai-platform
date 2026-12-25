# Independent review — PR #120 (V2-R1 CORE / LOCAL AI / PROVIDERS split), re-review after MINOR fixes and acceptance workflow

| Field | Value |
|---|---|
| PR | KIHL-11/language-ai-platform #120 (Draft, `claude/v2-r1-core-runtime`) |
| HEAD reviewed | `115fac49ac2736b8d61ad7866f2847ccd6e3e207` |
| Base for the net diff | main `af43595280fcb1b1170e9ea14bfd273a32109054` (the PR's current base) |
| New commits since the previous review (2d09453) | 95920ec (merge of main af43595), 073f092, b1c6ab7, 9fbbd39, 160ccea, 115fac4 |
| Reviewer | An independent Claude reviewer. I am not the implementer. |
| Date | 2026-12-16 |
| Verdict | **APPROVE-WITH-NITS** for the code at `115fac4` only. |

This review does not replace the Codex review. Claude's self-review does not count as the Codex review, and the native `security_review` is **null**, not PASS.

### What the verdict covers

- **Code:** all 4 previous MINORs are resolved or properly carried over. I found no BLOCKER and no MAJOR.
- **Required checks:** all 5 required contexts are green on `115fac4`.
- **Acceptance is not complete.** The new non-required acceptance workflow fails honestly on A4: 173 MiB on x86_64 and 163 MiB on aarch64, against a threshold of 160 MiB.
  - An **Owner decision is required** on A4. This review does not recommend relaxing the threshold or the measurement.
  - A7 stays **NOT MEASURED**; only A7-proxy was measured.

### PR HEAD has moved past the reviewed SHA

When I finished, the PR head was `de0bbaa001945f479c365dcddf31bdef9efc0be3`, titled "V2-R1 acceptance: measure A4 on a pip-less CORE venv (Owner decision)". It changes the 2 acceptance files.

- This verdict does **not** extend to `de0bbaa`.
- `de0bbaa` changes the §9.2 A4 build/measurement procedure. It needs its own review, plus written proof that the Owner made that decision (see NOTE-2).

Worktrees: `/tmp/claude-0/s/387629362149/scratchpad/wt-r3b` (test runs) and `/tmp/claude-0/s/387629362149/scratchpad/wt-r3b-mut` (mutations). Both were detached at `115fac4` and removed after the review. Logs, probes and venvs are in `/tmp/claude-0/s/387629362149/scratchpad/r3b-work/`.

## Severity counts

BLOCKER 0 · MAJOR 0 · MINOR 2 (both carried over, disclosed, non-blocking) · NOTE 5

## 1. Net diff vs main af43595: **PASS**

### V2-04 files are untouched

`git diff --stat af43595 115fac4 -- backend/services/limits.py backend/services/document_worker.py backend/tests/test_resource_limits.py docs/` prints nothing. The files are byte-identical to main.

### `backend/app.py` contains only V2-R1 hunks

The hunks are:
- the lazy edge-tts imports and the PEP 562 `__getattr__`;
- the `OptionalDependencyMissing` 503 handler;
- `synth` → `edge_tts_provider.synthesize`;
- the qualified except clauses;
- `except OptionalDependencyMissing: raise` in `/api/extract`;
- the TTS dependency check (`app.py:207-214, 229-230`);
- `require("faster_whisper", …)` (`app.py:500`) and the widened re-raise in `/api/transcribe` (`app.py:537`).

No V2-04 symbol is edited: `RESOURCE_LIMITS`, `ASR_SLOT`, `EXTRACT_DOC_SLOT`, `TTS_CLOUD_LIMITER`, the body-size middleware, `read_upload_capped` and the `/api/segment` / `/api/ipa` caps are all unchanged.

### TTS ordering: no bypass of the rate limit

The check is `synth is _edge_synth and not available("edge_tts")` (`app.py:214`).
- It can only *add* an early 503 when the package is absent.
- With edge-tts installed it is False and the limiter runs exactly as before.
- With a replaced `synth` (tests) it is also False.
- No request input influences it.

Probe `probes/p_tts_bypass.py` (cloud mode, `SlidingWindowLimiter(1)`, real `synth`, provider call faked):

| venv | Request 1 ("one") | Request 2 ("two") | Request 3 ("one" again) | Upstream calls |
|---|---|---|---|---|
| Full (edge-tts installed) | 200 | **429 `tts_rate_limited`** | 200 (cache hit) | `["one"]` |
| Core | 503 `dependency_missing` | 503 `dependency_missing` | 503 `dependency_missing` | `[]` |

In the full venv the limiter is still enforced. In the core venv no quota is spent.

The cache-hit path is unchanged, and the check runs only on a cache miss. In a core install the cache can never be filled anyway.

### ASR slot on the 503 path

- `OptionalDependencyMissing` is raised inside the `try` at `app.py:528-546`, so the existing `finally: ASR_SLOT.release()` (`app.py:548`) still runs.
- The upload cap (`:521`), the slot acquire (`:524`) and the duration check (`:532`) all run before the 503, unchanged.
- The test asserts that the slot is released, and that assertion is meaningful. The default `asr_concurrency` is 1 (`limits.py:46`), and when I removed the release (mutation below) the test failed.

## 2. Disposition of the prior MINORs

| Prior ID | Disposition | Evidence |
|---|---|---|
| MINOR-1: a TTS 503 consumed the rate limit | **RESOLVED** (073f092) | `app.py:229-230` check before the limiter. New test `test_cloud_tts_without_edge_tts_does_not_spend_the_rate_limit`. **Reverting the 2 lines makes it fail** with `assert 429 == 503` in both the full and the core venv. The bypass probe above shows the limiter is still enforced with edge-tts installed. |
| MINOR-2: #106 lock `# via` drift + `paths` filter | **CARRIED** (document-only, as agreed) | The net diff touches no `deploy/` file and no #106 workflow, so #106 is not modified. It remains an integration item for when #106 is next authorised: regenerate the locks and add `backend/requirements-*.txt` to `deploy-validate.yml` `paths:`. |
| MINOR-3: transcribe / ST / Azure returned 500 in a core install | **PARTIALLY RESOLVED** (b1c6ab7); the rest is carried | Details below the table. |
| MINOR-4: the `audit_core_selection.py` set check was vacuous | **RESOLVED** (9fbbd39) | Details below the table. |

**MINOR-3 details.**
- `/api/transcribe` now returns a stable 503 `{"code":"dependency_missing","capability":"transcription.local_whisper",…}`. The test `test_transcribe_without_faster_whisper_returns_dependency_missing` uses a fake `_to_wav16k`, so it needs no ffmpeg.
- **Both reverts fail the test**, each with `assert 500 == 503`:
  - (a) going back to `except HTTPException:`;
  - (b) going back to a plain `from faster_whisper import WhisperModel`.
- **Removing `ASR_SLOT.release()`** fails the slot assertion.
- Still open: sentence-transformers (`services/retrieval/embedder.py:30`) and Azure (`app.py:373`). Both are disclosed for step 6 / C7. See carried MINOR-3b.
- `/api/extract-doc` now has a 503-contract test, `test_extract_doc_missing_parser_uses_the_same_503_contract`. It blocks the parser inside the real worker child, for pdf and docx.

**MINOR-4 details.**
- The committed list is `backend/tests/optional_dependency_markers.txt` (12 node IDs). `reconcile()` (`audit_core_selection.py:71-82`) fails in both directions.
- **Mutation:** I added `@pytest.mark.providers` to a core test in `test_optional_dependencies.py`. Then:
  - the required-job test `test_marked_tests_equal_the_committed_list` fails with "Extra items in the left set: …test_require_returns_the_imported_module";
  - `audit_core_selection.py` (core venv) prints `::error::Marked but not in the committed marker list (unreviewed deselection)` with `collected=1220 selected=1207 deselected(marked)=13 expected_marked=12`.
- The drift check also runs in the required full job, so the gate, and not only the non-required job, catches marker drift.

## 3. New workflow `.github/workflows/core-runtime-acceptance.yml` + `.github/scripts/core_runtime_acceptance.py`: **PASS** (with NOTE-1, NOTE-3)

### Trigger, permissions and runners
- **Not required.** The ruleset contexts on main are Browser E2E gate, Backup drill, Backend and tenant isolation (merge), Frontend regression (merge) and collection. "CORE runtime acceptance (…)" is not among them, and no other job `needs` it.
- **Trigger** is `pull_request` (branches main, paths filter) plus `workflow_dispatch`. There is **no `pull_request_target`**.
- **Permissions:** `permissions: contents: read`, `persist-credentials: false`.
- **No secrets:** no `secrets.*` is referenced anywhere. A fork PR therefore gets a read-only token and no secrets.
- **Runners:** `ubuntu-24.04` and `ubuntu-24.04-arm`, with `fail-fast: false` and `timeout-minutes: 30`. Concurrency is per PR with cancel-in-progress.
- **Action pinning:** `actions/checkout@v4` and `upload-artifact@v4` use tags. That matches every other workflow in the repo (11× checkout@v4, etc.).
- **Checkout** uses `ref: HEAD_SHA`, the PR head and not the merge ref. This is intentional, so the measurement is tied to the exact commit, and the JSON records it.

### No paid or real API calls
- The unit gets only `--setenv=AI_MODE=mock`, binds to `127.0.0.1:8000`, and receives only `/api/health`, `/api/ipa` and `/api/segment`.
- No TTS, extraction, Realtime or OpenAI route is exercised.
- The core venv is checked to contain none of torch, sentence_transformers, faster_whisper, ctranslate2, edge_tts, aiohttp, yt_dlp, azure or pytest.

### systemd-run safety on a disposable runner
- It creates a system user `lapcore` with nologin and no home, and a private copy `/srv/lap-core/backend` chowned to that user.
- The command is `systemd-run --unit=lap-core --property=CPUQuota=200% --property=MemoryMax=12G --uid=lapcore --gid=lapcore`.
- Root is used only for systemd-run, `systemctl stop`/`reset-failed` and `/proc/sys/vm/drop_caches`. That is acceptable on a throwaway hosted VM.
- `finally: launcher.stop()` always runs, and on failure the journal is dumped.

### Conformance with spec §9

| Spec item | At HEAD |
|---|---|
| §9.2 build | `python3.12 -m venv /tmp/core-venv && /tmp/core-venv/bin/pip install --no-cache-dir -r backend/requirements-core.txt`. No dev deps, no tests. Exact match. |
| §9.2 measurement | `du -s --block-size=1M` judged, `--apparent-size` recorded (workflow line 51-52, script `du_mib`). Units are MiB. Exact match. |
| §9.2 record | Arch, Python (3.12.3), pip (24.0), commit SHA and `pip freeze --all` sha256, all in the JSON. Match. |
| §9.3 A5 | VmRSS of MainPID, 30 s after start, median of 3. Match. |
| §9.3 A6 | VmRSS after 50 `/api/ipa` + 50 `/api/segment` (each asserted to return 200), median of 3. Match. |
| §9.3 A7 | Before each run: `systemctl stop`, `sync`, `echo 3 > drop_caches`; poll `/api/health` every 50 ms; median of 3. Match, except the timer start (NOTE-1). |
| §9.3 artifact / fail | One JSON per arch, uploaded with `if: always()`. Exit 1 on any breach. Match. Thresholds 160/160/300/5.0 s are hard-coded as specified and **not relaxed**. |

## 4. A4 / A5 / A6 / A7 / A9 status at `115fac4` (CI run on this exact SHA, artifact values from the job logs)

| | x86_64 (`ubuntu-24.04`, Xeon Platinum 8573C, 4 vCPU) | aarch64 (`ubuntu-24.04-arm`, 4 vCPU) | Threshold | Status |
|---|---|---|---|---|
| A4 `du -s --block-size=1M` | **173 MiB** (apparent 162) | **163 MiB** (apparent 152) | ≤ 160 MiB each | **FAIL on both. Owner decision required.** |
| A5 idle VmRSS (median of 3) | 85.6 MiB (raw 85.9 / 85.6 / 85.6) | 85.2 MiB (85.7 / 85.2 / 85.2) | ≤ 160 | PASS |
| A6 loaded VmRSS (median) | 268.3 MiB (268.5 / 268.3 / 268.2) | 268.0 MiB (268.4 / 268.0 / 267.9) | ≤ 300 | PASS |
| A7-proxy (CPUQuota=200%, MemoryMax=12G, non-root) | 1.155 s (1.421 / 1.155 / 1.103) | 1.051 s (1.834 / 1.051 / 1.048) | ≤ 5 s | PASS (proxy only) |
| **A7** | — | — | ≤ 5 s on a 2 OCPU VM or an equivalent runner | **NOT MEASURED.** It stays that way until the Owner accepts the constrained runner as "equivalent". |
| **A9** (aarch64) | — | Measured on `ubuntu-24.04-arm` | — | **MEASURED** per §9.3: A5, A6 and A7-proxy pass on aarch64, and A4 fails at 163 MiB. |

Both arches report the same `pip_freeze_sha256`, `ed28d159…fecfa`, so the package sets are identical.

**Largest site-packages entries (x86_64 / aarch64, MiB).** No other entry is above 3 MiB.

| Package | x86_64 | aarch64 |
|---|---|---|
| numpy | 39 | 34 |
| numpy.libs | 37 | 27 |
| pip | 16 | 16 |
| lxml | 13 | 13 |
| wordsegment | 12 | 12 |
| psycopg_binary.libs | 11 | 16 |
| psycopg_binary | 9 | 9 |
| eng_to_ipa | 9 | 9 |

The A4 failure is an honest, spec-conformant result. I do not recommend relaxing the 160 MiB threshold or changing the §9.2 command. The figures below are given only so the Owner can decide with the facts.

### Why the local figure was 149 MiB while CI showed 173 MiB (root cause found)

This container has `/etc/pip.conf` with `[install] compile = false`, shown by `pip config debug`. pip therefore wrote **no `.pyc` files** for the installed packages: numpy had 409 `.py` files and 0 `.pyc`. Only pip's own 495 `.pyc` files, which ensurepip creates, were present.

I reproduced both numbers here with the same Python 3.12.3, pip 24.0 and ext4 with 4 KiB blocks, and the same 30 packages:
- with the container's pip config: **149 MiB** (apparent 141);
- with `PIP_CONFIG_FILE=/dev/null`, i.e. pip's default compile=on as on the CI runners: **173 MiB** (apparent 162), with 1656 `.pyc` files. That is exactly the CI x86_64 figure.

The roughly 24 MiB gap is bytecode compiled at install time: numpy 27→39, pydantic 3→5, pypdf 2→4, docx 2→3, lxml 12→13. The filesystem block size and the pip cache (`--no-cache-dir` in both) are **not** the cause.

The 149 MB figure that the PR reported, and that §9.2 quotes, therefore came from a non-default pip configuration. The CI value of 173 MiB is the one that conforms to the spec.

## 5. Security: **PASS**

- No secret is referenced or printed. No `VITE_*` variable is added. `OPENAI_API_KEY` is not touched; it stays backend-only.
- The net diff contains no `.env`, `.env.local`, cookie, venv, `node_modules`, `dist` or media file.
- The acceptance unit runs in mock mode on loopback with a minimal environment. The 503 bodies contain no package name, path or stack; this is unchanged.
- No paid API call and no real Realtime / WebRTC session was made by CI or by this review.

## Findings

| ID | Sev | Location (HEAD 115fac4) | Finding | Disposition |
|---|---|---|---|---|
| MINOR-2 (carried) | MINOR (integration) | `backend/requirements*.txt` vs #106 `deploy/scripts/compile-locks.sh`, `deploy-validate.yml` `paths:` | Unchanged from the previous review. With the #106 compile command, the `# via` comments drift, and the `paths:` filter misses the group files. | Document-only. Do not modify #106 now. Fix it when #106 is next authorised (regenerate the locks, extend `paths:`). |
| MINOR-3b (carried) | MINOR (disclosed follow-up) | `backend/services/retrieval/embedder.py:30`, `backend/app.py:373` | sentence-transformers (semantic retrieval) and Azure (`/api/assess`) still do not go through `require()`. In a CORE install they report a generic failure, not the stable 503. | Disclosed for step 6 / C7. Not blocking for this step. |
| NOTE-1 | NOTE | `.github/scripts/core_runtime_acceptance.py:184-186` vs docstring `:10` and spec §9.3 | The spec says to start the A7 timer when `systemd-run` *returns*. The code sets `started` *before* invoking systemd-run, and the docstring says "from the start command returning". | The deviation is conservative: it overstates startup by the systemd-run round-trip, so it cannot hide a breach. Optionally align the docstring with the code, or the code with the spec. Not blocking. |
| NOTE-2 | NOTE (process) | PR head `de0bbaa` (after 115fac4) | The newer commit "measure A4 on a pip-less CORE venv (Owner decision)" changes the A4 procedure away from the §9.2 command, which builds the venv including pip. | Out of scope for this verdict. It needs a separate review and a recorded Owner decision. The spec §9.2 text should be amended in the same change if the Owner accepts it. This review takes no position on the merits. |
| NOTE-3 | NOTE | `.github/scripts/core_runtime_acceptance.py:130` (`LocalLauncher`) | The local smoke launcher passes through the caller's environment, minus `PYTHON*`, `TEST_POSTGRES*` and `CLOUD_*`. A local `OPENAI_API_KEY` would reach the process, although `AI_MODE=mock` is forced and only mock routes are hit. CI uses the systemd launcher, which gets a clean environment. | No action needed. Optionally use an explicit allowlist. |
| NOTE-4 | NOTE | §9.2 text (review branch) | "#120 报告的 149 MB" was produced with pip `compile=false` (see §4 above). | Correct the record when the Owner rules on A4. |
| NOTE-5 | NOTE | core run warnings | 7 `SyntaxWarning: invalid escape sequence` from the third-party `eng_to_ipa/transcribe.py:109`, emitted when the fresh venv compiles bytecode. | Third-party and harmless. No action. |

## Test evidence

Environment for all runs:
- this container, Python 3.12.3;
- disposable PostgreSQL 16 on 127.0.0.1:5544, DB `lap_test_r3`;
- `AI_MODE=mock CLOUD_P1_REQUIRE_POSTGRES=1 CLOUD_BACKUP_REQUIRE_PG_TOOLS=1 CLOUD_DRILL_DISPOSABLE=yes CLOUD_PG_BIN=/usr/lib/postgresql/16/bin PYTHONPATH=backend`;
- the same pytest invocations as `phase8-cloud-foundation.yml`. The full and core runs were sequential.

Report format: passed / failed / allowed-skips / unexpected-skips / deselected.

### Full suite: **1211 / 0 / 9 / 0 / 0**
- venv: `core-split/venv-full`.
- Command: `pytest -q -rs -p no:cacheprovider backend/tests` gave `1211 passed, 9 skipped` in 166 s.
- `audit_skips.py`: `tests=1220, skipped=9, allowed=9, failures=0, errors=0`, rc 0.

### Core suite: **1199 / 0 / 9 / 0 / 12**
- venv: a fresh venv built from `requirements-core.txt` + `requirements-dev.txt`. It has 36 packages, `pip check` is clean, and none of the 8 optional packages can be found.
- The pre-existing `core-split/venv-core` was stale: it had no numpy, which predates the current core list. I discarded it and did not use it for any result.
- Command: `-m "not local_ai and not providers"` gave `1199 passed, 9 skipped, 12 deselected` in 162 s.
- `audit_skips.py`: `tests=1208, skipped=9, allowed=9`, rc 0.
- The skip set is the same 9 `test_dictionary_real_data` items as in the full run, so A3 rule 1 holds.

### `audit_core_selection.py` (core venv): rc 0
- `collected=1220 selected=1208 deselected(marked)=12 expected_marked=12`
- `core run: reported=1208 expected=1208`

### Mutation checks (worktree `wt-r3b-mut`)
| Mutation | Result |
|---|---|
| Remove the TTS check | `assert 429 == 503`, in both the full and the core venv |
| Revert the transcribe except clause | `assert 500 == 503` |
| Revert to a plain faster_whisper import | `assert 500 == 503` |
| Remove `ASR_SLOT.release()` | slot assertion fails |
| Add a stray `providers` marker | the required-job drift test fails, and the audit reports an unreviewed deselection |

After each mutation I restored the file. The baseline `test_optional_dependencies.py` gives 21 passed.

### Local A4 reproduction
- 149 MiB with the container's `compile=false`;
- 173 MiB with pip defaults, which equals CI.

## CI evidence: `gh api …/commits/115fac4…/check-runs` (21 runs)

### Success
- **Required:** Backend and tenant isolation (merge); Frontend regression (merge); Browser E2E gate (0009 + 0014); Backup, restore and 0014 rollback drill; collection.
- **Others:**
  - Backend and tenant isolation (head)
  - Frontend regression (head)
  - Backend core-only (head, merge)
  - chromium (PostgreSQL 0009, 0014)
  - Resolve head and target commits
  - Resolve exact release candidate
  - Browser matrix: chromium-desktop, mobile-chromium, **mobile-webkit**, webkit-desktop, firefox-desktop
  - Browser matrix summary (non-required)

The previous review's mobile-webkit failure is gone now that main af43595 (#114) has been merged in.

### Backend counts in the CI logs
| Job | Result | audit_skips | audit_core_selection |
|---|---|---|---|
| Full, head | `1211 passed, 9 skipped` | `tests=1220, allowed=9` | — |
| Full, merge | `1211 passed, 9 skipped` | `tests=1220, allowed=9` | — |
| Core, head | `1199 passed, 9 skipped, 12 deselected` | `tests=1208, allowed=9` | `collected=1220 selected=1208 deselected(marked)=12 expected_marked=12`, `reported=1208 expected=1208` |
| Core, merge | same as core, head | same | same |

These match my local counts exactly.

### Failure (non-required)
- CORE runtime acceptance (x86_64): `A4_venv_MiB = 173 exceeds 160`.
- CORE runtime acceptance (aarch64): `A4_venv_MiB = 163 exceeds 160`.

These are the honest A4 failures described in §4.

### PR state
Draft, open, `mergeable_state: blocked`. The head is now `de0bbaa`, which is not covered by this verdict.

## Not checked
- `de0bbaa`, which is beyond the bound HEAD.
- A real Oracle A1 / 2 OCPU VM, needed for A7 proper.
- Frontend lint/build and e2e locally. The net diff touches no frontend file, and CI is green.
- Real Edge TTS, yt-dlp, Azure or OpenAI calls: all were mocked or absent by design.

---

## Coordinator note (2026-12-16, added after the review; not part of the reviewer's verdict)

- **Gap in this review:** MINOR-3 is marked resolved for `/api/transcribe`, but at `115fac4` the contract test mocks `_to_wav16k`. The real handler still calls ffmpeg before checking faster-whisper, so a core install without ffmpeg returns 500. CI job 153381113946 at `160ccea` shows the failure, and ChatGPT's source review also found it. The reviewer's container has ffmpeg installed, so the real path never failed there.
- **Correct status:** MINOR-3 for `/api/transcribe` is **NOT resolved** at `115fac4`. The fix is Final Remediation Gate Task 2 and needs an incremental review on the new HEAD.
- **Scope:** this verdict does not cover `de0bbaa` or later commits.
