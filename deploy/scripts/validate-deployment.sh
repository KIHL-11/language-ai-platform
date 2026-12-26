#!/usr/bin/env bash
# Isolated end-to-end validation of the Linux deployment on ONE disposable host.
# Never touches AWS. Synthetic data, synthetic credentials, loopback services.
#
#   sudo validate-deployment.sh <release-tarball> systemd   # real systemd units (CI VM)
#   sudo validate-deployment.sh <release-tarball> direct    # no systemd (containers)
#
# Needs: a local PostgreSQL 16 superuser DSN in VALIDATE_PG_SUPERUSER_URL (used
# ONLY to create an RDS-like master role: NOSUPERUSER, CREATEROLE, CREATEDB,
# NOBYPASSRLS), caddy, curl, python3. Uses the production paths
# (/opt/language-ai, /srv/media, /etc/language-ai, /run/language-ai), so only
# run it on a throwaway machine.
#
# Checks (each PASS/FAIL; exit 1 on any FAIL):
#   roles: master without superuser/BYPASSRLS creates owner + runtime roles;
#          migrations as owner; runtime preflight at 0014
#   secrets: allowlisted names only, 0640/0400 files, unknown names refused
#   service: single uvicorn worker as user lap, release read-only, media on /srv/media
#   https: Caddy front end healthy; direct plain-http bypass refused by the boundary
#   auth: e-mail sign-in through HTTPS (sandbox outbox), /me, Library list via runtime role
#   persistence: session and data survive a service restart
#   recovery: kill -9 -> restarted (systemd mode); watchdog restarts after 3 failures
#   deploy: tampered release refused; unhealthy release rolled back automatically
#   media (DEP-03): /srv/media is a real ext4 loop-device volume prepared by
#          lap-prepare-media; the app does not start, activate or stay healthy
#          with the volume unmounted, detached or replaced by a wrong volume,
#          and the original volume is re-accepted (never reformatted)
#   logs: no sign-in code, password or DSN in the service and proxy logs
#   release integrity (SEC-07, F1-F8): T0 tools and the formal trust policy are
#          installed outside any release; the formal policy refuses this run's
#          pull-request attestation; with the labelled harness-only policy
#          (differs only in source_refs, test mode only) unsigned, re-signed,
#          appended-to and unsafe archives are refused before anything is
#          unpacked or executed (sentinels); venv/bytecode tampering after
#          verification is refused; root units run only /usr/local/sbin tools;
#          releases that ship their own tools never get them executed; the
#          preflight runs as lap without the owner DSN; a tampered previous
#          release is never rolled back to (service stopped, alert); lower
#          release_index needs --allow-downgrade (audited); test hooks are
#          ignored without the test-mode marker; records and variant ids from
#          test mode are refused once it is off; --upgrade-tools only from a
#          verified release with the formal policy that passes the downgrade
#          gate; production lint (incl. test-mode records).
#          Mutation checks: the rollback re-verification and the preflight
#          identity regressions detect a mutant lap-activate; the upgrade gate
#          check detects a mutant lap-install-host.
# SEC-07 inputs (the workflow provides them): VALIDATE_BUNDLE (attestation
# bundle of this run's release-build.yml), VALIDATE_HARNESS_DIR (signed harness
# variants), VALIDATE_HARNESS_SOURCE_REF (this run's ref), optional
# VALIDATE_TRUSTED_ROOT (offline Sigstore trusted root) and
# VALIDATE_FOREIGN_BUNDLE (the same tarball attested by another workflow).
set -uo pipefail
tarball="$(readlink -f "${1:?release tarball}")"; mode="${2:?systemd|direct}"
case "$mode" in systemd|direct) ;; *) echo "mode must be systemd or direct" >&2; exit 2 ;; esac
: "${VALIDATE_PG_SUPERUSER_URL:?}"
here="$(cd "$(dirname "$0")" && pwd)"
pass=0; fail=0; failures=()
ok() { pass=$((pass + 1)); echo "PASS  $*"; }
bad() { fail=$((fail + 1)); failures+=("$*"); echo "FAIL  $*"; }
check() { local name="$1"; shift; if "$@" >/dev/null 2>&1; then ok "$name"; else bad "$name"; fi; }
host=localhost; port=8443; origin="https://$host:$port"
work="$(mktemp -d)"; chmod 0755 "$work"
logdir="${VALIDATE_LOG_DIR:-$work/logs}"; mkdir -p "$logdir"
exec 3>&1   # SEC-07 diagnostics reach the job log although check() silences its command

