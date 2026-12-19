# Delta review: PR #106 at c9e824a (SEC-07 round 3 + Lane A2 / V2-R1 step 7)

| | |
|---|---|
| PR | KIHL-11/language-ai-platform#106, branch `claude/phase9-deployment-engineering` |
| BASE (delta) | `38c440c8b72b0cc87fbcfd0f5d6ebb20d7fa4e7c` (previous review: REVIEW-106-delta-38c440c.md) |
| HEAD | `c9e824ab7381841d3605fc3662e2b378b523e557` (= `origin/claude/phase9-deployment-engineering`, confirmed after fetch) |
| TREE | `e38dea4fd7e0304f4a8f1e377dd2de4d722c25ad` (confirmed) |
| Range | `38c440c..c9e824a`, 5 commits, 18 files, +2519/−91. SEC-07 round 3 is `a33c5ad`, `302f608`, `a605cbf` (6 files). Lane A2 is `27f9717`, `c9e824a` (13 files, confirmed). |
| Reviewer | independent Claude subagent (not the author) |
| Date | 2026-12-17 |
| **Verdict** | **APPROVE-WITH-NITS.** No BLOCKER and no MAJOR. CORE stays **pending Owner review**, as the PR itself says. R-1 (rulesets) from the earlier reviews is still OPEN and still blocks any real activation. |

> This review does **not** replace the Codex review. Native `security_review` is still **null**.
> - I did not push, comment on GitHub, merge, install anything to /etc, /usr/local/sbin or /opt, or start systemd. GitHub access was `gh api` REST only.
> - I worked in the detached worktree `/tmp/claude-0/s/387629362149/scratchpad/wt-rev106`, which was clean, at c9e824a.
> - My new probes and mutants are in `/tmp/claude-0/s/387629362149/scratchpad/mut4/` (`probe5.py`, `run4.py`, `run4.out`, `probe5.out`). The CI logs are in `/tmp/claude-0/s/387629362149/scratchpad/rv106c/`.

## 1. Status of earlier findings

| ID | Status | Evidence |
|---|---|---|
| **N-a** (staged `.next` files, crash window, misleading lint) | **RESOLVED** (four nits below: N-a1 to N-a4) | See "N-a evidence" below. |
| **N-b** (VM `previous` = `current`) | **RESOLVED** | The VM step "N-b: previous is a distinct release" passes on both architectures (jobs 154463469384 and 154463469361). The sec07 log shows `reverify f0daf877…-older: REVERIFIED`, followed by `PASS D-1 fix: reverify re-binds the previous release (f0daf877…-older)`. |
| **N-c** (P1/P3/P4/P5/P9 test gaps) | **RESOLVED** | My `run3.py` now kills **10/10** (it was 5/10). The P4 anchor (`{hint}`) was already adapted in `run3.py` and applies exactly once. All five mutants are also in `mutation-sec07.py` (84/84). The tests are real: `assertIs(staged…["test_mode"], True)` for P1; `test_reverify_in_test_mode_writes_a_test_mode_record` for P3; the P4 loop over `test in (False, True)` with `policy_sha256=None`; the `geteuid` mock for P5; tarballs with a missing or symlinked `RELEASE.json` for P9. |
| **D-2** (`forge_record` masking) | **RESOLVED (unchanged, still masks nothing)** | `forge_record` (`validate-deployment.sh:536-544`) is unchanged in this range. It runs only on the CI VM, after the m-2 refusals, and the originals are restored. The new N-a crash-window block restores T0, the policy and `verified/` afterwards, and checks that the restore worked. Neither the CORE job nor `validate-core-release.sh` uses it. No production path reads what it writes. |
| R-1 (rulesets), m-4 remainder, m-5, N-1 tag pattern, N-2 remainder | **OPEN (out of scope)** | Unchanged. |

**N-a evidence.** `commit_restamp` is at `lap-verify-release:777-820`.
- **Loop structure:** it lists `verified/`.
  - For each `<id>.json.next`, it first reads `policy_sha256`.
  - A staged record bound to another policy is put on the stale list and **never** used.
  - Every other staged record goes through the full `check_release(…, record_file=staged)` under the installed policy, with the real `test` flag. Outside test mode that includes `lint_policy --formal` and `record_problem`, plus `verify_tree` and the comparison of the record with `RELEASE.json`/`MANIFEST.v2`.
  - Only after every check passes does the second loop run `os.replace`. Then stale files and `*.tmp-*` files are unlinked, `verified/` is fsynced, and `RESTAMP_COMMITTED` is audited.
