# V2-04 · Input and compute resource limits (SEC-01..SEC-04)

Source findings: `docs/v2-review/04-SECURITY-AND-OVERENGINEERING.md` (review
branch), SEC-01..SEC-04. Implementation: `backend/services/limits.py`, route
handlers in `backend/app.py`, tests in `backend/tests/test_resource_limits.py`.

## Limits

All limits are enforced server-side, in both deployment modes unless noted.
Each is an integer env variable read once at startup; an empty/unset value
keeps the default, anything else that is not an integer in `1..ceiling`
stops the server from starting (`ValueError` at import of `app`).

| Env variable (`LANGUAGE_AI_LIMIT_…`) | Default | Applies to | Response |
|---|---|---|---|
| `TRANSCRIBE_MAX_BYTES` | 25 MiB | `/api/transcribe` upload | 413 `upload_too_large` |
| `TRANSCRIBE_MAX_SECONDS` | 600 | decoded audio length | 422 `audio_too_long` |
| `ASR_CONCURRENCY` | 1 | local ffmpeg + Whisper jobs per process | 429 `asr_busy`, `Retry-After: 5` |
| `EXTRACT_DOC_MAX_BYTES` | 10 MiB | `/api/extract-doc` upload | 413 `upload_too_large` |
| `PDF_MAX_PAGES` | 200 | PDF page tree | 422 `document_too_many_pages` |
| `DOCX_MAX_UNCOMPRESSED_BYTES` | 50 MiB | sum of declared sizes in the DOCX central directory, checked before parsing | 422 `document_too_large` |
| `TTS_MAX_CHARS` | 2000 | `TTSReq.text` | 422 (validation) |
| `TTS_CLOUD_REQUESTS_PER_MINUTE` | 30 | cloud only, per authenticated user, upstream (cache-miss) requests | 429 `tts_rate_limited`, `Retry-After` |
| `SEGMENT_MAX_CHARS` | 2000 | `SegReq.text`, `SegReq.answer` | 422 (validation) |
| `IPA_MAX_CHARS` | 64 | `/api/ipa?word=` | 422 (validation) |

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
  `/api/tts` and `/api/segment`). The handler then enforces the exact file cap.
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
- **DOCX zip bomb.** Python's `zipfile` never inflates an entry past its
  declared `file_size`, so the declared total from the central directory
  bounds what python-docx can decompress.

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
- Running document parsing in a time-limited subprocess; an ffmpeg wall-clock
  timeout. Limits here bound input size, pages, decompressed size and decoded
  duration, not parser CPU time on pathological-but-small inputs.
- The in-process limiter and ASR slot are per process; a multi-worker
  deployment multiplies them.
