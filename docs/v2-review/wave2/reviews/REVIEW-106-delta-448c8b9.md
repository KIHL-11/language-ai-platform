# Delta review: PR #106 remediation commit 448c8b9

| | |
|---|---|
| PR | KIHL-11/language-ai-platform#106, branch `claude/phase9-deployment-engineering` |
| BASE (delta) | `d9ad2c4c4e30283c71658434a5acb87664fcdafd` (previous review: REVIEW-106-d9ad2c4.md) |
| HEAD | `448c8b9e9857790e4e496bdb6fe52a0fcdf01b77` (parent d9ad2c4, confirmed) |
| TREE | `6cc4720a1df47dbffff23ed265b4cb47a0a67b5a` (confirmed with `git rev-parse HEAD^{tree}`) |
| Range | `d9ad2c4..448c8b9`: 7 files, +688/−50 (lap-verify-release, lap-install-host, make-harness-variants.sh, mutation-sec07.py, test_verify_release.py, validate-deployment.sh, README) |
| Reviewer | independent Claude subagent (not the author) |
| Date | 2026-12-17 |
| **Verdict** | **APPROVE-WITH-NITS** for the code. The MAJOR code finding F-1 is resolved. One new MINOR finding (D-1) is a fail-closed availability problem, not a security one. **R-1 (repository rulesets) is still OPEN** and still blocks any real `lap-activate`. |

> This review does **not** replace the Codex review, and the native `security_review` is still **null**. I did not push, comment, merge, change the branch, install anything as root, or run systemd. All work ran in the detached worktree `/tmp/claude-0/s/387629362149/scratchpad/wt-rev106`, now at 448c8b9.

## 1. Status of each earlier finding

| ID | Earlier severity | Status | Evidence |
|---|---|---|---|
| **F-1** symlink escape through an allowlisted absolute link | MAJOR | **RESOLVED** | See the F-1 notes below the table. |
| R-1 rulesets (no tag rule, 0 approvals, SEC-07 jobs not required) | MAJOR (repository settings) | **OPEN** | `gh api …/rulesets` still returns one ruleset (`main-protection-phase1`). The author has deferred this to the Owner, and that is the right owner for it. |
| m-1 test gaps | MINOR | **RESOLVED (mostly)** | Tests went from 41 to 64. My original 48 mutants now kill 46. The 2 survivors (R29, R37) are equivalent, as I said before. |
| m-2 test-mode state after test mode is off | MINOR | **RESOLVED** | See the m-2 notes below the table. Over-broad, see new finding D-1. |
| m-3 `--upgrade-tools` downgrade gate | MINOR | **RESOLVED** | `lap-install-host:41-56`: argument parsing, then `"$verify" gate "$rel" "${gate_extra[@]}"`, which runs after `check` and before the policy lint and the copy. `--reason` must have text. On the VM: refused below the floor, refused without a reason, accepted with an audit when authorised, and a mutant lap-install-host without the gate was detected. |
| m-4 unit lint | MINOR | **PARTIAL (as the author declared)** | `[Unit] OnFailure=`/`OnSuccess=` must name allowlisted units (`:719-724`). For the lap unit, `AmbientCapabilities`, `CapabilityBoundingSet` and `SupplementaryGroups` must be empty and `Group` must be empty or lap (`:744-752`). Mutants N15–N17 are killed. `Wants=`, `Requires=`, `BindPaths=` and `LoadCredential=` are still deferred. |
| m-5 bootstrap does not verify itself | MINOR | **OPEN (deferred)** | Unchanged. |
| N-1 `--source-ref` and the `v*` pattern | NIT | **PARTIAL** | The README now says gh gets `--source-ref` only when the policy names exactly one ref. The `refs/tags/v*` pattern is deferred. Changing it is a policy byte change, so fix D-1 first. |
| N-2 operational fail paths | NIT | **PARTIAL** | The `gate` command now refuses `--reason` without text and a missing release directory with a usage error (`:908-916`; N18/N19 killed). The rest is deferred: no lock, no cleanup for a release without a record, a failed record-activation only raises an alert. |
| NOTE: member below a symlink declared later | NOTE | **RESOLVED** | The check now runs over the complete link set (`:405-411`). My probe ("member below a symlink declared later") is now refused. |
| NOTE: on-disk hardlinks | NOTE | **OPEN (deferred)** | `st_nlink` is still not checked. Exploiting this needs root, or `protected_hardlinks=0`. |

