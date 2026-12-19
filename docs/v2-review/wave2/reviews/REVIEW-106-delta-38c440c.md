# Delta review: PR #106 at 38c440c (fix for D-1)

| | |
|---|---|
| PR | KIHL-11/language-ai-platform#106, branch `claude/phase9-deployment-engineering` |
| BASE (delta) | `448c8b9e9857790e4e496bdb6fe52a0fcdf01b77` (previous review: REVIEW-106-delta-448c8b9.md) |
| HEAD | `38c440c8b72b0cc87fbcfd0f5d6ebb20d7fa4e7c` (parent 448c8b9, confirmed) |
| TREE | `02b69227315b692077386e6617898c2998dcd64f` (confirmed) |
| Range | `448c8b9..38c440c`, 6 files changed, +421/−20 |
| Reviewer | independent Claude subagent (not the author) |
| Date | 2026-12-17 |
| **Verdict** | **APPROVE-WITH-NITS** for the code. **R-1** (repository rulesets) is still OPEN and still blocks any real activation. |

> This review does **not** replace the Codex review. Native `security_review` is still **null**. I did not push, comment, run anything as root on the host or start systemd. I used the detached worktree `/tmp/claude-0/s/387629362149/scratchpad/wt-rev106` at 38c440c.

## 1. Status of earlier findings

| ID | Status | Evidence |
|---|---|---|
| **D-1** (policy byte change invalidates every record, with no way to re-verify) | **RESOLVED** (fail-closed). Two declared gaps remain; see N-a and N-b. | See "D-1 evidence" below. |
| N5 (realpath check uses a prefix without a separator) | **RESOLVED** | Killed by my `run2.py` and by the author's mutant set. |
| N7 (first-level symlink parent) | **RESOLVED** | Killed. |
| N20 (interpreter exemption widened) | **RESOLVED** | Killed. |
| R-1 (rulesets) | **OPEN** | Out of scope for code. The Owner must decide. |
| m-4 remainder, m-5, N-1 tag pattern, N-2 remainder, on-disk hardlinks | **OPEN (deferred)** | Unchanged. |

**D-1 evidence.**
- **Policy binding applies everywhere.** `check_release` (`:652-661`) now binds the record to the installed policy file in test mode too, so no code path accepts an old record silently:
  - every caller goes through `check_release`: `check`, `gate`, `record-activation`, `lap-activate` (including rollback), `lap-migrate` and `lap-install-host`;
  - when `record-activation` swallows a refusal for the previous release, the floor becomes the new release's index, which is the stricter outcome.
- **New `reverify` command** (`reverify_release`, `:684-717`; CLI `:1017-1038`, root only):
  - F1 runs again under the *installed* policy;
  - `inspect_members` runs with the real `test` flag;
  - the archive root must equal the directory name;
  - the signed `RELEASE.json` must be byte-identical to the one on disk;
  - full `verify_tree`, plus a commit check;
  - the record is rebuilt with `make_record` using the real `test` flag, and REVERIFIED is written to the audit log.

  The tree is fully determined by the signed `RELEASE.json`, which carries `manifest_sha256`, so `reverify` cannot be used to launder an untrusted tree.
- **New `restamp` command** (`:720-768`):
  - every release must pass `check_release` under the installed policy, with the production rules when not in test mode;
  - the new policy must lint as formal;
  - outside test mode, the `source_ref` and signer from the record are checked again against the *new* policy (P7 killed);
  - `verify_tree` runs again under the *new* policy's link rules, after the old-rules full check;
  - `test_mode`, `release_index` and the attestation fields are carried over unchanged, so this is no laundering or downgrade vector.

  It is all-or-nothing: everything is computed before `write_restamped` writes the `.json.next` files.
- **`lap-install-host --upgrade-tools`** re-stamps this release plus `current` and `previous` (`:66-72`) **before** any change. A refusal leaves T0, the policy and every record untouched. It moves the `.next` files into place after the policy swap (`:80`).
- **VM (both architectures):**
  - D-1 is reproduced: after a policy byte change, `current` and `previous` fail `check`;
  - `install` still refuses to re-install an existing release;
  - `reverify` re-binds the release and refuses the tarball of another release, leaving the record unchanged;
  - a lap-install-host mutant with no restamp is detected;
  - the real `--upgrade-tools` keeps `check` passing.

## 2. New findings

### N-a MINOR: `.next` files can be left behind, or moved only partly
- **Crash or `set -e` exit between the policy swap and the `.next` moves** (`lap-install-host:78-80`). Every record is then bound to the old policy. The host is back in the D-1 state: fail-closed, rollback refused. Recovery is a manual `mv` or `reverify`, and it is not documented. The author declared this gap.
- **Exit between `restamp` and the policy swap.** For example, an `install` of a tool fails under `set -e`. The `.json.next` files stay in `verified/` while the old records stay valid, which is harmless. A later restamp overwrites them atomically (`write_atomic` uses `os.replace`).
- **Effect on `production_lint`.** It lists every file in `verified/`. For a stale `<sha>.json.next`, the name does not end in `.json`, so the release id becomes `<sha>.json.next`. The lint then fails with the misleading message "has a harness variant id" or the policy-changed message. This is fail-closed but confusing, and the same applies to `.tmp-*` leftovers from `write_atomic`.
- **The move loop is not atomic as a whole.** Only each single `mv` is.
- **Suggested fix:** do the move inside `lap-verify-release` with an fsync'd journal of staged files, make `check` and `production-lint` name stale `.next` files explicitly, and document the manual recovery in the README.