# ---------------------------------------------------------------- host layout
# Clean leftovers of a previous validation run on this throwaway host.
pkill -f "uvicorn app:app --host 127.0.0.1 --port 8000" 2>/dev/null || true
[ "$mode" = systemd ] && systemctl stop language-ai 2>/dev/null
mediadir=/var/tmp/lap-validate-media
mountpoint -q /srv/media && umount /srv/media
for img in "$mediadir"/*.img; do [ -e "$img" ] && for l in $(losetup -j "$img" | cut -d: -f1); do losetup -d "$l"; done; done
rm -rf "$mediadir" /etc/language-ai/media.env
for m in $(awk '$2 ~ "^/opt/language-ai/releases/" {print $2}' /proc/mounts); do umount "$m" 2>/dev/null || true; done
XDG_CONFIG_HOME=/var/lib/caddy-validate-config caddy stop >/dev/null 2>&1 || true
rm -rf /opt/language-ai/releases/* /opt/language-ai/releases/.incoming-* /opt/language-ai/current /opt/language-ai/previous /var/lib/language-ai/outbox
t0_tools=(lap-verify-release lap-activate lap-install-host lap-preflight lap-healthcheck lap-check-media lap-fetch-secrets lap-recovery-point lap-migrate lap-prepare-media)
for t in "${t0_tools[@]}"; do rm -f "/usr/local/sbin/$t"; done
rm -rf /var/lib/lap-trust /etc/language-ai/trust /etc/language-ai/test-mode /dev/shm/lap-sentinel-* /dev/shm/lap-probe-preflight /var/tmp/lap-evil-* /opt/language-ai/lap-evil-*
id lap >/dev/null 2>&1 || useradd --system --home-dir /var/lib/language-ai --shell /usr/sbin/nologin lap
install -d -m 0755 /opt/language-ai /opt/language-ai/releases /etc/language-ai
# The build steps may have created these as the runner user: T0 requires root-owned parents.
# GitHub's runner image leaves /opt group/world-writable (tool caches); on a
# real host it is root:root 0755, which the T0 path rule requires all the way up.
echo "runner /opt before: $(stat -c '%U:%G %a' /opt)"
chown root:root /opt /opt/language-ai /opt/language-ai/releases; chmod go-w /opt; chmod 0755 /opt/language-ai /opt/language-ai/releases
# What cloud-init writes on EC2 (deploy/terraform/templates/cloud-init.yaml.tftpl);
# language-ai-secrets.service requires it and must not start without it.
cat > /etc/language-ai/instance.env <<ENV
LAP_ENV=staging
LAP_REGION=eu-central-1
LAP_APP_HOSTNAME=localhost
LAP_RELEASE_BUCKET=validation-none
ENV
install -d -m 0750 -o lap -g lap /var/lib/language-ai /var/lib/language-ai/cache /var/lib/language-ai/storage /var/lib/language-ai/media
install -d -m 0750 -o root -g lap /run/language-ai   # same owner/mode as the secrets unit's RuntimeDirectory
# Media volume: a real ext4 filesystem on a loop device, prepared exactly as on
# EC2 (cloud-init runs lap-prepare-media). $mediadev plays the stable
# /dev/disk/by-id/nvme-Amazon_Elastic_Block_Store_<vol> name.
install -d -m 0700 "$mediadir"; mediadev="$mediadir/dev-media"
export LAP_MEDIA_DEVICE_TIMEOUT=10s   # fstab x-systemd.device-timeout (EC2: 120s)
attach_media() { local l; l="$(losetup -f --show "$mediadir/media.img")" && ln -sfn "$l" "$mediadev"; }
truncate -s 512M "$mediadir/media.img"; attach_media

# ------------------------------------------- release integrity: install (SEC-07)
sbin=/usr/local/sbin; V="$sbin/lap-verify-release"
bundle="${VALIDATE_BUNDLE:?attestation bundle of this run}"; hdir="${VALIDATE_HARNESS_DIR:?signed harness variants}"
href="${VALIDATE_HARNESS_SOURCE_REF:?source ref of this run}"
arch="$(uname -m)"
# Structured read of the archive root (no tar -t text parsing).
sha="$(python3 -I -c 'import sys,tarfile; print(tarfile.open(sys.argv[1]).next().name.split("/")[0])' "$tarball")"
rel="/opt/language-ai/releases/$sha"
variant_tgz() { echo "$hdir/language-ai-$sha-$1-$arch.tar.gz"; }
sec07log="$logdir/sec07.log"
releases_now() { ls -A /opt/language-ai/releases | sort | tr '\n' ' '; }
detects() { ! "$@"; }   # mutation check: the regression test must FAIL against the mutant
no_sentinels() { ! compgen -G '/dev/shm/lap-sentinel-*' >/dev/null; }
no_escapes() { ! compgen -G '/var/tmp/lap-evil-*' >/dev/null && ! compgen -G '/opt/language-ai/lap-evil-*' >/dev/null && ! compgen -G '/opt/language-ai/releases/*evil*' >/dev/null; }
# rejected <tgz> <bundle> <message regex>: refused, nothing new under releases/,
# no verified record, no sentinel, nothing written outside.
rejected() {
  local before out; before="$(releases_now)"
  out="$("$V" install "$1" --bundle "$2" 2>&1)" && { echo "UNEXPECTED ACCEPT $1" >> "$sec07log"; return 1; }
  printf '%s: %s\n' "$(basename "$1")" "$out" | tee -a "$sec07log" | sed 's/^/  sec07| /' >&3
  grep -Eq "$3" <<<"$out" && [ "$(releases_now)" = "$before" ] && no_sentinels && no_escapes
}
install_ok() {
  local out; out="$("$V" install "$1" --bundle "$bundle" 2>&1)"
  printf '%s: %s\n' "$(basename "$1")" "$out" | tee -a "$sec07log" | sed 's/^/  sec07| /' >&3
  [ "$(tail -1 <<<"$out")" = "/opt/language-ai/releases/$2" ] && "$V" check "/opt/language-ai/releases/$2" >/dev/null; }

# T0 bootstrap (deploy/README.md "Trust anchor", section 6.4). The workflow
# already ran the workstation step (gh attestation verify on the runner); here
# only the T0 files are taken out of the verified tarball - checked against its
# MANIFEST.v2 - and installed root:root outside any release.
python3 -I "$here/t0-bootstrap.py" extract "$tarball" "$work/t0" > "$logdir/t0-bootstrap.txt"
for t in "${t0_tools[@]}"; do install -o root -g root -m 0755 "$work/t0/$t" "$sbin/$t"; done
install -d -m 0755 -o root -g root /etc/language-ai/trust
install -o root -g root -m 0644 "$work/t0/policy.json" /etc/language-ai/trust/policy.json
check "the bootstrap refuses a harness variant (harness-only policy, variant id); nothing extracted" \
  bash -c "! python3 -I '$here/t0-bootstrap.py' extract '$(variant_tgz tools)' '$work/t0-harness' && [ ! -e '$work/t0-harness' ]"
# The optional offline trusted root is installed only for the offline check below,
# so every other check exercises the default (online TUF) path.
install -d -m 0700 -o root -g root /var/lib/lap-trust
"$V" hash-t0 > /var/lib/lap-trust/t0.sha256
t0_ok() { for t in "${t0_tools[@]}"; do [ "$(stat -c '%U:%G %a' "$sbin/$t")" = "root:root 755" ] || return 1; done; [ "$(stat -c '%U:%G %a' /etc/language-ai/trust/policy.json)" = "root:root 644" ]; }
check "T0 tools installed root:root 0755 in /usr/local/sbin, policy root:root 0644 (bootstrap)" t0_ok
# Mutants of the T0 lap-activate (harness only, never installed): without the
# verification check (F3), without the rollback re-verification (F5), and one
# that runs the preflight as root (F4).
python3 -I - "$sbin/lap-activate" "$work" <<'PY'
import sys
src, work = sys.argv[1], sys.argv[2]
s = open(src).read()
muts = {
    "mut-no-verify-check": ('out=$("$verify" check "$new" 2>&1) ||', 'out=$(true) ||'),
    "mut-no-rollback-reverify": ('if ! out=$("$verify" check "$previous" 2>&1); then', 'if false; then'),
    "mut-root-preflight": ('"$sbin/lap-preflight" "$new" 2>&1', """/bin/sh -c 'cd "$0/backend" && exec "$0/venv/bin/python" scripts/cloud_db.py preflight' "$new" 2>&1"""),
}
for name, (a, b) in muts.items():
    assert s.count(a) == 1, name
    open(f"{work}/{name}", "w").write(s.replace(a, b))
PY
chmod 0755 "$work"/mut-*
check "the shipped trust policy is the formal policy" "$V" lint-policy --formal /etc/language-ai/trust/policy.json
check "formal policy refuses this run's pull-request attestation (fail closed: nothing unpacked)" rejected "$tarball" "$bundle" "source ref '?refs/pull/"
check "LAP_TEST_MODE=1 without the root-owned marker does not relax the formal policy (F8)" bash -c "LAP_TEST_MODE=1 '$V' attest-check '$tarball' --bundle '$bundle' 2>&1 | grep -q 'source ref'"

# HARNESS ONLY from here: the test-mode marker and a policy that differs from
# the formal one ONLY in source_refs (this run's ref). Never shipped: the
# formal lint refuses it and lap-install-host --upgrade-tools requires the
# formal policy. The formal positive path needs a main or v* tag run.
install -o root -g root -m 0644 /dev/null /etc/language-ai/test-mode
python3 -I - /etc/language-ai/trust/policy.json "$href" "$work/policy.harness-only.json" <<'PY'
import json, sys
p = json.load(open(sys.argv[1])); p["source_refs"] = [sys.argv[2]]
json.dump(p, open(sys.argv[3], "w"), indent=2, sort_keys=True)
PY
check "harness-only policy differs from the formal policy only in source_refs" python3 -I -c 'import json,sys; a,b=(json.load(open(f)) for f in sys.argv[1:]); a.pop("source_refs"); b.pop("source_refs"); sys.exit(a != b)' /etc/language-ai/trust/policy.json "$work/policy.harness-only.json"
check "harness-only policy is refused by the formal lint (not installable by the production bootstrap)" bash -c "! '$V' lint-policy --formal '$work/policy.harness-only.json'"
install -o root -g root -m 0644 "$work/policy.harness-only.json" /etc/language-ai/trust/policy.json
export LAP_TEST_MODE=1
check "without LAP_TEST_MODE the harness-only policy is refused (F8)" bash -c "env -u LAP_TEST_MODE '$V' attest-check '$tarball' --bundle '$bundle' 2>&1 | grep -q 'non-formal source refs'"

# Sentinel package: never signed; its interpreter and tools would write sentinels.
python3 -I - "$work/unsigned.tar.gz" "$sha" <<'PY'
import io, sys, tarfile
out, sha = sys.argv[1:]
with tarfile.open(out, "w:gz") as tf:
    for name, body, mode in ((f"{sha}/venv/bin/python", "#!/bin/sh\ntouch /dev/shm/lap-sentinel-python\n", 0o755),
                             (f"{sha}/deploy/host/bin/lap-activate", "#!/bin/sh\ntouch /dev/shm/lap-sentinel-activate\n", 0o755),
                             (f"{sha}/deploy/host/systemd/language-ai.service", "[Service]\nExecStart=/bin/touch /dev/shm/lap-sentinel-unit\n", 0o644)):
        ti = tarfile.TarInfo(name); data = body.encode(); ti.size = len(data); ti.mode = mode
        tf.addfile(ti, io.BytesIO(data))
PY
check "unsigned release refused before unpacking; no sentinel" rejected "$work/unsigned.tar.gz" "$bundle" "refused the release|not satisfy"
cp "$tarball" "$work/appended.tar.gz"; printf '\0' >> "$work/appended.tar.gz"
check "signed release with one appended byte refused (digest mismatch)" rejected "$work/appended.tar.gz" "$bundle" "refused the release|not an attested subject"
if [ -n "${VALIDATE_FOREIGN_BUNDLE:-}" ]; then
  check "same tarball attested by another workflow (deploy-validate.yml) refused (signer workflow)" rejected "$tarball" "$VALIDATE_FOREIGN_BUNDLE" "refused the release|signer workflow"
else bad "no foreign-signer bundle provided (VALIDATE_FOREIGN_BUNDLE)"; fi
for kind_re in "dotdot:'\.\.' component" "abs:absolute member" "hardlink:hard link" "device:device file" "fifo:FIFO" \
               "setuid:setuid/setgid" "worldwritable:world-writable" "symlink:escapes the release root" \
               "belowlink:below the symlink" "prefix:is outside" \
               "abshop:escapes the release root" "absup:escapes the release root"; do
  kind="${kind_re%%:*}"
  check "signed archive with an unsafe member refused before writing anything ($kind)" rejected "$hdir/evil-$kind-$arch.tar.gz" "$bundle" "${kind_re#*:}"
done
offline_ok() {
  [ -s "${VALIDATE_TRUSTED_ROOT:-}" ] || { echo "  sec07| no VALIDATE_TRUSTED_ROOT" >&3; return 1; }
  install -o root -g root -m 0644 "$VALIDATE_TRUSTED_ROOT" /etc/language-ai/trust/trusted_root.jsonl
  local out rc=0; out="$(unshare -n "$V" attest-check "$tarball" --bundle "$bundle" 2>&1)" || rc=$?
  printf 'offline: rc=%s %s\n' "$rc" "$out" | tee -a "$sec07log" | sed 's/^/  sec07| /' >&3
  rm -f /etc/language-ai/trust/trusted_root.jsonl
  [ "$rc" = 0 ] && [ "$(tail -1 <<<"$out")" = "$sha" ]; }
check "offline verification with the installed trusted root (no network namespace)" offline_ok
check "signed release verified and installed by the T0 verifier (harness policy)" install_ok "$tarball" "$sha"
# Everything below needs the verified release: stop here instead of cascading
# into the time limit.
[ -f "/var/lib/lap-trust/verified/$sha.json" ] || { echo "ABORT: the release could not be verified and installed; $fail failure(s) so far"; exit 1; }
check "an existing release is never overwritten (immutable releases)" rejected "$tarball" "$bundle" "already exists"
check "installed release is root:root and not writable by group/other" bash -c "[ -z \"\$(find '$rel' \\( ! -user root -o ! -group root -o \\( -perm /022 ! -type l \\) -o -perm /6000 \\) -print -quit)\" ]"
check "venv and Python bytecode are covered by the manifest" bash -c "grep -qP '\tvenv/bin/python\$' '$rel/MANIFEST.v2' && grep -qP '\.pyc\$' '$rel/MANIFEST.v2' && grep -qP '^f\t0755\t' '$rel/MANIFEST.v2'"

ln -sfn "$rel" /opt/language-ai/current
check "media volume prepared (blank device formatted once)" "$sbin/lap-prepare-media" "$mediadev" staging
echo validation > /srv/media/validate-sentinel
media_uuid="$(sed -n 's/^LAP_MEDIA_FS_UUID=//p' /etc/language-ai/media.env)"
check "media check accepts the prepared volume" "$sbin/lap-check-media"

# ----------------------------------------------------- database: RDS-like roles
psql_su() { psql "$VALIDATE_PG_SUPERUSER_URL" -X -q -v ON_ERROR_STOP=1 "$@"; }
pg_host_part="$(python3 -c 'import sys,urllib.parse as u;p=u.urlsplit(sys.argv[1]);print(f"{p.hostname}:{p.port or 5432}")' "$VALIDATE_PG_SUPERUSER_URL")"
psql_su -c "DROP DATABASE IF EXISTS lap" -c "DROP DATABASE IF EXISTS lap_admin" -c "DROP ROLE IF EXISTS lap_app" -c "DROP ROLE IF EXISTS lap_owner" -c "DROP ROLE IF EXISTS lap_master" \
        -c "CREATE ROLE lap_master LOGIN NOSUPERUSER CREATEROLE CREATEDB NOBYPASSRLS NOREPLICATION PASSWORD 'synthetic-master'" \
        -c "CREATE DATABASE lap_admin OWNER lap_master"
master="postgresql://lap_master:synthetic-master@$pg_host_part/lap_admin"
check "RDS-like master has no SUPERUSER/BYPASSRLS" bash -c "[ \"\$(psql '$master' -Atc \"select rolsuper::int + rolbypassrls::int from pg_roles where rolname=current_user\")\" = 0 ]"
check "create-roles.sql runs as the RDS-like master" psql "$master" -X -q -v ON_ERROR_STOP=1 -f "$rel/deploy/host/sql/create-roles.sql"
psql "$master" -X -q -c "ALTER ROLE lap_owner PASSWORD 'synthetic-owner'" -c "ALTER ROLE lap_app LOGIN PASSWORD 'synthetic-runtime'" >/dev/null
owner_dsn="postgresql://lap_owner:synthetic-owner@$pg_host_part/lap"
runtime_dsn="postgresql://lap_app:synthetic-runtime@$pg_host_part/lap"
check "lap-migrate refuses apply without --yes" bash -c "! CLOUD_ADMIN_DATABASE_URL='$owner_dsn' '$sbin/lap-migrate' apply --target 0014"
check "lap-migrate refuses when admin DSN equals runtime DSN" bash -c "! CLOUD_ADMIN_DATABASE_URL='$runtime_dsn' CLOUD_STORAGE_DATABASE_URL='$runtime_dsn' '$sbin/lap-migrate' plan"
check "migrations 0001-0014 applied as lap_owner (release code in a DynamicUser sandbox)" env CLOUD_ADMIN_DATABASE_URL="$owner_dsn" "$sbin/lap-migrate" apply --target 0014 --yes
# Harness steps that run release code: as user lap, never as root.
as_lap() { (cd "$rel/backend" && runuser -u lap -- env -i PATH=/usr/bin:/bin PYTHONDONTWRITEBYTECODE=1 "$@"); }
check "runtime grants applied by lap_owner" as_lap CLOUD_ADMIN_DATABASE_URL="$owner_dsn" "$rel/venv/bin/python" scripts/cloud_db.py grant-runtime --role lap_app
check "runtime-role preflight at 0014 (lap-preflight: user lap, sandbox, runtime DSN only)" bash -c "CLOUD_STORAGE_DATABASE_URL='$runtime_dsn' '$sbin/lap-preflight' '$rel' | grep -q '\"ok\": true'"
check "all tables owned by lap_owner (not the master)" bash -c "[ \"\$(psql '$owner_dsn' -Atc \"select string_agg(distinct pg_get_userbyid(relowner), ',') from pg_class c join pg_namespace n on n.oid=c.relnamespace where n.nspname='public' and relkind='r'\")\" = lap_owner ]"

# ------------------------------------------------------------------- secrets
cat > "$work/secrets.json" <<JSON
{"runtime_database_url": "$runtime_dsn", "auth_code_key": "$(openssl rand -hex 32)", "smtp_username": "synthetic", "smtp_password": "synthetic-smtp-password"}
JSON
echo '{"runtime_database_url": "x", "auth_code_key": "y", "owner_database_url": "z"}' > "$work/secrets-bad.json"
check "unknown secret names are refused" bash -c "! LAP_SECRETS_JSON='$work/secrets-bad.json' LAP_RUNTIME_DIR='$work' '$sbin/lap-fetch-secrets'"
check "secrets materialised from the allowlist" env LAP_SECRETS_JSON="$work/secrets.json" "$sbin/lap-fetch-secrets"
check "secrets.env is 0640 root:lap" bash -c "[ \"\$(stat -c '%a %U %G' /run/language-ai/secrets.env)\" = '640 root lap' ]"
check "smtp-password is readable by the service user (CLOUD_EMAIL_SMTP_PASSWORD_FILE)" runuser -u lap -- test -r /run/language-ai/smtp-password
check "smtp-password is 0400 lap:lap" bash -c "[ \"\$(stat -c '%a %U %G' /run/language-ai/smtp-password)\" = '400 lap lap' ]"

# Validation-only app configuration: loopback origin, sandbox e-mail outbox.
cat > /etc/language-ai/app.env <<ENV
LAP_ENV=validation
LAP_APP_HOSTNAME=$host
LAP_HTTPS_PORT=:$port
LAP_HTTPS_PORT_NUM=$port
LAP_TLS=internal
LAP_CADDY_GLOBAL=skip_install_trust
CLOUD_SESSION_ORIGIN=$origin
AI_MODE=mock
LANGUAGE_AI_STAGING=1
CLOUD_EMAIL_DELIVERY=sandbox-directory
CLOUD_EMAIL_SANDBOX_DIR=/var/lib/language-ai/outbox
ENV
# The SMTP settings in secrets.env are ignored: CLOUD_EMAIL_DELIVERY selects the outbox.

# --------------------------------------------------------------- service + proxy
set -a; . "$rel/deploy/host/env/common.env"; . /etc/language-ai/app.env; set +a
cat > "$work/restart-direct" <<'SH'
#!/usr/bin/env bash
# Direct-mode stand-in for "systemctl restart language-ai" (no systemd as PID 1).
pkill -f "uvicorn app:app --host 127.0.0.1 --port 8000" || true
for i in $(seq 1 20); do pgrep -f "uvicorn app:app --host 127.0.0.1 --port 8000" >/dev/null || break; sleep 1; done
[ "${1:-}" = stop ] && exit 0
# Emulate language-ai-media-check.service (DEP-03): never start on a missing or wrong media volume.
/usr/local/sbin/lap-check-media || exit 1
# Emulate the unit's BindPaths (state directories over the read-only release).
for d in storage media; do
  mountpoint -q /opt/language-ai/current/backend/$d || mount --bind /var/lib/language-ai/$d "$(readlink -f /opt/language-ai/current)/backend/$d"
done
( set -a; . /opt/language-ai/current/deploy/host/env/common.env; . /etc/language-ai/app.env; . /run/language-ai/secrets.env; set +a
  cd /opt/language-ai/current/backend
  exec setsid runuser -u lap -- /opt/language-ai/current/venv/bin/python -m uvicorn app:app \
    --host 127.0.0.1 --port 8000 --workers 1 --proxy-headers --forwarded-allow-ips 127.0.0.1 \
    --no-server-header --timeout-graceful-shutdown 20 ) >> "${VALIDATE_APP_LOG:?}" 2>&1 < /dev/null &
SH
chmod 0755 "$work/restart-direct"
printf '#!/bin/sh\nexec %s stop\n' "$work/restart-direct" > "$work/stop-direct"; chmod 0755 "$work/stop-direct"
export VALIDATE_APP_LOG="$logdir/app.log"
# systemd mode uses the tools' own default restart path (reset-failed + restart).
# (Test hooks are honoured only in test mode - LAP_TEST_MODE=1 + marker, F8.)
if [ "$mode" = systemd ]; then unset LAP_RESTART_CMD LAP_STOP_CMD; else export LAP_RESTART_CMD="$work/restart-direct" LAP_STOP_CMD="$work/stop-direct"; fi
restart_app() { if [ "$mode" = systemd ]; then systemctl reset-failed language-ai 2>/dev/null || true; systemctl restart language-ai; else "$work/restart-direct"; fi; }
stop_app() { if [ "$mode" = systemd ]; then systemctl stop language-ai; else "$work/restart-direct" stop; fi; }
wait_healthy() { for _ in $(seq 1 90); do LAP_CURRENT=/opt/language-ai/current "$sbin/lap-healthcheck" >/dev/null 2>&1 && return 0; sleep 2; done; return 1; }

if [ "$mode" = systemd ]; then
  cp /etc/language-ai/app.env "$work/app.env.validation"
  check "lap-install-host refuses an unverified release" bash -c "mkdir /opt/language-ai/releases/unverified-$sha && ! '$sbin/lap-install-host' /opt/language-ai/releases/unverified-$sha staging; r=\$?; rm -rf /opt/language-ai/releases/unverified-$sha; exit \$r"
  check "lap-install-host refuses production while test mode is on (F8)" bash -c "! '$sbin/lap-install-host' '$rel' production && [ ! -e /etc/systemd/system/language-ai.service ]"
  "$sbin/lap-install-host" "$rel" staging >/dev/null
  cp "$work/app.env.validation" /etc/language-ai/app.env   # keep the validation origin, not the staging template
  install -d /etc/systemd/system/language-ai-secrets.service.d
  printf '[Service]\nEnvironment=LAP_SECRETS_JSON=%s\n' "$work/secrets.json" > /etc/systemd/system/language-ai-secrets.service.d/validate.conf
  systemctl daemon-reload
  check "language-ai.service requires the media check unit on every start" bash -c "systemctl show -p Requires --value language-ai | grep -qw language-ai-media-check.service && systemctl show -p After --value language-ai | grep -qw language-ai-media-check.service && [ \"\$(systemctl show -p RemainAfterExit --value language-ai-media-check)\" = no ]"
  check "language-ai.service requires the /srv/media mount unit" bash -c "systemctl show -p Requires --value language-ai | grep -qw srv-media.mount && systemctl show -p After --value language-ai | grep -qw srv-media.mount"
  root_units_t0() { local u x; for u in language-ai-media-check language-ai-secrets language-ai-healthcheck language-ai-backup-check; do
      x="$(systemctl show -p ExecStart --value "$u")"; grep -q 'path=/usr/local/sbin/lap-' <<<"$x" && ! grep -q /opt/language-ai/ <<<"$x" || return 1; done; }
  check "the 4 root units run only /usr/local/sbin tools (systemctl show -p ExecStart, F2)" root_units_t0
  check "systemd units verify" systemd-analyze verify /etc/systemd/system/language-ai.service /etc/systemd/system/language-ai-secrets.service /etc/systemd/system/language-ai-media-check.service /etc/systemd/system/language-ai-healthcheck.service /etc/systemd/system/language-ai-healthcheck.timer /etc/systemd/system/language-ai-backup-check.service /etc/systemd/system/language-ai-backup-check.timer
  systemctl restart language-ai-secrets.service caddy
  systemctl restart language-ai
  if ! systemctl is-active -q language-ai; then   # diagnostics for the first start only
    echo "DIAG  language-ai did not start; environment files and first journal lines:"
    systemctl show -p EnvironmentFiles -p RequiresMountsFor -p Requires language-ai | sed 's/^/DIAG  /'
    for f in /opt/language-ai/current/deploy/host/env/common.env /etc/language-ai/app.env /run/language-ai/secrets.env; do ls -l "$f" 2>&1 | sed 's/^/DIAG  /'; done
    ls -ld /opt/language-ai/current /run/language-ai 2>&1 | sed 's/^/DIAG  /'
    journalctl -u language-ai -u language-ai-media-check -u srv-media.mount --no-pager -n 25 2>&1 | sed 's/^/DIAG  /'
  fi
  export LAP_CA_FILE=/var/lib/caddy/.local/share/caddy/pki/authorities/local/root.crt
else
  XDG_DATA_HOME=/var/lib/caddy-validate XDG_CONFIG_HOME=/var/lib/caddy-validate-config \
    caddy start --adapter caddyfile --config "$rel/deploy/host/caddy/Caddyfile" >> "$logdir/caddy.log" 2>&1
  export LAP_CA_FILE=/var/lib/caddy-validate/caddy/pki/authorities/local/root.crt
  "$work/restart-direct"
fi
for _ in $(seq 1 60); do [ -s "$LAP_CA_FILE" ] && break; sleep 1; done
check "service healthy through the HTTPS front end" wait_healthy
check "health check --full (incl. runtime preflight)" env LAP_CURRENT=/opt/language-ai/current CLOUD_STORAGE_DATABASE_URL="$runtime_dsn" "$sbin/lap-healthcheck" --full
check "exactly one uvicorn worker process, running as user lap" bash -c "[ \"\$(pgrep -fc '^/opt/language-ai/current/venv/bin/python -m uvicorn app:app --host 127.0.0.1 --port 8000')\" = 1 ] && [ \"\$(pgrep -u lap -fc '^/opt/language-ai/current/venv/bin/python -m uvicorn app:app')\" = 1 ]"
check "release directory is not writable by the service user" bash -c "! runuser -u lap -- touch /opt/language-ai/current/backend/probe"
check "app port 8000 is bound to loopback only (and refused on the host address)" python3 "$here/check-loopback-only.py" 8000

# ------------------------------------------------------------ sign-in and data
curl_s() { curl -sS --max-time 20 --resolve "$host:$port:127.0.0.1" --cacert "$LAP_CA_FILE" -H "Origin: $origin" "$@"; }
jar="$work/cookies"
email="validate-$(openssl rand -hex 4)@example.test"
start=$(curl_s -c "$jar" -b "$jar" -H 'Content-Type: application/json' -d "{\"email\":\"$email\"}" "$origin/api/account/email/start")
challenge=$(python3 -c 'import json,sys;print(json.loads(sys.argv[1]).get("challenge_id",""))' "$start" 2>/dev/null)
check "e-mail sign-in started through HTTPS" test -n "$challenge"
sleep 1
codefile=$(ls -t /var/lib/language-ai/outbox/*.txt 2>/dev/null | head -1)
code=$(sed -n 's/^Code: //p' "$codefile" 2>/dev/null | tr -d '-' | head -1)
check "sandbox outbox received the code (validation only)" test -n "$code"
verify=$(curl_s -c "$jar" -b "$jar" -H 'Content-Type: application/json' -d "{\"challenge_id\":\"$challenge\",\"code\":\"$code\"}" -o /dev/null -w '%{http_code}' "$origin/api/account/email/verify")
check "sign-in verified (HTTP $verify)" test "$verify" = 200
me=$(curl_s -b "$jar" "$origin/api/account/me")
check "/api/account/me returns the signed-in user" grep -q '"user_id"' <<<"$me"
lib=$(curl_s -b "$jar" -o /dev/null -w '%{http_code}' "$origin/api/library/items")
check "Library list via the runtime role (HTTP $lib)" test "$lib" = 200

restart_app
check "service healthy after restart" wait_healthy
me2=$(curl_s -b "$jar" "$origin/api/account/me")
check "session persists across a service restart" grep -q '"user_id"' <<<"$me2"

# -------------------------------------------------------- recovery behaviour
if [ "$mode" = systemd ]; then
  pid=$(systemctl show -p MainPID --value language-ai)
  # Never "kill -9 0" (that would kill this process group): only a real main PID.
  if [[ "$pid" =~ ^[0-9]+$ ]] && [ "$pid" -gt 1 ]; then kill -9 "$pid"; else bad "language-ai has no main PID before the crash test (service not running)"; fi
  sleep 6
  check "systemd restarted the app after kill -9" bash -c "[ \"\$(systemctl show -p MainPID --value language-ai)\" != '$pid' ] && [ \"\$(systemctl is-active language-ai)\" = active ]"
  check "healthy after crash recovery" wait_healthy
else
  ok "kill -9 recovery is covered by Restart=always (systemd mode only)"
fi
stop_app
rm -f /run/language-ai/health-failures
for _ in 1 2 3; do LAP_CURRENT=/opt/language-ai/current "$sbin/lap-healthcheck" --watchdog >/dev/null 2>&1; done
check "watchdog restarted the stopped app after 3 failures" wait_healthy

# ------------------------------------------------------- deploys and rollback
tampered=/opt/language-ai/releases/tampered-$sha
cp -a "$rel" "$tampered"; echo "# tampered" >> "$tampered/backend/app.py"
check "tampered release is refused (not verified)" bash -c "! LAP_RESTART_CMD=true '$sbin/lap-activate' '$tampered'"
check "current release unchanged after refusal" bash -c "[ \"\$(readlink -f /opt/language-ai/current)\" = '$rel' ]"
# Re-signing is not possible: a regenerated MANIFEST.v2 no longer matches the
# signed RELEASE.json (E5), and an unsigned copy has no verified record.
(cd "$tampered" && python3 -I "$V" build-manifest . > MANIFEST.v2 2>/dev/null)
check "tampered copy with a regenerated manifest is refused too" bash -c "! '$sbin/lap-activate' '$tampered'"
current_is() { [ "$(readlink -f /opt/language-ai/current)" = "$1" ]; }
# F3 after verification: venv site-packages, bytecode, planted bytecode.
psy="$(find "$rel/venv/lib" -path '*/site-packages/psycopg/__init__.py' | head -1)"
cp -p "$psy" "$work/psy.bak"
printf '\nopen("/dev/shm/lap-sentinel-venv", "w").close()\n' >> "$psy"
venv_tamper_refused() { local out; out=$(CLOUD_STORAGE_DATABASE_URL="$runtime_dsn" "$1" "$rel" 2>&1) && return 1
  echo "$out" >> "$sec07log"; grep -q "do not match MANIFEST.v2" <<<"$out" && no_sentinels && current_is "$rel"; }
