# Independent delta re-review #2: PR #119 (V2-04)

| Field | Value |
|---|---|
| PR | KIHL-11/language-ai-platform #119 (Draft, open) |
| HEAD reviewed | `ac00bd9912520fdd0697985d2c51fa99f236b780` (parent `1ba2d4c`, reviewed earlier in REVIEW-119-delta.md) |
| Base | main `7f6b1d58e5b10454b6945d80f4d3f3c0a214bce1` (unchanged; `git merge-tree` against it is clean) |
| Reviewer | Independent Claude reviewer `r1` (not the implementer); read-only on GitHub |
| Date | 2026-12-15 |
| Verdict | **APPROVE-FOR-MERGE-CANDIDATE** |

This is not a native `security_review`, which stays null. It does not replace the Codex review.

- Worktree: `/tmp/claude-0/s/387629362149/scratchpad/rv-r1e`
- Probe scripts, all in `/tmp/claude-0/s/387629362149/scratchpad/rv-r1-work/`:
  - `probe_delta2.py` and `probe_delta2b.py`: the D1, D2, timeout and temp-file probes.
  - `mk_surrogate_pdf.py`: builds synthetic PDFs with a hand-written ToUnicode CMap, one of which produces a lone surrogate.

## Severity counts

BLOCKER 0, MAJOR 0, MINOR 0, NOTE 3.

## Scope of ac00bd9

ac00bd9 is one commit that changes 5 files, all within this lane:
- `backend/app.py`: the `max_chars` argument, a 503 mapping and one message string.
- `backend/services/document_worker.py`
- `backend/services/limits.py`: the `doc_max_chars` default 1,000,000 with ceiling 50,000,000, and a re-export.
- `backend/tests/test_resource_limits.py`: +161 lines. The only new skip is `skipif(win32)`, which does not trigger on Linux CI.
- `docs/V2-04-RESOURCE-LIMITS.md`

Nothing else is touched. GitHub reports the commit as `verification.verified=true`.

## D1: child output is now bounded (FIXED)

| Probe | 1ba2d4c | ac00bd9 |
|---|---|---|
| 235 KiB DOCX, 45 MiB of CJK XML (15.1 M chars) | 200, 43 MiB response, parent VmHWM +190 MiB | **422 `document_too_large` in 0.7 s; 122-byte response; parent VmHWM 247 → 247 MiB (flat)** |
| Legitimate ~990k CJK chars | n/a | 200, 2.97 MB response. This is valid output just under the cap; at 3 bytes per UTF-8 character it is 2.97 MB, well under the 6,004,096-byte output cap and RLIMIT_FSIZE. |
| 1,000,200 chars (just over) | n/a | 422 `document_too_large` |

**Can RLIMIT_FSIZE break a legitimate extraction?** No. The cap is `max_chars × 6 + 4096` bytes. UTF-8 needs at most 4 bytes per character, and `json.dumps(ensure_ascii=False)` escapes only control characters, as `\uXXXX` (6 bytes). So text of `max_chars` characters always fits.

stderr shares the same per-file limit. A traceback is a few KB, and any pyc files Python writes are small, so neither can approach it. `RLIMIT_NOFILE=64` was enough for every probe and every test, including the real pypdf and python-docx imports.

## D2: a missing parser is now a 503 (FIXED)

The child was run with the venv-core interpreter, which has no pypdf or python-docx:

- DOCX gives 503 `{"code":"dependency_missing","capability":"document.docx","message":"This feature is not installed on this server."}`
- PDF gives 503 `{"code":"dependency_missing","capability":"document.pdf",...}`

Neither response contains a package name or a path.

- `_import_parser` (`document_worker.py:89-98`) maps only `ImportError.name == module` to dependency-missing. A broken transitive import becomes 503 `document_worker_unavailable`.
- The parent accepts a capability only from its own allowlist (`document_worker.py:289-293`), so a worker reporting an unknown capability is treated as unavailable rather than trusted.

## New temp-file path

