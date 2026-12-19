# Delta review: PR #106 at b5c7e2c (U-1 and test-gap round)

| | |
|---|---|
| PR | KIHL-11/language-ai-platform#106, branch `claude/phase9-deployment-engineering` |
| BASE (delta) | `7851545e17ec3791bdd5be60288f664b1fd58f13` (previous review: REVIEW-106-delta-7851545.md) |
| HEAD | `b5c7e2c6ff0bed2f564b59bfca5eff8c6109f551` (= `origin/claude/phase9-deployment-engineering` after fetch, confirmed) |
| TREE | `45755d9a34a2a06b6c054ae69aac3863aa5d8b2b` (confirmed) |
| Range | `7851545..b5c7e2c`, 3 commits (`97fc34d`, `b1a6170`, `b5c7e2c`), 7 files, +315/−54. No lockfile changes. |
| Reviewer | independent Claude subagent (not the author) |
| Date | 2026-12-17 |
| **Verdict** | **APPROVE-WITH-NITS.** No BLOCKER and no MAJOR. U-1 is resolved for the signer workflow. One residual NIT remains in the static checker: matrix axes (U-3). CORE and the build-tools method are still **pending Owner / independent review**, and R-1 (rulesets) is still OPEN. |

> This review does **not** replace the Codex review. Native `security_review` is still **null**.
>
> I did not push, comment, merge, run anything as root on the host, or start systemd. GitHub access was `gh api` REST only.
>
> I worked in the detached worktree `/tmp/claude-0/s/387629362149/scratchpad/wt-rev106`, now at b5c7e2c. My new files are in `/tmp/claude-0/s/387629362149/scratchpad/mut10/`: `run10.py`/`run10.out`, `run10b.py`/`run10b.out`, and `uvprobe2.py`/`uvprobe2.out`. The CI logs are in `/tmp/claude-0/s/387629362149/scratchpad/rvb5/`.

## 1. Status of earlier findings

### U-1 (MINOR): a matrix entry without `uv_sha256` → **RESOLVED**