check "venv site-packages changed after verification: activation refused, nothing executed (F3)" venv_tamper_refused "$sbin/lap-activate"
check "MUTATION: the F3 test detects a lap-activate without the verification check" detects venv_tamper_refused "$work/mut-no-verify-check"
rm -f /dev/shm/lap-sentinel-venv
cp -p "$work/psy.bak" "$psy"
pyc="$(ls "$rel"/backend/__pycache__/app.*.pyc | head -1)"; cp -p "$pyc" "$work/pyc.bak"; printf 'x' >> "$pyc"
check "backend bytecode changed after verification is refused" bash -c "! '$V' check '$rel'"
cp -p "$work/pyc.bak" "$pyc"
# The release venv may ship no bytecode for a package (installed without
# compiling): then __pycache__ itself is planted too, and must be refused.
pycache="$(dirname "$psy")/__pycache__"; made_pycache=0
# Planted with ordinary modes (0755/0644): the refusal must come from the
# manifest ("unlisted"), not from the group/other-write rule.
[ -d "$pycache" ] || { mkdir -m 0755 "$pycache"; made_pycache=1; }
planted="$pycache/lap_planted.cpython-312.pyc"; install -m 0644 /dev/null "$planted"
planted_refused() {
  local out rc=0; out="$("$V" check "$rel" 2>&1)" || rc=$?
  printf 'planted %s (exists: %s): rc=%s %s\n' "$planted" "$([ -e "$planted" ] && echo yes || echo no)" "$rc" "$out" \
    | tee -a "$sec07log" | sed 's/^/  sec07| /' >&3
  [ "$rc" != 0 ] && grep -q unlisted <<<"$out"; }
