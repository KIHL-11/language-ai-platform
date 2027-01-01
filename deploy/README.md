# Deployment (Phase 9) — single EC2 + RDS PostgreSQL 16 + EBS media + SES

Status: **reviewed design and tooling; nothing applied to AWS.** Every step that creates resources, costs money, uses real credentials or sends real email needs Owner authorization (`docs/OWNER-LAUNCH-CHECKLIST.md`).

## Layout

| Path | What |
|---|---|
| `terraform/` | AWS infrastructure (one root, one tfvars file per environment): VPC, security groups, EC2 (ARM64 by default, x86_64 fallback), EBS media volume, RDS PostgreSQL 16, KMS, IAM, DLM snapshots, SES identity, SNS alarms, budgets. `terraform validate` and Checkov run in CI; there is no apply in CI. |
| `requirements/linux-{aarch64,x86_64}.lock.txt` | FULL profile (the release default): every Python wheel pinned by hash, from `backend/requirements.txt` (all four groups). CPU-only torch, so no 3 GB CUDA stack. Regenerate with `scripts/compile-locks.sh` (uv 0.13.17, as in CI). |
| `requirements/linux-{aarch64,x86_64}.core.lock.txt` | CORE profile: `backend/requirements-core.txt` only, resolved with the FULL lock as a constraint. `scripts/lockfile-tool.py subset` proves it is a subset of the FULL lock (same versions, identical hash sets); CI checks both are current. |
| `scripts/build-release.sh` | Reproducible release for one commit and one architecture. Produces `RELEASE.json` (provenance, `release_id`, `release_index`) and `MANIFEST.v2` (backend, frontend, deploy **and venv**, bytecode included, with modes and symlink targets). |
| `host/trust/policy.json` | The formal trust policy (T0): which repository, signer workflow and source refs a release attestation must come from. |
| `scripts/validate-deployment.sh` | Isolated end-to-end validation on a throwaway host (systemd or direct mode). |
| `host/systemd/` | `language-ai.service` (single uvicorn worker, hardened), `language-ai-secrets.service`, the health-check service and its timer. |
| `host/caddy/Caddyfile` | HTTPS front end (automatic certificates), security headers, reverse proxy to 127.0.0.1:8000. |
| `host/bin/` | The T0 tools: `lap-verify-release`, `lap-activate` (switch with re-verified rollback), `lap-install-host`, `lap-preflight`, `lap-healthcheck`, `lap-check-media`, `lap-fetch-secrets`, `lap-recovery-point`, `lap-migrate` (operator-only), `lap-prepare-media`. They are only the **source** the bootstrap installs into `/usr/local/sbin`; nothing runs them from inside a release. |
| `host/sql/create-roles.sql` | One-time role setup as the RDS master user (no superuser, no BYPASSRLS needed). |
| `host/env/` | Non-secret configuration: `common.env`, plus `staging.app.env` and `production.app.env`. |

## Runtime shape

```
internet ─443─> Caddy (TLS, HSTS) ─127.0.0.1:8000─> uvicorn app:app --workers 1 (user lap)
                                                       │  read-only release /opt/language-ai/current
                                                       │  writable: /srv/media (EBS), /var/lib/language-ai
                                                       └─5432 (sg-app → sg-db)─> RDS PostgreSQL 16 (private)
```

- **One process.** The SMTP rate limit lives in that process, so it is the global limit (Owner decision; see `docs/CLOUD-EMAIL-DELIVERY.md` §4a).
- **HTTPS.** The session boundary requires `https` and an exact origin. uvicorn trusts `X-Forwarded-Proto` only from `127.0.0.1` (the local Caddy), and port 8000 is never exposed. A direct plain-http request is refused with `session_transport_invalid`, and the validation script checks this.
- **No active upstream health check in Caddy.** Its probe would carry neither the public Host nor the forwarded headers, so the boundary would refuse it and Caddy would take the only upstream out of service. Health is handled by systemd `Restart=always` and `language-ai-healthcheck.timer`, which restarts the app after 3 consecutive failures.
- **Read-only release.** The backend creates `backend/storage` and `backend/media` at import time. systemd `BindPaths=` mounts `/var/lib/language-ai/{storage,media}` over them, so the release stays byte-identical and unwritable.