- **Idempotence:** a second run returns `{moved: [], removed: []}`, as the unit test shows and the VM confirms.
- **Hint (`:656-667`):** `check` names `--finish-restamp` when a `.next` exists.
- **`production_lint` (`:997-1004`):** names `.json.next` and `.tmp-*` files explicitly. The misleading "harness variant id" message from the earlier review is gone.
- **CLI:** `:1105`.
- **`lap-install-host`:** `--finish-restamp` (`:45-49`); `--upgrade-tools` now calls `commit-restamp` instead of a shell `mv` loop (`:88-91`).
- **README:** the crash-window section (`:83-89`) documents a recovery sequence that is safe to re-run.
- **VM crash mutant (`validate-deployment.sh:713-739`):** it replaces the unique `commit-restamp` line with `exit 1`. The following all PASS on both architectures:
  - `check` refuses and names `--finish-restamp`, and `.next` files are present;
  - `--finish-restamp` prints `moved <sha>.json.next` and `moved <sha>-older.json.next`;
  - both releases pass `check`;
  - `RESTAMP_COMMITTED` and `RESTAMP_FINISHED` are in the audit log;
  - a second run is a no-op.

**Crafted `.next` probes** (`mut4/probe5.py`, all against the real code):

| Crafted staged record | Result |
|---|---|
| Release A's record staged under release B's name (wrong release id) | **Refused**: "B does not match its verified record". `release_json_sha256` binds the record to B's `RELEASE.json`, which carries `release_id`. |
| `release_index` changed to an older value (99 < 100) | **Refused** ("does not match its verified record") |
| `test_mode: true` (or the field missing) outside test mode | **Refused** ("verified in test mode") |
| `policy_sha256` of another policy | **Not moved**, removed as stale; the installed record is unchanged |
| Named `..json.next` (rid `..`) | **Refused** by `release_dir` ("not a release directory") |
| JSON that is not an object (`[1]`) | **Refused** ("unreadable … nothing moved") |
| Partial move (simulated `OSError` on the 2nd `os.replace`) | The 1st record is in place and the 2nd is still staged. A rerun moves the rest, and both pass `check`. |
| **Symlinked `.next`** pointing at a valid record elsewhere | **Accepted**: the symlink itself becomes `<id>.json` (with `check_owner=False`). With `check_owner=True`, `trusted_path` follows the link and checks the target's parents. Only root can plant a symlink in the root-0700 `/var/lib/lap-trust`. See N-a3. |
| `.next` for a **release that is not on disk** | **Refused, and it blocks everything**: "unreadable RELEASE.json … No such file". The valid staged record for `current` stays unmoved. See N-a2. |
| A **directory** named `*.tmp-*` | `IsADirectoryError` is raised **after** the moves, so no audit is written. Root-only. See N-a4. |

**Is `commit-restamp` reachable without root in a way that matters?** No. The CLI has no `geteuid` gate, unlike `reverify`. But `verified/` lives under `/var/lib/lap-trust`, which is 0700 root (`audit()` creates it 0700, and `lap-install-host` uses `install -d -m 0700`). A non-root caller cannot list it, move into it or append to the audit log; they get an OSError, exit 1. `--finish-restamp` runs under `lap-install-host`, which is root. The worst a non-root user can do is get an error message.

**Is the move loop atomic?** Not as a whole. Each `os.replace` is atomic, and all checks run before the first move. A crash part-way leaves some records moved (each one valid under the installed policy) and the rest staged. Every `check` names the staged ones, and a rerun finishes the job, as the partial-move probe shows. That is the right design. I see no need for a journal, because each staged record is self-validating.

### New N-a nits

