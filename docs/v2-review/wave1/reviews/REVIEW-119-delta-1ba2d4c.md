# Independent delta re-review: PR #119 (V2-04)

| Field | Value |
|---|---|
| PR | KIHL-11/language-ai-platform #119 (Draft, open) |
| HEAD reviewed | `1ba2d4c40ac87f8f3065db7cd72b127838396caf` |
| Delta since r1 | `e604acb` → `4b919da` (merge of main `7f6b1d5`) → `65e74e6` (r1 fixes) → `1ba2d4c` (removes the stray WAV) |
| Base | main `7f6b1d58e5b10454b6945d80f4d3f3c0a214bce1` |
| Reviewer | Independent Claude reviewer `r1` (not the implementer). Read-only on GitHub. |
| Date | 2026-12-15 |
| Verdict | **APPROVE-FOR-MERGE-CANDIDATE**, with 2 MINOR follow-ups that can be fixed before or after merge |

This is not a native `security_review`, which stays null. It does not replace the Codex review.

Worktree: `/tmp/claude-0/s/387629362149/scratchpad/rv-r1d`. Probes live in `/tmp/claude-0/s/387629362149/scratchpad/rv-r1-work/`. The ones added for this delta are `probe_delta_docs.py`, `probe_stdout.py`, `probe_e2e_rss.py` and `probe_child2.py`; `probe_http.py` was re-run against the new HEAD.

## Severity counts

BLOCKER 0, MAJOR 0, MINOR 2, NOTE 5.

## 1. Re-run of the r1 probes against 1ba2d4c

| r1 finding | Before (e604acb) | Now (1ba2d4c) | Status |
|---|---|---|---|
| F1 BLOCKER, DOCX amplification | 49 MiB `<w:p/>` (108 KiB upload): 114 s, +2618 MiB RSS, accepted | 422 `document_too_complex` in 1.1 s. 45 MiB of paragraphs also gives 422 in 1.0 s. No worker process is left behind. Parent RSS is unaffected; the child dies at RLIMIT_AS 512 MiB. | **FIXED** |
| F2 MAJOR, encrypted `/Count` lie | 3000 pages parsed | 422 `document_too_many_pages` in 0.8 s. A plain 201-page PDF also gives 422. | **FIXED** |
| F3 MINOR, sibling routes | 60 MiB fully read before a 503/422 | In cloud (unauthenticated), personal and root_path setups, a chunked 60 MiB upload to `/api/assess` gets 413 at 26279936 bytes and the shadowing attempt gets 413 at 10551296. A 60 MiB chunked POST to `/api/extract` gets 413 under the 16 MiB default cap, with the connection reset after about 20–23 MiB. | **FIXED** |
| F4 MINOR, root_path | Middleware bypassed, so the handler 413 came only after a full spool | With `root_path=/lap`, `/api/transcribe` gets 413 from the middleware cap (26279936) after about 29 MiB, and the connection is reset. | **FIXED** |
| F5 NOTE, drain after 413 | All 60 MiB were drained and the connection stayed open | After a streamed 413 the server closes the connection; the client sees `ConnectionResetError` after cap + socket buffers. | **FIXED** |
| F7 NOTE, env parsing | `５` and `²` were accepted, typos were ignored | ASCII-only `[0-9]+`. An unknown `LANGUAGE_AI_LIMIT_*` key raises at import. Tests cover both. | **FIXED** |
| F10 NOTE, slot-release tests | Duration path only | `test_f10_*` covers CalledProcessError, FileNotFoundError and a Whisper exception. | **FIXED** |
| F6, F8, F9 NOTE | n/a | Recorded as known-unfixed in the docs. | Accepted |

Unchanged and still correct: oversize Content-Length without a body gets 413; `Expect: 100-continue` gets 413 with no 100 Continue; duplicate Content-Length and CL+TE get 400 from uvicorn; the URL-encoded path is capped; temp-file counts are unchanged after the probes (2/2); the 5 MiB TTS JSON gets 413.

## 2. Child-process security (`backend/services/document_worker.py`)

