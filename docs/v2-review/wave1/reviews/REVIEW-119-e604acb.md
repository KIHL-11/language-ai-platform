# Independent review: PR #119 (V2-04, SEC-01..04 resource limits)

| Field | Value |
|---|---|
| PR | KIHL-11/language-ai-platform #119 (Draft, open), branch `claude/v2-04-resource-limits` |
| HEAD reviewed | `e604acb91f6537791daa532acd902139dd994135` (single commit) |
| Base | `1fcaac9c1afb2710c8ba85a917a366feacb318d7` (merge-base); current main `7f6b1d58e5b10454b6945d80f4d3f3c0a214bce1` |
| Reviewer | Independent Claude reviewer `r1` (not the implementer). I did not write any of this code. |
| Date | 2026-12-15 |
| Verdict | **CHANGES-REQUIRED** |

This is not a native `security_review`, which stays null. It does not replace the Codex review.

Worktree: `/tmp/claude-0/s/387629362149/scratchpad/rv-r1` (detached at e604acb). Probe scripts are in `/tmp/claude-0/s/387629362149/scratchpad/rv-r1-work/`: `probe_http.py`, `probe_docs.py`, `probe_docx_mem.py`, `probe_slot.py` and `probe_misc.py`. None were added to the repo, and I made no GitHub writes.

## Severity counts

BLOCKER 1, MAJOR 1, MINOR 2, NOTE 6.

## Scope checked