check "planted, unlisted bytecode in the venv is refused" planted_refused
rm -f "$planted"; [ "$made_pycache" = 0 ] || rmdir "$pycache"
check "the release verifies again once restored" "$V" check "$rel"
check "harness variant 'broken' (signed) verified and installed" install_ok "$(variant_tgz broken)" "$sha-broken"
broken="/opt/language-ai/releases/$sha-broken"
LAP_HEALTH_TIMEOUT=40 CLOUD_STORAGE_DATABASE_URL="$runtime_dsn" "$sbin/lap-activate" "$broken" > "$logdir/activate-broken.log" 2>&1
rc=$?
sed 's/^/  activate| /' "$logdir/activate-broken.log"
check "unhealthy release is not reported active (exit $rc)" test "$rc" != 0
check "automatic rollback to the previous release" grep -q "ROLLED BACK to $sha" "$logdir/activate-broken.log"
check "current points to the previous release again" bash -c "[ \"\$(readlink -f /opt/language-ai/current)\" = '$rel' ]"
check "healthy after rollback" wait_healthy
me3=$(curl_s -b "$jar" "$origin/api/account/me")
check "session still valid after rollback" grep -q '"user_id"' <<<"$me3"
# A release whose restart itself fails (unit refuses to start) is rolled back too.
cat > "$work/restart-fails-off-rel" <<SH
#!/usr/bin/env bash
if [ "\$(readlink -f /opt/language-ai/current)" != '$rel' ]; then
  if [ "$mode" = systemd ]; then systemctl stop language-ai; else '$work/restart-direct' stop; fi
  exit 1