**F-1 detail.**
- `_resolve` (`:285-322`) now returns `_ENDS_ABSOLUTE` when a path ends on an absolute link. A caller that reaches that marker through a relative link carries it on, and refuses any further component.
- My original probes are now refused:
  - `deploy/escape -> ../venv/l/../../../etc`: refused as "escapes the release root".
  - `venv/m -> l/../../..`: refused.
- Extra edge cases I ran:
  - `bin/python/`, `bin/python/.` and `bin/python3/..`: refused.
  - `bin/python3`, `bin/./python3` and `bin/../bin/python3`: accepted, which is correct.
- A real venv layout (`python -> /usr/bin/python3.12`, `python3 -> python`, `python3.12 -> python`, `lib64 -> lib`, plus `deploy/host/py -> ../../venv/bin/python3`) gives no virtual and no on-disk escape, so the fix does not refuse legitimate releases.
- The on-disk backstop `realpath_escapes` (`:325-340`) is called from `verify_tree` (`:580-582`). It therefore runs at install, after extraction and before the move, and in every full `check`. Mutants N1–N4 are killed.
- On the VM, the new evil archives `abshop` and `absup` were refused before anything was written, on both architectures.
- `data_filter` is still not used, and the reason (relative venv links) is documented. I accept this because the virtual check plus the realpath backstop cover link targets.

**m-2 detail.**
- `record_problem` (`:601-613`) refuses a record when:
  - `test_mode` is not exactly `False` (a missing field is refused too);
  - its `policy_sha256` differs from the installed policy;
  - the release id is not a plain 40-hex commit (a harness variant).
- `check_release` (`:635-640`) also requires the formal policy outside test mode.
- My probe ran 10 cases (5 record kinds, full and light check each) with test mode off. All were refused except the production record.
- `production_lint` scans `verified/` (`:822-834`).
- VM, both architectures: "harness policy still installed: every check refuses", "a release verified in test mode is refused", "variant id refused even with a production record", "production lint fails while test-mode records exist".

## 2. New findings

### D-1 MINOR (availability, fail-closed): any byte change to the policy invalidates every record, and there is no way to verify an existing release again
- **What happens.** `record_problem` compares `rec["policy_sha256"]` with the sha256 of the installed `policy.json` file. Two routes install a policy whose bytes differ: `--upgrade-tools` from a release whose formal policy changed (for example the deferred N-1 tag-pattern fix), or a reformatted file. After that:
  - every existing record fails `check`, including `current` and `previous`;
  - `lap-activate` rollback re-verification fails, so the service is stopped and lap-activate exits 3. This is fail-closed and correct for security, but a routine T0 update silently removes rollback;
  - `lap-migrate` refuses the current release;
  - `lap-install-host <rel> <env>` refuses the current release.
- **Why the documented remedy does not work.** The README and the refusal message both say "re-verify the release". But `lap-verify-release install` refuses an existing release directory (`safe_unpack`: "already exists … refusing to overwrite"). The active release cannot be removed, so there is no way to re-verify it.
- **The harness hides this.** It forges records (`forge_record`) and then runs `rm -f verified/*.json` ("releases can be re-verified").
- **Suggested fix**, any one of:
  - (a) bind records to the *semantic* policy: the sha256 of the canonical JSON of the formal fields plus `source_refs`, or simply require `lint_policy(formal)` to pass and `test_mode` to be false;
  - (b) have `--upgrade-tools` re-check every existing release with a full `check` under the old policy and re-stamp its record, with an audit entry;
  - (c) add a `reverify <release-dir> --bundle …` command that runs F1 against the original tarball and rewrites the record without unpacking.
