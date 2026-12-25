# Independent incremental review — PR #120 (V2-R1), delta `115fac4..46f005f`

| Field | Value |
|---|---|
| PR | KIHL-11/language-ai-platform #120. Branch `claude/v2-r1-core-runtime`. Open, **Draft** (`draft: true`, `mergeable_state: clean`) |
| HEAD reviewed | `46f005fa444f98573bca13411b3da1486fad3610`. This was the PR head when the review was taken. |
| Base | main `af43595280fcb1b1170e9ea14bfd273a32109054`. This is the PR base and the merge-base, and it is still main's tip. |
| Delta range | `115fac4..46f005f`, which is 4 commits: de0bbaa, 98e6b62, c210a87, 46f005f. A sanity check of the net diff against main is also included. |
| Reviewer | An independent Claude reviewer. I am not the author and not the previous (115fac4) reviewer. I wrote no code in this PR. |
| Date | 2026-12-16 |
| Verdict | **APPROVE-WITH-NITS**, for exact HEAD `46f005f` only |

This review does not replace the Codex review. Claude's own self-review does not count as the Codex review, and the native `security_review` is **null**, not PASS.

I pushed nothing, posted no comment, changed no PR state and modified no branch. My worktrees were removed at the end of the review.

## Verdict summary

- **BLOCKER:** 0
- **MAJOR:** 0
- **MINOR:** 0 new. MINOR-2 and MINOR-3b are carried over, as before.
- **NIT:** 4
- **NOTE:** 4

### The transcribe fix (98e6b62) is correct

- In a CORE install, `/api/transcribe` now answers 503 `transcription.local_whisper`. It does this before the ASR slot is taken and before ffmpeg runs, and it no longer depends on whether ffmpeg is present.
- A full install that has no ffmpeg answers 503 `media.ffmpeg`.
- I verified both on the **real** code path, with ffmpeg genuinely absent. This container **does** have `/usr/bin/ffmpeg`, so for those runs I pointed `PATH` at an empty directory with `env -i`. I also reproduced the old 500 at `115fac4`.
- Authentication, the upload cap, the empty-body check, the ASR slot, the duration check, temp-file cleanup and the no-leak 500 path are all preserved.

### The acceptance workflow changes conform to spec §9.2–§9.4

The changes are de0bbaa, c210a87 and 46f005f:
- A4 is measured on a pip-less venv.
- A1 and A3 run on both arches.
- Every distribution gets its own size entry.
- The learning endpoints are checked.
- The A7-proxy timer now starts when the start command returns.

### All checks are green

- All 21 check-runs on `46f005f` succeed.
- My local counts match CI exactly.

## Findings

### NIT

| ID | Location | Finding | Suggested fix |
|---|---|---|---|
| NIT-1 | `backend/tests/test_optional_dependencies.py:357` | The test name `test_transcribe_with_whisper_import_error_inside_the_package_is_500` is wrong. The test raises `RuntimeError("model file is corrupt")` from the model constructor, so it covers a broken *model*, not an import error. The import-error case is the next test (`:390`). | Rename it, for example to `..._with_a_broken_whisper_model_is_500`. |
| NIT-2 | `backend/tests/test_resource_limits.py:196`, `:917` | The 2 new `@pytest.mark.local_ai` decorators take 4 V2-04 no-leak and slot-release items out of the core job. They still run in the required full job, which passed 1215/0/9 here and in CI. In a core install these paths cannot be reached at all, because the request gets a 503 before ffmpeg. So the coverage loss is acceptable. It could have been avoided by stubbing `faster_whisper` with the new `_fake_whisper_module` helper. | Optional: keep these items core-runnable with that stub. |
| NIT-3 | `backend/app.py:548` | Only a `FileNotFoundError` whose `filename == "ffmpeg"` maps to 503, and that is correct. When ffmpeg is missing, `subprocess.run` sets `filename` to argv[0], which is exactly `"ffmpeg"`. Detection relies on that attribute, not on the message text. Any other `FileNotFoundError` is re-raised and becomes the generic 500 `asr_failed`, with no path in it. However, mutation M4 (map every FNF to 503) is caught **only** by the `local_ai` item `test_f10_…[failure1]` in the full job. No core-job test pins "a non-ffmpeg FNF stays 500". | Optional: add a core test that raises `FileNotFoundError(2, "x", "/some/path")` from `subprocess.run`, with the whisper stub, and asserts 500 and no `/some`. |
| NIT-4 | `.github/scripts/core_runtime_acceptance.py:273-274` | `reference_only_with_pip_MiB` is computed as the venv size plus the tool venv's `site-packages/pip` directory. That gives 174 on x86_64 and 163 on aarch64. The figure is approximate: it leaves out `pip-*.dist-info` and `bin/pip*`, and the old with-pip build measured 173 on x86_64. It is reference-only and never judged. | Optionally describe it as "approx." in the JSON or the PR body. |