- **N-a1 NIT (test gap, survived mutant A1b): "check all, then move" is not pinned.** If the code moves each record right after its own check, it still passes all 78 tests. The only multi-record unit test does not combine a valid staged record with a later failing one. The docstring promises "nothing is moved in that case". Add a test with two staged records, the second one bad, and assert that the first is not moved.
- **N-a2 MINOR (operability): a `.next` whose release directory is gone blocks `--finish-restamp` entirely.**
  - The error message does not name the staged file, only the missing `RELEASE.json`.
  - The valid staged records for current and previous stay unmoved, so every `check`, `lap-activate` and rollback stays refused. The host is fail-closed and the service is stopped on rollback.
  - The README's advice ("reverify that release instead") cannot apply to a release that is not there.
  - `restamp` only stages releases that pass `check`, so this needs a release that was deleted between the crash and the recovery. That is unlikely, but recovery would then be a manual `rm`.
  - Suggested fix: name the staged file in the refusal, and either document `rm verified/<id>.json.next` for a missing release, or treat a missing release directory as stale. My mutant A8 is that variant. It survives, so the behaviour is also untested.
- **N-a3 NIT: a staged record is opened following symlinks.** `json.load(open(staged))` and `os.replace` move a symlink in as the record. This is root-only, and `trusted_path` checks the target's parents. Still, `write_atomic` uses `O_NOFOLLOW`, so for consistency the record read should refuse non-regular files (`lstat` + `S_ISREG`).
- **N-a4 NIT: cleanup errors arrive after the moves.** A non-file `*.tmp-*` makes `os.unlink` raise after the records were moved, so `RESTAMP_COMMITTED` is not written. Mutants A7 (an unreadable staged record skipped instead of refused) and A6 (the `.tmp-*` lint branch removed) also survive. A6 is fail-closed and equivalent, because the leftover is still reported, only by a different message. Audit before the cleanup, or tolerate cleanup errors.

## 2. Lane A2 findings (V2-R1 step 7)

**What I verified.**
- **FULL locks:** both differ from 38c440c in **38 comment lines each, 0 pin/hash/option lines** (`lockfile-tool.py comments-only` on the per-file diff). Both have **85 packages and 2042 hashes**.
- **NOTE:** the two FULL locks are **byte-identical** (sha256 `32ba1c94…` for both; this was already so before this range). CI logs show the same `lockfile_sha256` for the x86_64 and aarch64 FULL builds. That is expected, because uv emits every wheel hash of a version, but the per-arch naming is cosmetic for FULL.
- **CORE subset:** `subset` gives **30/85 packages, 627 hashes identical** on both architectures, locally and in CI job 154461683597.
- **Scope:** A2 touches none of `lap-verify-release`, `t0-bootstrap.py` or `trust/policy.json`. The SEC-07 trust logic is unchanged by A2.

### A2-1 NOTE, Q1: profile versus SEC-07 binding
- **Attestation subjects are distinct per tarball:**
  - CORE x86_64 subject `9cc9f9d7…`, attestation 82950472;
  - CORE aarch64 subject `d66a18f8…`, attestation 82950593;
  - FULL x86_64 and aarch64 have their own attestations (82951002 and 82950896, 18 subjects each because of the PR harness variants).
- **What the verifier binds:**
  - F1 checks that the tarball's sha256 is an attested subject (`check_attestation`, "tarball sha256 is not an attested subject digest");
  - the record stores `digest`, `manifest_sha256` and `release_json_sha256`;
  - `check` re-binds the on-disk tree to those.

  So after install, a CORE tree cannot be swapped for a FULL tree (or the reverse) under one record. `deploy/PROFILE` and the RELEASE.json `profile` field are covered by MANIFEST.v2 and the record, and the `.pyc` tamper test on the VM confirms that venv contents are covered.
- **What it does not bind:** **which profile a host expects.** Both tarballs carry valid attestations for the same commit from the same signer, and both have `release_id = <sha>`. Whoever supplies the tarball chooses the profile, and `install` accepts either one. Once one is installed, the other cannot be installed for that commit ("already exists").
- **Why this is a NOTE and not a weakness:** both artifacts are trusted builds; the outcome is a capability difference (503 `dependency_missing`), not a privilege difference. The README states "one profile per commit".
- **Suggestion for the Owner:** an optional expected-profile pin, either in `policy.json` or as `install --profile`, plus printing `profile` in `lap-activate` and `check` output.

### A2-2 MINOR, Q3: build tools are not pinned in the signer workflow, and the README/compile-locks claim says they are

