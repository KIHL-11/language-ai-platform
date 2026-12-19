# Independent review — PR #106 (SEC-07 release integrity)

| | |
|---|---|
| PR | KIHL-11/language-ai-platform#106, branch `claude/phase9-deployment-engineering` |
| BASE | `main` @ `69f5fd48cb995aa35c1bfcc8c5ef20787d9e0232` (review range starts at `32a7e20`, the merge of 69f5fd4 into the branch) |
| HEAD | `d9ad2c4c4e30283c71658434a5acb87664fcdafd` |
| TREE | `0f9fe761c857476fe594316a2c65c6305820b526` (verified with `git rev-parse d9ad2c4^{tree}`) |
| Range | `32a7e20..d9ad2c4` (9 commits, 24 files, +2513/−118) |
| Spec | `origin/claude/v2-independent-review:docs/v2-review/09-SEC-07-RELEASE-INTEGRITY.md` (§3 F1–F5, §6.3 F1–F8, §6.4 bootstrap, §6.5 tests) |
| Reviewer | independent Claude subagent (not the author) |
| Date | 2026-12-17 |
| **Verdict** | **REQUEST-CHANGES**: one MAJOR code defect (F-1). Everything else is APPROVE-WITH-NITS quality. |

> This review does **not** replace the Codex review. The native GitHub `security_review` is still **null**. I did not push, comment on GitHub, merge, change the branch, install anything as root into `/etc`, `/usr/local/sbin` or `/opt`, or start systemd. All work ran in the detached worktree `/tmp/claude-0/s/387629362149/scratchpad/wt-rev106`.

---

## 0. Merge sanity (32a7e20)

- `32a7e20` has parents `173c8c6` (the branch) and `69f5fd4` (main). The merge commit is not GPG-verifiable locally because `gpg.ssh.allowedSignersFile` is not configured, so "signed" is NOT VERIFIED here.
- `git diff 69f5fd4 32a7e20` and `git diff merge-base(173c8c6,69f5fd4) 173c8c6` both show the same 58 files and +9172 lines, additions only.
- No file was changed by both main and the branch: the intersection of the two file sets is empty.
- Every file in `git diff 69f5fd4 32a7e20` is byte-identical to its copy in `173c8c6`.
- **Result:** the merge carried only #106's earlier content and regressed nothing from main.

## 1. Requirement table

### SEC-07 F1–F8 (§6.3)