### NOTE

| ID | Finding |
|---|---|
| NOTE-A | **Full install without ffmpeg changes from 500 to 503.** Before: 500 `asr_failed`. Now: 503 `media.ffmpeg`. This is the behaviour the Owner asked for ("no ffmpeg" case). Behaviour in a full install *with* ffmpeg is unchanged: the success path, 422 duration, 400 transcode, 429 busy and 500 model failure are all covered by the required job. No frontend file calls `/api/transcribe`; I grepped `frontend/src`. |
| NOTE-B | **The capability check runs before the slot.** In a CORE install, a request made while the ASR slot is held gets 503 and not 429. That is intended: no slot is consumed, so no slot can leak. Probe output: `slot-held 503 dependency_missing`. |
| NOTE-C | **A4 margin.** x86_64 is 158 MiB against a limit of 160, a 2 MiB margin. aarch64 is 147, a 13 MiB margin. Any bump to a CORE dependency (numpy alone is 74.6 MiB on x86_64) can breach the limit. That breach would be a real finding, not a measurement problem. |
| NOTE-D | **A7-proxy run-to-run variance.** The Task 3 figures quoted to the Owner came from the earlier SHA: x86_64 85.3 / 267.9 / 1.365 s, aarch64 85.2 / 268.0 / 1.162 s. At `46f005f`: x86_64 85.5 / 268.1 / 1.282 s, aarch64 85.2 / 268.0 / 0.715 s. The timer change only removes about 25–45 ms (`invoke_to_health_s − startup_to_health_s`). The rest of the aarch64 drop is runner variance. Quote the figures bound to `46f005f`. |

### Things I checked and found no problem

**The `_transcribe_text is _local_transcribe_text` seam (`app.py:511-520`)**
- Nothing in production rebinds `_transcribe_text`. I grepped `app.py` and `services/`. So in production the check is exactly `not available("faster_whisper")`.
- `available()` uses `find_spec`, which never imports the package. A test that replaces `_transcribe_text` brings its own recogniser, which is the same pattern as the already-reviewed TTS `_edge_synth` check.
- The seam can only *add* an early 503 when the package is absent.
- If the seam were ever defeated, the result is still safe. `require()` inside `_transcribe_text` still raises `OptionalDependencyMissing`, the handler re-raises it, and `finally` releases the slot.

**Order: identity → upload cap → empty → capability → slot → ffmpeg → duration → whisper**
- `IdentityDependency` resolves before the body is read. In cloud mode with no verifier, the probe got 503 `cloud_identity_not_configured`.
- The body-size middleware and `read_upload_capped` both apply before the capability check. A 25 MiB + 1 upload in the core venv with no ffmpeg got **413 `upload_too_large`**, not 503.
- An empty body got 400.

**Leaks**
- The 503 body is exactly `OptionalDependencyMissing.detail()`. It names a capability and contains no path or exception text. The tests assert the exact body.
- The 500 path's body is the fixed `asr_failed` text.
- Temp files: `_to_wav16k`'s own `finally` removes the input file and the output file it never filled when ffmpeg is missing. The probe saw no new `tmp*` files, and `test_transcribe_without_ffmpeg…` asserts this.
- The ASR slot was free after every probe.

**Broken dependency**
- If faster_whisper is present but its internal import fails (`ModuleNotFoundError(name="ctranslate2")`), `_is_missing` is False, so the request gets 500 and not 503 (test at `:390`). There, `available` is patched to True to simulate "installed". The failing path itself, `require` → re-raise → 500, runs for real.

**#121 preservation**
- `git diff --quiet af43595 46f005f` reports no change for `backend/services/limits.py`, `backend/services/document_worker.py` or `docs/`.
- `test_resource_limits.py` differs from main only by the 2 decorator lines.
- `RESOURCE_LIMITS`, `ASR_SLOT`, `EXTRACT_DOC_SLOT`, `TTS_CLOUD_LIMITER`, the body middleware, `read_upload_capped` and the `/api/extract-doc` worker path are all unchanged in the net `app.py` diff.

