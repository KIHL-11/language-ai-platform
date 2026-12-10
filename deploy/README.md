# Deployment (Phase 9) — single EC2 + RDS PostgreSQL 16 + EBS media + SES

Status: **reviewed design and tooling; nothing applied to AWS.** Every step that creates resources, costs money, uses real credentials or sends real email needs Owner authorization (`docs/OWNER-LAUNCH-CHECKLIST.md`).

## Layout

| Path | What |
|---|---|
| `terraform/` | AWS infrastructure (one root, one tfvars file per environment): VPC, security groups, EC2 (ARM64 by default, x86_64 fallback), EBS media volume, RDS PostgreSQL 16, KMS, IAM, DLM snapshots, SES identity, SNS alarms, budgets. `terraform validate` and Checkov run in CI; there is no apply in CI. |
| `requirements/linux-{aarch64,x86_64}.lock.txt` | Every Python wheel pinned by hash. CPU-only torch, so no 3 GB CUDA stack. Regenerate with `scripts/compile-locks.sh`. |
| `scripts/build-release.sh` | Reproducible release for one commit and one architecture. Produces `RELEASE.json` (provenance) and `MANIFEST.sha256`. |
| `scripts/validate-deployment.sh` | Isolated end-to-end validation on a throwaway host (systemd or direct mode). |
| `host/systemd/` | `language-ai.service` (single uvicorn worker, hardened), `language-ai-secrets.service`, the health-check service and its timer. |
| `host/caddy/Caddyfile` | HTTPS front end (automatic certificates), security headers, reverse proxy to 127.0.0.1:8000. |
| `host/bin/` | `lap-fetch-secrets`, `lap-healthcheck`, `lap-activate` (switch with rollback), `lap-migrate` (operator-only), `lap-install-host`. |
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

## Release lifecycle

1. **Build** on the target architecture (CI or the host): `build-release.sh <commit> <out>`. The venv is built at its final path, `/opt/language-ai/releases/<sha>`.
2. **Install**: extract into `/opt/language-ai/releases/`. On first install, `lap-install-host <release> <env>`.
3. **Migrate** (operator, only when the release needs a newer schema):
   1. record the RDS PITR point;
   2. `lap-migrate plan --target V`;
   3. `lap-migrate apply --target V --yes`;
   4. `cloud_db.py grant-runtime` as the owner.
4. **Activate**: `lap-activate /opt/language-ai/releases/<sha>`.
   1. Verify the manifest, the architecture and Python 3.12.
   2. Run the runtime preflight with the new code.
   3. Switch `current` atomically and restart.
   4. Health check (`lap-healthcheck --full`). On failure it **switches back to the previous release automatically** and exits non-zero.

## ARM64 and x86_64

- **Default:** Graviton (`t4g.medium`, 4 GiB; with CPU-only torch, the peak RSS with all ML libraries imported, measured in CI, is 533 MB on aarch64 and 550 MB on x86_64, before model weights; the app process is about 115 MB after the full deployment validation).
- **Lockfiles:** both architectures resolve to 85 pinned packages, CPU-only torch `2.15.0+cpu`, and no CUDA packages.
- **CI:** `deploy-validate.yml` builds and validates on `ubuntu-24.04` (x86_64) and `ubuntu-24.04-arm` (aarch64). On each it imports the ML stack, runs the full backend suite with the release venv, and deploys with real systemd units.
- **Fallback:** if anything ARM-specific fails on the real staging host, set `cpu_architecture = "x86_64"` and `instance_type = "t3.medium"` in the tfvars and use the x86_64 lockfile. No other change is needed.

## Validation (isolated, no AWS)

```bash
bash deploy/scripts/build-release.sh HEAD /tmp/dist
sudo VALIDATE_PG_SUPERUSER_URL=postgresql://... bash deploy/scripts/validate-deployment.sh /tmp/dist/language-ai-<sha>-<arch>.tar.gz systemd
```

The validation runs on a throwaway host only: it uses the production paths.