**Static check (`check-uv-pins.py`).**
- Every `include` entry of the step's own job (`job_range`) must set `arch` and a non-empty checksum equal to that arch's pinned value.
- A job with no `include` entries is refused, and so is a matrix axis named after the key.
- My earlier probe (a fifth entry without the key) is now **refused**.
- Mutants:
  - D1 (empty value accepted) is killed;
  - D7 (axis not refused) is killed;
  - D8 (no include entries accepted) is killed;
  - D2 (whole file instead of the step's job) is killed by `test_matrix_of_another_job_is_not_read`.

**Runtime guard (`release-build.yml:90-95`).**
- It runs `test -n "$UV_SHA256"` plus a check against `^[0-9a-f]{64}$`, with the value passed through `env`.
- It runs before setup-uv in every matrix entry of the signer job; the CI log for job 154756436973 shows the step running.
- This is the real defence for the attested build: it catches any empty value, however the matrix came to be. That includes U-3 below.

### C1 / C8 / C9 / U1 test gaps → **RESOLVED**

`commit_as_root` (`test_verify_release.py:1168`) mocks `os.fstat` **only for the staged inodes** (matched by dev and inode). It changes only `st_uid` and the permission bits, keeps the file type, and records the `trusted_path` calls.

**Does the test exercise the owner logic or only the mock?** It exercises the logic. The real comparison `st.st_uid != 0 or st.st_mode & 0o022` in `_read_staged` runs on the mocked result. I checked this with three extra mutants (`run10b.py`), and all three are killed by the owner test:
- **F1:** the check uses `lstat(path)` instead of `fstat(fd)`, so the mock no longer applies. Killed: the uid 1000 case is not refused any more. This proves the test is bound to the fd-based check.
- **F2:** group write is ignored (`0o002` only). Killed by the `0o664` case.
- **F3:** the uid is ignored. Killed by the `(1000, 0o644)` case.

The other three:
- **C8 (only partly exercised):** the test only asserts that `trusted_path` was called for `verified/` and for the release. It does not run the real traversal, which `TrustedPath` tests on its own. That is an acceptable split.
- **C9:** killed by `test_commit_forces_the_quarantine_directory_to_0700`.
- **U1 (`*.yaml`):** killed in the re-anchored `run8b.py`, which adds the `b.yaml` case.

### Quarantine lint NIT → **RESOLVED**

- `production_lint_warnings()` (`lap-verify-release:1166`) prints `PRODUCTION LINT WARNING: quarantine/<name> …` with a pointer to the recovery steps.
- The exit code depends on the problems only (CLI `:1310`).
- My E1 (warnings change the exit code) and E2 (warnings always empty) are both killed by `test_production_lint_warns_about_quarantined_records`.

### Checker NITs from 7851545 (U-2) → **RESOLVED for the listed cases; new heuristics gaps listed under U-4**

Now refused:
- an owner in another case (D3 killed);
- one-line flow mapping, while a multi-line flow mapping is itself a finding (D6 killed);
- composite actions under `.github/actions/**` (D4 killed);
- `pip`/`pipx`/`python -m pip install uv` and `astral.sh/uv` (D5 and D9 killed).

All five earlier bypasses in my `uvprobe.py` are refused. The two cases that still pass are a literal x86 checksum on an arm runner, which fails closed at runtime, and a cross-repository reusable workflow, which is documented as out of scope.

## 2. New findings (`uvprobe2.py`)

**U-3 NIT (the static checker misses matrix axes).** Take a job matrix with an axis and an include that matches only some combinations, for example `arch: [x86_64, aarch64]` with an include only for `arch: x86_64`, or an `os × arch` product where the include matches one `os`.
- The generated combination that no include matches gets **no** `uv_sha256`, so setup-uv would receive an empty checksum.
- `check-uv-pins.py` **passes** both shapes, because it reads only the include entries and refuses only an axis named after the key.
- In `release-build.yml` the runtime guard still stops such a build, so the attested release is safe. Other workflows only have the static check.
- Suggested fix: when the checksum comes from a matrix, refuse any matrix axis other than `include`, or compute the combinations.

**U-4 NIT (the detection of other uv installs is heuristic).** The following still pass the checker:
- `pip3.12 install uv`;
- `pip install 'uv[x]'` (with extras);
- a `pip install \` continued on the next line with `uv`;
- `pipx run uv …`, which **runs** an unpinned uv without installing it;
- `curl https://github.com/astral-sh/uv/releases/download/…`;
- `uses: >-` with a folded scalar;
- a composite action outside `.github/actions/`, for example `uses: ./deploy/ci/uv`.

None of these exist in the tree. The docstring scopes "a binary fetched by other means" out, and these are close relatives of that. Fine as a NIT; a reviewer has to catch them.

**U-5 NIT (fail-closed false positives).**
- `echo 'docs: https://docs.astral.sh/uv/'` is refused, because the pattern `astral\.sh/uv` also matches the documentation URL.
- An include entry written as a flow mapping `- {arch: x86_64, uv_sha256: …}` is refused, because its keys are not parsed.

Both fail closed and neither is in the tree.

**No false positive on the real tree.** `pip install uvicorn`, `pip install pyuv`, `uv pip install …`, `-r uv-tools-req.txt`, whole-line comments and inline ` # pip install uv` comments all pass correctly. All workflows of the tree pass.

## 3. Mutation table (new mutants)

**`run10.py` and `run10b.py`: 14/14 killed.**

| # | Mutant | Result |
|---|---|---|
| D1 | empty matrix checksum accepted | killed |
| D2 | `job_range` ignored (whole file) | killed |
| D3 | owner match case-sensitive | killed |
| D4 | composite actions not scanned | killed |
| D5 | `astral.sh/uv` alternative dropped | killed |
| D6 | multi-line flow mapping accepted silently | killed |
| D7 | axis named after the key not refused | killed |
| D8 | job without include entries accepted | killed |
| D9 | commented lines scanned for other installs | killed |
| E1 | production-lint warnings change the exit code | killed |
| E2 | `production_lint_warnings` always empty | killed |
| F1 | owner check on `lstat(path)` instead of `fstat(fd)` | killed (shows the mocked-fstat test is bound to the fd) |
| F2 | owner check ignores group write | killed |
| F3 | owner check ignores the uid | killed |

## 4. Exact counts

| Suite | Result |
|---|---|
| `test_verify_release.py` (local, Python 3.13.18, uid 0) | **Ran 94 tests, OK** (claim: 94) |
| `mutation-sec07.py` | **121/121 killed** (claim: 121/121) |
| `test_check_uv_pins.py` | **Ran 13 tests, OK** (claim: 13) |
| `test_lockfile_tool.py` | **Ran 11 tests, OK** |
| `check-uv-pins.py` on the tree | OK |
| `reproduce-sec07.sh` | REPRODUCED, then FIXED |
| `run.py` / `run2.py` / `run3.py` | **46/48** (R29 and R37 equivalent) / **20/20** / **10/10** |
| `run5b.py` / `run6b.py` | **22/24** (A2, A13) / **15/16** (B7). These are equivalent, as judged in the last review. |
| `run8.py` unmodified / `mut9/run8b.py` | **12/14** (U1 and U5 NOT APPLICABLE; their anchors moved) / **14/14**. I diffed `run8b.py`: only U1 and U5 were re-anchored, faithfully. |
| `ownerprobe.py` | **3/3 OK** |
| `uvprobe.py` | the 5 earlier bypasses are refused; 2 pass by design (arm runtime fail-closed, cross-repo out of scope) |
| My `run10.py` + `run10b.py` | **14/14** |
| My `uvprobe2.py` | 20 cases: 7 bypasses, which are the axis and heuristics NITs (U-3/U-4); 2 fail-closed false positives (U-5); 11 as expected |
| CI check runs for b5c7e2c | **34, all success** |
| SEC-07 job (154756435997) | 94 OK, 121/121 |
| Lockfiles job (154756435944) | uv-pins 13 OK, `OK every setup-uv pins version and checksum`, lockfile tool 11 OK |
| Release + deployment FULL and CORE ×2 arches | `150 passed, 0 failed` ×4 |

## 5. NOT VERIFIED

1. A real CI run with an empty `uv_sha256`, to prove the guard step fails. I verified it by reading the step and seeing it run in the log, not by mutating CI.
2. The `check_owner=True` path with real root-owned parent directories (C8 asserts only the `trusted_path` calls).
3. `commit-restamp`, quarantine and the production-lint warning on the VM outside test mode; the formal (main/tag) attestation path.
4. The Codex review and the native `security_review`, which is still **null**.

## 6. Recommended next steps

1. Optional (U-3): when the checksum comes from a matrix, refuse any matrix axis other than `include`.
2. Optional (U-4): match `pip\d*(\.\d+)?`, uv with extras, and `pipx run uv`, and narrow `astral.sh/uv` to `astral.sh/uv/install`.
3. Owner: review CORE and the build tools (both still pending), decide A2-1, and close R-1.