**Workflow security (`core-runtime-acceptance.yml`)**
- Trigger is `pull_request` plus `workflow_dispatch`, with no `_target`.
- `permissions: contents: read` and `persist-credentials: false`.
- No `secrets.*` is referenced.
- `BASE_REF` is passed through `env:` and is not interpolated into the script. The A1 base is checked out with `git archive <merge-base> backend | tar -x` into `$RUNNER_TEMP`: no code from the base is executed, only its requirements files are read by pip `--dry-run`.
- The backend runs with `AI_MODE=mock` on loopback only, and the endpoints hit are health, ipa, segment, lesson/create, voices, and tts (expected 503).
- No paid or real API call is made, and no Realtime session is started.
- The job is not required; the ruleset contexts are unchanged.

**A1 comparison**
- The comparison is meaningful. For each arch it runs `pip install --dry-run --ignore-installed --report` on base `requirements.txt` and on HEAD `requirements.txt`. It does this against **both** the PyTorch-CPU extra index and plain PyPI, at the same moment from the same tool pip.
- It compares the sets of lowercase `name==version`, which is the §6 A1 rule.
- It does not compare wheel hashes or markers, and the spec does not ask for that.

**Markers and selection**
- The marker list grew from 12 to 16, and the 4 new entries are exactly the parametrised `test_resource_limits` items.
- `audit_core_selection.py` reports `collected=1224 selected=1208 deselected(marked)=16 expected_marked=16 reported=1208` locally and in all 4 core jobs.

## Mutation tests (worktree `wt-r4-mut` at 46f005f, restored after each step; `git status` clean)

Each mutation was run against the transcribe, ASR and f10 subset of `test_optional_dependencies.py` and `test_resource_limits.py`.

| Mutation | Core venv (`-m "not local_ai and not providers"`) | Full venv |
|---|---|---|
| Baseline | 14 passed | 18 passed |
| **M1:** revert the order fix (`if _local_whisper_missing()` → `if False`) | **1 failed**: `test_transcribe_without_whisper_or_ffmpeg…`, which got the `media.ffmpeg` body, not `local_whisper` | 1 failed |
| **M2:** remove the ffmpeg 503 mapping | **1 failed**: `test_transcribe_without_ffmpeg_returns_ffmpeg_dependency_missing` | 1 failed |
| M3: check after the slot is acquired | 11 failed (the slot leaks) | 15 failed |
| M4: map every FileNotFoundError to 503 | 0 failed (NIT-3) | 1 failed (`test_f10…[failure1]`) |
| M5: drop `OptionalDependencyMissing` from the re-raise | 1 failed | 1 failed |

## Real-path probes: `/api/transcribe` through `TestClient`, no mocking

The `TestClient` calls the real `_to_wav16k` and `subprocess`.

| Code | venv | ffmpeg | Result |
|---|---|---|---|
| 46f005f | core (no faster_whisper) | absent (empty PATH) | **503 `transcription.local_whisper`**, slot free, no new temp files |
| 46f005f | core | present (`/usr/bin`) | 503 `transcription.local_whisper` |
| 46f005f | full (faster_whisper installed) | absent | **503 `media.ffmpeg`**, slot free, no new temp files |
| 115fac4 (old code) | core | absent | **500 `asr_failed`**: the regression is reproduced |

## Test evidence (local, Linux x86_64, Python 3.12.3, PostgreSQL 16.15 at 127.0.0.1:5544, DB lap_test_r2)

Environment variables: `AI_MODE=mock CLOUD_P1_REQUIRE_POSTGRES=1 CLOUD_BACKUP_REQUIRE_PG_TOOLS=1 CLOUD_DRILL_DISPOSABLE=yes CLOUD_PG_BIN=/usr/lib/postgresql/16/bin TEST_POSTGRES_DSN=…lap_test_r2 PYTHONPATH=backend`.

The pytest invocation and the audits mirror the workflow.

Counts are given as passed / failed / allowed-skips(9) / unexpected-skips(0) / deselected.

| Suite | venv | Result | Audits |
|---|---|---|---|
| Full | `core-split/venv-full` | **1215 / 0 / 9 / 0 / 0** (179 s) | `audit_skips`: tests=1224, skipped=9, allowed=9, rc 0 |
| Core | fresh `r4/venv-core-dev` (built with `PIP_CONFIG_FILE=/dev/null`; `pip check` clean; none of the 8 optional packages can be found) | **1199 / 0 / 9 / 0 / 16** (176 s) | `audit_skips`: tests=1208, allowed=9, rc 0. `audit_core_selection`: collected=1224 selected=1208 marked=16 expected=16 reported=1208, rc 0 |

These counts match the author's expected figures.

### Local A4 (x86_64)