## Roles and secrets

| Role | Created by | Used by | Secret location |
|---|---|---|---|
| `lap_master` (RDS master: NOSUPERUSER, CREATEROLE, no BYPASSRLS) | RDS | operator only (role setup) | RDS-managed Secrets Manager secret |
| `lap_owner` (migration owner, owns every table) | master (`create-roles.sql`) | operator only (`lap-migrate`) | `/lap/<env>/owner/database_url`. **The instance role cannot read it.** |
| `lap_app` (runtime: NOBYPASSRLS, exact grants, preflight-checked) | master; grants from `lap_owner` | the app | `/lap/<env>/app/runtime_database_url` |

The app's secrets are SSM SecureStrings under `/lap/<env>/app/`, decrypted with the environment's own KMS key:
- `runtime_database_url`
- `auth_code_key`
- `smtp_username`
- `smtp_password`
- optionally `openai_api_key`

`lap-fetch-secrets` writes them to `/run` (tmpfs), refuses any unknown name, and never prints a value.

## Trust anchor (SEC-07)

Status: **implemented, pending independent review.** The formal positive path (an attestation from `main` or a `v*` tag) is NOT VERIFIED until a `release-build.yml` run on `main` or a tag exists; pull-request runs exercise it with a labelled harness-only policy (below).

Nothing in a release is trusted until it is verified, and root never executes code from a release:

| T0 (outside every release, root:root, not writable by others) | Purpose |
|---|---|
| `/usr/local/sbin/lap-*` (0755) | the tools above; all four root units (`language-ai-media-check`, `-secrets`, `-healthcheck`, `-backup-check`) run these paths |
| `/etc/language-ai/trust/policy.json` (0644) | formal policy: `KIHL-11/language-ai-platform`, signer `.github/workflows/release-build.yml`, source refs `refs/heads/main` and `refs/tags/v*`, GitHub-hosted runners, SLSA provenance |
| `/etc/language-ai/trust/trusted_root.jsonl` (optional) | Sigstore trusted root for offline verification (`gh attestation trusted-root` on the workstation) |
| `/var/lib/lap-trust/` (0700) | verified records, `state.json` (`min_release_index`), `t0.sha256`, `audit.log` |