| # | Verdict | Evidence (HEAD d9ad2c4) |
|---|---|---|
| F1 signature / trust anchor | **PASS (code) / residual MAJOR (repository settings)** | `release-build.yml:18-47`: triggers on push to main and `v*`, plus workflow_call. It has `id-token: write` and `attestations: write`, and uses `attest-build-provenance@v2`. `lap-verify-release:200-229`: `--repo --signer-workflow --cert-oidc-issuer --predicate-type --deny-self-hosted-runners`, and `--custom-trusted-root` when one is installed. Lines `:232-262` check gh's verified output again: issuer, repository URI, `buildSignerURI == release-build.yml@<ref>`, ref against the policy, `github-hosted`, a 40-hex commit, predicate type, and the subject digest. `--source-ref` is passed **only** when the policy has exactly one exact ref (`:207-209`). The formal policy has two refs, so production relies on the post-check alone (NIT N-1). The residual risk from repository settings is R-1. |
| F2 root execution surface | **PASS** (MINORs m-3, m-4) | The 4 root units now run `/usr/local/sbin/*` (`systemd/*.service` diff). `lap-install-host:28` refuses unless `readlink -f $0` is `/usr/local/sbin/lap-install-host`. The unit lint is at `lap-verify-release:646-692`. `lap-healthcheck` uses `/usr/local/sbin/lap-check-media` and `lap-preflight`. The upgrade-tools path is `lap-install-host:40-59`. The VM tests "tools" variant sentinel and "4 root units ExecStart" passed on both architectures. |
| F3 complete artifact check | **PASS** | `COVERED` includes `venv` (`:73`). `walk_entries` includes `__pycache__` and `*.pyc` (`:461-474`), and modes and link targets are recorded (`:442-458`). `verify_tree` checks manifest_sha256, arch, pyvenv 3.12, exact equality and mount points (`:481-539`). Activation runs a full re-check (`lap-activate:57`). |
| F4 preflight de-privileged | **PASS** | `lap-preflight:25-35` runs `systemd-run --uid=lap --gid=lap` with ProtectSystem=strict, NoNewPrivileges, PrivateTmp, RestrictSUIDSGID and an empty CapabilityBoundingSet. The runtime DSN arrives only as a `LoadCredential`. The non-systemd path is allowed only in test mode (`:39`). `lap-activate:63` uses `env -i`. VM "probe" test passed on both architectures: uid lap, no owner DSN, and a bash mutant was killed. |
| F5 rollback re-verify, fail closed | **PASS** | `lap-activate:101-106` runs a full `check` of previous. On failure it stops the service, raises an alert and exits 3 without switching. VM tests "tampered previous … rollback refused" and "MUTATION … without rollback re-verification" passed on both architectures. |
| F6 safe unpack | **PARTIAL**, see **F-1** | Structured `tarfile.TarInfo` checks run before any write (`:311-375`). Extraction uses a filter (`:378-387`), goes into `.incoming-*` 0700, is normalised, re-verified and moved with `RENAME_NOREPLACE` (`:390-438`). However, the virtual symlink resolver (`:271-303`) can be bypassed, so a symlink that escapes the release root passes both inspection and `verify_tree`. |
| F7 downgrade protection | **PASS** (MINOR m-3) | `release_index` is the commit count (`build-release.sh`). `gate` is at `:583-594`. `record_activation` sets floor = min(new, prev) (`:604-613`). `--allow-downgrade --reason` is audited. VM tests (refused / no reason / authorised + audit) passed on both architectures. |
| F8 test hooks | **PASS** (MINOR m-2) | `test_mode()` requires `LAP_TEST_MODE=1` **and** an lstat-regular, uid-0 marker (`:103-112`). The same check is repeated in bash in lap-activate, lap-healthcheck, lap-preflight and lap-migrate. Hooks are unset outside test mode (`lap-activate:28`, `lap-healthcheck:20`). `production_lint` is at `:717-745`. VM tests "LAP_RESTART_CMD ignored", "production lint fails with marker" and "passes without" passed on both architectures. |

### Supplements 1–8

| # | Requirement | Verdict | Evidence / notes |
|---|---|---|---|
| 1 | T0 trust anchor independent of the release being verified | **PASS** (MINOR m-5) | The verifier and policy live in `/usr/local/sbin` and `/etc/language-ai/trust`, and `trusted_path()` walks every parent (`:123-138`). `lap-activate`, `lap-install-host` and `lap-migrate` call only `/usr/local/sbin/lap-verify-release`. `t0-bootstrap.py` extracts T0 files from the tarball **after** the workstation's gh verification. However, the script neither calls gh itself nor binds to the tarball that was verified (m-5). |
| 2 | Attestation bound to repo, signer workflow, source ref, commit and artifact digest | **PASS** | `:243-253`. `buildSignerURI` must equal `…/release-build.yml@<sourceRepositoryRef>`. The commit must equal the archive root (`:318`), and `RELEASE.json` commit and release_id must equal the directory (`:496-499`, `:432`). The digest is computed on the private copy that gh verifies and tarfile opens (`:265-267`, `:782-789`), so there is no TOCTOU on the operator's file. |
| 3 | Safe unpack with structured tar member checks | **PARTIAL** | Uses tarfile members, not a text listing. **F-1** (symlink escape) applies. The second-line filter is `tar_filter`, not `data_filter`, so it does not catch link targets (`:386`). |
| 4 | venv, bytecode, executables and symlinks under integrity protection | **PASS** (except F-1) | `:442-474`. Exec bits are recorded as `mode & ~0o022`. Planted or unlisted `.pyc` files are refused (unit test and VM). Symlink targets are recorded verbatim, but the escape check is defeated by F-1. |
| 5 | All root entry points, units and the tool-upgrade flow trusted-verified | **PASS** (MINOR m-3, m-4) | The installed-copy check is at `lap-install-host:28`. `--upgrade-tools` requires `check` (verified record plus full manifest) and `lint-policy --formal` (`:42-43`). Each tool is replaced atomically (`.new` then `mv`), and `t0.sha256` and the audit log are updated. There is no `release_index` gate on `--upgrade-tools` (m-3). |
| 6 | Preflight runs as `lap`, isolated, not root | **PASS** | See F4. `lap-healthcheck --full` also goes through `lap-preflight`. `lap-migrate` runs code as a DynamicUser or `nobody`, never as root or lap. |
| 7 | Trusted rollback, downgrade authorisation and fail-closed, each tested separately | **PASS** | Separate VM checks on both architectures: automatic rollback, failed-restart rollback, F5 refusal with stop, alert and exit 3, the F5 bash mutant, F7 refused / no-reason / authorised + audit. Unit test: `test_record_check_and_gate`. |
| 8 | No test signing policy substituted for the formal one | **PASS for policy / PARTIAL for state** | `lint_policy` fixes every field except `source_refs`, and non-formal refs only in test mode (`:163-184`). The bootstrap refuses variants, `harness_variant`, a MANIFEST mismatch and a non-formal policy, and leaves nothing extracted (tests and my own probes). `--upgrade-tools` requires `--formal`. However, **records and variant ids verified in test mode stay activatable after test mode is turned off** (m-2). |