**uv.** `compile-locks.sh` says "The resolver is pinned in CI (astral-sh/setup-uv "version", deploy-validate.yml **and release-build.yml**)".
- That is false for `release-build.yml:73`: `astral-sh/setup-uv@v6` has no `version`, and the FULL build log says "Could not determine uv version … **Falling back to latest**". It happened to download 0.13.17.
- Only the Lockfiles job pins it (`deploy-validate.yml:88-90`).
- The signer job also restores and saves the uv cache ("Cache hit for: setup-uv-1-x86_64-…", `enable-cache: auto`). The FULL attested build can therefore take eng-to-ipa's **built wheel** from an Actions cache entry. uv checks the hash of the sdist it downloads, not of the wheel it builds and caches.
- PR-scoped caches cannot poison main or tag builds; a cache written by another main-branch workflow could.
- Fix: pin `version: '0.13.17'` in release-build.yml, set `enable-cache: false` for the signer job, and correct the comment.
- The uv line and setting were already present at 38c440c; the false comment is new in this range.

**Cold-cache build.** I could not reproduce the reported cold-cache failure: locally, uv 0.13.17 with `--no-cache` and `--require-hashes --no-deps` built `eng-to-ipa==0.0.2` from its sdist without error. So I cannot confirm that FULL *depends* on the cache. It is still worth a cold-cache CI run of the signer job.

**pip 24.0 (CORE installer).** It comes from the runner's Ubuntu `python3.12-venv` (ensurepip). That source is apt-signed, but its version is implied by the runner image, not pinned. A runner image update can change the installer, and with it the installed metadata files, so reproducibility across image updates is not guaranteed. It is never inside the release.

**setuptools in build isolation: a real gap, for both profiles, already present for FULL, and disclosed in the README.**
- Locally, with pip 24.0 and `install -v --no-cache-dir --require-hashes --no-deps` of the CORE lock entry, pip ran "Installing build dependencies … Collecting setuptools>=40.8.0 … Successfully installed **setuptools-84.2.1**".
- That is the latest setuptools, **without any hash check**.
- It was also "**Using cached**" despite `--no-cache-dir`: on this machine the isolated build-env subprocess used `~/.cache/pip`. On a fresh runner the cache is empty, but the README's "with no cache, so every file comes from the index" does not hold for build dependencies.
- uv does the same for FULL: its isolated build env is not hash-checked.
- Impact: code from an unpinned PyPI package runs inside the attested signer job and can change any file of the release before the manifest is written. Likelihood is low (setuptools), but the impact is a fully trusted malicious release.
- Remedies, any one of them:
  - build the eng-to-ipa wheel once, pin its hash, and install with `--only-binary :all:`;
  - `--no-build-isolation`, with hash-pinned setuptools/wheel in the tool venv;
  - uv `--build-constraint` with hashes.
- I rate this MINOR rather than MAJOR because it predates this PR for FULL, is disclosed and affects one sdist. **It should be closed before the first formal (main/tag) release of either profile.**

### A2-3 NIT, Q4: the production build documentation is precise and marked pending, with two inaccuracies
- **What is right:**
  - `deploy/README.md` "Deployment profiles" and readiness report §2.6 both say **pending Owner / independent review**;
  - both explicitly say the method is **not** the A4 measurement;
  - the README lists the differences (hashes versus none, lock versus fresh resolution, checked-hash versus timestamp bytecode, final path);
  - it gives the exact install command, the installer source and version, the interpreter link and its consequence, and the setuptools gap.

  This meets the Owner rule (不得把 A4 的无 pip 测量自动等同于生产部署方案；生产 profile 的实际构建方式必须明确记录并经过审核): the method is written down and handed to review, not asserted equal to A4.
- **Inaccuracy 1:** "These two entries are the only change to a FULL release" is not exact. A FULL release also ships the two new `deploy/requirements/*.core.lock.txt` files (because `cp -a deploy/requirements`), and the FULL locks' comment lines changed.
- **Inaccuracy 2:** "with no cache" does not cover build dependencies (A2-2).
- **Sizes:** the README's 158 MiB is the local x86_64 figure. The CI figures match: x86_64 **158/149** and aarch64 **147/139** MiB (disk/apparent); with pip, 173/162 and 163/151.

### A2-4 NOTE, Q5: CORE has not run under systemd + Caddy + PostgreSQL. Acceptable for "pending review"; not acceptable for production sign-off
- **What carries over from FULL:** the units, T0 tools and verifier path are profile-agnostic, and FULL runs them (150/0 on both architectures).
- **What CORE adds on top:** the CORE job covers what differs:
  - the attested tarball through the real verifier, as root on the VM, 14/14;
  - the CORE venv suite against real PostgreSQL 16;
  - a start of the release plus `/api/health` 200.