### N-b NIT: the VM test of a distinct `previous` release is vacuous
The VM log shows that both `reverify` calls targeted the same release, `f3eee4be…`: `previous` equals `current` at that point. The step "D-1 fix: reverify re-binds the previous release (…)" therefore checks no new release. Restamping a distinct `previous` is covered only by unit tests, as the author declared. Either rename the step or switch to a distinct previous release first (for example, activate `older` and come back).

### N-c MINOR: test gaps in the new code (code is correct; these regressions would go unnoticed)
My `run3.py` mutants P1, P3, P4, P5 and P9 survive (see §3):
- **P1:** nothing pins `restamp` keeping `test_mode`. A regression that resets it to `False` would launder test-mode records into production records. This invariant is exactly what the VM comment promises ("restamp keeps test_mode").
- **P3:** `reverify` run in test mode could write a production record and no test would notice.
- **P9:** `reverify` could fall back to the on-disk `RELEASE.json` when the tarball has no regular one, which makes the comparison with the signed file vacuous.
- **P4 and P5 (NIT):** P4 accepts records without `policy_sha256` in test mode (outside test mode `record_problem` still refuses them). P5 allows a non-root `reverify` (the writes to the state directory would fail anyway).

### D-2 status: `forge_record` still masks nothing
`forge_record` is unchanged.
- It now also needs to set `policy_sha256` to the formal policy, because the binding applies in test mode too, and it does.
- It runs after the m-2 refusal checks, and the originals are restored.
- The new m-3 and D-1 steps copy the whole `verified/` directory and restore it afterwards. This happens only on the CI VM.
- No production path reads anything it writes.

## 3. Mutation results and counts

| Suite | Result |
|---|---|
| `test_verify_release.py` (local, Python 3.13.18, uid 0) | **Ran 73 tests, OK** |
| `mutation-sec07.py` (local) | **74/74 killed** |
| `reproduce-sec07.sh` (local) | REPRODUCED before the fix, FIXED after |
| My `run.py`, original 48 mutants | **46/48** (R29 and R37 survive; both are equivalent) |
| My `run2.py`, 20 mutants | **20/20** (N5, N7 and N20 are now killed) |
| My `run3.py`, 10 new mutants on the D-1 code | **5/10** (table below) |
| CI check runs for 38c440c | 26 runs: **25 success, 1 failure** (`Lockfiles are current`: 76 changed lines, **0 that are not comments**) |
| Release + deployment, x86_64 (job 154024599161) | **`validate-deployment (systemd, x86_64): 144 passed, 0 failed`** |
| Release + deployment, aarch64 (job 154024599236) | **`validate-deployment (systemd, aarch64): 144 passed, 0 failed`** |
| SEC-07 unit + mutation job | 73 tests, 74/74 |

`run3.py` mutants (output in `/tmp/claude-0/s/387629362149/scratchpad/mut/out3-38c.txt`):

| # | Mutant | Result |
|---|---|---|
| P1 | restamp sets `test_mode` to `False` (laundering) | **SURVIVED** (gap, N-c) |
| P2 | reverify accepts a variant root outside test mode | killed |
| P3 | reverify writes a production record in test mode | **SURVIVED** (gap) |
| P4 | records without `policy_sha256` accepted in test mode | **SURVIVED** (NIT) |
| P5 | reverify allowed for non-root | **SURVIVED** (NIT) |
| P6 | restamp binds the record to the old policy digest | killed |
| P7 | restamp checks the source ref against the current policy instead of the new one | killed |
| P8 | restamp bypasses the production-record check | killed |
| P9 | reverify falls back to the directory's `RELEASE.json` | **SURVIVED** (gap) |
| P10 | restamp drops the duplicate-path dedupe | killed |

## 4. NOT VERIFIED

1. The crash window between the policy swap and the `.next` moves (N-a). I derived it from the code; it is untested on the VM, as declared.
2. Restamping a distinct `previous` release on the VM (N-b).
3. The formal positive path from `main` or a `v*` tag, and `reverify` with a formal attestation outside test mode.
4. A local `gh attestation verify`, real systemd, and Python 3.12 tarfile behaviour (I tested on 3.13).
5. The Codex review and the native `security_review`, which is still null.

## 5. Recommended next steps

1. Pin P1, P3 and P9 with tests.
2. Handle stale `.next` files and the crash window (N-a), and document the manual recovery.
3. Make the VM test switch to a distinct `previous` release (N-b).
4. The Owner closes R-1 before any real activation.