**DEP-01/02/03 and existing acceptance:** preserved. The VM runs show `validate-deployment (systemd, x86_64): 124 passed, 0 failed` and `(systemd, aarch64): 124 passed, 0 failed`, plus 31 media-preparation PASS lines on each architecture (155 PASS lines, 0 FAIL). The DEP-03 checks pass: media check required on every start, wrong or missing volume refused, and lap-activate refused without the device. The failed-restart rollback passes. The baseline of "63 items" quoted in the spec has grown to 124; I did not map old to new one by one (NOT VERIFIED item 5).

---

## 2. Findings

### F-1 MAJOR — the symlink escape check can be bypassed by a relative link that traverses an allowlisted absolute link
`lap-verify-release:280-303` (`_resolve`). When a relative link resolves *through* another link whose target is absolute, the inner `_resolve` call treats the absolute link as a harmless **leaf** (`:299 continue`) because it is the last component of the *inner* parts list. Any remaining `..` components of the *outer* path are then applied to the in-tree stack instead of the absolute target. The kernel applies them to `/usr/bin/python3.12`.

Reproduced end to end with `safe_unpack` (script `/tmp/claude-0/s/387629362149/scratchpad/mut/probe2.py`):

```
venv/bin/python3 -> /usr/bin/python3.12   (allowlisted)
venv/l           -> bin/python3
deploy/escape    -> ../venv/l/../../../etc
=> INSTALLED …/releases/aaaa…; deploy/escape realpath: /etc
```

The same tree also passes `verify_tree`, and therefore `check`, `lap-activate` and `lap-install-host`. The simpler `venv/m -> l/../../..` (which resolves to `/`) is also accepted by `inspect_members` (probe.py).

- **Impact.** Defense in depth only: the archive must still carry a valid formal attestation. Even so, it breaks a requirement the spec states explicitly ("目标越出 release 根目录的符号链接" must be refused), and README claim 2, "symlinks that escape the root (resolved through the release's own links)", is false. Root tools read release paths through such links: `lap-install-host` installs `$rel/deploy/host/{env,caddy,systemd}/…`. A signed but buggy or malicious build could therefore make root read host files into `/etc/language-ai/app.env` or `/etc/caddy`.
- **Fix (small).** Make `_resolve` return a marker when a resolution ends on an absolute link. Treat any further component of the outer path, including `..`, as an escape. Alternatively, refuse any relative link whose resolution *passes through* an absolute link unless it is the final component of the outermost path. As a backstop, switch the second-line filter to `tarfile.data_filter` (keeping the explicit python-link exception), or run a post-extraction `os.path.realpath` containment check for every link except the allowlisted `PYTHON_LINKS`.
- **Tests to add.** A unit test with the two-hop case above, for both `inspect_members` and `verify_tree`. Add `evil-abshop` to `make-harness-variants.sh`.

