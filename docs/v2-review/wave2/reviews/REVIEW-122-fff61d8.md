# Independent review: PR #122 (V2-05 / C7 capabilities contract and optional-dependency degradation)

| | |
|---|---|
| PR | KIHL-11/language-ai-platform#122, branch `claude/v2-05-capabilities`, Draft (confirmed `draft: true`) |
| HEAD reviewed | `fff61d8a34e3d50984cc3dfed91021cba8b925d0` (tree `6e0f48b2d55488c63ab5bcbe066e5e513cdc7a40`) |
| Base | main `69f5fd48cb995aa35c1bfcc8c5ef20787d9e0232` (current main tip; compare: ahead 2, behind 0) |
| Commits reviewed | `a19cad6` (capabilities registry, endpoint, degradation fixes, tests) and `fff61d8` (URL extraction needs ffmpeg; Windows-style missing ffmpeg). Both GitHub-verified signatures (`verified: true, reason: valid`). |
| Reviewer | Independent Claude reviewer subagent. I am not the author, and I worked in my own worktree. This review does not stand in for a Codex review. The native `security_review` is **null, not PASS**. |
| Scope | All 9 changed files (1112+/18-). The net diff against main covers only `backend/`, with no workflow, dependency or migration change. |

## Verdict

**APPROVE-WITH-NITS at `fff61d8a34e3d50984cc3dfed91021cba8b925d0`.**

I found no blocker or major issue. The four Owner priorities for Lane B are met: missing sentence-transformers, missing Azure SDK, the `/api/assess` leak, and CORE / LOCAL AI / PROVIDERS consistency. Authentication, tenant/storage gates, provider gates and resource limits are preserved. The PR has no DB migration and no learning-feature refactor. The minor findings below are pre-existing leaks next to the changed code, or are already listed as follow-ups. None of them is a regression introduced by this PR.

## Findings

### BLOCKER
None.

### MAJOR
None.

### MINOR

1. **`backend/app.py:400-403`: the Azure `Canceled` branch still returns upstream `cancellation_details.error_details` in a 200 body.** This is pre-existing and not touched by the PR. Azure error details can contain the endpoint host (which names the region), connection IDs and transport errors. That is the same class of leak as the Owner's `/api/assess` priority, but on the non-exception path. It is reachable only in personal mode, because the cloud provider gate closes `/api/assess`. Recommendation: map it to a fixed message plus a reason code and log the details. This can be a follow-up, or part of this PR if the Owner reads "assess leak" broadly.
2. **`backend/app.py:316` and `backend/services/api/lesson_api.py:57`: `/api/extract` and `/api/lesson/from-url` still return `str(ex)` on the generic 400.** This is pre-existing and acknowledged in the PR body as a follow-up. Both routes sit behind `require_personal_storage`, so the leak is personal mode only.

### NIT

3. **`backend/services/runtime/capabilities.py:154`: `_closed_by_profile` calls the gate with a synthetic `RequestIdentity(mode=mode)` (no principal).** This is correct today, because both gates look only at `mode`. If a future gate also checks the principal, the report would drift from the route. A comment or an assertion in `test_registry_routes_exist_and_carry_the_declared_profile_gate` would pin the assumption.
4. **`backend/services/media/discovery.py:27` and `subtitle_enrichment.py:23` keep their own capability string literals instead of importing `capabilities.MEDIA_DISCOVERY` / `SUBTITLE_ENRICHMENT`.** A mismatch would still be caught: the contract test compares the route's 503 body with the registry name. A single source would be cleaner.
5. **`capabilities.ENDPOINTS[("POST","/api/extract-doc")]` (`capabilities.py:115`) lists both parsers as a chain.** Per extension only one applies. The probes handle this with subsets, but a frontend consumer that reads ENDPOINTS-like semantics could over-disable. This is only relevant once the frontend follow-up exists.
6. **`/api/capabilities` is `async` and does `find_spec` / `shutil.which` filesystem work on the event loop.** The cost is negligible (10 capabilities), so this is only a note.

### NOTE (checked, no action)

- **Same source for report and route.** `report()` and every route check go through `capabilities.missing_dependency()` → `optional.available()` (find_spec, never imports) and `shutil.which`. The profile reason is computed by calling the same gate functions the routes depend on, and `test_registry_routes_exist_and_carry_the_declared_profile_gate` walks the FastAPI dependants to prove it. The contract test runs real / present / absent:<each of 10> × personal/cloud and checks both directions. Report and route can disagree in these known cases:
  - (a) a document parser reachable only through PYTHONPATH or user site-packages (the parent passes, the `-E -s` child answers its own 503). This is documented.
  - (b) a monkeypatched replacement recogniser, synthesizer, extractor or embedder. This only happens in tests, and follows the existing pattern.
  - (c) a TTS cache hit can answer 200 while edge-tts is reported missing. This is harmless.

  Configured-vs-installed is handled: SDK, then key, then `not_configured`. This deviation from spec 14 C7's reason list is documented and needed for consistency.