| # | Focus item | Result | Evidence |
|---|---|---|---|
| 1 | Upload size limit bypass | **PASS for the four targeted routes; one latent bypass (F4); uncovered sibling routes (F3)** | Tests ran against a real uvicorn 0.49 + Starlette 1.10 server over raw sockets (`probe_http.py`). A chunked 60 MiB body to `/api/transcribe` or `/api/extract-doc` gets 413 `upload_too_large` with the middleware cap (26279936 / 10551296) in personal mode, in unauthenticated cloud mode and in authenticated cloud mode. `Content-Length: 100MiB` with no body gets 413 without reading. With `Expect: 100-continue` + 100 MiB the server returns 413 and sends no 100 Continue. Duplicate CL `10`/`1e8` gets 400 from uvicorn before the app. CL+TE is framed as chunked and bounded. `/api/%74ranscribe` is decoded by uvicorn, so the cap applies (413). A query string makes no difference (413). `/api/transcribe/`, `/API/transcribe` and `//api/transcribe` get 405 from the SPA fallback; no handler reads the body. A chunked 5 MiB JSON body to `/api/tts` gets 413. Multipart overhead is file cap + 64 KiB, and the handler enforces the exact file cap via `read_upload_capped`. Matching is exact on `scope["path"]`, which includes `root_path`, so a `--root-path` deployment bypasses the middleware (F4). Not covered: `/api/assess`, `/api/library/items/{id}/shadowing/attempt` and every JSON POST route (F3). |
| 2 | Resource release after 413 | **PASS** (NOTE F5) | Before/after counts of `tmp*` files in the temp dir were 1/1 after all oversize probes, so the spooled parts were closed. Starlette's MultiPartParser closes `_files_to_close_on_error`. A 413 raised from `limited_receive` propagates through FastAPI's body parsing and is rendered by ExceptionMiddleware (no 500). The ASR slot is acquired only after the upload is read (`app.py:499`), so a 413 cannot leak it. After a mid-stream 413, uvicorn keeps draining and discarding the rest of the body on the keep-alive connection: all 60 MiB were accepted by the socket and the connection was not closed (F5). |
| 3 | ASR concurrency and failure recovery | **PASS** (NOTE F6, F10) | `probe_slot.py`: real ffmpeg on garbage gives 400 `transcode_failed`, slot=1. ffmpeg missing (FileNotFoundError carrying a path) gives 500 `asr_failed` with no path in the body, slot=1. Whisper raising RuntimeError with a path gives 500 `asr_failed`, slot=1. Duration over the limit gives 422, slot released (existing test). In a real-socket test (personal mode, and cloud mode where BaseHTTPMiddleware is in the stack), 3 clients disconnected mid-recognition. They did not cancel the handler, so the slot was held until Whisper finished; `whisper_max` stayed 1. The next 3 parallel requests got 429, 429, 200 with `Retry-After: 5`. Explicit task cancellation does release the slot while the threadpool job keeps running (F6). `BoundedSemaphore.acquire(blocking=False)` is thread-safe and is only called on the event loop. Multi-worker multiplication is documented. |
| 4 | PDF/DOCX parsing | **FAIL** (F1 BLOCKER, F2 MAJOR) | A DOCX that lies about `file_size` (declares 1000 bytes, really inflates to 200 MB) gets 422 `document_unreadable` in 0.28 s. That PASS confirms zipfile truncates at the declared size and the CRC check fails. Corrupt PDF/DOCX gives a stable 422 with no exception text (PASS). Small DOCX bodies under the 50 MiB declared cap still amplify enormously through lxml/python-docx: 49 MiB of `<w:p/>` (108 KiB upload) took **114 s and +2618 MiB peak RSS** (F1). An encrypted PDF (empty user password) whose `/Count` is edited down to 1 bypasses the page cap. pypdf returns `/Count` for encrypted files, and 3000 pages were fully parsed (F2). `/api/extract-doc` has no concurrency bound. The doc's "not parser CPU time on pathological-but-small inputs" understates the memory risk. |
| 5 | TTS rate limit and tenant isolation | **PASS** (NOTE F8) | The key is `_identity.authenticated_user_id`, which is server-derived from the trusted verifier (`identity.py:84-129`). No client header is involved, and in cloud mode a principal is always present (otherwise 401/503). The limit applies in cloud mode only. The existing test shows the two tenants are independent. Cache hits make no upstream call, and the cache key is (text, voice, rate), so a cache hit cannot be used to buy upstream calls. Memory is bounded by `max_keys=10_000` and a deque of at most `limit` entries per key. LRU eviction resets an evicted key's history (F8). Personal mode has no rate limit; this is documented and tested. |
| 6 | Env limit validation | **PASS** (NOTE F7) | `0`, `-1`, `1e3`, `3.0`, `+5`, `abc` and over-ceiling values all raise ValueError at import, and `test_server_refuses_to_start_with_invalid_limit` covers a subprocess start. Empty or whitespace keeps the default. Gaps: `５` (full-width) is accepted as 5, `²` raises a raw `int()` ValueError (still fail-fast), and misspelt variable names are silently ignored (F7). |
| 7 | Known-unfixed list accuracy | **FAIL (incomplete)** | Every item listed is real. `/api/assess` still returns ffmpeg stderr (`app.py:420`) and `str(ex)`. There is no parser subprocess or timeout. `subprocess.run` for ffmpeg has no `timeout=` (`app.py:325`). There are no persistent quotas and no per-IP limits. Multi-worker multiplication is real. Missing from the list: (a) DOCX XML memory amplification and the lack of an extract-doc concurrency bound (F1); (b) the encrypted-PDF page-cap bypass (F2); (c) the same pre-dependency unbounded body read on `/api/assess`, the shadowing upload and all JSON POST routes (F3); (d) the `root_path` dependency (F4). |
| 8 | Regression | **PASS** | Full suite results are below. Frontend (`frontend/src/api`) calls only `/api/tts` (dictionary.ts:75, a single lemma, well under 2000 chars and 64 KiB) and the shadowing upload, which this PR does not touch. Nothing in `frontend/src` calls `/api/transcribe`, `/api/extract-doc`, `/api/segment` or `/api/ipa`, so the PR's claim holds. |

## Findings