| Check | Result | Evidence |
|---|---|---|
| Credentials in the child env | **PASS** | The probe spied on `_run_child` with `AZURE_SPEECH_KEY` and `OPENAI_API_KEY` set. The child env keys were `LC_CTYPE, PATH, TEMP, TMP, TMPDIR`, and no secret values were present. The allowlist is at `document_worker.py:35`. `-E` ignores `PYTHON*` variables. |
| Shell or injection | **PASS** | The child is started with an argv list and no shell: `[sys.executable, "-E", "-s", "-m", "services.document_worker", <json config>]`. The config is `json.dumps` of server integers plus `ext`, where `ext` is already restricted to `.pdf`/`.docx` (`app.py:557-558`). The document goes over stdin, so no filename ever reaches argv. `cwd=BACKEND_DIR`, which contains only `app.py` and `services/`, so no stdlib module is shadowed. |
| Temp files | **PASS (none used)** | Input and output travel over pipes, so the worker creates no temp files. Starlette's spooled upload is closed as before. |
| Timeout, kill, zombies | **PASS** | With wall timeout 1 s on an 8 MiB `<w:p/>` file: 1.0 s, `document_too_complex`. `subprocess.run` kills and reaps the child on `TimeoutExpired`. `ps` showed no `services.document_worker` process after the timeout, AS-kill and normal cases. If the server itself is SIGKILLed, an orphan dies within RLIMIT_CPU (20 s). |
| Limits applied before parser import | **PASS** | `_child_main` reads stdin (≤ 10 MiB), calls `_apply_rlimits`, and only then calls `extract_text`, whose `pypdf`/`docx` imports are lazy. Before the limits apply, the child has imported only stdlib modules and the empty `services/__init__.py`. |
| Spawn failure | **PASS** | With `sys.executable` set to a nonexistent path: 503 `document_worker_unavailable` in 0.0 s, and the slot is restored to 1. |
| Child writes outside temp | **NOTE D3** | There is no filesystem or network sandbox: the child has the server user's privileges. The parsers do not write files, so this is no regression from the in-process parsing it replaced. |
| Parser dependency missing in the child | **MINOR D2** | Using the venv-core interpreter, which has no python-docx: the child raises ModuleNotFoundError and the client gets 422 `document_unreadable`. |
| Output size | **MINOR D1** | See below. |
| Extract-doc concurrency slot | **PASS** | It is acquired after the upload is read and released in `finally` (`app.py:592-614`). `test_f1_second_concurrent_extraction_is_rejected` gives 429 `document_busy`. The slot was 1 after every probe. |
| 16 MiB default cap vs. legitimate traffic | **PASS** | I enumerated the routes myself via `app.routes`. The only multipart routes are transcribe, assess, extract-doc and the shadowing attempt, and each has an explicit cap; the shadowing cap is `MAX_SHADOWING_UPLOAD_BYTES` 10 MiB + 64 KiB, matching the handler. The other 49 body routes (account, lesson, chunks, library items/progress/repair, study-bank bulk, review, speaking, topics, integration, dictionary, ai chunk suggestions, media discover, extract, segment/tts) all take JSON with no base64 media. There are no HTTP backup or restore or import upload routes; backup is CLI-only. The frontend sends only small JSON plus the shadowing recording. |

### D1 MINOR: the child's output is not bounded

**Location:** `document_worker.py:169-189` (`capture_output=True`, then `json.loads`) and `app.py:620`.

**Evidence:**
- A synthetic DOCX of 235 KiB, holding 45 MiB of XML with CJK text and staying under the 50 MiB declared cap, returns **15.1 M characters**.
- Calling `run_extraction` directly shows a parent tracemalloc peak of 203 MiB. The child's stdout is `ensure_ascii` JSON, so CJK expands to 6 bytes per character.
- End to end through `/api/extract-doc` the response is 43 MiB, with parent VmHWM going from 121 to 311 MiB (that figure includes the TestClient side).
- At 25 MiB of XML the parent peak is 115 MiB; at 10 MiB it is 44 MiB.

**Why it matters:** the child's RLIMIT_AS does not bound what the parent receives. With the slot at 1 this is one request of roughly 200–300 MiB at a time, which is survivable but large for a 1 GB host. No learning-material flow needs millions of characters.

**Fix:**
- Cap the extracted text in the child, for example `LANGUAGE_AI_LIMIT_DOC_MAX_CHARS`, default 500k–1M characters, returning 422 `document_too_large` when exceeded.
- Send `ensure_ascii=False` UTF-8.
- In the parent, reject stdout longer than about 4× the cap.

**Test:** the CJK DOCX above should give 422 and a parent peak under 64 MiB.

### D2 MINOR: a missing parser dependency is reported as an unreadable document

**Location:** `document_worker.py:147-152`.

**Evidence:** `probe_child2.py` showed the log line `parser raised ModuleNotFoundError` and the client received 422 `document_unreadable`.

**Why it matters:**
- The same thing happens when python-docx or pypdf is absent from the interpreter, for example in a CORE-only install from #120.
- It also happens when the dependencies live in user site-packages, because the child runs with `-s`.
- The user is told the file is broken when in fact the capability is missing.

**Fix:** map ImportError in the child to a distinct code, surfaced as 503 `document_worker_unavailable`, or later V2-05's `capability_disabled`.

**Test:** monkeypatch the child interpreter to one without the parsers and expect 503.

### NOTE D3: no filesystem or process sandbox in the child

**Suggestion:** add cheap hardening in `_apply_rlimits`: `RLIMIT_FSIZE=0`, `RLIMIT_NOFILE` around 32, and `RLIMIT_NPROC` where available. This is optional; it is no regression.

## 3. The merge commit adds nothing beyond main

`diff <(git diff 1fcaac9 e604acb) <(git diff 7f6b1d5 4b919da)` is byte-identical: the merge's net change against main is exactly the reviewed e604acb change.

`git diff 7f6b1d5 1ba2d4c --name-only` lists only these 5 files: `backend/app.py`, `backend/services/document_worker.py`, `backend/services/limits.py`, `backend/tests/test_resource_limits.py` and `docs/V2-04-RESOURCE-LIMITS.md`.