fi
if [ "$mode" = systemd ]; then systemctl reset-failed language-ai 2>/dev/null || true; systemctl restart language-ai; else '$work/restart-direct'; fi
SH
chmod +x "$work/restart-fails-off-rel"
# Same settings as the broken-release case: the timeout and DSN also apply to the
# rollback's health check (--full, incl. runtime preflight).
LAP_RESTART_CMD="$work/restart-fails-off-rel" LAP_HEALTH_TIMEOUT=40 CLOUD_STORAGE_DATABASE_URL="$runtime_dsn" "$sbin/lap-activate" "$broken" > "$logdir/activate-restartfail.log" 2>&1
rc=$?
sed 's/^/  activate| /' "$logdir/activate-restartfail.log"
check "failed restart is not reported active (exit $rc)" test "$rc" != 0
check "failed restart is rolled back to the previous release" bash -c "grep -q 'ROLLED BACK to $sha' '$logdir/activate-restartfail.log' && [ \"\$(readlink -f /opt/language-ai/current)\" = '$rel' ]"
check "healthy after the failed-restart rollback" wait_healthy
rm -rf "$tampered"

# ---------------------------------- release integrity: activation (SEC-07 F2/F4/F5/F7/F8)
uvicorn_up() { pgrep -f "uvicorn app:app --host 127.0.0.1 --port 8000" >/dev/null; }
app_stopped() { if [ "$mode" = systemd ]; then ! systemctl is-active -q language-ai; else ! uvicorn_up; fi; }

# F5: the previous release is tampered after verification, then the new release
# fails its health check -> never roll back onto unverified code: no switch,
# service stopped (fail closed), alert; then recover onto the verified release.
f5_holds() {
  local act="$1" log rc ok=1; log="$logdir/activate-f5-$(basename "$1").log"
  cp -p "$psy" "$work/psy.bak"; echo "# tampered previous" >> "$psy"
  LAP_HEALTH_TIMEOUT=40 CLOUD_STORAGE_DATABASE_URL="$runtime_dsn" "$act" "$broken" > "$log" 2>&1; rc=$?
  cp -p "$work/psy.bak" "$psy"
  sed 's/^/  activate| /' "$log"
  { [ "$rc" = 3 ] && grep -q "ROLLBACK REFUSED" "$log" && current_is "$broken" && app_stopped; } || ok=0
  if [ "$mode" = systemd ] && [ "$ok" = 1 ]; then journalctl -t lap-activate --no-pager | grep -q "ROLLBACK REFUSED" || ok=0; fi
  CLOUD_STORAGE_DATABASE_URL="$runtime_dsn" "$sbin/lap-activate" "$rel" >> "$log" 2>&1
  wait_healthy && current_is "$rel" && [ "$ok" = 1 ]
}
check "tampered previous release: rollback refused, not switched, service stopped, alert raised (F5)" f5_holds "$sbin/lap-activate"
check "recovered onto the verified release after the refused rollback" bash -c "'$V' check '$rel' && [ \"\$(readlink -f /opt/language-ai/current)\" = '$rel' ]"
check "MUTATION: the F5 test detects a lap-activate without rollback re-verification" detects f5_holds "$work/mut-no-rollback-reverify"
check "healthy after the F5 scenarios" wait_healthy

# F4: the probe variant's interpreter records who runs the preflight.
check "harness variant 'probe' (signed) verified and installed" install_ok "$(variant_tgz probe)" "$sha-probe"
probe="/opt/language-ai/releases/$sha-probe"
probe_holds() {
  local f=/dev/shm/lap-probe-preflight rc; rm -f "$f"
  CLOUD_ADMIN_DATABASE_URL="$owner_dsn" CLOUD_STORAGE_DATABASE_URL="$runtime_dsn" "$1" "$probe" > "$logdir/activate-probe-$(basename "$1").log" 2>&1; rc=$?
  [ -f "$f" ] && sed 's/^/  probe| /' "$f"
  [ "$rc" != 0 ] && current_is "$rel" && [ -f "$f" ] && [ "$(stat -c %U "$f")" = lap ] && grep -qx 'uid=[0-9]* user=lap' "$f" \
    && grep -qx 'owner_password_hits=0' "$f" && ! grep -q CLOUD_ADMIN_DATABASE_URL "$f" && grep -q CLOUD_RUNTIME_DATABASE_URL "$f"
}
check "preflight of the new release runs as lap, without the owner DSN, and refusal keeps current (F4)" probe_holds "$sbin/lap-activate"
check "MUTATION: the F4 test detects a lap-activate that runs the preflight as root" detects probe_holds "$work/mut-root-preflight"
rm -f /dev/shm/lap-probe-preflight

# F2: a release that ships its own (sentinel) T0 tools never gets them executed.
check "harness variant 'tools' (signed) verified and installed" install_ok "$(variant_tgz tools)" "$sha-tools"
tools="/opt/language-ai/releases/$sha-tools"
rm -f /dev/shm/lap-sentinel-*
tools_holds() { CLOUD_STORAGE_DATABASE_URL="$runtime_dsn" "$sbin/lap-activate" "$tools" > "$logdir/activate-tools.log" 2>&1 \
  && grep -q "ACTIVE $sha-tools" "$logdir/activate-tools.log" && current_is "$tools" && no_sentinels; }