| ID | Sev | Location (at e604acb) | Finding |
|---|---|---|---|
| F1 | **BLOCKER** | `backend/services/limits.py:41`, `:241-253`; `backend/app.py:553-557` | The DOCX limit (50 MiB of declared uncompressed bytes) does not prevent a decompression or XML-amplification DoS on the target host. |
| F2 | **MAJOR** | `backend/app.py:550` | `PDF_MAX_PAGES` can be bypassed with an encrypted PDF: pypdf's `len(reader.pages)` returns the unverified `/Count`. |
| F3 | MINOR | `backend/app.py:50-55`, `:400-409`; `services/api/library_api.py:225-258` | The body guard covers only 4 exact paths. `/api/assess`, the shadowing upload and JSON POST routes still read unbounded bodies before dependencies run (including unauthenticated cloud requests), and the known-unfixed list does not mention it. |
| F4 | MINOR | `backend/services/limits.py:127` | The cap lookup uses `scope["path"]`, which includes `root_path`. Under `uvicorn --root-path` the middleware never matches. |
| F5 | NOTE | `backend/services/limits.py:142-151` | A mid-stream 413 carries no `Connection: close`, so uvicorn drains the rest of the body. |
| F6 | NOTE | `backend/app.py:499-523` | Task cancellation releases the ASR slot while the ffmpeg/Whisper thread keeps running. |
| F7 | NOTE | `backend/services/limits.py:67-82` | Unicode digits are accepted, and misspelt `LANGUAGE_AI_LIMIT_*` names are silently ignored. |
| F8 | NOTE | `backend/services/limits.py:229-231` | LRU eviction at `max_keys` resets an evicted identity's window. |
| F9 | NOTE | `backend/app.py:659-668` | `/api/segment` at 2000 chars takes 0.47 s in the worst case I found, is unauthenticated and has no rate limit. Per-IP limiting is correctly deferred. |
| F10 | NOTE | `backend/tests/test_resource_limits.py:485-497` | The slot-release test covers only the duration-reject path. |

### F1 BLOCKER: the DOCX limit does not stop XML amplification

**Evidence** (`probe_docx_mem.py` calls `app._extract_doc_text` directly; Python 3.12, python-docx 1.2.0, lxml 6.2.1):

```
empty 4MiB xml,  upload 41 KiB:  9.4 s,  rss_peak_delta=223 MiB
empty 8MiB xml,  upload 47 KiB:  19.3 s, rss_peak_delta=441 MiB
para 10MiB xml,  upload 65 KiB:  17.7 s, rss_peak_delta=218 MiB
para 45MiB xml,  upload 169 KiB: 84.4 s, rss_peak_delta=923 MiB   -> HTTP 200 via /api/extract-doc (82.8 s)
empty 49MiB xml, upload 108 KiB: 114.4 s, rss_peak_delta=2618 MiB  (accepted: 49 MiB < 50 MiB cap)
```

"empty" means `<w:p/>` repeated. "para" means `<w:p><w:r><w:t>x</w:t></w:r></w:p>` repeated.

**Why it matters:** SEC-02 is about a malicious docx (zip bomb) tying up parser CPU and memory on a 1 vCPU / 1 GB host. One authenticated user can upload a 108 KiB file that needs about 2.6 GiB and about 2 minutes of CPU. On the target host the kernel OOM-kills the single backend process, which takes the service down for every tenant. `/api/extract-doc` has no concurrency slot, so parallel requests multiply this. The docs say the zip bomb is handled ("the declared total ... bounds what python-docx can decompress"), but decompressed bytes are not the resource that runs out.

**Minimal fix (any of these):**
- (a) Lower the default substantially, for example to 2 MiB per `word/document.xml`, and add an element-count cap. Even 4 MiB of XML produced +223 MiB in my runs, so a byte cap alone stays weak.
- (b) Better: drop python-docx for extraction and stream `word/document.xml` with `lxml.etree.iterparse` (`resolve_entities=False`, `huge_tree=False`). Clear elements as you go, collect only `w:t` text, and stop at an element or character budget.
- (c) Also run document parsing in a subprocess with `RLIMIT_AS` and a wall-clock timeout, behind a `ConcurrencySlot`. This is the deferred item, but it is the only robust bound.