The build follows the CI procedure: `python3.12 -m venv --without-pip` + a separate tool venv running pip 24.0, `pip --python … install --no-cache-dir -r requirements-core.txt`, run with `PIP_CONFIG_FILE=/dev/null`.

| Measure | Value |
|---|---|
| Disk usage | **158 MiB** |
| Apparent size | **149 MiB** |
| pip package (16 MiB) added back | 174 MiB |
| Filesystem | ext2/ext3, 4 KiB blocks |
| `.pyc` files | 1161 (21.0 MiB apparent) |
| pip in the venv | `find_spec('pip')` returns `None` |

The figures match CI to within 1 MiB.

### Reconciliation with the old 149 MB figure
- It was measured with pip included but **without bytecode**, because the container's pip config has `compile=false`.
- Arithmetic: 158 − 21 (pyc) + about 12–16 (pip) ≈ 149.
- The 173 MiB CI figure was with pip and with bytecode: 158 + 16 ≈ 174.

### Largest distributions, local x86_64 (disk / apparent MiB)

| Distribution | Disk | Apparent |
|---|---|---|
| numpy 1.26.4 (incl. numpy.libs; pyc 10.6) | 74.64 | 71.41 |
| psycopg-binary 3.3.6 | 19.10 | 18.99 |
| lxml 6.2.1 | 12.25 | 11.72 |
| wordsegment 1.3.1 | 11.79 | 11.75 |
| eng_to_ipa 0.0.2 | 8.84 | 8.78 |
| pydantic_core 2.50.5 | 5.38 | 5.32 |
| pydantic 2.14.4 | 4.30 | 3.76 |
| pypdf 6.13.2 | 3.44 | 3.13 |
| python-docx 1.2.0 | 2.80 | 2.21 |
| psycopg 3.3.6 | 2.07 | 1.69 |
| The other 20 distributions | ≤ 1.6 each | |
| **Distribution sum** | **157.17** | **148.77** |

The site-packages total is 157.19 disk and 148.77 apparent.

On aarch64 (CI), numpy is 59.27 and psycopg-binary is 24.04.

## CI evidence: `gh api …/commits/46f005f…/check-runs` gives 21 runs, all `completed/success`

### The 5 required contexts
- Backend and tenant isolation (merge)
- Frontend regression (merge)
- Browser E2E gate (0009 + 0014)
- Backup, restore and 0014 rollback drill
- collection

### Other checks
- Backend and tenant isolation (head)
- Frontend regression (head)
- Backend core-only (head and merge)
- chromium (PostgreSQL 0009 and 0014)
- The 5 browser-matrix jobs: chromium-desktop, mobile-chromium, mobile-webkit, webkit-desktop, firefox-desktop
- Browser matrix summary
- Resolve head and target commits
- Resolve exact release candidate
- CORE runtime acceptance (x86_64, job 153399708016)
- CORE runtime acceptance (aarch64, job 153399708372)

### Backend counts from the job logs

| Job | Result | Audits |
|---|---|---|
| Full (head 153399804619, merge 153399804655) | `1215 passed, 9 skipped` | tests=1224, allowed=9 |
| Core-only (head 153399804660, merge 153399804656) | `1199 passed, 9 skipped, 16 deselected` | tests=1208, allowed=9. collected=1224 selected=1208 marked=16 expected=16 reported=1208 |
| Acceptance A3 (each arch, PG16) | `1199 passed, 9 skipped, 16 deselected` | Same audits, both rc 0 |

## Acceptance table at exact HEAD `46f005f`

Figures come from the job logs and the JSON report. Both arches ran Python 3.12.3 and tool pip 24.0. The `pip freeze` sha256 is identical on both arches: `c2c42e85…5c69`.

