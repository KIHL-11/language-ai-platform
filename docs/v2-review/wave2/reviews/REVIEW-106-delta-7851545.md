# Delta review: PR #106 at 7851545 (small fix round)

| | |
|---|---|
| PR | KIHL-11/language-ai-platform#106, branch `claude/phase9-deployment-engineering` |
| BASE (delta) | `59056b993ab1c53249a5d4e610124ce2a11edb6e` (previous review: REVIEW-106-delta-59056b9.md) |
| HEAD | `7851545e17ec3791bdd5be60288f664b1fd58f13` (= `origin/claude/phase9-deployment-engineering` after fetch, confirmed) |
| TREE | `06134bb0dc3aea722421c510e8ebfccb3ea0b404` (confirmed) |
| Range | `59056b9..7851545`, 3 commits (`5effede`, `1f74ff8`, `7851545`), 10 files, +576/−88 |
| Reviewer | independent Claude subagent (not the author) |
| Date | 2026-12-17 |
| **Verdict** | **APPROVE-WITH-NITS.** No BLOCKER and no MAJOR. One new MINOR: **U-1**, the pin checker misses a matrix entry that lacks the checksum key. CORE and the build-tools method are still **pending Owner / independent review**. R-1 (rulesets) is still OPEN. |

> This review does **not** replace the Codex review. Native `security_review` is still **null**.
>
> I did not push, comment, merge, run anything as root on the host, or start systemd. I used `gh api` REST only. The one exception was a read-only anonymous `git clone` of the public `astral-sh/setup-uv` repository to read its source at the pinned SHA.
>
> I worked in the detached worktree `/tmp/claude-0/s/387629362149/scratchpad/wt-rev106`, now at 7851545. My new scripts are in `/tmp/claude-0/s/387629362149/scratchpad/mut8/`: `run8.py`, `run8.out`, `uvprobe.py` and `ownerprobe.py`. The CI logs are in `/tmp/claude-0/s/387629362149/scratchpad/rv78/`.

## 1. Status of earlier findings

### uv checksum (A2-2 residual, MINOR): RESOLVED

- **Where the checksum is set:**
  - `release-build.yml` sets `uv_sha256` on every matrix entry and passes `checksum: ${{ matrix.uv_sha256 }}`.
  - `deploy-validate.yml` (the locks job, which runs on x86_64) sets the x86_64 checksum as a literal.
  - The source of truth is `compile-locks.sh:25-34`.
- **The CI logs show it was passed.** The Build + attest x86_64 job (154698135742) shows `checksum: aed32e5d…` for `uv-x86_64-unknown-linux-gnu.tar.gz`. The Build + attest aarch64 core job (154698135697) shows `checksum: 2eefc2d3…` for the aarch64 archive. The Lockfiles job shows `aed32e5d…`.
- **setup-uv at the pinned SHA `d0cc045d…` really enforces it.** In `src/download/checksum/checksum.ts`, `validateChecksum` hashes the downloaded archive whenever the `checksum` input is non-empty. If the hash differs it **throws** ("Checksum for … did not match"), before uv is used. `download-version.ts:105` calls it after the download.
- **Two caveats (NOTE):**
  1. An **empty** checksum skips verification silently: the action falls back to its known-checksums list, which has no entry for 0.13.17. This is what makes U-1 below matter.
  2. A hit in the runner's tool cache (`tc.find`, `download-version.ts:26`) is used **without** any checksum. The logs show "Downloading uv …", so there is no cache hit on GitHub-hosted runners. Self-hosted runners are excluded by the trust policy.
- **The pinned values.** You confirmed them against the official `.sha256` files. I did not re-download the archives.

### Pin-check nit (`*.yml` only, single quotes only): RESOLVED, with one new gap (U-1)

`deploy/scripts/check-uv-pins.py` scans `*.yml` and `*.yaml`, works per step, accepts any quoting, requires a checksum and fails when there are no steps at all. It passes on the tree (8 tests OK). My bypass probes (`mut8/uvprobe.py`):

| Probe | Checker result | Real effect |
|---|---|---|
| **A matrix entry that does not set `uv_sha256`** (for example a fifth entry added later) | **PASSES** | setup-uv gets an empty checksum, so **uv is not verified**. This is **U-1, MINOR**. |
| `uses: Astral-sh/setup-uv@v6` (owner in a different case) | PASSES | GitHub resolves the owner case-insensitively, so this would be unchecked. NIT. |
| Flow-mapping step `- {uses: astral-sh/setup-uv@v6}` | PASSES | Unchecked. NIT. |
| setup-uv inside a composite action (`.github/actions/*/action.yml`) | PASSES (not scanned) | Unchecked. NIT. None exist today. |
| `pip install uv` or `curl` in a `run:` step | PASSES (out of scope) | Unchecked. NIT. None exist today. |
| Reusable workflow from another repository | PASSES (out of scope) | NOTE. |
| `checksum: ${{ env.X }}`, an empty matrix value, or `version: *anchor` | refused | Correct. |
| Literal x86_64 checksum on an arm runner | PASSES | Harmless: setup-uv fails the download. |
| Multi-document YAML | n/a | GitHub workflows do not support multiple documents. |