**Regression test idea:** build a synthetic DOCX with N×`<w:p/>` that stays under the byte cap. Assert 422 `document_too_large`, or assert that tracemalloc peak stays below X MiB and the handler returns within Y seconds. Add a test that a second concurrent extract-doc call gets 429.

### F2 MAJOR: the PDF page cap can be bypassed with an encrypted PDF

**Evidence** (`probe_docs.py`): pypdf writes 3000 blank pages with RC4-128 encryption (user password `""`), and the probe edits `/Count 3000` to `/Count 1` at the same length.

```
PDF 201 plain:                      422 document_too_many_pages
PDF 3000 encrypted honest /Count:   422 document_too_many_pages
PDF 3000 encrypted /Count -> 1:     400 "没有可提取的文字" (all 3000 pages parsed, 0.62 s, 370 KiB file)
```

**Cause:** in pypdf 6.13.2, `_doc_common.py:348-349` returns `self.root_object["/Pages"]["/Count"]` when `is_encrypted`. pypdf decrypts with the empty password automatically, so the extraction loop then walks the whole flattened page tree. A 10 MiB file can hold tens of thousands of pages, and with real content that becomes a page-proportional CPU cost.

**Fix:** count the pages that are actually flattened. Either force flattening (`reader.flattened_pages` after `reader._flatten()`), or simply count inside the extraction loop: `for i, page in enumerate(reader.pages): if i >= cap: raise DocumentLimitError(...)`. Optionally reject encrypted PDFs outright.

**Test idea:** the same synthetic encrypted PDF with a falsified `/Count`, expecting 422 `document_too_many_pages`.

### F3 MINOR: sibling upload and JSON routes have no body guard (missing from the known-unfixed list)

**Evidence** (raw socket, chunked 60 MiB):

```
cloud, no verifier: /api/assess                             -> 503 cloud_identity_not_configured, after reading all 60 MiB (5.3 s)
cloud, no verifier: /api/library/items/x/shadowing/attempt  -> 503, after reading all 60 MiB
personal:           both of the above                       -> 422, after reading all 60 MiB
personal and cloud: POST /api/extract (JSON) 60 MiB         -> no response within 10 s; the whole body is read into memory
```

**Why it matters:** the PR's stated design ("FastAPI parses and spools a multipart body before it resolves route dependencies") applies equally to these routes. When a browser session policy is installed, `BrowserSessionBoundary` rejects unauthenticated POSTs before the body is read, which is why this is MINOR. Authenticated cloud users, personal mode and cloud-without-policy are still unbounded. The scope was SEC-01..04, but the known-unfixed list is presented as complete and omits this.

**Fix:** add a default cap for every request with a body (for example 1 MiB), plus explicit larger caps for `/api/assess` and the shadowing pattern. The latter needs prefix or regex matching. Alternatively, list the gap explicitly as deferred.

**Test:** a chunked oversize POST to `/api/assess` and to `/api/extract` gets 413.

### F4 MINOR: the cap lookup depends on `root_path`

**Evidence:** with `uvicorn.Config(root_path="/lap")`, a chunked 60 MiB upload to `/api/transcribe` got 413 with the handler cap `26214400` instead of the middleware cap `26279936`, after the whole 60 MiB had been accepted (5.3 s, no read timeout). The full multipart body was parsed and spooled before the handler refused it. Starlette routes on `get_route_path(scope)`, which strips `root_path`, while the middleware looks at the raw `scope["path"]`. No current deployment file uses `--root-path`, so this is latent.

**Fix:** `from starlette._utils import get_route_path`, or strip `scope.get("root_path")` yourself.

**Test:** a `TestClient(app, root_path="/x")` chunked upload is cut off at the middleware cap.

### F5–F10 NOTEs

