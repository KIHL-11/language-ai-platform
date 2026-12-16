# V2-04 · Input and compute resource limits (SEC-01..SEC-04)

Source findings: `docs/v2-review/04-SECURITY-AND-OVERENGINEERING.md` (review
branch), SEC-01..SEC-04. Implementation: `backend/services/limits.py`,
`backend/services/document_worker.py` (isolated parser child), route handlers
in `backend/app.py`, tests in `backend/tests/test_resource_limits.py`.

## Limits

All limits are enforced server-side, in both deployment modes unless noted.
Each is an integer env variable read once at startup; an empty/unset value
keeps the default, anything else that is not an integer in `1..ceiling`
stops the server from starting (`ValueError` at import of `app`). Only ASCII
digits are accepted, and an unknown `LANGUAGE_AI_LIMIT_*` name (a typo) also
stops startup.

| Env variable (`LANGUAGE_AI_LIMIT_…`) | Default | Applies to | Response |
|---|---|---|---|
| `TRANSCRIBE_MAX_BYTES` | 25 MiB | `/api/transcribe` upload | 413 `upload_too_large` |
| `TRANSCRIBE_MAX_SECONDS` | 600 | decoded audio length | 422 `audio_too_long` |
| `ASR_CONCURRENCY` | 1 | local ffmpeg + Whisper jobs per process | 429 `asr_busy`, `Retry-After: 5` |
| `EXTRACT_DOC_MAX_BYTES` | 10 MiB | `/api/extract-doc` upload | 413 `upload_too_large` |
| `PDF_MAX_PAGES` | 200 | PDF page tree | 422 `document_too_many_pages` |
| `DOCX_MAX_UNCOMPRESSED_BYTES` | 50 MiB | sum of declared sizes in the DOCX central directory, checked before parsing (cheap pre-check only) | 422 `document_too_large` |
| `EXTRACT_DOC_CONCURRENCY` | 1 | document parser children per process | 429 `document_busy`, `Retry-After: 5` |
| `DOC_PARSE_MEMORY_BYTES` | 512 MiB | parser child `RLIMIT_AS` (Linux) | 422 `document_too_complex` |
| `DOC_PARSE_CPU_SECONDS` | 20 | parser child `RLIMIT_CPU` (POSIX) | 422 `document_too_complex` |
| `DOC_PARSE_TIMEOUT_SECONDS` | 30 | parser child wall clock, then killed | 422 `document_too_complex` |
| `API_BODY_MAX_BYTES` | 16 MiB | body of any other `/api/*` request | 413 `upload_too_large` |
| `DOC_MAX_CHARS` | 1,000,000 | characters extracted from one PDF/DOCX (child stops early; parent also caps the child's stdout at 6 bytes/char + 4 KiB before reading it) | 422 `document_too_large` |
| `TTS_MAX_CHARS` | 2000 | `TTSReq.text` | 422 (validation) |
| `TTS_CLOUD_REQUESTS_PER_MINUTE` | 30 | cloud only, per authenticated user, upstream (cache-miss) requests | 429 `tts_rate_limited`, `Retry-After` |
| `SEGMENT_MAX_CHARS` | 2000 | `SegReq.text`, `SegReq.answer` | 422 (validation) |
| `IPA_MAX_CHARS` | 64 | `/api/ipa?word=` | 422 (validation) |

Fixed body caps (not env-configurable): `/api/assess` = transcribe cap +
64 KiB; `/api/library/items/{id}/shadowing/attempt` = its existing 10 MiB
handler cap + 64 KiB; `/api/tts` and `/api/segment` = 64 KiB. If the parser
child cannot be started (or its parser install is broken) the route returns
503 `document_worker_unavailable`. If pypdf or python-docx is not installed
(CORE-only install, V2-R1) it returns 503 with the V2-R1 contract
`{"code": "dependency_missing", "capability": "document.pdf" | "document.docx"}`
and no package name or path.

`DOC_MAX_CHARS` = 1,000,000 is roughly a 400-page book of English prose. No
frontend flow calls `/api/extract-doc` today, and text practice / lesson use
needs passages, not millions of characters; a whole book is still accepted,
while the review's 235 KiB DOCX that expanded to 15.1 M CJK characters
(a 43 MiB response) is refused.

Errors use the existing `detail={"code", "message"}` contract. Unparseable
documents return 422 `document_unreadable`; transcode/ASR failures return
`code` `transcode_failed` / `asr_failed`. Exception text, ffmpeg stderr and
file paths go to server logs only, never to the client.

## Design choices

- **Body guard before identity.** FastAPI parses and spools a multipart body
  before it resolves route dependencies, so a handler-level cap alone would
  still let an unauthenticated client make the server read an unbounded
  body. `BodySizeLimitMiddleware` refuses a declared `Content-Length` over the
  cap without reading, and cuts a chunked body off at the first byte over the
  cap (file cap + 64 KiB multipart framing; 64 KiB for the JSON bodies of
  `/api/tts` and `/api/segment`; 16 MiB for every other `/api/*` body). The
  streamed 413 carries `Connection: close`, so the server stops reading
  instead of draining the rest. Paths are matched with `root_path` stripped,
  like Starlette's router. The handler then enforces the exact file cap.
- **Documents are parsed in a child process.** A DOCX under the 50 MiB
  declared cap can still amplify through lxml/python-docx (review r1: a
  108 KiB upload cost 114 s and +2618 MiB RSS in the server process), and
  `zipfile` inflates a lying entry in one call before truncating it. So
  `_extract_doc_text` runs `python -m services.document_worker` with the
  upload on stdin, an allowlisted environment (no credentials) and a
  wall-clock timeout; the child lowers its own `RLIMIT_AS`/`RLIMIT_CPU`
  before importing a parser. Exhaustion becomes 422 `document_too_complex`
  and the server process RSS does not move. One child per process at a time
  (429 otherwise). A streaming `iterparse` extractor would be cheaper but
  changes python-docx's paragraph semantics; it is not needed for safety.
- **PDF pages are counted after flattening.** For encrypted PDFs pypdf's
  `len(reader.pages)` is the unverified `/Count`; the child counts the
  flattened page list it actually parses.
- **Duration from decoded audio, not headers.** ffmpeg runs with
  `-t <max+1>`, which bounds its own decode work, and the resulting 16 kHz WAV
  length is compared to the limit. Container durations can lie and are absent
  for MediaRecorder WebM, so a separate ffprobe pass would add work without
  being trustworthy.
- **429 instead of a queue for ASR.** A queued request keeps its upload in
  memory and parks a threadpool worker; on a 1 vCPU / 1 GB host the waiting
  requests themselves become the exhaustion. One slot per process, immediate
  429 with `Retry-After`. The slot is held across transcode + recognition and
  released in `finally`.
- **TTS rate limit counts upstream calls only.** Cache hits make no outbound
  request and are not counted. Personal mode (single local user) has no rate
  limit; the length limit applies in both modes. The current frontend sends
  only a single lemma to `/api/tts` and does not call `/api/transcribe`,
  `/api/extract-doc`, `/api/segment` or `/api/ipa`, so no client change is
  needed.
- **Platform fallback.** Linux enforces all three child limits. macOS does
  not enforce `RLIMIT_AS`, and Windows has no `resource` module; there the
  wall-clock timeout and the concurrency slot are the bound, and a
  pathological document can still use a lot of memory in the child (never in
  the server process). No path is hardcoded: the child is `sys.executable`
  with the backend directory as working directory.

## Personal mode

The size, duration, page, length and concurrency limits also apply in
personal mode: they protect the local machine, no existing test asserted the
old unbounded behavior, and the shipped frontend stays far inside them. Only
the TTS rate limit is cloud-only.

## Deferred (not in V2-04)

- Persistent per-account daily quotas (transcription minutes, TTS characters)
  — need storage; deferred with V2-03/P-2 (no migration, no cleanup worker).
- Capabilities endpoint and `capability_disabled` 503 for local ASR / edge-tts
  in the free cloud profile — V2-05.
- Per-IP rate limiting for the unauthenticated `/api/segment` and `/api/ipa`
  — needs a trusted proxy/forwarded-header decision first.
- ffmpeg has no wall-clock timeout (`subprocess.run` without `timeout=`).
- `/api/assess` still returns ffmpeg stderr and exception text to the client
  (route outside this lane; its body is now capped).
- Cancelling the transcribe task (shutdown, an outer timeout) releases the
  ASR slot while the ffmpeg/Whisper thread may still run; a client
  disconnect does not cancel it (review r1 F6).
- The TTS limiter evicts the least recently used identity beyond 10,000
  keys, which resets that identity's window (F8; needs 10,000 accounts).
- `/api/segment` at 2,000 characters costs up to ~0.5 s CPU and is
  unauthenticated (F9; per-IP limiting above).
- D3 (delta review): the parser child has no filesystem or network sandbox;
  it runs with the server user's privileges. It now also gets
  `RLIMIT_FSIZE` (= the output cap) and `RLIMIT_NOFILE` = 64 on POSIX, but no
  namespace/seccomp isolation. The parsers do not write files, so this is no
  regression from in-process parsing.
- D4 (delta review): commit `65e74e6` added a stray ~160 KB synthetic WAV
  (named after the worker's JSON config) that `1ba2d4c` removed; it stays in
  branch history. Whether to squash on merge is an Owner decision; no history
  was rewritten.
- D5 (delta review): uvicorn still drains a body sent to a route that never
  reads it (e.g. `POST /api/transcribe/` gets 405 only after the whole body
  is drained), because the cap only fires when the app reads. Bandwidth
  only, no memory; a reverse-proxy body limit (#106 Caddy `max_size`) covers
  it in deployment.
- PDF CPU bombs inside the page cap (complex content streams) are bounded by
  the child's CPU/wall-clock limits only.
- The in-process limiter and both slots are per process; a multi-worker
  deployment multiplies them.

## Review follow-up (r1)

Independent review r1 of `e604acb` (CHANGES-REQUIRED). Fixes are in the
commit after the `origin/main` merge on this branch.

| Finding | Fix | Regression test |
|---|---|---|
| F1 BLOCKER DOCX XML amplification; no parser timeout; no extract-doc concurrency bound | `services/document_worker.py`: child process with `RLIMIT_AS`/`RLIMIT_CPU`, wall-clock kill, allowlisted env; `EXTRACT_DOC_SLOT` → 429 `document_busy` | `test_f1_*` (reviewer's 49 MiB `<w:p/>` sample → 422 in about 1 s, server peak RSS growth < 64 MiB; timeout; CPU limit; concurrency; worker start failure; env allowlist) |
| F2 MAJOR encrypted PDF `/Count` bypass | count the flattened pages actually parsed | `test_f2_*` (encrypted 300-page PDF with `/Count 1` → 422) |
| F3 MINOR sibling routes unbounded | caps for `/api/assess`, the shadowing upload pattern, 16 MiB default for other `/api/*` bodies | `test_f3_*` |
| F4 MINOR `root_path` bypass | match on the path with `root_path` stripped | `test_f4_*` |
| F5 NOTE drain after 413 | `Connection: close` on the streamed 413 | `test_f5_*` |
| F7 NOTE Unicode digits, typos | ASCII-only digits; unknown `LANGUAGE_AI_LIMIT_*` fails fast | `test_f7_*` |
| F10 NOTE slot release coverage | (behaviour already correct) | `test_f10_*` |
| F6, F8, F9 NOTE | documented above as known-unfixed | — |

Delta review of `1ba2d4c` (APPROVE-FOR-MERGE-CANDIDATE with 2 MINOR):

| Finding | Status | Regression test |
|---|---|---|
| D1 MINOR child output unbounded | fixed: `DOC_MAX_CHARS` in the child, UTF-8 JSON, stdout/stderr to temp files, parent rejects stdout over the byte cap before reading it, `RLIMIT_FSIZE` on the child | `test_d1_*` (CJK DOCX → 422 `document_too_large`, server RSS flat) |
| D2 MINOR missing parser reported as unreadable | fixed: 503 `dependency_missing` + capability; broken transitive import → 503 `document_worker_unavailable` | `test_d2_*` (real child with the import blocked) |
| D3 NOTE no FS sandbox | partly: `RLIMIT_FSIZE`, `RLIMIT_NOFILE`; rest known-unfixed | `test_d3_*` |
| D4 NOTE stray WAV in history | Owner decision | — |
| D5 NOTE drain on non-reading routes | known-unfixed | — |

Route inventory for the default body cap (F3): the only multipart uploads
are `/api/transcribe`, `/api/assess`, `/api/extract-doc` and the shadowing
attempt, and each has its own cap. Every other body-accepting route
(`lesson`, `library`, `study-bank` bulk, `chunks`, `speaking`, `topics`,
`review`, `integration`, `media discovery`, `realtime`, `account`,
`config/azure`, `extract`) takes JSON without base64 media, so 16 MiB leaves
a wide margin over any legitimate request.