- **Must be fixed before** any change to the policy file, including N-1.

### D-2 NOTE: the harness's forged records are confined to the CI script
`validate-deployment.sh` contains `forge_record`, labelled HARNESS ONLY.
- It rewrites only `test_mode` and `policy_sha256` for `$sha` and `$sha-older`.
- It runs **after** the three m-2 refusal checks. It is used only by the variant-id refusal check and the "LAP_RESTART_CMD ignored" positive check.
- The original records and the harness policy are restored right after.
- It does not change `lap-verify-release`, any T0 file, or the manifest, digest and attestation checks. Those still run in full on the forged-record activation.
- Nothing ships into a release or a production path; the script exists only on the CI VM.
- Because `check` does not abort, a failing check in between still reaches the restore.

It does not mask a real check. Its only effect is to hide D-1.

### D-3 NOTE: TOCTOU and bypass review of the realpath backstop
- **Time of check vs time of use.** The backstop runs on root-owned trees (`.incoming-*` 0700, then `releases/<id>`), so only root could race it. Between `check` and the switch in `lap-activate`, only the preflight runs, as user lap under `ProtectSystem=strict`, and it cannot write to the release.
- **Interpreter exemption.** `real in interpreters` is the realpath of `/usr/bin/python3.12` on the host. A link can only get there through the allowlisted absolute link, and the virtual check now refuses anything that continues past that link.
- **Hardlinks.** Not covered, as declared.
- **Remaining test gaps on the backstop** (redundant with the virtual check, so low risk):
  - N5: a sibling directory with the same prefix (`startswith(base)` without the separator) is not tested;
  - N20: the interpreter exemption widened to any `/usr/…` path is not detected.

### D-4 NIT: test gap for a first-level symlink parent
Mutant N7 (`range(2,…)` changed to `range(3,…)`) survives. No test has a member below a **top-level** symlink such as `TOP/backend -> deploy` followed by `TOP/backend/x`. The tree is still refused later, because the redirected file is unlisted and `walk_entries` does not follow `backend` as a link. Even so, the explicit check is unpinned.

## 3. Mutation results

**Author's own mutation script.** `mutation-sec07.py` killed **61/61** locally. The CI job "Release trust unit + mutation tests (SEC-07)" also shows 61/61 and 64 tests.

**My original 48 mutants** (`/tmp/claude-0/s/387629362149/scratchpad/mut/run.py`, output in `/tmp/claude-0/s/387629362149/scratchpad/mut/out-448.txt`): **46/48 killed**. The survivors are R29 (no go-w normalisation; `tar_filter` already clears go-w) and R37 (commit comparison is enforced elsewhere). Both are equivalent. This matches the author's claim.

**New mutants on the delta code** (`/tmp/claude-0/s/387629362149/scratchpad/mut/run2.py`, output in `/tmp/claude-0/s/387629362149/scratchpad/mut/out2-448.txt`): **17/20 killed**.

| # | Mutant | Result |
|---|---|---|
| N1 | `_resolve`: components after an absolute link not refused | killed (test_escape_through_allowlisted_absolute_link) |
| N2 | `_resolve`: `_ENDS_ABSOLUTE` not carried out of recursion | killed |
| N3 | `verify_tree`: realpath backstop not called | killed (test_realpath_backstop_enforced_by_full_check) |
| N4 | backstop accepts any resolved path | killed |
| N5 | backstop prefix check without `os.sep` | **SURVIVED** (gap, D-3) |
| N6 | complete-set member-below-symlink check removed | killed |
| N7 | first-level link parent skipped (`range(3,…)`) | **SURVIVED** (gap, D-4) |
| N8 | `record_problem`: test_mode record accepted | killed |
| N9 | `record_problem`: missing test_mode field accepted | killed |
| N10 | `record_problem`: policy digest not compared | killed |
| N11 | `record_problem`: variant id accepted | killed |
| N12 | `check_release`: production-record check skipped | killed |
| N13 | `check_release`: installed policy need not be formal | killed |
| N14 | `production_lint`: records not scanned | killed |
| N15 | lint: OnFailure/OnSuccess allowlist removed | killed |
| N16 | lint: lap unit capabilities allowed | killed |
| N17 | lint: lap unit `Group=` other than lap | killed |
| N18 | gate CLI: `--reason` without text accepted | killed |
| N19 | gate CLI: missing release dir accepted | killed |
| N20 | backstop interpreter exemption widened to `/usr/*` | **SURVIVED** (gap, D-3) |

