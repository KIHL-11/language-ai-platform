# Cloudflare Study Backend

A small Cloudflare Worker with D1 for one person: Words & Chunks (Study Bank v3),
Daily Review and the AI Chunk Organizer for pasted text. It runs next to the local
FastAPI backend, which keeps media, transcription, lessons, Library, dictionary and
speaking. The frontend does not use this Worker yet.

Status: tested offline only. It has not been deployed, and has not been run against a
real Cloudflare account, a remote D1 database or a real LLM provider.

## Develop

Node 24 or later.

```bash
cd cloudflare
npm ci
npm run typecheck
npm test
```

Tests are offline: SQL runs on real SQLite (`node:sqlite`) with D1's limits added, and
any unmocked network access fails. `test/fixtures/python-vectors.json` and
`src/html-entities.ts` are generated from the Python implementation by
`scripts/generate_python_vectors.py`. That script only runs against a copy of `backend/`
outside any Git worktree, named on the command line; its header has the commands. It
refuses to run while `PYTHONPATH` is set, or if Python can find a `services` package
anywhere else. Links and junctions in the path are refused, so on macOS use the resolved
path (`/private/tmp`, not `/tmp`). Its safety tests need Python 3.11 or later on `PATH`.

## Configure

`wrangler.toml` holds non-secret settings and a placeholder `database_id`. Secrets go in
`.dev.vars` (ignored by Git, see `.dev.vars.example`) or `wrangler secret put`.

| Name | Secret | Purpose |
|---|---|---|
| `APP_ACCESS_TOKEN` | yes | Bearer token. Missing or blank: every authenticated endpoint answers 503. |
| `ALLOWED_ORIGINS` | no | Exact origins, comma separated. `*` is ignored. |
| `AI_PROVIDER`, `AI_MODEL` | no | `groq`, `gemini` or `lyrouter`, and one allowed model. Empty provider: AI off. |
| `GROQ_API_KEY`, `GEMINI_API_KEY`, `LYROUTER_API_KEY` | yes | Provider keys, only for accounts without billing. |
| `AI_VERIFIED_FREE_KEY_SHA256` | yes | SHA-256 digests of the keys you checked. Unlisted keys are never used. |
| `GROQ_FREE_MODELS`, `GEMINI_FREE_MODELS` | no | Can narrow the built-in allowlist, not extend it. |
| `LYROUTER_*` | no | Reserved slot, off until the flag, URL, model and key are all set and allowlisted. |

Never put the access token in a `VITE_*` variable: those are published in the bundle.

## API

`GET /api/deployment` is public and returns `{"mode":"personal"}`. Everything else under
`/api/` needs `Authorization: Bearer <token>`. Errors are `{"detail": ...}`.

| Method and path | Notes |
|---|---|
| `GET /api/study-bank/items` | `kind`, `language`, `active` (default true), `library_item_id`, `search` |
| `POST /api/study-bank/items/bulk` | 1-100 items, all or nothing |
| `PATCH /api/study-bank/items/:id` | needs `expected_revision` in the body |
| `DELETE /api/study-bank/items/:id` | needs `?expected_revision=` |
| `GET /api/review/summary`, `GET /api/review/queue` | |
| `POST /api/review/items/:id/rate` | needs `expected_review_count` |
| `POST /api/ai/chunk-suggestions` | `manual_text` only |
| `GET /api/ai/chunk-suggestions/:batch_id` | |
| `POST /api/ai/chunk-suggestions/:batch_id/decisions` | `accept`, `edit_and_accept`, `reject` |

## Differences from the local backend

- The token decides the owner. `user_id` from the client is ignored, and responses carry
  the constant `personal-owner`.
- `expected_revision` is mandatory for PATCH and DELETE, as in the FastAPI cloud mode.
- The unique key includes `target_language`, as in PostgreSQL. The local JSON store
  leaves it out.
- There is no Learning Library to check media provenance against. The Worker only checks
  that the saved words occur in the submitted sentence, in order for chunks and
  contiguously for words. It trusts the rest of the snapshot.
- Saving does not sync to Chunk Memory.
- Timestamps always have three decimals (`2026-01-01T00:00:00.000Z`).
- 422 details have FastAPI's `type`/`loc`/`msg` but never echo the input. NUL characters
  and lone surrogates are rejected.
- A card whose stored record would exceed 1.8 MB is refused with 422 (D1 rows are limited
  to 2 MB).
- Any unusable model output is a 502. FastAPI answers 422 when the model returns a phrase
  without words.
- Gemini is called through its OpenAI-compatible endpoint instead of `generateContent`.
- Groq uses `openai/gpt-oss-20b`. The backend's `llama-3.1-8b-instant` is no longer
  available to free accounts.

## Concurrency

D1 does not treat an UPDATE that matches no row as an error, so the rest of a batch would
still commit. Every multi-statement write therefore starts with a guard (`Db.guard`) that
violates a NOT NULL constraint when the data changed since it was read. That rolls back
the whole batch. The guard covers every stored card a request relies on, including cards
that need no change. A bulk save then reads again and retries, and answers 409 after three
attempts. A chunk decision answers 409 at once and leaves the candidate undecided.

Saving 100 new items takes 2 statements, resending 100 unchanged ones takes 2, updating
100 takes 3 and a mix of new and changed takes 4. Very
large payloads are split by size. The Worker refuses to run more than 48 statements per
request, counting each statement inside a batch.