check "activating a release that ships its own lap-activate/lap-healthcheck/lap-check-media runs only the T0 copies" tools_holds
restart_app
t0_after_switch() { wait_healthy && no_sentinels && { [ "$mode" != systemd ] || root_units_t0; }; }
check "after switching current, restarts and health checks still run only the T0 tools (no sentinel)" t0_after_switch
t0_before="$("$V" hash-t0)"
check "--upgrade-tools refuses a verified release whose trust policy is not formal; T0 unchanged" bash -c "! '$sbin/lap-install-host' --upgrade-tools '$tools' && [ \"\$('$V' hash-t0)\" = \"\$1\" ] && ! compgen -G '/dev/shm/lap-sentinel-*'" _ "$t0_before"
mkdir -p "/opt/language-ai/releases/unsigned-$sha/deploy/host/bin"
printf '#!/bin/sh\ntouch /dev/shm/lap-sentinel-upgrade\n' > "/opt/language-ai/releases/unsigned-$sha/deploy/host/bin/lap-activate"
check "--upgrade-tools refuses an unverified (unsigned) release; T0 unchanged" bash -c "! '$sbin/lap-install-host' --upgrade-tools '/opt/language-ai/releases/unsigned-$sha' && [ \"\$('$V' hash-t0)\" = \"\$1\" ] && ! compgen -G '/dev/shm/lap-sentinel-*'" _ "$t0_before"
rm -rf "/opt/language-ai/releases/unsigned-$sha"
check "back on the base release" bash -c "CLOUD_STORAGE_DATABASE_URL='$runtime_dsn' '$sbin/lap-activate' '$rel' >/dev/null 2>&1 && [ \"\$(readlink -f /opt/language-ai/current)\" = '$rel' ]"

# F7: release_index below min_release_index.
check "harness variant 'older' (signed, release_index-10) verified and installed" install_ok "$(variant_tgz older)" "$sha-older"
older="/opt/language-ai/releases/$sha-older"
check "lower release_index refused without --allow-downgrade; current unchanged (F7)" bash -c "out=\$(CLOUD_STORAGE_DATABASE_URL='$runtime_dsn' '$sbin/lap-activate' '$older' 2>&1); r=\$?; [ \$r != 0 ] && grep -q 'downgrade refused' <<<\"\$out\" && [ \"\$(readlink -f /opt/language-ai/current)\" = '$rel' ]"
check "--allow-downgrade without --reason is refused" bash -c "! CLOUD_STORAGE_DATABASE_URL='$runtime_dsn' '$sbin/lap-activate' --allow-downgrade '$older' && [ \"\$(readlink -f /opt/language-ai/current)\" = '$rel' ]"
check "--allow-downgrade --reason activates the older release and writes the audit log" bash -c "CLOUD_STORAGE_DATABASE_URL='$runtime_dsn' '$sbin/lap-activate' --allow-downgrade --reason 'SEC-07 validation' '$older' >/dev/null 2>&1 && [ \"\$(readlink -f /opt/language-ai/current)\" = '$older' ] && grep -q DOWNGRADE_AUTHORIZED /var/lib/lap-trust/audit.log"
check "back on the base release after the authorized downgrade" bash -c "CLOUD_STORAGE_DATABASE_URL='$runtime_dsn' '$sbin/lap-activate' '$rel' >/dev/null 2>&1 && [ \"\$(readlink -f /opt/language-ai/current)\" = '$rel' ]"
check "healthy on the base release" wait_healthy

if [ "$mode" = systemd ]; then
  # F8: without the marker a test hook is ignored even with LAP_TEST_MODE=1.
  rm -f /etc/language-ai/test-mode
  printf '#!/bin/sh\ntouch /dev/shm/lap-sentinel-restartcmd\nexit 0\n' > "$work/restart-sentinel"; chmod 0755 "$work/restart-sentinel"
  # m-2: state from test mode is not activatable once test mode is off.
  refused_off() {  # refused_off <release> <message regex>: lap-activate refuses, current and sentinels unchanged
    local out; out="$(LAP_TEST_MODE=1 LAP_RESTART_CMD="$work/restart-sentinel" CLOUD_STORAGE_DATABASE_URL="$runtime_dsn" "$sbin/lap-activate" "$1" 2>&1)" && return 1
    printf 'test mode off: %s\n' "$(grep -m1 REFUSED <<<"$out")" | tee -a "$sec07log" | sed 's/^/  sec07| /' >&3
    grep -Eq "$2" <<<"$out" && [ "$(readlink -f /opt/language-ai/current)" = "$rel" ] && no_sentinels; }
  check "test mode off, harness policy still installed: every check refuses (installed policy must be formal, m-2)" refused_off "$rel" "non-formal source refs"
  cp /etc/language-ai/trust/policy.json "$work/policy.in-test-mode.json"
  install -o root -g root -m 0644 "$work/t0/policy.json" /etc/language-ai/trust/policy.json   # the formal policy (bootstrap)
  check "test mode off, formal policy: a release verified in test mode is refused (m-2)" refused_off "$rel" "verified in test mode"
  # HARNESS ONLY: turn the records of $rel and $older into production records
  # (test_mode false, the formal policy's digest), as the install command
  # writes them on a production host; a pull-request run cannot produce a formal attestation.
  # Restored right below.
  forge_record() { install -o root -g root -m 0644 "/var/lib/lap-trust/verified/$1.json" "$work/record.$1.json"
    python3 -I - "/var/lib/lap-trust/verified/$1.json" /etc/language-ai/trust/policy.json <<'PY'
import hashlib, json, sys
rec = json.load(open(sys.argv[1]))
rec.update(test_mode=False, policy_sha256=hashlib.sha256(open(sys.argv[2], "rb").read()).hexdigest())
json.dump(rec, open(sys.argv[1], "w"), indent=2, sort_keys=True)
PY
  }
  forge_record "$sha"; forge_record "$sha-older"
  check "test mode off: a harness variant id is refused even with a production record (m-2)" refused_off "$older" "harness variant id"
  check "production profile: LAP_RESTART_CMD is ignored without the test-mode marker (F8)" bash -c "LAP_TEST_MODE=1 LAP_RESTART_CMD='$work/restart-sentinel' CLOUD_STORAGE_DATABASE_URL='$runtime_dsn' '$sbin/lap-activate' '$rel' 2>&1 | grep -q 'ACTIVE $sha' && ! compgen -G '/dev/shm/lap-sentinel-*'"
  for r in "$sha" "$sha-older"; do install -o root -g root -m 0644 "$work/record.$r.json" "/var/lib/lap-trust/verified/$r.json"; done
  install -o root -g root -m 0644 "$work/policy.in-test-mode.json" /etc/language-ai/trust/policy.json
  install -o root -g root -m 0644 /dev/null /etc/language-ai/test-mode
  # m-3: --upgrade-tools passes the same downgrade gate as activation. The
  # activation above left min_release_index at the base release's index.
  t0_before="$("$V" hash-t0)"
  rm -rf "$work/verified.before-m3"; cp -a /var/lib/lap-trust/verified "$work/verified.before-m3"
  upgrade_gate_holds() { local out; out="$("$sbin/lap-install-host" --upgrade-tools "$older" 2>&1)" && return 1
    printf 'upgrade-tools older: %s\n' "$(grep -m1 REFUSED <<<"$out")" | tee -a "$sec07log" | sed 's/^/  sec07| /' >&3
    grep -q "downgrade refused" <<<"$out" && [ "$("$V" hash-t0)" = "$t0_before" ]; }
  check "--upgrade-tools refuses a verified release below min_release_index; T0 unchanged (m-3)" upgrade_gate_holds
  check "--upgrade-tools --allow-downgrade without --reason is refused; T0 unchanged (m-3)" bash -c "! '$sbin/lap-install-host' --upgrade-tools --allow-downgrade '$older' && [ \"\$('$V' hash-t0)\" = \"\$1\" ]" _ "$t0_before"
  # Mutant of the T0 lap-install-host without the gate (harness only). It has
  # to run as /usr/local/sbin/lap-install-host, so it is installed there for
  # this one check and the T0 copy is put back right after.
  python3 -I - "$sbin/lap-install-host" "$work/mut-upgrade-no-gate" <<'PY'