The bash-level m-3 mutant (`--upgrade-tools` without the gate) was killed on the VM on both architectures.

## 4. Re-run probes

Scripts: `probe.py`, `probe2.py`, `probe3.py` and `probe4.py` in `/tmp/claude-0/s/387629362149/scratchpad/mut/`.

| Probe | d9ad2c4 | 448c8b9 |
|---|---|---|
| two-hop escape, end-to-end `safe_unpack` | ACCEPTED (realpath /etc) | **refused** ("escapes the release root") |
| `venv/m -> l/../../..` | ACCEPTED | **refused** |
| member below a later-declared symlink | accepted | **refused** |
| variant or test-mode record with test mode off | ACCEPTED | **refused** (all 10 combinations) |
| legitimate venv link layout | n/a | accepted (no false positive) |
| `RELEASE.json` as a symlink (inspect stage) | accepted, refused later by verify_tree | unchanged |
| on-disk hardlink | not detected | not detected (deferred) |
| bootstrap: tampered tool or tampered manifest | refused, nothing extracted | refused, nothing extracted |

## 5. Tests and exact counts

| What | Environment | Result |
|---|---|---|
| `test_verify_release.py` | this container, Python 3.13.18, uid 0 | **Ran 64 tests, OK** |
| `mutation-sec07.py` | same | **61/61 killed** |
| `reproduce-sec07.sh` | same | REPRODUCED (pre-SEC-07, uid 0), then FIXED; sentinel absent |
| My mutants | same | 46/48 (original set) + 17/20 (new set) |
| CI check-runs for 448c8b9 | GitHub | 26 runs: **25 success, 1 failure** (`Lockfiles are current`) |
| Release + deployment (x86_64), job 154008142378 | GitHub VM | **`validate-deployment (systemd, x86_64): 135 passed, 0 failed`**; 166 PASS / 0 FAIL lines including media preparation |
| Release + deployment (aarch64), job 154008142305 | GitHub VM | **`validate-deployment (systemd, aarch64): 135 passed, 0 failed`**; 166 PASS / 0 FAIL |
| SEC-07 job, 154007114230 | GitHub | 64 tests, 61/61 mutants, REPRODUCED/FIXED |
| Lockfiles job, 154007114137 | GitHub | 76 changed lines, **all of them `# via` / `-r` comments**, 0 pin or hash lines |

All the earlier VM checks still pass: F3, F4 and F5 bash mutants, rollback, F5 refusal, F7, and the DEP-03 media checks. The +11 VM checks are the new m-2, m-3 and abshop/absup tests. Frontend lint and build and the local backend suites were not run, because the range has no application changes. The CI backend and frontend jobs are green.

## 6. NOT VERIFIED

1. The formal positive path (an attestation from main or a `v*` tag): no such run exists yet.
2. D-1 on a real host: I derived it from the code (`record_problem` plus `safe_unpack` refusing an existing release) and did not exercise it end to end.
3. A local `gh attestation verify`.
4. Python 3.12 tarfile behaviour on Ubuntu 24.04 (I tested on 3.13; CI ran 3.12).
5. Real systemd and root behaviour on this machine (seen only in the CI logs).
6. The Codex review and the native `security_review` are still null.

## 7. Recommended next steps

1. Fix D-1: a semantic policy binding, or re-stamping and re-verification of existing releases during `--upgrade-tools`. Do this before any policy change, including N-1.
2. Add tests that kill N5, N7 and N20.
3. The Owner settles R-1 before any real activation.
4. Deferred items stay on the list: m-4 remainder, m-5, N-1, N-2 remainder, hardlink detection.
