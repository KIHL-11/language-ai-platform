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
rm -rf /opt/language-ai/releases/* /opt/language-ai/current /opt/language-ai/previous /var/lib/language-ai/outbox
id lap >/dev/null 2>&1 || useradd --system --home-dir /var/lib/language-ai --shell /usr/sbin/nologin lap
install -d -m 0755 /opt/language-ai /opt/language-ai/releases /etc/language-ai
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
tar -xzf "$tarball" -C /opt/language-ai/releases
sha="$(tar -tzf "$tarball" | head -1 | cut -d/ -f1)"
rel="/opt/language-ai/releases/$sha"
chown -R root:root "$rel"; chmod -R go-w "$rel"
ln -sfn "$rel" /opt/language-ai/current
check "release manifest verifies after extraction" bash -c "cd '$rel' && sha256sum --quiet -c MANIFEST.sha256"
check "media volume prepared (blank device formatted once)" "$rel/deploy/host/bin/lap-prepare-media" "$mediadev" staging
echo validation > /srv/media/validate-sentinel
media_uuid="$(sed -n 's/^LAP_MEDIA_FS_UUID=//p' /etc/language-ai/media.env)"
check "media check accepts the prepared volume" "$rel/deploy/host/bin/lap-check-media"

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
check "lap-migrate refuses apply without --yes" bash -c "! CLOUD_ADMIN_DATABASE_URL='$owner_dsn' '$rel/deploy/host/bin/lap-migrate' apply --target 0014"
check "lap-migrate refuses when admin DSN equals runtime DSN" bash -c "! CLOUD_ADMIN_DATABASE_URL='$runtime_dsn' CLOUD_STORAGE_DATABASE_URL='$runtime_dsn' '$rel/deploy/host/bin/lap-migrate' plan"
check "migrations 0001-0014 applied as lap_owner" env CLOUD_ADMIN_DATABASE_URL="$owner_dsn" "$rel/deploy/host/bin/lap-migrate" apply --target 0014 --yes
check "runtime grants applied by lap_owner" bash -c "cd '$rel/backend' && CLOUD_ADMIN_DATABASE_URL='$owner_dsn' '$rel/venv/bin/python' scripts/cloud_db.py grant-runtime --role lap_app"
check "runtime-role preflight at 0014" bash -c "cd '$rel/backend' && CLOUD_RUNTIME_DATABASE_URL='$runtime_dsn' '$rel/venv/bin/python' scripts/cloud_db.py preflight --minimum 0014 | grep -q '\"ok\": true'"
check "all tables owned by lap_owner (not the master)" bash -c "[ \"\$(psql '$owner_dsn' -Atc \"select string_agg(distinct pg_get_userbyid(relowner), ',') from pg_class c join pg_namespace n on n.oid=c.relnamespace where n.nspname='public' and relkind='r'\")\" = lap_owner ]"

# ------------------------------------------------------------------- secrets
cat > "$work/secrets.json" <<JSON
{"runtime_database_url": "$runtime_dsn", "auth_code_key": "$(openssl rand -hex 32)", "smtp_username": "synthetic", "smtp_password": "synthetic-smtp-password"}
JSON
echo '{"runtime_database_url": "x", "auth_code_key": "y", "owner_database_url": "z"}' > "$work/secrets-bad.json"
check "unknown secret names are refused" bash -c "! LAP_SECRETS_JSON='$work/secrets-bad.json' LAP_RUNTIME_DIR='$work' '$rel/deploy/host/bin/lap-fetch-secrets'"
check "secrets materialised from the allowlist" env LAP_SECRETS_JSON="$work/secrets.json" "$rel/deploy/host/bin/lap-fetch-secrets"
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
/opt/language-ai/current/deploy/host/bin/lap-check-media || exit 1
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
export VALIDATE_APP_LOG="$logdir/app.log"
# systemd mode uses the tools' own default restart path (reset-failed + restart).
if [ "$mode" = systemd ]; then unset LAP_RESTART_CMD; else export LAP_RESTART_CMD="$work/restart-direct"; fi
restart_app() { if [ "$mode" = systemd ]; then systemctl reset-failed language-ai 2>/dev/null || true; systemctl restart language-ai; else "$work/restart-direct"; fi; }
stop_app() { if [ "$mode" = systemd ]; then systemctl stop language-ai; else "$work/restart-direct" stop; fi; }
wait_healthy() { for i in $(seq 1 90); do LAP_CURRENT=/opt/language-ai/current /opt/language-ai/current/deploy/host/bin/lap-healthcheck >/dev/null 2>&1 && return 0; sleep 2; done; return 1; }

if [ "$mode" = systemd ]; then
  cp /etc/language-ai/app.env "$work/app.env.validation"
  "$rel/deploy/host/bin/lap-install-host" "$rel" staging >/dev/null
  cp "$work/app.env.validation" /etc/language-ai/app.env   # keep the validation origin, not the staging template
  install -d /etc/systemd/system/language-ai-secrets.service.d
  printf '[Service]\nEnvironment=LAP_SECRETS_JSON=%s\n' "$work/secrets.json" > /etc/systemd/system/language-ai-secrets.service.d/validate.conf
  systemctl daemon-reload
  check "language-ai.service requires the media check unit on every start" bash -c "systemctl show -p Requires --value language-ai | grep -qw language-ai-media-check.service && systemctl show -p After --value language-ai | grep -qw language-ai-media-check.service && [ \"\$(systemctl show -p RemainAfterExit --value language-ai-media-check)\" = no ]"
  check "language-ai.service requires the /srv/media mount unit" bash -c "systemctl show -p Requires --value language-ai | grep -qw srv-media.mount && systemctl show -p After --value language-ai | grep -qw srv-media.mount"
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
for i in $(seq 1 60); do [ -s "$LAP_CA_FILE" ] && break; sleep 1; done
check "service healthy through the HTTPS front end" wait_healthy
check "health check --full (incl. runtime preflight)" env LAP_CURRENT=/opt/language-ai/current CLOUD_STORAGE_DATABASE_URL="$runtime_dsn" /opt/language-ai/current/deploy/host/bin/lap-healthcheck --full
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
for i in 1 2 3; do LAP_CURRENT=/opt/language-ai/current /opt/language-ai/current/deploy/host/bin/lap-healthcheck --watchdog >/dev/null 2>&1; done
check "watchdog restarted the stopped app after 3 failures" wait_healthy

# ------------------------------------------------------- deploys and rollback
tampered=/opt/language-ai/releases/tampered-$sha
cp -a "$rel" "$tampered"; echo "# tampered" >> "$tampered/backend/app.py"
check "tampered release is refused (manifest mismatch)" bash -c "! LAP_RESTART_CMD=true '$rel/deploy/host/bin/lap-activate' '$tampered'"
check "current release unchanged after refusal" bash -c "[ \"\$(readlink -f /opt/language-ai/current)\" = '$rel' ]"
broken=/opt/language-ai/releases/broken-$sha
cp -a "$rel" "$broken"
printf '\nraise RuntimeError("validation: deliberately broken release")\n' >> "$broken/backend/app.py"
(cd "$broken" && find backend frontend deploy -type f -print0 | LC_ALL=C sort -z | xargs -0 sha256sum > MANIFEST.sha256)
LAP_HEALTH_TIMEOUT=40 CLOUD_STORAGE_DATABASE_URL="$runtime_dsn" "$rel/deploy/host/bin/lap-activate" "$broken" > "$logdir/activate-broken.log" 2>&1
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
LAP_RESTART_CMD="$work/restart-fails-off-rel" LAP_HEALTH_TIMEOUT=40 CLOUD_STORAGE_DATABASE_URL="$runtime_dsn" "$rel/deploy/host/bin/lap-activate" "$broken" > "$logdir/activate-restartfail.log" 2>&1
rc=$?
sed 's/^/  activate| /' "$logdir/activate-restartfail.log"
check "failed restart is not reported active (exit $rc)" test "$rc" != 0
check "failed restart is rolled back to the previous release" bash -c "grep -q 'ROLLED BACK to $sha' '$logdir/activate-restartfail.log' && [ \"\$(readlink -f /opt/language-ai/current)\" = '$rel' ]"
check "healthy after the failed-restart rollback" wait_healthy
rm -rf "$tampered" "$broken"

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
  ! LAP_RESTART_CMD=true LAP_HEALTH_TIMEOUT=5 "$rel/deploy/host/bin/lap-activate" "$rel" > "$logdir/activate-media.log" 2>&1 \
    && grep -q "media volume check failed; not activating" "$logdir/activate-media.log" && [ "$(readlink -f /opt/language-ai/current)" = "$rel" ]; }
media_unhealthy() {  # health check fails, naming the media volume
  local out; out=$(LAP_CURRENT=/opt/language-ai/current /opt/language-ai/current/deploy/host/bin/lap-healthcheck) && return 1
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
  "$rel/deploy/host/bin/lap-prepare-media" "$mediadev" staging >/dev/null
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
check "lap-prepare-media refuses a blank volume on this host (never formats)" bash -c "truncate -s 64M '$mediadir/blank.img' && l=\$(losetup -f --show '$mediadir/blank.img') && ! '$rel/deploy/host/bin/lap-prepare-media' \$l staging; r=\$?; ! blkid -p \$l; b=\$?; losetup -d \$l; [ \$r = 0 ] && [ \$b = 0 ]"

# e. original volume re-attached (as after a reboot or an instance replacement): accepted, not reformatted.
attach_media
check "original volume re-accepted by lap-prepare-media" "$rel/deploy/host/bin/lap-prepare-media" "$mediadev" staging
check "media content intact (not reformatted)" bash -c "[ \"\$(cat /srv/media/validate-sentinel)\" = validation ]"
[ "$mode" = systemd ] && systemctl daemon-reload
restart_app
check "healthy again on the original media volume" wait_healthy
me4=$(curl_s -b "$jar" "$origin/api/account/me")
check "session still valid after the media scenarios" grep -q '"user_id"' <<<"$me4"

# ----------------------------------------------------------------------- logs
if [ "$mode" = systemd ]; then journalctl -u language-ai -u caddy --no-pager > "$logdir/journal.log" 2>&1; fi
check "logs contain no sign-in code" bash -c "[ -n '$code' ] && ! grep -rqF '$code' '$logdir' --exclude=activate-broken.log"
check "logs contain no database passwords" bash -c "! grep -rqE 'synthetic-(owner|runtime|master)' '$logdir'"
rss_kb=$(ps -o rss= -p "$(pgrep -u lap -f '^/opt/language-ai/current/venv/bin/python -m uvicorn app:app' | head -1)" | tr -d ' ')
echo "INFO  app RSS after validation: $((rss_kb / 1024)) MB on $(uname -m)"

echo
echo "validate-deployment ($mode, $(uname -m)): $pass passed, $fail failed"
[ "$fail" -eq 0 ] || { printf '  - %s\n' "${failures[@]}"; exit 1; }