- **Information disclosure.** The body is a whitelist: `version`, `deployment_mode`, and for each capability `{group, state, reason}`. It contains no module names, paths, versions, regions, keys or key tails. The 503 `dependency_missing` detail names the capability and never the package. In cloud mode, `pronunciation.azure` reports `disabled_by_profile` before configuration, so key configuration is not revealed there.
- **Identity on `/api/capabilities`.** It uses `IdentityDependency`. In cloud mode, an unconfigured verifier gives 503 `cloud_identity_not_configured`, a verifier that raises `InvalidAuthentication` gives 401, and a verifier that returns None gives 401. An invalid deployment mode gives 503 `deployment_mode_invalid`. Personal mode is open, consistent with the other personal routes. The pre-existing `/api/config/azure` `key_tail` and region exposure is personal-storage gated (closed in cloud) and is not touched here.
- **`/api/assess`.**
  - The order is: provider gate (dependency), then SDK installed, then key, then empty audio, then transcode, then assess.
  - The 500 and 400 bodies are fixed strings. Exception text and ffmpeg stderr go only to `log.exception` / `log.warning`.
  - The decoded wav is unlinked in `finally` (my mutation M18 is killed), and the input temp is cleaned inside `_to_wav16k`.
  - SDK-before-key reveals SDK presence only in personal mode, where `/api/capabilities` reports it anyway. That is acceptable.
  - A broken SDK install, where find_spec passes but the import fails on another module, falls to the generic 500 without a leak.
- **`ffmpeg_not_found()` is not over-broad.**
  - `filename == "ffmpeg"` → True.
  - `filename is None` → True only if `shutil.which("ffmpeg")` is None.
  - Any named non-ffmpeg file (for example a temp file) → False, re-raised, generic 500.

  Mutations M8 (always True), M9 (ignore PATH) and M19 (drop the filename branch) are all killed.
- **Embedder and retriever.**
  - Missing sentence-transformers now gives 503 `retrieval.semantic`, including on an empty store. This is an intentional change from 200 `[]`, made so the route agrees with the report.
  - With sentence-transformers installed, an empty store still gives 200 `[]`.
  - A broken install, where one of the package's own imports is missing, is still a real error.
  - No import at module load: `capabilities` imports only identity, fastapi and document_worker. The subprocess `-I` test proves that `GET /api/capabilities` loads no heavy package.
- **`/api/extract` and `/api/lesson/from-url`.**
  - `ensure_runnable()` runs inside the handler body. FastAPI resolves `PersonalStorageDependency` (identity, then the cloud storage gate) before the handler runs, and the body-size middleware runs before routing.
  - `ensure_runnable()` does no network or file work. It resolves yt-dlp (or a patched `YoutubeDL`) and does a PATH lookup.
  - URL/SSRF validation is still inside `extract_media`, unchanged.
- **`lesson_api.py` line endings.** The file has mixed CRLF/LF endings. Numstat shows 3 additions and 0 deletions, the CR count is 17 before and 17 after, and the original lines are byte-identical.
- **#120 / #121 preservation.** `services/limits.py`, `services/document_worker.py` and `tests/test_resource_limits.py` are unchanged. The transcribe order is still local-Whisper check, then ASR slot, then ffmpeg, and the slot is released in `finally`. Mutation M16b (Whisper check after slot acquisition, no release) is killed. The TTS dependency check still runs before `TTS_CLOUD_LIMITER` (M20 killed). EXTRACT_DOC_SLOT is unchanged. The new parent-side parser check runs before the slot (M14 killed).
- **Test quality.**
  - The autouse `_restore_extractor_exports` fixture snapshots the cached LazyExports names before the test and pops and restores them after. It only undoes state leakage that `monkeypatch.delitem(raising=False)` cannot undo. It adds no assertion and swallows no exception, so it cannot hide a failure.
  - The `test_optional_dependencies.py` change is exactly one line: the patch target `app.available` becomes `optional.available`. That is needed because `app` no longer imports `available`, and the registry calls `optional.available` through the module attribute. The assertions are unchanged.
  - Absent packages are simulated with `sys.modules[name] = None`, which raises a real ModuleNotFoundError. Absent ffmpeg is a real empty-PATH lookup. No failing path is mocked away.
- **Codex V2-05 alignment.** The design (`docs/v2/ARCHITECTURE.md`) asks for a whitelist of profile, version, capability, state and reason codes, which this PR delivers. The PR does not deliver the rest of V2-05: EN/DE fixtures across local/cloud/demo, and the frontend degradation UI. Those are correctly out of this lane.

## Independent mutation tests (my own, applied one at a time, reverted with `git checkout`)

Runner: the full venv. Each mutant ran against `test_capabilities_contract.py`, `test_capability_degradation.py`, `test_optional_dependencies.py` and `test_resource_limits.py` with `-x`. The unmutated baseline is 159 passed.

