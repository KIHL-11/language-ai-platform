# Cloud release gate: exact-version acceptance in CI

This replaces the hand-pinned E2E gate (`E2E_APP_SHA`, `E2E_APP_TREE`, `E2E_APP_BASE_MAIN` and `E2E_REQUIRED_HEADS` in the workflow file). Those pins went stale on the first merge after #102. Now every run **resolves** what it certifies from the live repository and **proves it again** at the start and at the end. Nothing in a workflow file needs re-pinning.

## What a run certifies

| Trigger | Certified target |
|---|---|
| push to `main` | The pushed commit. It must still be the tip of `main`, otherwise the run fails: a newer push has its own run. |
| `pull_request` into `main` | The PR head merged `--no-ff` into the **current** tip of `main`. This is read from the API, not taken from GitHub's possibly stale merge ref. Same-repository PRs only. |
| `workflow_dispatch`, `target=main` | The current `main`. |
| `workflow_dispatch`, `target=104` | PR #104 merged into the current `main`. |
| `workflow_dispatch`, `target="96 97 95"` | An integration candidate: the PRs merged in that order into the current `main`. |

Optional dispatch inputs:
- `expected_main`: refuses to run unless `main` is exactly that commit.
- `expected_heads`: refuses to run unless the PR heads are exactly those commits.

`.github/scripts/release_target.sh` builds the candidate with a fixed identity and fixed dates, so the same inputs always give the same commit. Every job rebuilds it and must reach the resolved commit **and** tree; the candidate is never pushed.

## Fail-closed rules

The single check to read, and the one to make required, is **`Browser E2E gate (0009 + 0014)`**. It passes only when all of the following hold:

1. **Resolution.** The resolve job succeeded.
2. **Both profiles passed.** Both `chromium (PostgreSQL 0009)` and `chromium (PostgreSQL 0014)` concluded `success`. `skipped`, `cancelled`, `failure` or a missing result is a failure.
3. **Exact browser test counts.** Each profile ran exactly 7 + 1 + 1 + 1 Playwright tests, all passing, with zero skipped and zero flaky. That is 20 browser executions in total, checked by `e2e/scripts/require_test_counts.mjs` on Playwright's JSON report.
4. **Outbox regression.** The outbox retention check reports exactly 11 checks on each profile.
5. **Complete evidence.** Each of the 4 phases has a manifest for each profile. Every manifest names the resolved candidate commit, its tree, the database profile and the harness, and lists exactly the expected evidence files.
6. **No stale baseline.** `main` and every PR head are re-read after the browser jobs finish and still equal what was resolved.
7. **Start and end checks.** Each chromium job also refuses a moved baseline before it starts testing and again after it finishes.

The decision itself is `e2e/scripts/release_gate_verdict.mjs`, a pure function with 33 unit tests. They cover:
- skipped, cancelled, empty and missing job results;
- a stale `main` and stale PR heads;
- missing profiles and phases;
- evidence naming a different commit, tree, profile, harness or phase;
- missing or extra evidence files;
- a short outbox check;
- Playwright and node test counts that are short, skipped, flaky or cancelled.

These are unchanged:
- the 0009 and 0014 database profiles;
- evidence redaction and the scan before any upload;
- the OTP-mask probe;
- one artifact per profile.

The browser jobs are no longer limited to the two gate branches or to `e2e/**` paths. They run for every PR into `main`, every push to `main`, and on demand.

## Required checks (proposal; no ruleset change in this PR)

| Check | Workflow | Runs on | Why it is safe to require |
|---|---|---|---|
| `Browser E2E gate (0009 + 0014)` | `cloud-browser-e2e-sandbox.yml` | every PR into main, every push to main | Never skipped. A skipped or cancelled leg turns it red. |
| `Backup, restore and 0014 rollback drill` | `cloud-backup-drill.yml` | every PR into main, every push to main (path filter removed) | Single job, never skipped. It tests the same exactly-resolved candidate and refuses a stale baseline after the drill. |
| `Backend and tenant isolation (merge)` | `phase8-cloud-foundation.yml` | every PR into main (the `**/*.md` path filter is removed, so docs-only PRs also produce it) | Runs the full suite. Matching PostgreSQL 16 tools are required, and any skip outside the allowlist fails it. |
| `Frontend regression (merge)` | `phase8-cloud-foundation.yml` | every PR into main (no path filter) | Tests, lint and build. |
| `collection` | `cloud-browser-e2e-collection.yml` | every PR into main, every push to main | Exactly 26 scanner tests, 33 gate tests and 10 discovered browser tests. |

Making these required is a GitHub ruleset change, which needs Owner authorization. This PR does not touch rulesets.

Use `strict_required_status_checks_policy: true` ("require branches to be up to date before merging"). The gate certifies the PR merged into main *as main was when the checks ran*. Check results do not re-run by themselves when main moves later. Without the up-to-date requirement, a PR whose checks passed against an older main could be merged into a newer one that no check has ever seen. With it, every merge is preceded by checks on exactly the result being merged.

### Backup drill policy

- **Required for every PR into main.** The path filter is removed. Docs-only or frontend-only PRs therefore also run the drill (about 2–3 minutes). This is deliberate: a required check that does not run sits "expected" forever, and an optional one is not a gate.
- **What it runs:** the drill workflow (61 backup tests plus 37 drill checks on runner-local PostgreSQL 16 on loopback).
- **Overlap with Phase 8:** the Phase 8 backend job now also runs all 61 backup tests, including the full drill test, so a backend PR is covered twice.
- **Drilling an arbitrary commit:** `workflow_dispatch` with `ref=<sha>` drills exactly that commit. This makes no baseline claim and is meant for forensic re-runs.

## PostgreSQL client version mismatch: fixed, not skipped

Before this change, Phase 8 ran on `ubuntu-latest` (`pg_dump` 18) against a `postgres:16` service container. The backup tooling correctly refuses a client of a different major version, so **17 backup tests were skipped** in Phase 8.

Phase 8's backend job now:
- runs on `ubuntu-24.04`, which ships PostgreSQL 16;
- starts a runner-local PostgreSQL 16 on loopback, because the drill guard does not accept a published container port as loopback;
- sets `CLOUD_PG_BIN=/usr/lib/postgresql/16/bin`, `CLOUD_BACKUP_REQUIRE_PG_TOOLS=1` and `CLOUD_DRILL_DISPOSABLE=yes`.

`.github/scripts/audit_skips.py` reads the junit report and fails the job on **any** skip outside its allowlist. The allowlist holds only the opt-in real-dictionary smoke tests (9), which need data CI must not have. A missing report or zero tests also fails.

Expected hosted result: 0 backup skips. Everything else runs, and only the 9 allowlisted skips remain.

## Not covered

These remain separate release gates (see the production readiness report):
- the historical 61/61 browser suite;
- production TLS and proxy;
- real email;
- the real hosting platform;
- the production 0014 migration;
- Real-Mac.