- **What is still unexercised for CORE:**
  - the CORE interpreter **symlink** (`venv/bin/python3.12 -> /usr/bin/python3.12`) under the unit's sandboxing (`ProtectSystem`, read-only paths);
  - `lap-preflight`, `lap-migrate` and `lap-healthcheck --full`, which run from the release venv;
  - the read-only release with bind mounts. The health check ran from a **writable copy** of the tarball, not from `/opt/language-ai/releases/<sha>`.

  FULL uses `--copies`, so the symlink path is genuinely CORE-only. One `validate-deployment.sh systemd` run with the CORE tarball should be required before CORE is selectable in production.

### A2-5 NOTE, Q2: the subset check is sound for uv output and runs in CI; the hash-refusal test is real but tests pip, not build-release.sh
- **Soundness:** `subset` compares versions, **identical** hash sets (not just a subset; mutant L4 is killed) and index options. Unhashed entries are refused.
- **Where it runs:** `compile-locks.sh` runs it under `set -e` in the Lockfiles job (both architectures, confirmed in the log), and `validate-core-release.sh` runs it again.
- **Parser limits:** the parser is lenient.
  - A requirement line that does not match `name==version` (extras, `@ url`, `>=`) is folded into the previous entry.
  - Markers are ignored.
  - Duplicate refusal (L5) and name normalisation (L6) are untested; both survive.

  uv never emits those forms, and pip's hash mode refuses unpinned or unhashed lines anyway, so this is defence in depth only.
- **The hash-refusal step** (`deploy-validate.yml`) really runs pip with a zeroed hash and greps "DO NOT MATCH THE HASHES", which I saw in both CORE job logs. It re-implements the pip call, though. Removing `--require-hashes` from `build-release.sh` would be an **equivalent** mutant, because pip enables hash mode automatically when the file contains hashes. `validate-core-release.sh`'s check that the installed set equals the lock covers names and versions, not files.

### A2-6 NOTE, Q6: the paths-filter gap in core-runtime-acceptance.yml is confirmed and unchanged
Its `paths` list only `backend/**`, `core_runtime_acceptance.py` and the workflow file. It also runs `audit_skips.py`, `audit_core_selection.py` and `require_postgres.py` (`:134-138`). A change to those three scripts now triggers deploy-validate, and with it the CORE suite, which partly compensates, but not core-runtime-acceptance itself. The PR body declares this. Suggested fix: add `.github/scripts/**`.

### A2-7 NIT: the per-architecture comment in the CORE lock is the only difference between the arches
The CORE locks differ only in the `-c deploy/requirements/linux-<arch>.lock.txt` comment, because the FULL locks are identical. This is harmless; noted for whoever reads `lockfile_sha256` per architecture.

## 3. Mutation table (new mutants, this review)

Mutants A1 to A8 run against `test_verify_release.py` and L1 to L9 against `test_lockfile_tool.py` (`mut4/run4.py`, output in `mut4/run4.out`). A1b is in-line.

| # | Mutant | Result |
|---|---|---|
| A1 | commit_restamp: `os.replace` right after each check; `moves` stays empty | killed (only because `moved` is empty) |
| **A1b** | same, but `moves` still reported (check-all-then-move broken) | **SURVIVED** (N-a1) |
| A2 | check_release ignores `record_file` | killed |
| A3 | `RESTAMP_COMMITTED` not audited | killed |
| A4 | fsync of `verified/` removed | SURVIVED (equivalent for unit tests; needs a power-cut test) |
| A5 | commit_restamp always uses test mode (test-mode record moved in production) | killed |
| A6 | production_lint `.tmp-*` branch removed | SURVIVED (equivalent: still reported as a problem, other message) |
| A7 | unreadable staged record skipped, the others moved | **SURVIVED** (N-a4) |
| A8 | staged record for a missing release treated as stale | **SURVIVED** (behaviour untested, N-a2) |
| L1 | subset: hash sets not compared | killed |
| L2 | subset: index options not compared | killed |
| L3 | parse: unhashed entry accepted | killed |
| L4 | subset: CORE hashes need only be ⊆ FULL | killed |
| L5 | parse: duplicate entries accepted | SURVIVED (NIT) |
| L6 | parse: names not normalised | SURVIVED (NIT; uv emits normalised names) |
| L7 | test-overlay: CORE packages not subtracted | killed |
| L8 | comments-only counts pin/hash lines as comments | killed |
| L9 | subset: version not compared | killed |
| S1 (analysis) | build-release.sh CORE without `--require-hashes` | equivalent (pip auto-enables hash mode) |