- **F5:** a streamed 413 is sent without `Connection: close`, so uvicorn keeps reading and discarding the rest. In the probe, all 60 MiB were accepted after the 413 and the connection stayed open. That costs bandwidth but no memory. Fix: add a `connection: close` header to the HTTPException, or send the 413 directly from the middleware and stop.
- **F6:** in `probe_slot.py`, cancelling the `api_transcribe` task gives slot=1 while the Whisper thread is still running. Client disconnects did not trigger cancellation (verified in both modes), so this only matters on shutdown or under an outer timeout. Fix: release from the thread's own completion, for example a done-callback on the threadpool future, or document the behaviour.
- **F7:** `str.isdigit()` accepts `５` and `²`. Typos such as `LANGUAGE_AI_LIMIT_TRANSCRIBE_MAX_BYTE` are ignored silently. Use `re.fullmatch(r"[0-9]+", text)` and warn or fail on unknown `LANGUAGE_AI_LIMIT_*` keys.
- **F8:** with `max_keys=3`, a limited key is evicted after 3 other keys and then allowed again. Exploiting this at 10,000 keys needs 10,000 authenticated identities, so I accept it.
- **F9:** `"a"*2000` text plus answer takes 0.47 s; other shapes take 0.02 s. This is acceptable now and covered by the deferred per-IP limiting.
- **F10:** add tests for slot release after `CalledProcessError`, `FileNotFoundError` and a Whisper exception. My probes show all three are correct today.

## Test evidence

- **Full backend suite, CI-equivalent:** Python 3.12 venv-full, PostgreSQL 16 at 127.0.0.1:5544, DB `lap_test_r1`, with `AI_MODE=mock CLOUD_P1_REQUIRE_POSTGRES=1 CLOUD_BACKUP_REQUIRE_PG_TOOLS=1 CLOUD_DRILL_DISPOSABLE=yes`. Result: **1094 passed, 9 skipped in 294.43 s**. `audit_skips.py` reported tests=1103, skipped=9, allowed=9, failures=0, errors=0, exit 0. The 9 skips are the allowlisted `test_dictionary_real_data` smoke tests. This matches the PR body. Baseline at 1fcaac9 is 1053 passed + 9 skipped, so the PR adds 41 tests.
- **Probes:** I ran them as listed above against the real ASGI app under uvicorn 0.49.0, Starlette 1.10.0, FastAPI 0.136.3, python-multipart 0.0.32, pypdf 6.13.2, python-docx 1.2.0 and real ffmpeg.
- **Accidental network attempt:** one probe call (`/api/tts` with 2000 emoji and voice `x`) missed the cache. In personal mode this tried an outbound edge-tts connection, which the sandbox refused (503 `tts_upstream_unavailable`). No audio was synthesised and no paid service was involved. I made no other outbound calls.

## CI on e604acb (gh api check-runs)

- **Success:** Resolve head/target; Backend and tenant isolation (head, merge); Frontend regression (head, merge); Browser E2E gate (0009 + 0014); chromium (PostgreSQL 0009, 0014); Backup, restore and 0014 rollback drill; Browser matrix chromium-desktop, firefox-desktop, webkit-desktop, mobile-chromium; collection; Resolve exact release candidate.
- **Failure:** Browser matrix (mobile-webkit), and therefore Browser matrix summary (non-required).
- **Why mobile-webkit fails:** e604acb is based on 1fcaac9, which predates the Speaking overflow fix merged in #114. Per the gate rules, this failure is **not acceptable** for the final candidate. The branch must be updated onto main 7f6b1d5 and the five required checks plus the five-browser matrix rerun.
- **Merge check:** `git merge-tree --write-tree origin/main(7f6b1d5) e604acb` merges cleanly (no conflicts).

## Not checked

- Real Whisper model inference.
- Real edge-tts behaviour (mocked except for the one refused attempt above).
- Behaviour behind Caddy or nginx from #106 (`max_size 64MB`).
- Multi-worker deployments.
- HTTP/2 and h11 (I tested only uvicorn's default httptools).
- Pathological-PDF CPU bombs beyond the page count.
- Zip64 and overlapping-entry archives. Python 3.12 zipfile rejects overlaps, but I did not probe them.
- The frontend lint and build, and the E2E suites (I relied on CI).
- Codex review.