### R-1 MAJOR (residual risk, repository settings, not code) — the formal policy trusts content any writer controls
Read-only check with `gh api repos/KIHL-11/language-ai-platform/rulesets`:
- The only ruleset is `27840424 main-protection-phase1` with target `branch`, covering `~DEFAULT_BRANCH`. It requires a pull request with `required_approving_review_count: 0`, `require_code_owner_review: false`, 5 status checks, non_fast_forward and deletion. There are no bypass actors.
- There is **no tag ruleset** and **no path or code-owner rule** for `.github/workflows/` or `deploy/host/`. Classic branch protection is 404. No tags exist yet.
- The required checks do **not** include `Release + deployment (*)`, `Release trust unit + mutation tests (SEC-07)` or `Release build / Build + attest`. A PR that breaks SEC-07 can therefore be merged to main.

Evaluation of the author's residual-risk statement (`deploy/README.md`, "Source protection of the signer workflow"): it is **accurate about tags**. Anyone with write access can push `v*` on any commit with a modified `release-build.yml` and get a formally valid attestation. Its mitigation, "until then, release from `refs/heads/main` only", is **insufficient**: with 0 required approvals, a single writer can open and merge their own PR to main, and the merge then produces a formally trusted attestation from `refs/heads/main`.

Before any real `lap-activate` the Owner should:
1. add a tag ruleset restricting creation and update of `v*`;
2. require at least one approving review, or CODEOWNERS review, for `.github/workflows/**` and `deploy/host/**`;
3. add the SEC-07 jobs to the required checks.

Until then, SEC-07 F1 protects against S3 or bucket writers (E7), but **not** against repository writers.

### m-1 MINOR — test gaps: 15 of my 48 mutants survived with real gaps (code is correct; regressions would go unnoticed locally)
See §3. The notable ones:
- the light-check bindings (R1 and R2): `release_json_sha256` is never tested on its own, only through `release_index`;
- `!` prefix privilege (R16);
- timer `Unit=` allowlist (R17);
- `verify_tree` arch, release_id-vs-dir, mount-point and TOP_FILES checks (R30–R33);
- `trusted_path` parent-directory check (R40);
- **bootstrap MANIFEST.v2 mismatch and T0-digest mismatch (B3, B4).** The author claims the bootstrap "refuses MANIFEST.v2 mismatch". My probe (`probe3.py`) confirmed the behaviour (`tool 1 … does not match MANIFEST.v2`, `manifest 1 … does not match RELEASE.json manifest_sha256`, out dir absent), but no test covers it.

### m-2 MINOR — state verified in test mode survives leaving test mode
- `check_release` (`:554-580`) and `verify_tree` (`:498`) accept `<commit>-<variant>` ids and records with `"test_mode": true` whether or not test mode is on (probe.py: "variant id + test_mode record, check_release with test mode OFF → ACCEPTED").
- `rec["policy_sha256"]` is stored but never compared.
- `production_lint` does not scan `/var/lib/lap-trust/verified/`.

A host that was ever in test mode, for example a re-purposed staging VM, keeps harness releases activatable. **Fix:** refuse records with `test_mode: true`, or variant ids, when `test_mode()` is false, and have `production-lint` flag any such record.

### m-3 MINOR — `--upgrade-tools` has no downgrade gate
`lap-install-host:40-59` runs `check` but never `gate`. Any older verified release still under `releases/` can roll the T0 verifier back to an older, possibly vulnerable version. **Fix:** call `"$verify" gate "$rel"`, which already honours `--allow-downgrade --reason` with an audit.

### m-4 MINOR — the unit lint does not constrain `[Unit]` and capability directives
`lint_unit` (`:646-683`) checks `Exec*`, `User=`, `EnvironmentFile=` and root `Environment=`. It does not check `[Unit] OnFailure=`, `OnSuccess=`, `Wants=` or `Requires=` pointing at arbitrary system units (for example `debug-shell.service`). For the lap unit it does not check `AmbientCapabilities=`, `Group=root`, `SupplementaryGroups=`, `BindPaths=` or `LoadCredential=` of root files. This goes beyond the spec (§6.3 F2② asks only for root `Exec*` paths), so it is defense in depth. Suggested fix: an allowlist of directives per unit, or rendering the units from T0.

### m-5 MINOR — the bootstrap is not self-verifying
`t0-bootstrap.py` trusts that the operator passes the same file gh verified. It also runs the **release's own** `lap-verify-release lint-policy --formal` (`:75-76`), so the policy check comes from the object being checked (it is safe only because the input is assumed verified). **Fix:** compare `policy.json` with a formal dict embedded in the script. Optionally run `gh attestation verify` with the formal flags inside the script and print the digest verified.