import sys
s = open(sys.argv[1]).read()
line = '  "$verify" gate "$rel" "${gate_extra[@]}" || die "refusing --upgrade-tools: $(basename "$rel") is below min_release_index"\n'
assert s.count(line) == 1
open(sys.argv[2], "w").write(s.replace(line, ""))
PY
  install -o root -g root -m 0755 "$sbin/lap-install-host" "$work/lap-install-host.t0"
  install -o root -g root -m 0755 "$work/mut-upgrade-no-gate" "$sbin/lap-install-host"
  check "MUTATION: the m-3 test detects an --upgrade-tools without the downgrade gate" detects upgrade_gate_holds
  # (the mutant really upgraded: the older release's tools are byte-identical,
  # its policy is the formal one, current/previous/older were re-stamped; put
  # the T0 copy, the harness policy and the records back)
  restore_t0() { install -o root -g root -m 0755 "$work/lap-install-host.t0" "$sbin/lap-install-host"
    install -o root -g root -m 0644 "$work/policy.in-test-mode.json" /etc/language-ai/trust/policy.json
    rm -rf /var/lib/lap-trust/verified; cp -a "$work/verified.before-m3" /var/lib/lap-trust/verified  # re-stamped by the upgrade (D-1)
    "$V" hash-t0 > /var/lib/lap-trust/t0.sha256; }
  restore_t0
  check "T0 lap-install-host and the harness policy restored after the mutation check" bash -c "[ \"\$('$V' hash-t0)\" = \"\$1\" ]" _ "$t0_before"
  downgrades="$(grep -c DOWNGRADE_AUTHORIZED /var/lib/lap-trust/audit.log)"
  check "--upgrade-tools --allow-downgrade --reason takes T0 from the older release and audits it (m-3)" bash -c "'$sbin/lap-install-host' --upgrade-tools --allow-downgrade --reason 'SEC-07 validation' '$older' >/dev/null 2>&1 && [ \"\$(grep -c DOWNGRADE_AUTHORIZED /var/lib/lap-trust/audit.log)\" -gt \"\$1\" ] && [ \"\$(cat /var/lib/lap-trust/t0.sha256)\" = \"\$('$V' hash-t0)\" ]" _ "$downgrades"
  restore_t0
  # F2: a signed release whose root unit runs release code is refused by the lint.
  check "harness variant 'rootunit' (signed) verified and installed" install_ok "$(variant_tgz rootunit)" "$sha-rootunit"
  unit_before="$(sha256sum < /etc/systemd/system/language-ai-healthcheck.service)"
  check "lap-install-host refuses a release whose root unit runs /opt/language-ai code (unit lint, F2)" bash -c "! '$sbin/lap-install-host' '/opt/language-ai/releases/$sha-rootunit' staging && [ \"\$(sha256sum < /etc/systemd/system/language-ai-healthcheck.service)\" = \"\$1\" ]" _ "$unit_before"
fi

# -------------------------------------------------------- media volume (DEP-03)
app_running() { pgrep -f "uvicorn app:app --host 127.0.0.1 --port 8000" >/dev/null; }
app_not_running() { ! systemctl is-active -q language-ai && ! app_running; }
start_refused() {  # the app must not start; never "healthy"
  if [ "$mode" = systemd ]; then
    systemctl reset-failed language-ai 2>/dev/null
    local rc=0; systemctl start language-ai 2>/dev/null || rc=1; sleep 2
    local up=0; app_running && up=1; systemctl is-active -q language-ai && up=1
    systemctl stop language-ai 2>/dev/null   # cancel Restart=always retries
    [ "$rc" = 1 ] && [ "$up" = 0 ]
  else ! "$work/restart-direct" && sleep 2 && ! app_running; fi; }
activate_refused() {
  ! LAP_RESTART_CMD=true LAP_HEALTH_TIMEOUT=5 "$sbin/lap-activate" "$rel" > "$logdir/activate-media.log" 2>&1 \
    && grep -q "media volume check failed; not activating" "$logdir/activate-media.log" && [ "$(readlink -f /opt/language-ai/current)" = "$rel" ]; }
media_unhealthy() {  # health check fails, naming the media volume
  local out; out=$(LAP_CURRENT=/opt/language-ai/current "$sbin/lap-healthcheck") && return 1
  grep -q "media volume missing or not the expected volume" <<<"$out"; }
root_disk_closed() { ! mountpoint -q /srv/media && [ "$(stat -c '%U %a' /srv/media)" = "root 0" ] && ! runuser -u lap -- touch /srv/media/probe 2>/dev/null; }

# a. volume unmounted under a running app: health fails; a restart re-mounts the recorded volume.
umount /srv/media 2>/dev/null || umount -l /srv/media
check "health check fails while the media volume is unmounted" media_unhealthy
check "empty mount point on the root disk is closed to the service user" root_disk_closed
if [ "$mode" = systemd ]; then
  restart_app
  check "restart re-mounts the recorded volume first (RequiresMountsFor)" bash -c "mountpoint -q /srv/media && [ \"\$(blkid -p -s UUID -o value \"\$(findmnt -no SOURCE --mountpoint /srv/media)\")\" = '$media_uuid' ]"
  check "healthy after the mount came back" wait_healthy
  # b. explicit stop of the mount unit stops the app; a cold start (as at boot) mounts it first.
  systemctl stop srv-media.mount; sleep 2
  # app_running, not pgrep inside bash -c: that command line would match itself.
  check "stopping the media mount unit stops the app" app_not_running
  systemctl daemon-reload; restart_app
  check "cold start (boot order) mounts the volume before the app and is healthy" wait_healthy
else
  check "app refuses to start with the media volume unmounted" start_refused
  "$sbin/lap-prepare-media" "$mediadev" staging >/dev/null
  restart_app
  check "healthy after the media volume is mounted again" wait_healthy
fi

# c. volume detached (missing device): no start, no activation, nothing on the root disk.
stop_app; umount /srv/media; losetup -d "$(readlink -f "$mediadev")"; rm -f "$mediadev"
check "app refuses to start without the media device" start_refused
check "root disk stays closed while the device is missing" root_disk_closed
check "lap-activate refuses without the media device (current unchanged)" activate_refused

# d. wrong volume mounted at /srv/media (another lapmedia filesystem of this environment).
truncate -s 64M "$mediadir/wrong.img"; wrong="$(losetup -f --show "$mediadir/wrong.img")"
mkfs.ext4 -q -L lapmedia "$wrong"; mount "$wrong" /srv/media; echo env=staging > /srv/media/.lap-media
check "app refuses to start on a wrong media volume" start_refused
check "lap-activate refuses on a wrong media volume (current unchanged)" activate_refused
check "health check fails on a wrong media volume" media_unhealthy
umount /srv/media; losetup -d "$wrong"
check "lap-prepare-media refuses a blank volume on this host (never formats)" bash -c "truncate -s 64M '$mediadir/blank.img' && l=\$(losetup -f --show '$mediadir/blank.img') && ! '$sbin/lap-prepare-media' \$l staging; r=\$?; ! blkid -p \$l; b=\$?; losetup -d \$l; [ \$r = 0 ] && [ \$b = 0 ]"

# e. original volume re-attached (as after a reboot or an instance replacement): accepted, not reformatted.
attach_media
check "original volume re-accepted by lap-prepare-media" "$sbin/lap-prepare-media" "$mediadev" staging
check "media content intact (not reformatted)" bash -c "[ \"\$(cat /srv/media/validate-sentinel)\" = validation ]"
[ "$mode" = systemd ] && systemctl daemon-reload
restart_app
check "healthy again on the original media volume" wait_healthy
me4=$(curl_s -b "$jar" "$origin/api/account/me")
check "session still valid after the media scenarios" grep -q '"user_id"' <<<"$me4"

# ------------------------- release integrity: policy change (review D-1)
# Verified records are bound to the installed policy file, in test mode too.
# A byte change of the policy (here: the same content, reformatted) must leave
# no record silently usable, and the two explicit ways back must work:
# reverify (F1 again + full tree check on the existing release) and the
# re-stamping in --upgrade-tools.
# N-b: previous must be a release distinct from current here (the earlier
# steps left previous = current): activate older (authorized downgrade), then
# current again.
check "N-b: previous is a distinct release (older activated with --allow-downgrade --reason, then the base release)" bash -c "CLOUD_STORAGE_DATABASE_URL='$runtime_dsn' '$sbin/lap-activate' --allow-downgrade --reason 'SEC-07 validation (N-b)' '$older' >/dev/null 2>&1 && CLOUD_STORAGE_DATABASE_URL='$runtime_dsn' '$sbin/lap-activate' '$rel' >/dev/null 2>&1 && [ \"\$(readlink -f /opt/language-ai/current)\" = '$rel' ] && [ \"\$(readlink -f /opt/language-ai/previous)\" = '$older' ]"
check "healthy on the base release (N-b)" wait_healthy
prev_rel="$(readlink -f /opt/language-ai/previous)"
tgz_of() { local id; id="$(basename "$1")"; if [ "$id" = "$sha" ]; then echo "$tarball"; else variant_tgz "${id#"$sha"-}"; fi; }
python3 -I - /etc/language-ai/trust/policy.json "$work/policy.reformatted.json" <<'PY'
import json, sys
with open(sys.argv[2], "w") as f:
    json.dump(json.load(open(sys.argv[1])), f, indent=4, sort_keys=True)
    f.write("\n")
PY
install -o root -g root -m 0644 "$work/policy.reformatted.json" /etc/language-ai/trust/policy.json
"$V" hash-t0 > /var/lib/lap-trust/t0.sha256
d1_broken() { local out; out="$("$V" check "$rel" 2>&1)" && return 1
  printf 'policy reformatted: %s\n' "$out" | tee -a "$sec07log" | sed 's/^/  sec07| /' >&3
  grep -q 'another trust policy' <<<"$out" && ! "$V" check "$prev_rel" >/dev/null 2>&1; }
check "D-1 reproduced: after a byte change of the installed policy, current and previous fail check (a rollback would be refused)" d1_broken
check "D-1: install cannot re-verify an existing release (immutable releases)" rejected "$tarball" "$bundle" "already exists"
reverify_ok() { local out; out="$("$V" reverify "$1" "$(tgz_of "$1")" --bundle "$bundle" 2>&1)"
  printf 'reverify %s: %s\n' "$(basename "$1")" "$out" | tee -a "$sec07log" | sed 's/^/  sec07| /' >&3
  grep -q "^REVERIFIED $(basename "$1") " <<<"$out" && "$V" check "$1" >/dev/null; }