| Check | Result | Evidence |
|---|---|---|
| Creation, mode and location | PASS | `tempfile.TemporaryFile()` lives in the parent's temp dir. On Linux it is O_TMPFILE or created and unlinked atomically via `mkstemp`, so it has no name. A spy showed `/proc/self/fd/N` → `/tmp/#221224 (deleted)` with mode `0o600`. |
| Symlink and race issues | PASS | The file has no path: it is never reopened by name and never passed to the child as a path. The child only inherits fd 1 and fd 2. There is nothing for a symlink attack or a race to target. |
| Cleanup on every path | PASS | Both files are inside a `with` block. I checked the normal, timeout (wall 1 s, kills in 1.0 s, 422 `document_too_complex`), dependency-missing, child-exit and parent-exception (`_run_child` raising RuntimeError, giving 422 `document_unreadable`) paths. In every case `/tmp` entries stayed 47 → 47, the slot returned to 1 and no `services.document_worker` process was left. The unnamed inode is freed on close, and also by the kernel if the server crashes. |
| Oversized output is rejected before being read | PASS | `stdout.seek(0, SEEK_END)` is compared with the cap before `read()` (`document_worker.py:271-276`). |
| No paths leak into responses | PASS | Every response body above contains only `code`, `message` and, for D2, `capability`. stderr goes to the server log only (its last 500 bytes). |

## NOTEs

- **N1, lone surrogates.** pypdf decodes ToUnicode CMaps with `surrogatepass`, so a crafted PDF can return text containing a lone `\ud800`. `mk_surrogate_pdf.py` confirms this: pypdf returns `'A\ud800A'`. At ac00bd9 the child's `.encode("utf-8")` raises, the child exits non-zero, and the client gets 422 `document_too_complex`. That code is misleading, but the outcome is a stable 4xx.
  - At 1ba2d4c the same file failed later, while Starlette rendered the JSON, and came back as 503 `cloud_session_unavailable` (in personal mode). So ac00bd9 improves on it, and this is not a regression.
  - Suggested fix: run `text.encode("utf-8", "replace").decode()` in the child, or encode with `errors="surrogatepass"` and use `"replace"` on the parent side. Test: the synthetic surrogate PDF should give 200 with U+FFFD.
- **N2, soft limits only.** `_apply_rlimits` lowers only the soft limits and leaves the hard limits at their old values. Parser code that reached code execution could raise the soft limits back. Setting `(value, value)` would close this cheaply. The parsers do not normally run arbitrary code, so this is defence in depth.
- **N3, earlier NOTEs still open.** D3 (no namespace or seccomp sandbox), D4 (the stray WAV remains in branch history; I still recommend a squash merge) and D5 (uvicorn drains bodies on routes that never read them) are now all recorded accurately in the docs' known-unfixed and delta-review sections.

## Test evidence

Full backend suite, CI-equivalent setup:
- Environment: Python 3.12 venv-full, PostgreSQL 16 at 127.0.0.1:5544, DB `lap_test_r1`, with `AI_MODE=mock CLOUD_P1_REQUIRE_POSTGRES=1 CLOUD_BACKUP_REQUIRE_PG_TOOLS=1 CLOUD_DRILL_DISPOSABLE=yes`.
- Result: **1132 passed, 9 skipped in 165.07 s**.
- `audit_skips.py`: tests=1141, skipped=9, allowed=9, failures=0, errors=0, exit 0. The 9 skips are the allowlisted real-dictionary smoke tests.
- Delta: +10 tests compared with 1ba2d4c.
- `git status --porcelain` after the run: empty.

## CI on ac00bd9 (`check-runs?filter=latest`)

All 17 runs are `completed/success` on `ac00bd9`:
- The 5 required checks: Backend and tenant isolation (head and merge), Frontend regression (head and merge), Browser E2E gate (0009 + 0014).
- The 5 browser projects: chromium-desktop, firefox-desktop, webkit-desktop, mobile-chromium, mobile-webkit, plus the summary.
- Also green: chromium (PostgreSQL 0009 and 0014), the Backup/restore/0014 rollback drill, Resolve head/target, Resolve exact release candidate, and collection.

## Not checked

- macOS and Windows fallbacks.
- Multi-worker deployments.
- #120 integration of these files; that is a separate review.
- Codex review.