**Suggested fix for U-1.** In `matrix_entries`, collect every entry of the matrix that drives the setup-uv job, and refuse an entry that lacks the key. As a defence in depth, add a step in `release-build.yml` that runs `test -n "${{ matrix.uv_sha256 }}"`. Mutant U1 (`*.yaml` no longer scanned) also survives, so the `.yaml` branch is untested.

### N-a5 (orphan quarantine; an empty releases root): RESOLVED

- **Current and previous are protected.** `_active_release_ids` (`:843`) refuses when the `current` or `previous` link exists but is dangling or missing. I killed this with mutant C3.
- **Every orphan means refuse.** When every staged record would be an orphan, the commit is refused (`:923`), which covers an empty or wrong releases root. I killed this with mutant C4.
- **Quarantine instead of deletion.** An orphan is written to `<state>/quarantine/<name>.<UTC>-<rand>` with `O_EXCL|O_NOFOLLOW` (file 0600, directory 0700) and audited as `RESTAMP_ORPHANED` with its path and sha256. Only then is it unlinked from `verified/`. Mutants C5 (file mode 0644) and C7 (no quarantine copy) are killed.
- **Quarantine outside `verified/` is the right choice.** `commit_restamp`, `production_lint` and `check` all scan `verified/`, and nothing reads `quarantine/`. It also sits under the root-only 0700 state directory. The README says correctly that a quarantined file must not be copied back, and that the way back is `reverify`.
- **Is there still a path that destroys a staged record?**
  - Only a record bound to **another policy** is deleted. That is by design: the old records are still valid then, and re-running `--upgrade-tools` regenerates the staged ones.
  - A moved record is unlinked only after its bytes are in place under the final name.
  - If writing the quarantine copy fails (ENOSPC), an OSError is raised **before** any unlink.
  - A crash after the quarantine write but before the unlink just quarantines the record again on the next run.
- **Is there a path that exits 0 having moved nothing?** Only when there are no staged records, or only stale or `*.tmp-*` ones. Both are correct outcomes.
- **NIT:** `--production-lint` does not mention files waiting in `quarantine/`. An operator relies on the `RESTAMP_ORPHANED` line in the audit log.

### N-a6 (read once, then write exactly the checked bytes): RESOLVED. The owner branch was untested; I added a probe.

- **One open.** `_read_staged` (`:788`) opens once with `O_NOFOLLOW|O_NONBLOCK|O_CLOEXEC`. It then calls `fstat` and requires S_ISREG, and under `check_owner` also uid 0 and no group/other write.
- **No re-open.** `check_release(record=)` (`:653`) does not open the path again.
- **Exact bytes written.** Phase 2 writes the checked `raw` bytes with `_write_bytes_atomic` (`:837`).
- **Mutants:** C2 (`O_NONBLOCK` dropped) is killed by the FIFO test, which does not hang. C6 (phase 2 re-reads the path) is killed.
- **`check_owner=True` is untested, confirmed.** My mutants **C1** (the owner/mode check removed) and **C8** (`trusted_path(verified)` skipped) **survive** the 91 tests.
  - `mut8/ownerprobe.py` exercises the C1 branch. It mocks `trusted_path` and `load_policy` and calls `commit_restamp(check_owner=True)` on a staged record that is group-writable (0666) or owned by uid 1000. On HEAD it gets 3/3 OK, and the record is left in place. On the C1 mutant 2 of its 3 tests fail, so the probe kills C1.
  - **Recommendation:** add it, or an equivalent, to `test_verify_release.py`.
  - C8 needs root-owned parent directories, so it fits the VM suite better.

### Equivalence claims for the author's survivors in mut7

| Mutant | My judgement | Reason |
|---|---|---|
| A2 (`record_file` ignored) | **Equivalent: agreed** | `commit_restamp` now always passes `record=`, so `rec_file` is used only for the "staged" hint, and that hint is suppressed when `record_file` is given. Side note: `record_file` is now practically dead in that call. |
| A13 (no `isdir(releases)` guard) | **Equivalent: agreed** | With the releases root missing, every staged record would become an orphan, and the every-orphan guard (`:923`) refuses. A record cannot be moved without the root, because `check_release` fails first. |
| B7 (no `rid` guard for `""`, `.`, `..`) | **Equivalent: agreed** | `releases/""`, `releases/.` and `releases/..` always `lexists`, so none of them is ever classified as an orphan. |