| # | Threshold | x86_64 (ubuntu-24.04, Xeon 8573C) | aarch64 (ubuntu-24.04-arm) |
|---|---|---|---|
| A1 | Same name==version set, base vs HEAD | **PASS**: cpu index 85 = 85, pypi 104 = 104, no differences in either direction | **PASS**: 85 = 85, 104 = 104, no differences |
| A2 | Full suite ≥ baseline, 0 failed, no new skip | **PASS** (required job): 1215 / 0 / 9 / 0 | — |
| A3 | 0 failed, skips = allowed 9, deselected = marker set | **PASS**: 1199 / 0 / 9 / 0 / 16 | **PASS**: 1199 / 0 / 9 / 0 / 16 |
| A4 | pip-less CORE venv `du -s` ≤ 160 MiB | **PASS: 158** (apparent 149; reference with pip ≈ 174) | **PASS: 147** (apparent 139; reference with pip ≈ 163) |
| A5 | Idle RSS ≤ 160 MiB (median of 3) | **PASS: 85.5** (runs 86.0, 85.5, 85.5) | **PASS: 85.2** (85.7, 85.2, 85.2) |
| A6 | Loaded RSS ≤ 300 MiB (median of 3) | **PASS: 268.1** | **PASS: 268.0** |
| Endpoints | health / ipa / segment / lesson/create / voices = 200, tts = 503 `dependency_missing`, all from the pip-less venv | all_ok | all_ok |
| A7-proxy | Median ≤ 5 s, from the systemd-run return; CPUQuota=200%, MemoryMax=12G, non-root | **1.282 s** (invoke → health 1.324 s) | **0.715 s** (invoke → health 0.742 s) |
| **A7** | Oracle 2 OCPU VM, or a CI runner the Owner accepts as equivalent | **NOT MEASURED** | **NOT MEASURED** |
| A8 | Behaviour unchanged in the full install | **PASS** (required job). The one intended exception is NOTE-A, full install without ffmpeg (500 → 503). | — |
| **A9** | A1 and A3–A6 all pass on aarch64, and the Owner rules on A7 | — | **OPEN.** A1 and A3–A6 now all pass on aarch64. A9 stays open until the Owner rules on whether the A7-proxy environment is acceptable. |

None of this claims that a real Oracle deployment has been verified.

## Disposition of prior findings (from REVIEW-120-115fac4 and its Coordinator note)

| Prior ID | Disposition at 46f005f |
|---|---|
| MINOR-2: #106 lock `# via` drift and `paths` filter | **CARRIED** (document-only). The net diff still touches no `deploy/` file and no #106 workflow. |
| MINOR-3: transcribe in a CORE install | **RESOLVED** (98e6b62). The prior review marked it resolved incorrectly at 115fac4, as the Coordinator note says. It is now verified on the real path with ffmpeg genuinely absent, and the mutations M1 and M2 fail the new tests. |
| MINOR-3b: sentence-transformers (`services/retrieval/embedder.py`) and Azure `/api/assess` | **CARRIED**, unchanged by the delta. One related item is pre-existing on main and not in this delta. `/api/assess` calls ffmpeg after the Azure-key check and maps any other exception to 500 with `"message": str(ex)` (`app.py` around `:443`). So a host without ffmpeg would echo `[Errno 2] … 'ffmpeg'`. This route is behind the provider gate and AZURE_KEY. Track it with C7 / step 6. |
| NOTE-1: A7 timer starts before systemd-run | **RESOLVED** (46f005f). The timer now starts when the command returns (`core_runtime_acceptance.py:285`), and `invoke_to_health_s` is also recorded. This is spec §9.3 / §9.4 compliant. |
| NOTE-2: de0bbaa needs review and an Owner decision | **RESOLVED.** The Owner decision is recorded in spec §9.2 ("口径变更（Owner 2026-12-16）") and §9.4. de0bbaa matches it exactly: the venv is built `--without-pip` and filled from a separate tool venv, bytecode is kept, the threshold stays at 160, and the with-pip value is reference-only. Both the workflow and the script assert that pip is absent. |
| NOTE-3: `LocalLauncher` passes the caller's environment through | **CARRIED**, unchanged (`core_runtime_acceptance.py:203`). CI uses the systemd launcher. |
| NOTE-4: the §9.2 "149 MB" provenance | **PARTIALLY OPEN** (doc-only, review branch). §9.2 still describes the 149 MB as "包含 pip，不含 dev 依赖" and does not mention that bytecode was absent (`compile=false`). §6's basis note ("numpy … 64 MB") also predates bytecode-inclusive figures: numpy is 74.6 MiB on x86_64 and 59.3 MiB on aarch64. Correct this when the spec is next edited. It does not affect the verdict. |
| NOTE-5: SyntaxWarning from `eng_to_ipa` | Unchanged, third-party, no action. |

## Not checked

- Real ffmpeg combined with a real faster-whisper model transcription. It would need a model download. The full-install success path is covered by stub tests in the required job.
- A real Oracle A1 / 2 OCPU VM.
- Frontend lint, build or e2e run locally. No frontend file is in the net diff, and the CI frontend and browser jobs are green.
- Any paid or real provider call (TTS, Azure, OpenAI, Realtime). None was made.

## Local artefacts

- Working files: `/tmp/claude-0/s/387629362149/scratchpad/r4/`. This contains the logs, junit files, probes, `a4-breakdown.txt` and the CI job logs in `ci/`.
- The worktrees `wt-r4`, `wt-r4-mut` and `wt-r4-old` were removed.