| ID | Mutation | Result |
|---|---|---|
| M1 | `/api/assess` 500 returns exception text again | KILLED |
| M2 | `/api/assess` 400 echoes ffmpeg stderr again | KILLED |
| M3 | drop the Azure SDK `ensure_installed` in `/api/assess` | KILLED |
| M4 | retriever drops the up-front embedder check (empty-store 200) | KILLED |
| M5 | embedder reverts to `RuntimeError` on a missing package | KILLED |
| M6 | report ignores the profile gate | KILLED |
| M7 | `/api/capabilities` without identity (mode only) | KILLED |
| M8 | `ffmpeg_not_found` always True (over-broad) | KILLED |
| M9 | `ffmpeg_not_found` ignores PATH when filename is None | KILLED |
| M10 | `ensure_runnable` drops the ffmpeg check | KILLED |
| M11 | drop `media.ffmpeg` from the `/api/assess` ENDPOINTS chain | KILLED |
| M12 | key check removed (SDK check only) | KILLED |
| M12b | key check moved before the SDK check | KILLED |
| M13 | report adds `region` | KILLED |
| M14 | `/api/extract-doc` drops the parent-side parser check | KILLED |
| M15 | report ignores binaries | KILLED |
| M16 | Whisper check moved after ASR slot acquisition, with release | SURVIVED (equivalent for this PR: only changes 503 vs 429 when the slot is busy; #120 territory, not a regression of this PR) |
| M16b | Whisper check after slot acquisition, slot leaked | KILLED |
| M17 | `not_configured` reason ignored | KILLED |
| M18 | `/api/assess` stops unlinking the decoded wav | KILLED |
| M19 | `ffmpeg_not_found` drops the POSIX filename branch | KILLED |
| M20 | TTS dependency check removed (limiter first) | KILLED |
| M21 | `/api/extract` drops `ensure_runnable()` | KILLED |
| M22 | `/api/assess` no longer maps a missing ffmpeg to 503 | KILLED |

**22 of the 23 non-equivalent mutants were killed.** The one survivor, M16, is a near-equivalent #120-scope mutant. A test for "slot busy and Whisper missing gives 503, not 429" would kill it. That is optional and would belong to the #120 test set.

## Test evidence (my runs, HEAD `fff61d8`, Python 3.12.3, PG16 at 127.0.0.1:5544, CI env and invocations)

The environment was `AI_MODE=mock`, `CLOUD_P1_REQUIRE_POSTGRES=1`, `CLOUD_BACKUP_REQUIRE_PG_TOOLS=1`, `CLOUD_DRILL_DISPOSABLE=yes`, `CLOUD_PG_BIN=/usr/lib/postgresql/16/bin`, `TEST_POSTGRES_DSN=…lap_test_r1…` and `PYTHONPATH=backend`. The CI helper scripts were copied outside the tested tree.

| venv | passed | failed | allowed skips | unexpected skips | deselected | audit_skips | audit_core_selection |
|---|---|---|---|---|---|---|---|
| full (`core-split/venv-full`) | 1270 | 0 | 9 | 0 | 0 | rc=0 | n/a |
| fresh core+dev (`PIP_CONFIG_FILE=/dev/null`, `pip check` clean) | 1254 | 0 | 9 | 0 | 16 | rc=0 | rc=0, reported=1263 expected=1263 |
| fresh core+dev, ffmpeg removed from PATH (symlink dir without ffmpeg/ffprobe/ffplay) | 1254 | 0 | 9 | 0 | 16 | rc=0 | rc=0, reported=1263 expected=1263 |

These match the author's claims exactly: full 1270/0/9/0, and core 1254/0/9/0/16.

Live probe in the fresh core venv with no ffmpeg on PATH (personal mode):
- `/api/capabilities` reports every LOCAL AI / PROVIDERS capability and `media.ffmpeg` as `dependency_missing`, and `document.pdf` / `document.docx` as available.
- `/api/transcribe`, `/api/assess`, `/api/chunks/search` and `/api/extract` each answer the stable 503 for the first capability in their chain.
- No response body contains a path, package name or stack trace.

No paid API call, no real Realtime session and no network provider call was made.

## CI evidence (`commits/fff61d8…/check-runs`, 21 runs)

All 21 runs are `completed / success`:
- Five Required Checks: collection; Backend and tenant isolation (head and merge); Frontend regression (head and merge); Browser E2E gate (0009 + 0014, chromium PostgreSQL 0009 / 0014); Backup, restore and 0014 rollback drill.
- Backend core-only (head and merge).
- Browser matrix: chromium-desktop, firefox-desktop, webkit-desktop, mobile-chromium, mobile-webkit, and the summary.
- CORE runtime acceptance (x86_64) and (aarch64).
- Resolve head and target commits; Resolve exact release candidate.

## Remaining risks

- The pre-existing leaks in findings 1 and 2 remain in personal mode.
- The frontend does not consume `/api/capabilities` yet. Spec 14 C7's "hide or disable entry points" is still open.
- `offline` is never reported, because no provider reachability probe exists (V2-14).
- The parent and child document-parser view diverges for parsers installed only through PYTHONPATH or user site-packages. This is documented, and the child still fails closed with 503.
- This is a Claude review only. A Codex review and the Owner's authorisation are still needed, and the PR stays Draft.