check "D-1 fix: reverify (signature under the installed policy, tarball = directory, full tree) re-binds the current release" reverify_ok "$rel"
check "D-1 fix: reverify re-binds the previous release ($(basename "$prev_rel"))" reverify_ok "$prev_rel"
check "reverify refuses a signed tarball of another release; record unchanged" bash -c "r=/var/lib/lap-trust/verified/$sha.json; b=\$(sha256sum < \$r); ! '$V' reverify '$rel' '$(variant_tgz older)' --bundle '$bundle' && [ \"\$(sha256sum < \$r)\" = \"\$b\" ]"
check "reverify is audited (REVERIFIED)" grep -q '"event": "REVERIFIED"' /var/lib/lap-trust/audit.log
# --upgrade-tools changes the policy bytes here (harness-only -> formal). A
# mutant lap-install-host without the re-stamping (harness only, installed for
# this one check, then the T0 copy, policy and records are put back) shows what
# D-1 did to rollback; the real one keeps current and previous verifiable.
python3 -I - "$sbin/lap-install-host" "$work/mut-upgrade-no-restamp" <<'PY'
import sys
lines = open(sys.argv[1]).read().splitlines(keepends=True)
hits = [i for i, l in enumerate(lines) if l.startswith('  "$verify" restamp ')]
assert len(hits) == 1
del lines[hits[0]]
open(sys.argv[2], "w").write("".join(lines))
PY
install -o root -g root -m 0755 "$sbin/lap-install-host" "$work/lap-install-host.t0"
install -o root -g root -m 0644 /etc/language-ai/trust/policy.json "$work/policy.before-d1.json"
rm -rf "$work/verified.before-d1"; cp -a /var/lib/lap-trust/verified "$work/verified.before-d1"
t0_before_d1="$("$V" hash-t0)"
upgrade_keeps_rollback() { "$sbin/lap-install-host" --upgrade-tools "$rel" > "$logdir/upgrade-tools.log" 2>&1 \
  && "$V" check "$rel" >/dev/null 2>&1 && "$V" check "$prev_rel" >/dev/null 2>&1; }
install -o root -g root -m 0755 "$work/mut-upgrade-no-restamp" "$sbin/lap-install-host"
check "MUTATION: the D-1 test detects an --upgrade-tools that does not re-stamp current/previous" detects upgrade_keeps_rollback
install -o root -g root -m 0755 "$work/lap-install-host.t0" "$sbin/lap-install-host"
install -o root -g root -m 0644 "$work/policy.before-d1.json" /etc/language-ai/trust/policy.json
rm -rf /var/lib/lap-trust/verified; cp -a "$work/verified.before-d1" /var/lib/lap-trust/verified
"$V" hash-t0 > /var/lib/lap-trust/t0.sha256
check "T0, policy and records restored after the D-1 mutation check" bash -c "[ \"\$('$V' hash-t0)\" = \"\$1\" ] && '$V' check '$rel' >/dev/null" _ "$t0_before_d1"
# N-a: a crash after the policy swap, before the staged records are moved in.
# HARNESS ONLY: a mutant lap-install-host that stops at that point (the T0
# install before it already put the release's real lap-install-host back).
# Every check then names the staged record; --finish-restamp moves the records
# in after a full check under the installed policy and is idempotent. The T0
# copy, policy and records are put back for the real upgrade below.
python3 -I - "$sbin/lap-install-host" "$work/mut-upgrade-crash" <<'PY'
import sys
lines = open(sys.argv[1]).read().splitlines(keepends=True)
hits = [i for i, l in enumerate(lines) if l.startswith('  "$verify" commit-restamp >/dev/null ')]
assert len(hits) == 1
lines[hits[0]] = "  exit 1  # HARNESS ONLY: simulated crash after the policy swap\n"
open(sys.argv[2], "w").write("".join(lines))
PY
install -o root -g root -m 0755 "$work/mut-upgrade-crash" "$sbin/lap-install-host"
crash_window() { local out; "$sbin/lap-install-host" --upgrade-tools "$rel" > "$logdir/upgrade-tools-crash.log" 2>&1 && return 1
  out="$("$V" check "$rel" 2>&1)" && return 1
  printf 'after a crash in --upgrade-tools: %s\n' "$out" | tee -a "$sec07log" | sed 's/^/  sec07| /' >&3
  grep -q 'finish-restamp' <<<"$out" && compgen -G '/var/lib/lap-trust/verified/*.json.next' >/dev/null; }
check "N-a: a crash after the policy swap leaves staged records; check refuses and names lap-install-host --finish-restamp" crash_window
check "N-a: lap-install-host --finish-restamp moves the staged records in; current and previous pass check" bash -c "out=\$('$sbin/lap-install-host' --finish-restamp) && grep -qx 'moved $sha.json.next' <<<\"\$out\" && grep -qx 'moved $(basename "$prev_rel").json.next' <<<\"\$out\" && '$V' check '$rel' >/dev/null && '$V' check '$prev_rel' >/dev/null && ! compgen -G '/var/lib/lap-trust/verified/*.next' && grep -q '\"event\": \"RESTAMP_COMMITTED\"' /var/lib/lap-trust/audit.log && grep -q '\"event\": \"RESTAMP_FINISHED\"' /var/lib/lap-trust/audit.log"
check "N-a: --finish-restamp is idempotent (nothing left to move; checks still pass)" bash -c "[ -z \"\$('$V' commit-restamp)\" ] && '$sbin/lap-install-host' --finish-restamp >/dev/null && '$V' check '$rel' >/dev/null && '$V' check '$prev_rel' >/dev/null"
install -o root -g root -m 0755 "$work/lap-install-host.t0" "$sbin/lap-install-host"
install -o root -g root -m 0644 "$work/policy.before-d1.json" /etc/language-ai/trust/policy.json
rm -rf /var/lib/lap-trust/verified; cp -a "$work/verified.before-d1" /var/lib/lap-trust/verified
"$V" hash-t0 > /var/lib/lap-trust/t0.sha256
check "T0, policy and records restored after the crash-window check" bash -c "[ \"\$('$V' hash-t0)\" = \"\$1\" ] && '$V' check '$rel' >/dev/null && '$V' check '$prev_rel' >/dev/null" _ "$t0_before_d1"

# --------------------------------- release integrity: T0 upgrade and production lint
check "--upgrade-tools from the verified release (formal policy) re-stamps current and previous (D-1); both still pass check" upgrade_keeps_rollback
check "--upgrade-tools replaced T0 with the formal policy, recorded the hashes and audited the re-stamping" bash -c "'$V' lint-policy --formal /etc/language-ai/trust/policy.json && [ \"\$(cat /var/lib/lap-trust/t0.sha256)\" = \"\$('$V' hash-t0)\" ] && grep -q T0_UPGRADED /var/lib/lap-trust/audit.log && grep -q '\"event\": \"RESTAMPED\"' /var/lib/lap-trust/audit.log"
check "T0 still root:root 0755 after the upgrade" t0_ok
if [ "$mode" = systemd ]; then
  check "production lint fails while the test-mode marker exists (F8)" bash -c "! '$sbin/lap-install-host' --production-lint"
  rm -rf /etc/systemd/system/language-ai-secrets.service.d   # the validation's secrets drop-in
  rm -f /etc/language-ai/test-mode; unset LAP_TEST_MODE
  lint_names_records() { local out; out="$("$sbin/lap-install-host" --production-lint 2>&1)" && return 1
    grep -m2 'verified record' <<<"$out" | sed 's/^/  sec07| /' >&3
    grep -q 'verified record .*test mode' <<<"$out"; }
  check "production lint fails while records verified in test mode exist (m-2)" lint_names_records
  # Re-purposing a test host: its test-mode records go. (They cannot become
  # production records: reverify outside test mode needs a formal attestation,
  # restamp keeps test_mode. The policy-change path is tested above, D-1.)
  rm -f /var/lib/lap-trust/verified/*.json
  check "production lint passes: no test mode, formal policy, T0 unchanged, units lint-clean, no drop-ins, no test-mode records" "$sbin/lap-install-host" --production-lint
fi

# ----------------------------------------------------------------------- logs
if [ "$mode" = systemd ]; then journalctl -u language-ai -u caddy --no-pager > "$logdir/journal.log" 2>&1; fi
check "logs contain no sign-in code" bash -c "[ -n '$code' ] && ! grep -rqF '$code' '$logdir' --exclude=activate-broken.log"
check "logs contain no database passwords" bash -c "! grep -rqE 'synthetic-(owner|runtime|master)' '$logdir'"
rss_kb=$(ps -o rss= -p "$(pgrep -u lap -f '^/opt/language-ai/current/venv/bin/python -m uvicorn app:app' | head -1)" | tr -d ' ')
echo "INFO  app RSS after validation: $((rss_kb / 1024)) MB on $(uname -m)"

echo
echo "validate-deployment ($mode, $(uname -m)): $pass passed, $fail failed"
[ "$fail" -eq 0 ] || { printf '  - %s\n' "${failures[@]}"; exit 1; }