**New mutants: 11/18 killed.** All 7 survivors are explained above: 4 are test-gap nits (A1b, A7, A8, L5) and 3 are equivalent or low value (A4, A6, L6). None of them is a live defect in the current code; all target behaviour that the code gets right today but the tests do not pin.

## 4. Exact counts

| Suite | Result |
|---|---|
| `test_verify_release.py` (local, Python 3.13.18, uid 0) | **Ran 78 tests, OK** (the claim was 78) |
| `mutation-sec07.py` (local) | **84/84 killed** (the claim was 84/84) |
| `reproduce-sec07.sh` (local) | REPRODUCED (pre-SEC-07 runs the release's venv python as uid 0), then FIXED (the verifier refuses) |
| My `run.py`, 48 mutants | **46/48** (R29 and R37 survive, both equivalent, unchanged) |
| My `run2.py`, 20 mutants | **20/20** |
| My `run3.py`, 10 mutants | **10/10** (was 5/10) |
| My `run4.py` + A1b, 18 new | **11/18** (table above) |
| `probe5.py`, 12 crafted-`.next` probes | 12 run, behaviour as in §1 |
| `test_lockfile_tool.py` (local) | **Ran 8 tests, OK** |
| Lock facts (local) | FULL: 85 pkgs / 2042 hashes ×2, 38/38 comment-only lines changed ×2. CORE: 30/85, 627 hashes ×2. |
| CI check runs for c9e824a | **30 runs, 30 success** |
| Release + deployment x86_64 / aarch64 (jobs 154463469384 / 154463469361) | `validate-deployment (systemd, …): 150 passed, 0 failed` on both; media 31/0 on both; FULL suite **1215 passed, 9 skipped** on both |
| CORE release x86_64 / aarch64 (jobs 154463469546 / 154463469508) | `validate-core-release` **14 passed, 0 failed** on both. CORE suite **1199 passed, 9 skipped, 16 deselected** on both, and `audit_core_selection` gives `collected=1224 selected=1208 deselected(marked)=16 expected_marked=16`. Hash probe refused. `/api/health` 200. Venv 158/149 MiB (x86_64) and 147/139 MiB (aarch64). |
| Build + attest (core) x86_64 / aarch64 (jobs 154461683560 / 154461683982) | pip 24.0 tool venv; `profile: core`, CORE lockfile, one subject each (digests in A2-1) |
| Lockfiles are current (job 154461683597) | uv 0.13.17; 8 tests OK; subset OK ×2; 0 changed lines |
| SEC-07 unit + mutation (job 154461683129) | 78 tests OK, 84/84 |

## 5. NOT VERIFIED

1. A local CORE or FULL release build (`LAP_PROFILE=core build-release.sh`). I relied on the CI logs. Build reproducibility (two builds giving the same tarball) is untested for either profile.
2. A cold-cache uv build of the **signer job**. My local cold build succeeded, so I could neither reproduce nor rule out the author's observed failure.
3. CORE under systemd + Caddy + PostgreSQL, the unit sandboxing with the interpreter symlink, and `lap-preflight`/`lap-migrate`/`lap-healthcheck --full` from a CORE venv (A2-4).
4. `commit-restamp` on the VM **outside** test mode. The VM crash-window check runs with the test-mode marker; the production branch is covered by unit tests only.
5. The formal positive path (a main or `v*` attestation) for either profile; a local `gh attestation verify`; Python 3.12 tarfile behaviour (I tested on 3.13).
6. Real power-loss durability of the `verified/` fsync (A4).
7. The Codex review and the native `security_review`, which is still **null**.

## 6. Recommended next steps

1. Before any formal release: pin uv in `release-build.yml` and disable the uv cache in the signer job; close the setuptools build-isolation gap for eng-to-ipa (A2-2); fix the `compile-locks.sh` comment.
2. Run `validate-deployment.sh systemd` once with the CORE tarball before CORE is offered for production (A2-4).
3. Pin N-a1 (two staged records, the second one bad) and N-a2 (the missing-release message, and either the recovery documentation or stale handling).
4. Owner: decide on CORE (pending review) and on R-1 (rulesets).
