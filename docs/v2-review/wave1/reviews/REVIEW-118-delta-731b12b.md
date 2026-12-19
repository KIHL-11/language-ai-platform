# Independent delta re-review: PR #118

| Field | Value |
|---|---|
| PR | #118, KIHL-11/language-ai-platform, `claude/v2-11-synthetic-dictionary` (Draft; GitHub mergeable_state=`clean`) |
| HEAD reviewed | `731b12b03572a9d551556a1bfc7269ac6cd0809f` |
| Previous reviewed HEAD | `24423005d82971cf4c0105f0986f0f5daeb7ef74` (REVIEW-118.md, APPROVE-FOR-MERGE-CANDIDATE, 3 MINOR / 6 NOTE) |
| Delta | `0e61824` (merge of main `7f6b1d58e5b10454b6945d80f4d3f3c0a214bce1`) + `731b12b` (loader hardening and 10 tests) |
| Base | main `7f6b1d58e5b10454b6945d80f4d3f3c0a214bce1` |
| Reviewer | `r2`, an independent Claude reviewer (not the implementer) |
| Date | 2026-12-15 |
| Verdict | **APPROVE-FOR-MERGE-CANDIDATE**: 0 BLOCKER, 0 MAJOR, 0 MINOR open (MINOR-1/2/3 closed), 1 NOTE closed (NOTE-5), 1 new NOTE |

This is not a substitute for a Codex review, and native `security_review` stays null. I did not run a merge, push, comment or other GitHub write. I worked in a detached worktree, `scratchpad/rv-r2-d`.

## 1. Net diff vs main, and fixture bytes: PASS
- `git diff --stat 7f6b1d5 731b12b` touches only the 4 files: PROVENANCE.md +54, `cloud_synthetic_en_de.json` +66, `synthetic_fixture.py` +310, test +383.
- The fixture blob is still `e524d40143a43a84b250e647a15823787005794f`, identical to #83 `c89b94b` and to 2442300.
- PROVENANCE.md is unchanged.
- The pinned `FIXTURE_SHA256` and `CANONICAL_DIGEST` constants are unchanged, and both tests pass.

## 2. The merge commit adds nothing beyond main: PASS
- The parents of `0e61824` are `2442300` and `7f6b1d5`.
- Its tree `f8655092e1c0535be1c872a4573d75eb4887b006` is **identical** to the result of an independent `git merge-tree --write-tree 7f6b1d5 2442300`. So there was no manual conflict editing and nothing was added beyond a clean merge.
- `git diff 0e61824 731b12b` touches only `synthetic_fixture.py` (+36/−9 effective) and the test file (+108/−2).
- GitHub verification is `verified=true` with reason `valid` for both `0e61824` and `731b12b`.

## 3. MINOR fixes: all closed (probes re-run against the 731b12b loader)
I ran the probe script `rv-r2-work/probe2.py` with `-I` under venv-full. Each malformed file was placed in a directory named `secret-location`, so any path leak in an error message would show.

| Earlier finding | Probe at 731b12b | Result |
|---|---|---|
| MINOR-1 (unbounded read before the size check) | A 50 MB file now hits the `stat()` precheck: tracemalloc peak **0.00 MB** (it was 52.4 MB). With `Path.stat` patched to lie (`st_size=10`) on the same 50 MB file, the bounded `read(MAX+1)` gives peak **0.07 MB**, then `SyntheticFixtureError: larger than the allowed size`. A valid oversized JSON (fixture plus 70 kB of padding) is rejected for size. | **Closed** |
| MINOR-2 (duplicate keys) | A duplicate top-level `license` and a duplicate nested `definition` both give `SyntheticFixtureError: Synthetic fixture has duplicate JSON keys`. | **Closed** |
| MINOR-3 (foreign exceptions) | Each input below gives `SyntheticFixtureError` with a fixed message, the path not in the message, and `__cause__` None. Context is suppressed (`from None`) for the decode and OS paths.<br>• Deep array of 64,000 B: `not valid UTF-8 JSON`<br>• Deep object of 60,001 B (10,000 levels): `not valid UTF-8 JSON`<br>• Invalid UTF-8: `not valid UTF-8 JSON`<br>• Huge 5000-digit int: `not valid UTF-8 JSON`<br>• Broken JSON: `not valid UTF-8 JSON`<br>• Missing path: `could not be read`<br>• Directory: `could not be read` | **Closed** |
| NOTE-5 (mutable shared translations) | After mutating `entries[0].senses[0].translations["de"]` and a `lookup()` result, a later lookup still returns `('laufen', 'rennen')`. The new test also re-checks `canonical_digest`. | **Closed** |

Code review of the fix (`synthetic_fixture.py`, `load_fixture_payload` and `_reject_duplicate_keys`):
- `stat()` runs first, then `open("rb")` and `read(MAX_FIXTURE_BYTES + 1)`, then the length check. `OSError` maps to the "could not be read" error.
- `json.loads` uses `object_pairs_hook=_reject_duplicate_keys`. `SyntheticFixtureError` raised inside the hook passes through. `UnicodeDecodeError`, `ValueError` (covering `JSONDecodeError` and the integer-digit limit) and `RecursionError` map to the fixed error, `from None`.
- `entries` and `lookup` now return fresh `ProviderSense` objects with copied translation dicts.
- No new path, environment input or import. `json`, `hashlib` and `pathlib` are unchanged.

