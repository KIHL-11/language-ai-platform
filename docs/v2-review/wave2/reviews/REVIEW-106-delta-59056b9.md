# Delta review: PR #106 at 59056b9 (fix round for the c9e824a review)

| | |
|---|---|
| PR | KIHL-11/language-ai-platform#106, branch `claude/phase9-deployment-engineering` |
| BASE (delta) | `c9e824ab7381841d3605fc3662e2b378b523e557` (previous review: REVIEW-106-delta-c9e824a.md) |
| HEAD | `59056b993ab1c53249a5d4e610124ce2a11edb6e` (= `origin/claude/phase9-deployment-engineering` after fetch, confirmed) |
| TREE | `7b8dad4b65ecf68eda64c59f0ea1a3610bce890a` (confirmed) |
| Range | `c9e824a..59056b9`: 5 commits, 14 files, +551/−104 |
| Commits | `d88e6ec` N-a1..N-a4; `067267c` A2-2; `02e4b5d` A2-4; `bb96c11` A2-6; `59056b9` A2-3 |
| Reviewer | independent Claude subagent (not the author) |
| Date | 2026-12-17 |
| **Verdict** | **APPROVE-WITH-NITS.** No BLOCKER and no MAJOR. CORE and the build-tools method stay **pending Owner / independent review**, as the docs say. R-1 (rulesets) is still OPEN and still blocks any real activation. |

> This review does **not** replace the Codex review. Native `security_review` is still **null**.
>
> I did not push, comment on GitHub, merge, run anything as root on the host, or start systemd. GitHub access was `gh api` REST only.
>
> I worked in the detached worktree `/tmp/claude-0/s/387629362149/scratchpad/wt-rev106`, now at 59056b9. My new mutants and probes are in `/tmp/claude-0/s/387629362149/scratchpad/mut6/` (`run6.py`, `run6.out`, `probe6.py`, `probe6.out`, and the reproducible wheel build in `rb/`). The CI logs are in `/tmp/claude-0/s/387629362149/scratchpad/rv59/`.

## 1. Status of earlier findings