## 2. New findings

- **U-1 MINOR:** the pin checker accepts a matrix with an entry that has no `uv_sha256`, and for that entry setup-uv would skip verification silently. Details and fix in §1.
- **U-2 NIT:** the pin checker's scope stops at owner-case variants, flow-mapping steps, composite actions and `run:` installs. None of these exist today.
- **N-a7 NIT:** the `check_owner=True` branches (C1, C8) and the quarantine directory chmod (C9) are untested. C9 matters only for a pre-existing quarantine directory with another mode.
- **NOTE:** with this commit's epoch the eng-to-ipa wheel digest is `5e9e2107…` on all builds. That matches the per-commit reproducibility described in the last review (`ec07f285…` was for the previous commit's epoch).

## 3. Mutation table (new mutants, `mut8/run8.py`)

| # | Mutant | Result |
|---|---|---|
| C1 | `_read_staged`: owner/mode check removed (**check_owner=True**) | **SURVIVED** in the suite; **killed** by `ownerprobe.py` (2 of its 3 tests fail) |
| C2 | `O_NONBLOCK` dropped | killed (FIFO test) |
| C3 | dangling current/previous not refused | killed |
| C4 | every-orphan guard removed | killed |
| C5 | quarantine file mode 0644 | killed |
| C6 | phase 2 re-reads the path | killed |
| C7 | orphan unlinked without a quarantine copy | killed |
| C8 | `trusted_path(verified)` skipped (**check_owner=True**) | **SURVIVED** (N-a7) |
| C9 | quarantine directory not chmod 0700 | SURVIVED (near-equivalent: `makedirs` already uses 0700) |
| U1 | check-uv-pins: `*.yaml` not scanned | **SURVIVED** (untested) |
| U2 | check-uv-pins: a run with no steps accepted | killed |
| U3 | check-uv-pins: literal checksum need not be a pinned value | killed |
| U4 | check-uv-pins: version not compared | killed |
| U5 | check-uv-pins: matrix value need not match its arch | killed |

**run8: 10/14 in the suite** (11/14 counting `ownerprobe.py`).

## 4. Exact counts

| Suite | Result |
|---|---|
| `test_verify_release.py` (local, Python 3.13.18, uid 0) | **Ran 91 tests, OK** (claim: 91) |
| `mutation-sec07.py` | **103/103 killed** (claim: 103/103) |
| `test_lockfile_tool.py` | **Ran 11 tests, OK** |
| `test_check_uv_pins.py` | **Ran 8 tests, OK** |
| `check-uv-pins.py` on the tree | OK |
| `reproduce-sec07.sh` | REPRODUCED, then FIXED |
| `run.py` / `run2.py` / `run3.py` | **46/48** (R29 and R37 equivalent) / **20/20** / **10/10** |
| Author's `mut7/run5b.py` / `run6b.py` | **22/24** (survivors A2 and A13) / **15/16** (survivor B7). All three are equivalent; I agree. |
| My `run8.py` | **10/14**; C1 killed by `ownerprobe.py` |
| `uvprobe.py` | 11 probes, results in §1 |
| CI check runs for 7851545 | **34, all success** |
| SEC-07 job (154698135165) | 91 tests OK, 103/103 |
| Lockfiles job (154698134765) | uv-pins 8 tests OK; `OK every setup-uv pins version and checksum`; lockfile tool 11 OK |
| Release + deployment, FULL and CORE, both arches | `validate-deployment (systemd, …): 150 passed, 0 failed` (×4) |

## 5. NOT VERIFIED

1. I did not download the uv 0.13.17 archives and recompute their sha256 myself. I relied on your confirmation and on setup-uv's enforcement in CI.
2. The `check_owner=True` path end to end, with real root-owned parent directories (C8). My probe mocks `trusted_path`.
3. A real empty `checksum` reaching setup-uv in CI. U-1 is derived from the setup-uv source and from my checker probe; I did not run it.
4. `commit-restamp` and quarantine on the VM outside test mode; the formal (main/tag) attestation path; Python 3.12 tarfile behaviour (I tested on 3.13).
5. The Codex review and the native `security_review`, which is still **null**.

## 6. Recommended next steps

1. U-1: refuse a matrix entry without `uv_sha256`, and add `test -n` on the matrix value in `release-build.yml`.
2. Add `ownerprobe.py`'s cases as unit tests, plus a `*.yaml` test for check-uv-pins.
3. Owner: review CORE and the build tools (both still pending), decide A2-1, and close R-1.