### N-1 NIT — `--source-ref` is not passed to gh under the formal policy
With the two formal refs, gh gets no `--source-ref` (`:207-209`). The ref is enforced by the explicit `fnmatchcase` post-check on gh-verified certificate fields, which is equivalent. The PR description and README imply gh itself enforces the ref, so either state this or pass `--source-ref` once the attested ref is known. Also, `refs/tags/v*` matches any tag starting with `v` (e.g. `vtest`). Consider `refs/tags/v[0-9]*`.

### N-2 NIT — operational fail paths
- `gate --reason` as the last argument raises an IndexError traceback (still exit 1, fail closed).
- A crash between `_rename_noreplace` and `write_atomic(record)` leaves a release with no record. That is fail closed, but reinstalling is refused with "already exists" and there is no documented cleanup.
- `lap-activate` has no lock against concurrent runs.
- `record-activation` failure only raises an alert, so the floor is not raised (`lap-activate:92`).
- A preflight is skipped silently when `CLOUD_STORAGE_DATABASE_URL` is unset (`lap-activate:62`). It is still caught by `healthcheck --full` (`:?`).

### NOTE
- Member-ordering case: `backend/x/evil` followed later by symlink `backend/x` passes `inspect_members`, because `links` is filled in order (`:337-340`). No escape is possible: escaping links are refused regardless of order, and extraction fails or the manifest catches it. Still worth closing by checking against the complete link set after the loop.
- On-disk hard links to release files are not detected (`st_nlink`). This needs root or `fs.protected_hardlinks=0`.
- The CI log prints full attestation bundles (public Sigstore data; no secret).
- 72fee24 changes only the throwaway VM's `/opt` ownership and mode (`validate-deployment.sh:80-83`). `trusted_path` was **not** weakened.
- 35dfd05 changes only the bundle suffix (`bundle_suffix` plus `_private_copy(..., suffix)`), with a unit test.
- c365567, b833ab4 and d9ad2c4 **strengthen** the planted-bytecode check: they create `__pycache__` if it is missing, plant with ordinary modes, and require `rc != 0` together with "unlisted". No check was relaxed.

---

## 3. Mutation results

### Author's mutants
`python3 deploy/scripts/mutation-sec07.py`: **25/25 killed** locally, matching the CI job "Release trust unit + mutation tests (SEC-07)" (25/25). The VM bash mutants for F3, F5 and F4 ran on both architectures ("MUTATION: …" PASS lines).

### My mutants
48 mutants, run with my runner `/tmp/claude-0/s/387629362149/scratchpad/mut/run.py` against the author's `test_verify_release.py`. Each mutant runs in a full copy of `deploy/`, so `t0-bootstrap.py` mutants are covered too. Raw output: `/tmp/claude-0/s/387629362149/scratchpad/mut/out.txt`.

**Totals:** 27 killed and 21 survived. Of the 21 survivors, 6 are equivalent or redundant and 15 are real test gaps.