1. **Signature (F1).** `release-build.yml` (main, `v*` tags) builds each architecture and runs `actions/attest-build-provenance` (`id-token: write`, `attestations: write`, `contents: read`). `lap-verify-release install <tgz> --bundle <attestation.jsonl>` copies both into `/var/lib/lap-trust/incoming` (root 0700), runs `gh attestation verify --bundle --repo --signer-workflow --cert-oidc-issuer --predicate-type --deny-self-hosted-runners` (`--custom-trusted-root` when installed), and then checks gh's verified output itself (gh gets `--source-ref` only when the policy names exactly one exact ref; with the formal `refs/heads/main` + `refs/tags/v*` the ref is enforced by this check on gh's verified certificate): repository URI, signer URI `release-build.yml@<ref>`, ref matches the policy, GitHub-hosted runner, OIDC issuer, and the tarball sha256 is an attested subject. The attested commit must equal `RELEASE.json` `commit` and the release directory name.
2. **Structured unpack (F6).** Python `tarfile` member objects, before anything is written: absolute paths, `..`, wrong prefix, hard links, devices, FIFOs, setuid/setgid/sticky, world-writable, symlinks that escape the root (resolved through the release's own links; nothing may follow an absolute link, so `x -> ../venv/l/../..` with `venv/l -> bin/python3 -> /usr/bin/python3.12` is refused), members below a symlink (wherever the link appears in the archive) and anything inside the state mount points are refused. It unpacks into a fresh `releases/.incoming-*` directory without owners, normalises to root:root and go-w, re-verifies the complete manifest (including an on-disk backstop: `os.path.realpath` of every symlink must stay inside the release, except the allowlisted python links and links to that same interpreter), and moves it into place with `RENAME_NOREPLACE` (an existing release is never overwritten).
3. **Complete manifest (F3).** `MANIFEST.v2` lists every directory, file and symlink below `backend/`, `frontend/`, `deploy/`, `venv/`, **including `*.pyc`/`__pycache__`**, with mode (exec bits) and sha256 or link target. Absolute links are allowed only for `venv/bin/python*` to the policy's `python3.12`. Bytecode policy: backend bytecode is compiled at build time and hashed; the release is read-only at runtime, and any unlisted file (a planted `.pyc`) is refused. `RELEASE.json` `manifest_sha256` binds the manifest, and the signature binds `RELEASE.json`; the verified record stores the sha256 of `RELEASE.json` and its `release_index`, so an edited `RELEASE.json` (e.g. a raised `release_index` to pass the downgrade gate) is refused by every later check.
4. **Activation (F2, F4, F5, F7).** `lap-activate` requires the verified record and a full re-check, refuses a `release_index` below `min_release_index` unless `--allow-downgrade --reason TEXT` (audited), runs the preflight through `lap-preflight` (user lap, `systemd-run` with `ProtectSystem=strict`, `NoNewPrivileges`, `PrivateTmp`, clean environment, runtime DSN as a credential file, never the owner DSN), checks the media volume with the T0 `lap-check-media`, and health-checks with the T0 `lap-healthcheck`. Rollback re-verifies the previous release; if that fails it does not switch, stops the service (fail closed) and raises an alert (`logger -p daemon.crit`, exit 3). After a healthy activation `min_release_index` becomes the lower of the new and the previous release index.
5. **Host configuration (F2).** `lap-install-host <release> <env>` installs units only after the lint: an allowlisted unit set, no root `ExecStart*`/`ExecStop*` outside `/usr/local/sbin`, no `+`/`!` prefixes in the lap unit, allowlisted `EnvironmentFile=`s, `[Unit] OnFailure=`/`OnSuccess=` only to the allowlisted units, no `AmbientCapabilities=`, `CapabilityBoundingSet=` grants, `SupplementaryGroups=` or `Group=` other than lap for the lap unit, and a key allowlist for root-read env files. `lap-migrate` runs migration code as a throwaway `DynamicUser`, not as root or lap.
6. **Test hooks (F8).** `LAP_RESTART_CMD`, `LAP_STOP_CMD`, `LAP_MEDIA_CHECK` (and, in the verifier, non-formal refs and `<commit>-<variant>` release ids) take effect only with `LAP_TEST_MODE=1` **and** a root-owned `/etc/language-ai/test-mode`. Outside test mode every record-based check (`check`, `gate`, `record-activation`) also requires the installed policy to be formal and the verified record to be a production record: `test_mode: false`, `policy_sha256` equal to the installed policy, a plain commit id. A host that was ever in test mode keeps no activatable harness release. The binding to the installed policy file holds in test mode too (see "Policy changes" below). `lap-install-host --production-lint` requires that file absent, the formal policy, T0 hashes equal to `t0.sha256`, lint-clean installed units, no unit drop-ins and no such test-mode or foreign-policy records under `/var/lib/lap-trust/verified/`.

**Bootstrap (first install, section 6.4 of the SEC-07 review).** The only manual trust step:

1. Workstation (official `gh`): `gh attestation verify language-ai-<sha>-<arch>.tar.gz --bundle attestation.jsonl --repo KIHL-11/language-ai-platform --signer-workflow KIHL-11/language-ai-platform/.github/workflows/release-build.yml --source-ref refs/heads/main --deny-self-hosted-runners` (or the `refs/tags/vX.Y.Z` ref), and `gh attestation trusted-root > trusted_root.jsonl` for offline hosts.
2. Workstation: `python3 -I deploy/scripts/t0-bootstrap.py extract <tgz> t0/` takes **only** the T0 files and `policy.json` out of the verified tarball (checked against its `MANIFEST.v2`, itself checked against `RELEASE.json`) and prints their sha256 for the change record (#115). It refuses a harness variant (`<commit>-<variant>` id or `harness_variant`) and any policy that is not the formal one (`lap-verify-release lint-policy --formal`), leaving nothing extracted.
3. Host, over SSH: `install -o root -g root -m 0755 t0/lap-* /usr/local/sbin/`, `install -d -m 0755 /etc/language-ai/trust`, `install -o root -g root -m 0644 t0/policy.json [trusted_root.jsonl] /etc/language-ai/trust/`, `install -d -m 0700 /var/lib/lap-trust`, `lap-verify-release hash-t0 > /var/lib/lap-trust/t0.sha256`.
4. From then on the host only runs `lap-verify-release install`, `lap-install-host`, `lap-activate`. T0 updates go through `lap-install-host --upgrade-tools [--allow-downgrade --reason TEXT] <verified release>`: the installed copy checks the release, applies the same `release_index` gate as activation (an older release cannot roll the verifier back without an audited `--allow-downgrade --reason`), requires its policy to be formal, replaces the tools atomically and records old and new hashes in `audit.log` and `t0.sha256`.

**Policy changes (D-1).** Every verified record carries the sha256 of the policy file it was verified under, and every `check` (also in test mode) refuses a record whose digest differs from the installed `/etc/language-ai/trust/policy.json`. Any byte change of that file therefore makes every release unverifiable, including `current` and `previous`, so a rollback would stop the service (exit 3). Old records are never accepted silently; there are two explicit ways back:

1. `lap-install-host --upgrade-tools <release>` (the normal way a policy changes) first runs `lap-verify-release restamp <new policy> <release> <current> <previous>`. Each of them must pass `check` under the installed policy, the source ref and signer that gh verified at install time must satisfy the new formal policy, and the tree must pass the new policy's link rules. Only then are T0 and the policy replaced and the re-stamped records (`<id>.json.next`) moved in by `lap-verify-release commit-restamp`, which checks each staged record in full under the installed policy before it moves it (`RESTAMP_COMMITTED`). One refusal before the swap changes nothing. The audit log gets `RESTAMPED` per release.
2. Any other release (or one left without a record after a crash between the move and the record write): `sudo lap-verify-release reverify /opt/language-ai/releases/<id> <the release's tarball> --bundle <its attestation bundle>`. This runs F1 again under the installed policy, requires the tarball's archive root to be this release and its `RELEASE.json` to be byte-identical to the directory's, re-runs the full manifest check, and rewrites the record (`REVERIFIED` in the audit log). The tarball and bundle are the ones in the release bucket.

**Crash window of `--upgrade-tools` (N-a).** If the host stops after the policy swap but before the staged records are moved in, the new policy is installed and current/previous still carry the old records next to their staged `<id>.json.next`. Nothing is accepted silently: every `check`, `lap-activate` and rollback refuses and names the staged record, and `--production-lint` names each leftover `verified/<id>.json.next` and `verified/*.tmp-*` (an interrupted record write). Recovery, safe to re-run:

1. `sudo lap-install-host --finish-restamp` (runs `lap-verify-release commit-restamp`). It checks **every** staged record before it moves any. It moves a staged record in only if it passes the full check under the installed policy, and removes staged records made for another policy and `*.tmp-*` leftovers. Each staged record is read once through one file descriptor (`O_NOFOLLOW|O_NONBLOCK`, then `fstat` must say regular file, root-owned, not group/other-writable), and exactly those checked bytes are written as the record; the path is never re-opened. A staged record whose release directory no longer exists (deleted after the crash) is never moved in and never deleted: it is **quarantined** to `/var/lib/lap-trust/quarantine/<id>.json.next.<UTC time>-<rand>` (directory 0700, file 0600, the same bytes) and audited as `RESTAMP_ORPHANED` with that path and its sha256; the other records are still committed. It refuses, changing nothing: if `/opt/language-ai/current` or `previous` exists but its target is missing or dangling (current/previous are never treated as orphans; restore or reverify that release first), if **every** staged record would be an orphan (an empty or wrong releases directory), and, naming the file, if a staged record is unreadable, is not a regular file (a symlink or FIFO is never followed or waited on), or is bound to the installed policy but does not pass; reverify that release instead (item 2 above). A `*.tmp-*` entry that is a directory also refuses before anything moves (remove it by hand). Audited as `RESTAMP_COMMITTED` (moved, removed, orphaned, quarantined, and any removal error, which then also fails the command) and `RESTAMP_FINISHED`.

   *Recovery from quarantine.* A quarantined record is evidence, not an active record: nothing reads `quarantine/`. If the release directory comes back (for example a restored `/opt/language-ai/releases/<id>`), do not copy the quarantined file into `verified/`; run `sudo lap-verify-release reverify /opt/language-ai/releases/<id> <its tarball> --bundle <its bundle>` (item 2 above), which re-runs F1 and the full tree check and writes a new record. To check what was quarantined, compare `sha256sum /var/lib/lap-trust/quarantine/<file>` with the `sha256` of its `RESTAMP_ORPHANED` audit line. Remove a quarantined file by hand once the release is reverified or retired. Until then `--production-lint` lists each file under `quarantine/` as a `PRODUCTION LINT WARNING` with this pointer; a warning alone does not fail the lint.
2. Run the same `lap-install-host --upgrade-tools <release>` again: the policy bytes are now the same, so the re-stamping is a no-op, and the step records the T0 hashes (`t0.sha256`), which the interrupted run did not reach (`--production-lint` reports them until then).
3. `lap-verify-release check` current and previous, then `--production-lint`.

Operator procedure for a policy change: run `--upgrade-tools` from the release that ships the new policy, then `lap-verify-release check` the current and previous releases; reverify any other release before activating it. `install` still refuses an existing release directory (releases are immutable).

**Source protection of the signer workflow (F1, read-only finding).** The formal policy trusts whatever `release-build.yml` ran on `refs/heads/main` or a `refs/tags/v*` ref. On 2026-12-16 the repository ruleset `main-protection-phase1` covers only the default branch (pull request with 0 required approvals, 5 required checks, no force push, no deletion); it has no path rule or code-owner review for `.github/workflows/`, and **no ruleset covers tags**: anyone with write access can push a `v*` tag on any commit, including one with a modified `release-build.yml`, and its attestation would satisfy the formal policy. Recommendation for the Owner (not changed here): a tag ruleset restricting creation of `v*` tags, and a required review for `.github/workflows/` and `deploy/host/` on main; until then, release from `refs/heads/main` only.

**Harness-only policy (CI).** Pull-request attestations carry `refs/pull/<n>/merge`; the formal policy refuses them, and the validation proves it. For the positive path the validation writes, as root on the throwaway VM, a policy that differs from the formal one only in `source_refs` and creates the test-mode marker; it also uses signed `<commit>-<variant>` harness releases built by `deploy/scripts/make-harness-variants.sh` (pull requests only). Neither can reach a production host: the verifier refuses non-formal refs and variant ids outside test mode, `--upgrade-tools` requires the formal policy, and the production lint refuses the marker. Pull-request attestations of this public repository are recorded in the public Sigstore transparency log; no GitHub Release is created.

## Release lifecycle

1. **Build and attest** in CI: `release-build.yml` (main, `v*` tags) runs `build-release.sh <commit> <out>` on each architecture and attests the tarball; the artifact holds the tarball and `attestation.jsonl`. The venv is built at its final path, `/opt/language-ai/releases/<sha>`.
2. **Install**: `lap-verify-release install <tgz> --bundle attestation.jsonl` (never `tar -x`). On first install, the bootstrap above and `lap-install-host /opt/language-ai/releases/<sha> <env>`.
3. **Migrate** (operator, only when the release needs a newer schema):
   1. record the RDS PITR point;
   2. `lap-migrate plan --target V`;
   3. `lap-migrate apply --target V --yes`;
   4. `cloud_db.py grant-runtime` as the owner.
4. **Activate**: `lap-activate /opt/language-ai/releases/<sha>`.
   1. Verified record + full manifest (venv and bytecode), the architecture and Python 3.12 (from `pyvenv.cfg`, nothing executed), the `release_index` gate.
   2. Run the runtime preflight with the new code as user lap (`lap-preflight`).
   3. Switch `current` atomically and restart.
   4. Health check (`lap-healthcheck --full`). On failure it re-verifies the previous release and **switches back automatically**, exiting non-zero; if the previous release no longer verifies it stops the service instead (exit 3).

## Deployment profiles

Status: **CORE is pending Owner / independent review.** FULL stays the release default. What changed for a FULL release: two metadata entries (below), the shipped `deploy/requirements/` directory (it now also carries `linux-*.core.lock.txt`, `build-tools.in` and `build-tools.lock.txt`), and how its one sdist is built ("Build tools" below); its runtime pins and hashes did not change.

| | FULL (default) | CORE |
|---|---|---|
| Requirements | `backend/requirements.txt` (core + local-ai + providers + dev) | `backend/requirements-core.txt` only |
| Lock | `requirements/linux-<arch>.lock.txt` | `requirements/linux-<arch>.core.lock.txt` (subset of the FULL lock) |
| Build | `bash deploy/scripts/build-release.sh <commit> <out>` | `LAP_PROFILE=core bash deploy/scripts/build-release.sh <commit> <out>` |
| Tarball | `language-ai-<sha>-<arch>.tar.gz` | `language-ai-<sha>-<arch>-core.tar.gz` |
| CI artifact | `release-<arch>` | `release-<arch>-core` |
| Capabilities | everything | local Whisper, semantic retrieval (sentence-transformers), Edge TTS, yt-dlp and Azure answer 503 `dependency_missing` |

Both tarballs have the archive root `<sha>` (`release_id` = commit, as the SEC-07 verifier requires), are built by the same `release-build.yml` job matrix and attested with the same signer identity, and go through the same `lap-verify-release install` / `check` / `lap-activate` path. A host therefore installs **one** profile per commit. To tell which one is installed, read `RELEASE.json` `profile` (`full` or `core`) together with `requirements` and `lockfile`/`lockfile_sha256`, or `deploy/PROFILE` (listed in `MANIFEST.v2`, so `lap-verify-release check` covers it); `RELEASE.json` itself is bound by the signature and the verified record. Which profile a host *expects* is not pinned (either attested tarball installs; A2-1 of the c9e824a review, deferred to the Owner: an optional expected-profile pin in the policy or `install --profile`).

### How the production CORE venv is built (pending Owner / independent review)

This is the production method in `build-release.sh`. It is **not** the A4 measurement (`docs/v2-review/14-CORE-RUNTIME-IMPL-SPEC.md` §9.2) and is not claimed to be; it is close to it, and the differences are listed.

| Question | CORE production build |
|---|---|
| pip in the venv | **No.** `python3.12 -m venv --without-pip /opt/language-ai/releases/<sha>/venv`. Reason: the release is read-only and manifest-verified; nothing is ever installed into it on the host (a new dependency is a new attested release), so pip is dead weight (about 15 MiB) and one more tool inside the trust boundary. |
| Installer | pip **26.3.1, hash-pinned** (`deploy/requirements/build-tools.lock.txt`), in a **separate tool venv outside the release**: `python3.12 -m venv <work>/pip-tool` (the host's ensurepip pip only bootstraps it) and then `pip install --require-hashes --no-deps --only-binary :all: -r build-tools.lock.txt`; the build refuses to continue unless pip and setuptools are exactly the locked versions. `--python` targets the release venv. |
| Install command | `lockfile-tool.py split` writes the CORE lock without `eng-to-ipa` (`binary.lock`) and with only it (`sdist.lock`), same pins, hashes and index options. Then `pip --python <release>/venv/bin/python install --quiet --no-compile --require-hashes --no-deps --only-binary :all: -r binary.lock`, then the built wheel (below) from a local index (`--no-index --find-links <work>/wheels`, pinned by its sha256), then `pip --python … check`. |
| Hash enforcement | `--require-hashes --no-deps --only-binary :all:`: every file must match a hash in the lock, nothing outside the lock is resolved, and no sdist is ever built during the install. |
| Bytecode | **Kept.** `site-packages` is compiled at build time with `SOURCE_DATE_EPOCH=<commit time> python -m compileall --invalidation-mode checked-hash` (like `backend/`), so it stays valid after the archive normalises mtimes, nothing is written at runtime, and every `.pyc` is in `MANIFEST.v2`. |
| Interpreter | The venv default links `python`, `python3 -> python3.12 -> /usr/bin/python3.12`: the one absolute link the formal trust policy allows (`python_symlink_targets`). FULL copies the interpreter (`--copies`, three 7.6 MiB copies); the stdlib comes from the host's python3.12 in both cases (`pyvenv.cfg` `home`). Consequence: the CORE tarball carries that one absolute symlink, so it must be installed with `lap-verify-release install` (which allowlists exactly it), never with a plain `tar -x` (the rule for every release anyway). |

### Build tools (both profiles, A2-2; pending Owner / independent review)

| Question | Both profiles |
|---|---|
| uv | pinned to **0.13.17** and to the **sha256 of its release archive** in every workflow that builds or compiles locks (`astral-sh/setup-uv` `version` and `checksum`, per architecture: `uv-x86_64-unknown-linux-gnu.tar.gz` `aed32e5d…ac55c`, `uv-aarch64-unknown-linux-gnu.tar.gz` `2eefc2d3…80b4`, from the release's published `<asset>.sha256` and `sha256.sum`, recomputed over the downloaded archives; the x86_64 binary is byte-identical to the one in the PyPI `uv==0.13.17` wheel). `deploy/scripts/check-uv-pins.py` (run by the locks job, with unit tests) requires both in every `setup-uv` step of `.github/workflows/*.yml`/`*.yaml` and of composite actions (`.github/actions/**/action.yml`), against `UV_EXPECTED`/`UV_SHA256_*` in `compile-locks.sh`: block and one-line flow-mapping steps, owner/repo matched case-insensitively; a `${{ matrix.<key> }}` checksum needs a non-empty `<key>` equal to its arch's value in **every** `include` entry of that job (setup-uv silently skips verification when `checksum` is empty), and `pip`/`pipx install uv` or the astral.sh install script in a run step is refused. Out of its scope: uv from a container image, cargo or a binary fetched otherwise, and reusable workflows of other repositories. `release-build.yml` also fails before `setup-uv` if `matrix.uv_sha256` is empty or not a sha256 hex digest; and the attested build job runs with **no cache** (`enable-cache: false`, `UV_NO_CACHE=1`, `uv pip install --no-cache --no-config`). |
| The one sdist | `eng-to-ipa==0.0.2` exists only as an sdist (no `pyproject.toml`, so the backend is `setuptools.build_meta:__legacy__`). It is built **once**, from its hash-pinned sdist, by the hash-pinned pip with the **hash-pinned setuptools 84.2.1** of the tool venv and `--no-build-isolation` (`pip wheel --no-deps --no-binary :all: --require-hashes`), so no build dependency is fetched at all. The wheel is then installed by its sha256 (printed in the build log) from a local index, so no `direct_url.json` with a build path enters the release. With the same `SOURCE_DATE_EPOCH` the wheel is byte-identical (same sha256 for the FULL and the CORE build of one commit). |
| Everything else | wheels only: FULL `uv pip install --no-build`, CORE `pip install --only-binary :all:`. A new sdist-only dependency fails the build until it is added to `sdist_only` in `build-release.sh`. |
| Cache and config | none: the installers run with an empty `HOME`/`XDG_*` directory, `PIP_CONFIG_FILE=/dev/null`, `PIP_NO_CACHE_DIR=1`, `UV_NO_CACHE=1`, `UV_NO_CONFIG=1`, and only the TLS/proxy variables passed through; the build fails if a pip or uv cache appears in that `HOME`. (Before this, pip's isolated build environment read `~/.cache/pip` despite `--no-cache-dir`, and the attested FULL build restored an Actions cache that could hold a built `eng-to-ipa` wheel.) "No cache" therefore now covers the build dependencies too. |
| Why FULL needed it | uv builds an sdist for a `--copies` venv with the interpreter it derives as `<base_prefix>/bin/python` (`/usr/bin/python`), not with the venv's python3.12. Where that is another Python, a cold-cache build fails with `No module named 'setuptools'` (reproduced locally with uv 0.13.17: fails with `--copies`, passes without); in CI the cached wheel hid it. FULL no longer builds anything with uv. |

Differences from the A4 measurement venv: the A4 venv used pip's default timestamp bytecode (written by pip), no hashes (`-r backend/requirements-core.txt`) and an unconstrained resolution; the production venv uses the hashed CORE lock, checked-hash bytecode compiled after the install, and is built at its final path. Both have the same 30 distributions, but A4 resolves freshly, so transitive versions can drift from the lock (on 2026-12-17 outside CI: idna 3.22 and urllib3 2.8.1 in the A4 venv, 3.21 and 2.8.0 in the lock). The measured sizes are reported per architecture by the `CORE release (<arch>)` job in `deploy-validate.yml` (`du -s --block-size=1M`, disk and apparent), next to a reference venv built the same way **with** pip.

Measured on x86_64 (Python 3.12.3, pip 24.0, the method before the A2-2 build-tools change, outside CI, 2026-12-17; the per-architecture CI values for the current method are in the PR): **158 MiB disk / 149 MiB apparent** without pip; 173 / 162 MiB with pip (+15 MiB); 134 MiB disk without pip and without bytecode. With `--copies` the same venv would be 181 MiB. The CI values per architecture are recorded in the PR.

CI coverage of CORE (`deploy-validate.yml`, both architectures): the locks are current and CORE is a subset of FULL; the CORE tarball is built and attested by `release-build.yml`; `gh attestation verify` on the runner; `deploy/scripts/validate-core-release.sh` on the throwaway VM (T0 bootstrap from the CORE tarball, formal policy refuses the pull-request attestation, harness-only policy install + `check`, appended byte refused, `.pyc` tamper refused, profile metadata, installed set = CORE lock, no pip, no optional packages); a mismatched hash is refused; the CORE backend suite with the verified CORE venv (`-m "not local_ai and not providers"`, `audit_skips.py`, `audit_core_selection.py`); `check` again after the suite. The complete systemd + Caddy + PostgreSQL deployment of `validate-deployment.sh systemd` also runs with the CORE tarball and its own signed harness variants (`Release + deployment (<arch>, core)`), so start, `/api/health`, `lap-preflight`, `lap-migrate`, `lap-healthcheck --full`, rollback and the SEC-07 checks run from the verified, root-owned CORE release under the unit sandbox, with its interpreter symlink. Not run for CORE: the heavy ML imports, the FULL suite and the media volume script (FULL-only; the script does not use the release), and the A5–A7 measurements.

## ARM64 and x86_64

- **Default:** Graviton (`t4g.medium`, 4 GiB; with CPU-only torch, the peak RSS with all ML libraries imported, measured in CI, is 533 MB on aarch64 and 550 MB on x86_64, before model weights; the app process is about 115 MB after the full deployment validation).
- **Lockfiles:** both architectures resolve to 85 pinned packages, CPU-only torch `2.15.0+cpu`, and no CUDA packages.
- **CI:** `deploy-validate.yml` builds and validates on `ubuntu-24.04` (x86_64) and `ubuntu-24.04-arm` (aarch64). On each it imports the ML stack, runs the full backend suite with the release venv, and deploys with real systemd units.
- **Fallback:** if anything ARM-specific fails on the real staging host, set `cpu_architecture = "x86_64"` and `instance_type = "t3.medium"` in the tfvars and use the x86_64 lockfile. No other change is needed.

## Validation (isolated, no AWS)

```bash
bash deploy/scripts/build-release.sh HEAD /tmp/dist                    # FULL (default)
LAP_PROFILE=core bash deploy/scripts/build-release.sh HEAD /tmp/dist   # CORE
sudo VALIDATE_PG_SUPERUSER_URL=postgresql://... bash deploy/scripts/validate-deployment.sh /tmp/dist/language-ai-<sha>-<arch>.tar.gz systemd
```

The validation runs on a throwaway host only: it uses the production paths.