| ID | Status | Evidence |
|---|---|---|
| **N-a1** (check all, then move) | **RESOLVED** | Phase 1 (`lap-verify-release:813-841`) checks every entry before phase 2 moves anything. My re-anchored A1b ("move inside the check loop, moves still reported") is now **killed**, by `test_commit_checks_every_staged_record_before_moving_any` among others. A refused check names the file: "staged record verified/<n> … nothing moved". |
| **N-a2** (a missing release blocks the commit) | **RESOLVED** | Probes, A8 and the residual risk: see "N-a2 evidence" below. |
| **N-a3** (symlinked `.next`) | **RESOLVED** | `_read_staged` (`:779-794`) uses lstat + `S_ISREG`, then `O_NOFOLLOW`, then a dict check. My probe: a symlinked `.next` is "not a regular file (symlink or other type); nothing moved". B1 (`O_NOFOLLOW` removed while lstat stays) survives; it is equivalent without a race (see N-a6). |
| **N-a4** (cleanup errors after the moves) | **RESOLVED** | A `*.tmp-*` directory is refused in phase 1, before anything moves (author's A11 is killed). Removal errors after the moves go into `cleanup_errors` in `RESTAMP_COMMITTED`, and the command then fails. My B5 ("errors swallowed") is killed. My re-anchored A7 ("unreadable record skipped") is killed. |
| **A2-1** (no expected-profile pin) | **DEFERRED (Owner)** | Now documented in the README and in readiness report §2.6. No code change; acceptable. |
| **A2-2** (uv not pinned, cache, setuptools build isolation) | **RESOLVED** (two residual risks, both declared) | See §2. |
| **A2-3** (docs inaccuracies) | **RESOLVED** | The README now lists the full set of FULL changes: the metadata, the shipped `deploy/requirements/` additions and the sdist build. "No cache" now also covers build dependencies. Both documents still say **pending Owner / independent review** (README `:113`, `:126`, `:139`; report §2.6). The "not the A4 measurement" wording is kept (README `:128`, `:149`; report `:113`). The size figures are labelled as measured with the method before A2-2; the CI sizes are unchanged at 158/149 and 147/139 MiB. |
| **A2-4** (CORE not run under systemd) | **RESOLVED** | See §3. |
| **A2-6** (core-runtime-acceptance paths) | **RESOLVED** | `paths` now lists `audit_skips.py`, `audit_core_selection.py` and `require_postgres.py`, next to `core_runtime_acceptance.py`. Those are all four scripts the workflow runs. |
| A2-5, A2-7 (NOTE/NIT) | unchanged | Informational only. |

**N-a2 evidence.**

What the code does:
- A staged record bound to the installed policy whose `releases/<rid>` does not even `lexists` (and the releases root does exist) is audited as `RESTAMP_ORPHANED` (staged name, sha256 and reason) and then removed.
- The other records are still committed.
- The orphan is never moved in. Author's A9 is killed; my B6 ("orphans removed in phase 1, before a later refusal") is killed; my B3 ("sha256 not recorded") is killed.

My probes (`probe6.py`):
- **A dangling symlink as the release directory.** It is not an orphan (`lexists`), so `check_release` refuses it and names the file. That is correct, but untested: my B4 (`exists` instead of `lexists`) survives.
- **A releases root that exists but is empty.** Every staged record is orphaned and deleted, including those for current/previous. See N-a5.

Can an attacker or a race delete a legitimate staged record?
- I found **no realistic race.**
  - Release directories are never temporarily absent: `install` unpacks into `.incoming-*` and renames into place, and nothing in `deploy/host/bin` removes a release directory.
  - Activation only flips the `current`/`previous` symlinks.
  - A new release that is being installed has no `.next`, because `restamp` only stages releases that pass `check`.
- Everything involved (`verified/` under `/var/lib/lap-trust` 0700, `/opt/language-ai/releases`) is root-only.
- On the lstat→open TOCTOU, see N-a6.

### New findings (N-a)

- **N-a5 NIT: an orphaned record is unrecoverable, and an empty-but-present releases root orphans everything.**
  - `RESTAMP_ORPHANED` keeps only the sha256, not the record. After the policy swap, the old record no longer passes, so the only way back for that release is `reverify` with its tarball and bundle.
  - In my probe, a releases root that exists but is empty (for example a mistaken `RELEASES_DIR`, or a restored `/opt` without its releases) made `commit-restamp` delete the staged records of **every** release, current and previous included, with exit 0.
  - This is unlikely: releases live on the root filesystem (`cloud-init.yaml.tftpl:36`), and a host without its release directories cannot run anyway.
  - Suggested fix: move orphans to `verified/orphaned/` instead of unlinking them, and/or refuse to orphan an id that `current` or `previous` points to.
- **N-a6 NIT: a staged record is read by path three times.**
  - The three reads are `_read_staged` (lstat + `O_NOFOLLOW` open), `check_release(record_file=path)` (`isfile`/`open`, which follow symlinks), and `os.replace` by path.
  - A swap between them could change what is checked versus what is moved. Swapping to a FIFO between the lstat and the open would hang the open, because there is no `O_NONBLOCK`.
  - All of this is root-only, so it is a hardening point, not a vulnerability.
  - Suggested fix: `fstat` the opened fd, pass the parsed record into `check_release` instead of re-opening it, and open with `O_NONBLOCK`.

## 2. A2-2: build tools, verified

**Pinning and caches.**
- uv is pinned: `release-build.yml:83-86` sets `version: '0.13.17'` and `enable-cache: false`, with job env `UV_NO_CACHE=1` and `PIP_NO_CACHE_DIR=1`.
- All four Build + attest logs show "uv 0.13.17" and a temporary `uv cache dir` with `UV_NO_CACHE=1`. There is no "Cache hit" any more.
- `deploy-validate.yml` checks every `setup-uv` in `.github/workflows/*.yml` against `UV_EXPECTED`. That check is fail-closed for a missing or unquoted version. NIT: it only globs `*.yml` (there are no `*.yaml` workflows today) and only finds a single-quoted `version:` within four lines.

**Build tools lock.**
- I downloaded `build-tools.lock.txt` from PyPI with `--require-hashes --only-binary :all:`:
  - `pip-26.3.1-py3-none-any.whl` sha256 `5a08f470…`;
  - `setuptools-84.2.1-py3-none-any.whl` sha256 `ca140b45…`.

  Both match the lock.
- All four CI builds log "build tools: pip 26.3.1, setuptools 84.2.1 (hash-pinned …)".

**The one sdist.**
- `pip wheel --no-deps --no-build-isolation --no-binary :all: --require-hashes` on the split `sdist.lock` builds it.
- I **reproduced the CI wheel digest locally**: with the hermetic env and `SOURCE_DATE_EPOCH=1797530429` (the commit time of the built merge commit `2388fe1d`), I got `eng_to_ipa-0.0.2-py3-none-any.whl` sha256 **`ec07f2852f2d9c2ab4bb739056dd96b55de248244c7e0d2270cd74519b49d4ed`**. That is the same digest as all 4 CI builds.
- A different epoch gives `2479b191…`. So the wheel is reproducible per commit, not across commits; the README correctly says "with the same SOURCE_DATE_EPOCH".
- The hermetic `HOME` held no `.cache` after the build.

**Is the find-links install hash-bound?** Yes.
- `built.lock` pins the sha256 of the file just built.
- The install uses `--no-index --find-links <work>/wheels --require-hashes` (and `--only-binary`/`--no-build`), so nothing but that file can satisfy it.
- The wheel itself is a derived artifact and is not pinned in git. Its inputs are: the hash-pinned sdist, the hash-pinned setuptools/pip, and the epoch.
- A `direct_url.json` check fails the build if one appears.

**`lockfile-tool split` does not alter pins.** I ran it on all four runtime locks and re-parsed the outputs:
- binary ∪ sdist equals the original, and they are disjoint;
- versions, hash sets and index options are identical: 84+1 entries / 2042 hashes (FULL) and 29+1 / 627 (CORE), on both arches.

My mutants S1–S5 are all killed. `git diff c9e824a..59056b9 -- deploy/requirements` contains only `build-tools.in` and `build-tools.lock.txt`. The runtime locks are unchanged, and the subset check still gives 30/85 and 627.

**Root cause of the cold-cache failure: partly verified.**
- Locally, `uv 0.13.17 pip install -v --no-cache` into a `python3.12 -m venv --copies` venv logs "**Using base executable for virtual environment: /usr/bin/python**". `/usr/bin/python` is 3.13.18 here. So uv does derive `<base_prefix>/bin/python`, not the venv's python3.12.
- On this machine the build still succeeded, and the build env was laid out as `lib/python3.12`. So I could not reproduce the `No module named 'setuptools'` failure. The README's "reproduced locally" is the author's observation, not mine.
- The fix (FULL builds nothing with uv: `--no-build`) removes the question either way.

**Is the bootstrap pip 24.0 a real gap?** No, in my assessment; NOTE.
- ensurepip's pip 24.0 comes from the runner's apt-signed `python3.12-venv`. That is the same trust anchor as the `python3.12` interpreter the release links to and runs.
- It only executes `pip install --require-hashes --only-binary :all:` of the two pinned wheels, and the build then asserts the exact versions.
- (FULL's `--copies` venv still carries that ensurepip pip *inside* the release, as before; that predates this range.)

**Can anything unpinned still reach the attested tarball?** Residual risks:

| Risk | Severity | Detail |
|---|---|---|
| **uv binary integrity** | MINOR, declared | The setup-uv log says "manifest-file does not contain version 0.13.17 … Falling back to GitHub releases", so the uv binary is version-pinned but **not checksum-verified**. It runs inside the signer job. Suggested fix: set setup-uv's `checksum` input, or verify a pinned sha256 before use. |
| Actions pinned by tag, not SHA | NOTE, predates this range | `setup-uv@v6`, `checkout@v4`, `attest-build-provenance@v2`, `upload-artifact@v4`. |
| Floating Node and npm | NOTE, predates this range | `node-version: '22'` floats within the major. The npm registry tarballs are lockfile-pinned (`npm ci`). |
| apt-provided `python3.12-venv` and the interpreter | NOTE, predates this range | Their version is not pinned; this is the host trust anchor. |

Nothing else from PyPI reaches the tarball unhashed.

## 3. A2-4: CORE under systemd, confirmed from the job logs

- **Matrix:** `deploy-validate.yml` "Release + deployment" is now a matrix over arch × profile.
- **x86_64 core (job 154543243743):**
  - downloaded `name: release-x86_64-core`;
  - `language-ai-2388fe1d…-x86_64-core.tar.gz: OK` (sha256), and `deploy/PROFILE` was asserted equal to `core`;
  - the attestation subject is the core tarball, `sha256:0194ac16…`.
- **aarch64 core (job 154543243645):** the same, with `release-aarch64-core` and subject `a22f8420…`.
- **The SEC-07 negatives ran on the CORE tarball** (sec07 log lines):
  - formal policy refuses `refs/pull/106/merge`;
  - unsigned and appended-byte tarballs refused;
  - the evil-* variants (dotdot, abs, hardlink, device, fifo, setuid, world-writable, symlink, belowlink, prefix, abshop, absup) all refused, built from the CORE release;
  - re-install refused ("already exists");
  - planted `.pyc` refused;
  - harness variant `broken` verified, then the health check fails, then rollback.
- **Service under the unit sandbox:** "service healthy through the HTTPS front end", "health check --full (incl. runtime preflight)", restart and crash recovery, and the N-a crash-window and N-b steps all PASS.
- **Totals:** `validate-deployment (systemd, x86_64): 150 passed, 0 failed` and `(systemd, aarch64): 150 passed, 0 failed` for core; FULL is 150/0 on both as well.
- **FULL-only steps:** the ML-imports step, the FULL suite (1215 passed, 9 skipped) and media (31/0) appear only in the FULL jobs (154543243727 and 154543243654).
- **Writable copy removed:** the writable-copy health step is gone from the `core-release` job.
- **Harness variants:** they are now built and signed for CORE on pull requests too (18 subjects per core attestation). That is PR-only (`github.event_name == 'pull_request'`), and the formal policy rejects `refs/pull/*`. No change to the trust surface.

## 4. Mutation table

**Author's scripts:** `mut4/run4.py` unmodified gives 14/17 (A1, A7 and A8 are NOT APPLICABLE; their anchors moved). The author's `mut5/run5.py` gives 24/24. I read it first; it only applies string mutants to copies.

My `mut6/run6.py` re-anchors A1b, A7 and A8 independently and adds 13 new mutants:

| # | Mutant | Result |
|---|---|---|
| A1b | moves inside the check loop, moves still reported | killed |
| A7 | unreadable staged record skipped, others moved | killed |
| A8 | missing-release record silently removed (no audit) | killed |
| B1 | `_read_staged`: `O_NOFOLLOW` dropped (lstat kept) | SURVIVED (equivalent without a race; N-a6) |
| B2 | `_read_staged`: non-object JSON accepted | killed |
| B3 | `RESTAMP_ORPHANED` without sha256 | killed |
| B4 | orphan uses `exists` instead of `lexists` (dangling-symlink release becomes an orphan) | SURVIVED (NIT, untested; code correct) |
| B5 | cleanup errors swallowed, exit 0 | killed |
| B6 | orphans removed in phase 1, before a later refusal | killed |
| B7 | orphan `rid` guard (`""`, `.`, `..`) removed | SURVIVED (equivalent: those paths always exist) |
| B8 | stale (other-policy) record no longer removed | killed |
| S1 | split drops hash lines | killed |
| S2 | split accepts an unknown package | killed |
| S3 | split does not normalise names | killed |
| S4 | split drops index options | killed |
| S5 | split leaves the sdist package in binary.lock | killed |

**run6: 13/16 killed.** All 3 survivors are equivalent or test-only nits; none is a live defect.

## 5. Exact counts

| Suite | Result |
|---|---|
| `test_verify_release.py` (local, Python 3.13.18, uid 0) | **Ran 86 tests, OK** (claim: 86) |
| `mutation-sec07.py` (local) | **94/94 killed** (claim: 94/94) |
| `test_lockfile_tool.py` (local) | **Ran 11 tests, OK** (claim: 11) |
| `reproduce-sec07.sh` (local) | REPRODUCED, then FIXED |
| `run.py` / `run2.py` / `run3.py` | **46/48** (R29, R37 equivalent) / **20/20** / **10/10** |
| `run4.py` unmodified | **14/17** (3 NOT APPLICABLE; matches the claim) |
| Author's `run5.py` | **24/24** (matches the claim) |
| My `run6.py` | **13/16** |
| `probe6.py` | 3 probes, results in §1 |
| CI check runs for 59056b9 | **34, all success** |
| Release + deployment FULL x86_64 / aarch64 | 150/0 and 150/0; FULL suite 1215 passed, 9 skipped (both); media 31/0 (both) |
| Release + deployment CORE x86_64 / aarch64 | 150/0 and 150/0 |
| CORE release x86_64 / aarch64 | `validate-core-release` 14/0 (both); CORE suite 1199 passed, 9 skipped, 16 deselected (both); venv 158/149 and 147/139 MiB |
| Build + attest ×4 | uv 0.13.17, no cache; pip 26.3.1 + setuptools 84.2.1; eng-to-ipa wheel `ec07f285…` on all 4 (and reproduced locally) |
| SEC-07 job | 86 tests OK, 94/94 |

## 6. NOT VERIFIED

1. A complete local `build-release.sh` run (FULL or CORE). I reproduced only the tool-venv and sdist-wheel steps, and their digest matches CI. I did not compare two full tarballs for byte reproducibility.
2. The author's strace claim of 0 opens of `~/.cache`. I only checked that the hermetic `HOME` held no cache after my build.
3. The cold-cache `No module named 'setuptools'` failure. The base-executable selection is confirmed; the failure itself did not reproduce here.
4. The uv binary's integrity (no checksum pinned). I did not check the downloaded binary against astral's published checksum.
5. `commit-restamp` on the VM outside test mode; the formal (main/tag) attestation path; Python 3.12 tarfile behaviour (I tested on 3.13).
6. The Codex review and the native `security_review`, which is still **null**.

## 7. Recommended next steps

1. Add a checksum pin for uv in `release-build.yml` (the residual from A2-2).
2. N-a5: quarantine orphans instead of deleting them, or never orphan `current`/`previous`. N-a6: fstat the fd and hand the parsed record to `check_release`. Add a test for B4.
3. Owner: review the CORE profile and the build-tools method (both pending), decide A2-1, and close R-1.