| # | Mutant | Result | Class |
|---|---|---|---|
| R1 | light check: `release_json_sha256` not compared (release_index still compared) | SURVIVED | gap |
| R2 | light check: MANIFEST digest vs RELEASE.json skipped (full=False) | SURVIVED | gap (the full check runs first in lap-activate) |
| R3 | record `manifest_sha256` not compared | SURVIVED | equivalent (implied by release_json_sha256) |
| R4 | test_mode: marker uid 0 not required | killed | |
| R5 | test_mode: symlink marker accepted | killed | |
| R6 | variant id accepted outside test mode (unpack) | killed | |
| R7 | variant of another commit accepted in test mode | killed | |
| R8 | `--allow-downgrade` without reason | killed | |
| R9 | downgrade not audited | killed | |
| R10 | floor = new index (previous no longer allowed) | killed | |
| R11 | floor never raised | killed | |
| R12 | EnvironmentFile allowlist removed | killed | |
| R13 | root Environment= allowlist removed | killed | |
| R14 | unit set need not equal the allowlist | SURVIVED | gap (missing units; extra units still refused by lint_unit) |
| R15 | User= other than root/lap | killed | |
| R16 | `!` prefix not privileged | SURVIVED | gap |
| R17 | timer `Unit=` not allowlisted | SURVIVED | gap |
| R18 | OIDC issuer not checked | killed | |
| R19 | predicate type not checked | killed | |
| R20 | commit format not checked | killed | |
| R21 | `--deny-self-hosted-runners` dropped from the gh command | SURVIVED | equivalent locally (runnerEnvironment post-check); gh is VM-only |
| R22 | gh non-zero exit ignored | SURVIVED | near-equivalent (empty stdout leads to a "no JSON" refusal) |
| R23 | FIFO allowed | killed | |
| R24 | world-writable allowed | killed | |
| R25 | members in state mount points | killed | |
| R26 | duplicate members | killed | |
| R27 | unexpected top-level entry | killed | |
| R28 | second-line filter → `fully_trusted` | SURVIVED | redundant (but see F-1: the second line is weak) |
| R29 | no go-w normalisation | SURVIVED | equivalent (tar_filter clears go-w) |
| R30 | arch not checked | SURVIVED | gap |
| R31 | release_id vs directory not checked | SURVIVED | gap |
| R32 | mount-point dirs not required | SURVIVED | gap |
| R33 | TOP_FILES regular/non-writable not checked | SURVIVED | gap |
| R34 | absolute link allowed anywhere | killed | |
| R35 | gh path need not be absolute | SURVIVED | gap (minor) |
| R36 | python_symlink_targets regex removed | killed | |
| R37 | RELEASE.json commit vs attested commit not compared | SURVIVED | equivalent (enforced by `:318` + `:498`) |
| R38 | production-lint ignores the test-mode marker | SURVIVED locally | gap locally; **killed on VM** ("production lint fails while the test-mode marker exists") |
| R39 | production-lint ignores drop-ins | SURVIVED | gap (no negative drop-in test on VM either) |
| R40 | trusted_path accepts writable parents | SURVIVED | gap (no negative test) |
| R41 | bundle suffix always .jsonl (35dfd05 regression) | killed | |
| B1 | bootstrap ignores `harness_variant` | killed | |
| B2 | bootstrap: 40-hex top not required | killed | |
| B3 | bootstrap: MANIFEST.v2 vs RELEASE.json not compared | SURVIVED | gap (behaviour confirmed correct by probe3.py) |
| B4 | bootstrap: T0 digest vs MANIFEST not compared | SURVIVED | gap (behaviour confirmed correct by probe3.py) |
| B5 | bootstrap: policy lint result ignored | killed | |
| B6 | bootstrap: output kept on refusal | killed | |
| B7 | bootstrap: lint-policy without `--formal` | killed | |

### Additional adversarial probes
Scripts: `/tmp/claude-0/s/387629362149/scratchpad/mut/probe.py`, `/tmp/claude-0/s/387629362149/scratchpad/mut/probe2.py` and `/tmp/claude-0/s/387629362149/scratchpad/mut/probe3.py`.

| Probe | Outcome |
|---|---|
| Two-hop escape through the allowlisted python link | **ACCEPTED, F-1** (end-to-end install, realpath /etc) |
| `venv/m -> l/../../..` | **ACCEPTED, F-1** |
| member below a symlink that is declared later | accepted by inspect (NOTE, no escape) |
| `RELEASE.json` as symlink | accepted by inspect, refused later by verify_tree's lstat |
| symlink loop | refused |
| empty link target | refused |
| newline in name | refused |
| on-disk hard link | not detected (NOTE) |
| variant + test_mode record outside test mode | **ACCEPTED, m-2** |
| bootstrap: tampered tool or tampered manifest | refused, nothing extracted |

---

## 4. Tests run and exact counts

| What | Environment | Result |
|---|---|---|
| `python3 deploy/scripts/test_verify_release.py` | this container, Python 3.13.18, uid 0 | `Ran 41 tests … OK` |
| `python3 deploy/scripts/mutation-sec07.py` | same | `25/25 mutants killed` |
| `bash deploy/scripts/reproduce-sec07.sh` | same | `REPRODUCED (pre-SEC-07) … executed by uid 0` then `FIXED (SEC-07): … unexpected top-level entries ['MANIFEST.sha256']`, sentinel absent |
| My mutants | same | 27/48 killed (21 survived: 6 equivalent, 15 gaps) |
| CI check-runs for d9ad2c4 | GitHub | 26 runs: 25 success, 1 failure (`Lockfiles are current`) |
| CI `Release + deployment (x86_64)` (job 153935524700) | GitHub VM | `validate-deployment (systemd, x86_64): 124 passed, 0 failed`; 155 PASS / 0 FAIL lines incl. media prep |
| CI `Release + deployment (aarch64)` (job 153935524743) | GitHub VM | `validate-deployment (systemd, aarch64): 124 passed, 0 failed`; 155 PASS / 0 FAIL |
| CI `Release trust unit + mutation tests (SEC-07)` (job 153934471980) | GitHub | `Ran 41 tests`, `25/25 mutants killed`, REPRODUCED (uid 1001) / FIXED |