The new tests cover these fixes:
- `test_oversized_valid_json_is_rejected_without_reading_it`: asserts `open` is never called.
- `test_read_is_bounded_even_if_the_file_grows_after_stat`: lying stat; asserts the total bytes read are at most MAX+1.
- `test_duplicate_json_keys_are_rejected`.
- `test_unreadable_content_fails_with_the_fixture_error_only`: 5 cases; asserts no path leak and `__cause__ is None`.
- `test_missing_or_unreadable_path_fails_without_leaking_it`: 2 cases.
- `test_returned_entries_cannot_mutate_the_provider`.

That gives 40 + 10 = 50 tests. The file passes **50/50** in both venv-full and the CORE-only venv.

Still open from the first review, accepted as NOTE: NOTE-1 (`version: true` still accepted, re-probed), NOTE-2, NOTE-3 (Mieterin, documented), NOTE-4 (origin commit `2b65c67` unsigned) and NOTE-6. NOTE-6 concerned the PR body's "before parsing" claim, which is now accurate in the code.

**New NOTE-7 (QUESTION-level, not a finding):** if a caller passes a FIFO path with no writer, `open()` and `read()` would block. That requires code to pass such a path. Only the packaged file and test `tmp_path` files are used, so this is not exploitable today. If the loader is ever exposed to configurable paths, consider adding an `S_ISREG(stat.st_mode)` check.

## 4. Full suite: PASS
Environment: Linux sandbox, Python 3.12, `core-split/venv-full` (requirements @1fcaac9, which main 7f6b1d5 does not change for the backend), local PostgreSQL 16 at 127.0.0.1:5544, DB `lap_test_r2`. The CI-equivalent command was run with `CLOUD_P1_REQUIRE_POSTGRES=1 CLOUD_BACKUP_REQUIRE_PG_TOOLS=1 CLOUD_DRILL_DISPOSABLE=yes`.

- **1103 passed, 9 skipped, 0 failed** (152.75 s). This is 1053 + 50.
- `audit_skips.py` reports `tests=1112, skipped=9, allowed=9, failures=0, errors=0`, rc=0. All 9 are `test_dictionary_real_data.py` skips with the reason `set RUN_REAL_DICTIONARY_SMOKE=1`.
- CI's backend jobs show the same counts: head and merge both report `1103 passed, 9 skipped` and an audit line of `tests=1112, skipped=9, allowed=9`.

## 5. CI on 731b12b: PASS
Source: `gh api commits/731b12b/check-runs?filter=latest`. There are **17 latest check runs, all `completed/success`**:

- collection; Resolve head and target commits; Resolve exact release candidate
- Backend and tenant isolation (head) and (merge)
- Frontend regression (head) and (merge)
- Backup, restore and 0014 rollback drill
- chromium (PostgreSQL 0009) and chromium (PostgreSQL 0014)
- Browser E2E gate (0009 + 0014)
- Browser matrix: chromium-desktop, firefox-desktop, webkit-desktop, mobile-chromium, **mobile-webkit**
- Browser matrix summary (non-required)

The old Speaking overflow failure on mobile-webkit is gone: it now reports `11 passed, 1 skipped`.

**First-attempt failures (from `filter=all`), all infrastructure, none in a test:**

| Job | First attempt | Cause from the job log |
|---|---|---|
| chromium (PostgreSQL 0014) | 152691037426 | `registry-1.docker.io … postgres/manifests/16-alpine: received unexpected HTTP status: 502 Bad Gateway` |
| Browser matrix (mobile-chromium) | 152690935074 | `E: The repository 'https://packages.microsoft.com/ubuntu/24.04/prod noble InRelease' is no longer signed.` then `Failed to install browsers` (apt exit 100) |
| Browser E2E gate, Browser matrix summary | — | Downstream aggregators failing on the two jobs above |

The causes were a Docker Hub 502 and an unsigned apt repository, not an "apt 403". The re-runs are the latest records and succeeded.

**Re-runs did not skip anything new:**
- The re-run mobile-chromium (152695468936) reports `11 passed, 1 skipped`.
- The re-run chromium 0014 (152695432970) reports suites of `7 passed`, `1 passed`, `1 passed`, `1 passed` with no failures or skips in the grep.
- Each matrix project at 731b12b reports **11 passed / 1 skipped**. The skip is project-conditional by design: `touch tap navigates on mobile projects` is skipped on desktop projects, and `layout survives window resize…` is skipped on mobile projects.
- Main `7f6b1d5`'s latest matrix runs report the same 11 passed / 1 skipped for all 5 projects, so skip parity with main is confirmed.

## NOT checked
- Python 3.11.
- An external verbatim dictionary comparison (out of bounds, same as the first review).
- A native or Codex security review.
- I did not open the CI logs of the frontend regression jobs beyond their conclusion. Those jobs are unaffected by this backend-only delta.