`git merge-tree --write-tree origin/main 1ba2d4c` is clean, and main is still `7f6b1d5`.

The GitHub API reports all three new commits as `verification.verified=true`.

## 4. The stray WAV (NOTE D4)

- **What it is:** blob `2a7db886effa01d39dfecebc16e5129106f57613`, 160,044 bytes, added in `65e74e6` and deleted in `1ba2d4c`. Its file name is the worker's JSON config argv: `{"ext": ".pdf", "pdf_max_pages": 3, ...}`.
- **Content:** RIFF/WAVE PCM, mono, 16 bit, 16 kHz, 80,000 frames (5.0 s). Every sample byte is `0x00`, i.e. digital silence. It is synthetic and harmless, with no voice, PII or secret.
- **Cause:** the tests' `_fake_ffmpeg` replaces the global `subprocess.run` and writes a WAV to `command[-1]`. During development it intercepted the worker's spawn and wrote to a path named after the config argument, in the repo-root cwd.
- **Current fix:** `document_worker._run_child = subprocess.run` is bound at import (`document_worker.py:31`). I ran the full suite at 1ba2d4c and afterwards `git status --porcelain` showed nothing untracked; only gitignored `__pycache__/` and `backend/storage/` are present. So the tests no longer write into the repo.
- **Residual fragility:** the fake ffmpeg still writes to whatever `command[-1]` is. Suggested hardening for the tests: `assert command[0] == "ffmpeg"` inside `_fake_ffmpeg`, plus a session-scoped autouse fixture that fails if `git status --porcelain` changes.
- **History:** the blob remains in branch history (`65e74e6`). AGENTS.md says not to commit generated runtime media. **Recommendation: squash-merge #119**, so main never contains the blob. If merge commits must be kept, then rewriting the branch (dropping the blob from `65e74e6`) needs an explicit force-push authorisation from the Owner. I do not consider it a merge blocker given the content above.

## 5. Known-unfixed list (docs/V2-04-RESOURCE-LIMITS.md "Deferred")

Every item from r1 that was not fixed is now listed, with accurate wording:
- persistent quotas
- V2-05 capabilities
- per-IP limits for segment/ipa
- no ffmpeg wall-clock timeout
- the `/api/assess` stderr and exception leak (I confirmed the body is now capped)
- F6 slot released on cancellation
- F8 LRU reset
- F9 segment CPU
- PDF CPU bombs bounded only by the child's limits
- per-process limits under multi-worker deployments

The platform fallback (macOS does not enforce RLIMIT_AS; Windows has no `resource` module) is documented at lines 88-89.

Not listed: D1 output size, D2 missing-dependency mapping, D3 no FS sandbox, and NOTE D5. **D5:** uvicorn still drains bodies sent to routes that never read them; for example `/api/transcribe/` gets 405 after the full 60 MiB is drained, because the cap only fires when the app reads. That costs bandwidth only. All four should be added to the list or fixed.

The new strict unknown-variable check affects no existing config. A grep of every remote branch finds `LANGUAGE_AI_LIMIT_` only in this PR, in #120 (which carries the same files) and in the review docs. #106 has no such keys.

## 6. Full suite (CI-equivalent)

- Environment: Python 3.12 venv-full, PostgreSQL 16 at 127.0.0.1:5544, DB `lap_test_r1`, with `AI_MODE=mock CLOUD_P1_REQUIRE_POSTGRES=1 CLOUD_BACKUP_REQUIRE_PG_TOOLS=1 CLOUD_DRILL_DISPOSABLE=yes`.
- Result at 1ba2d4c: **1122 passed, 9 skipped in 162.02 s**.
- `audit_skips.py`: tests=1131, skipped=9, allowed=9, failures=0, errors=0, exit 0.
- The 9 skips are the allowlisted real-dictionary smoke tests.
- The new Linux-only and POSIX-only `skipif` markers did not trigger on Linux, which is why there are 0 extra skips.
- Delta against e604acb: +28 tests.

## 7. CI on 1ba2d4c (`check-runs?filter=latest`)

All 17 runs are `completed/success` and all run on `1ba2d4c`:
- The 5 required checks: Backend and tenant isolation (head), Backend and tenant isolation (merge), Frontend regression (head), Frontend regression (merge), Browser E2E gate (0009 + 0014).
- The 5 browser projects: chromium-desktop, firefox-desktop, webkit-desktop, mobile-chromium, **mobile-webkit**, plus the Browser matrix summary.
- Also green: chromium (PostgreSQL 0009 and 0014), the Backup/restore/0014 rollback drill, Resolve head/target, Resolve exact release candidate, and collection.

The old Speaking overflow failure is gone now that the branch includes #114.

## Not checked

- Real Whisper and edge-tts. No outbound calls were made in this delta.
- macOS and Windows fallback behaviour.
- Multi-worker deployments.
- The Caddy front from #106.
- #120's integration of these files; that is a separate review.
- Codex review.