**CI context.** The CI tested `refs/pull/106/merge` = `d350a389…`, which has parents 69f5fd4 (current main) and d9ad2c4. On both architectures the VM negative tests ran:
- unsigned release refused;
- one appended byte refused;
- another signer workflow refused;
- all 10 evil archives refused;
- PR attestation refused under the formal policy;
- F8 marker gating;
- the three bash mutants.

**Lockfiles job (153934472246).** The `git diff --exit-code -- deploy/requirements` output contains 76 changed lines, and **all 76 are `# via …` or `#   -r …` comment lines** (`requirements.txt` replaced by `requirements-{core,providers,local-ai,dev}.txt`). No pin or hash line changed. The author's claim is confirmed. The job is not a required check.

**Lint/build:** frontend lint and build were not run (no frontend change in range). Backend suites were not run locally (no backend change in range); CI head and merge backend and frontend jobs are green.

## 5. Author claims: outcome

| Claim | Outcome |
|---|---|
| `release_json_sha256` bound into the record and checked by both full and light checks | **TRUE** (`:576-579`, a shared path). Only the release_index edit is tested (m-1/R1). |
| t0-bootstrap refuses variants, MANIFEST.v2 mismatch and non-formal policy, and leaves nothing extracted | **TRUE** (tests plus probe3). The MANIFEST/digest paths are untested (B3, B4). |
| 35dfd05 `_private_copy` suffix fix | **TRUE**, tested (R41 killed). |
| 72fee24: `/opt` go-w on the CI VM only, no check weakened | **TRUE**. |
| lap-install-host runs only as the installed `/usr/local/sbin` copy | **TRUE** (`:28`, `readlink -f "$0"`). |
| `--upgrade-tools` requires a verified release and the formal policy | **TRUE**. No downgrade gate (m-3). |
| gh uses `--repo --signer-workflow --source-ref --deny-self-hosted-runners`; the formal policy trusts only `refs/heads/main` and `refs/tags/v*` | **PARTIAL**. `--source-ref` is only passed for a single exact ref, so in production it is enforced by the post-check (N-1). The policy content is TRUE. |
| 41 tests OK, 25/25 mutants, REPRODUCED/FIXED | **TRUE**, reproduced locally and in CI. |

## 6. NOT VERIFIED

1. The formal positive path, an attestation from `refs/heads/main` or a `v*` tag: no such `release-build.yml` run exists. The CI positive path uses the harness policy in test mode.
2. A real `gh attestation verify` locally (no gh call was made against bundles here). I relied on the CI logs.
3. Signature of merge commit 32a7e20 (no allowed-signers file locally).
4. Behaviour of `/usr/bin/python3` 3.12 tarfile filters on Ubuntu 24.04. I tested on Python 3.13; CI ran on 3.12.
5. A one-to-one mapping of the spec's original "63 items" to the current 124 VM checks.
6. Any real systemd, `systemd-run --uid=lap` sandbox or root install on this machine. All of these were seen only in the CI logs, by design.
7. Codex independent review and native `security_review`: still **null**.

## 7. Recommended next steps
1. Fix F-1 (resolver plus `data_filter` or a realpath backstop) and add the two-hop unit test and VM evil archive.
2. Fix m-2 (refuse test-mode records and variants outside test mode; production-lint scans records) and m-3 (gate on `--upgrade-tools`).
3. Add tests for the R1/R2/R16/R17/R30–R33/R40/B3/B4 gaps.
4. Owner: settle R-1 (tag ruleset, required review for `.github/workflows/**` and `deploy/host/**`, SEC-07 jobs as required checks) before any real activation. Until then, keep SEC-07 as the release-activation blocker.
