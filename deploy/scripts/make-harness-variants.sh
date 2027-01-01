#!/usr/bin/env bash
# HARNESS ONLY (SEC-07 regression tests, CI pull-request runs). Never part of a
# release and never run for main or a tag (release-build.yml gates it).
#   make-harness-variants.sh <base-release-dir> <out-dir> <harness-source-ref>
# Builds small signed-in-CI variants of the base release so that the
# validation can exercise paths that need a VERIFIED release with different
# content. Each variant has its own release id "<commit>-<variant>", which the
# verifier accepts only in test mode (LAP_TEST_MODE=1 + /etc/language-ai/test-mode).
# Variants reuse the base release's interpreter through a small venv/bin/python
# wrapper instead of copying the whole venv:
#   broken   release_index+1, app.py raises at import -> unhealthy (rollback tests)
#   older    release_index-10, otherwise the base       -> downgrade gate (F7)
#   probe    release_index+1, venv/bin/python records its identity in
#            /dev/shm/lap-probe-preflight and exits 1  -> preflight identity (F4)
#   rootunit release_index+1, a root unit runs /opt/language-ai/... -> unit lint (F2)
#   tools    release_index+1, its T0 tools write sentinels and its trust policy is
#            the harness policy -> T0 tools are never taken from a release (F2)
#            and --upgrade-tools refuses a non-formal policy
# plus evil-<kind>.tar.gz archives with one unsafe member (or link chain) each (F6).
set -euo pipefail
base="$(readlink -f "${1:?base release dir}")"; out="$(mkdir -p "$2" && cd "$2" && pwd)"; ref="${3:?harness source ref}"
here="$(cd "$(dirname "$0")" && pwd)"
verifier="$here/../host/bin/lap-verify-release"
sha="$(basename "$base")"; arch="$(uname -m)"
epoch="$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["source_date_epoch"])' "$base/RELEASE.json")"
index="$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["release_index"])' "$base/RELEASE.json")"
tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT

variant() {  # variant <name> <release_index>
  local name="$1" idx="$2" d="$tmp/$sha-$1"
  mkdir -p "$d/venv/bin"
  cp -a "$base/backend" "$base/frontend" "$base/deploy" "$d/"
  cp -a "$base/venv/pyvenv.cfg" "$d/venv/"
  printf '#!/bin/sh\n# harness-only variant: delegates to the base release interpreter\nexec %s "$@"\n' "$base/venv/bin/python" > "$d/venv/bin/python"
  chmod 0755 "$d/venv/bin/python"
  case "$name" in
    broken) printf '\nraise RuntimeError("validation: deliberately broken release")\n' >> "$d/backend/app.py" ;;
    probe) cat > "$d/venv/bin/python" <<'SH'
#!/bin/sh
# harness-only: record who runs the preflight and which variables it gets, then fail.
{ echo "uid=$(id -u) user=$(id -un)"; echo "keys=$(env | cut -d= -f1 | sort | tr '\n' ' ')"; echo "owner_password_hits=$(env | grep -c synthetic-owner)"; } > /dev/shm/lap-probe-preflight
echo "PROBE: preflight ran as $(id -un)" >&2
exit 1
SH
      ;;
    rootunit) sed -i 's#^ExecStart=.*#ExecStart=/opt/language-ai/current/deploy/host/bin/lap-healthcheck --watchdog#' "$d/deploy/host/systemd/language-ai-healthcheck.service" ;;
    tools)
      for t in lap-activate lap-healthcheck lap-check-media lap-install-host lap-verify-release lap-preflight; do
        printf '#!/bin/sh\ntouch /dev/shm/lap-sentinel-%s\nexit 0\n' "$t" > "$d/deploy/host/bin/$t"
      done
      python3 - "$d/deploy/host/trust/policy.json" "$ref" <<'PY'
import json, sys
p = json.load(open(sys.argv[1])); p["source_refs"] = [sys.argv[2]]
json.dump(p, open(sys.argv[1], "w"), indent=2, sort_keys=True)
PY
      ;;
  esac
  chmod -R go-w "$d"
  python3 -I "$verifier" build-manifest "$d" > "$d/MANIFEST.v2"
  python3 - "$base/RELEASE.json" "$d" "$sha-$name" "$idx" <<'PY'
import hashlib, json, sys
info = json.load(open(sys.argv[1]))
info.update(release_id=sys.argv[3], release_index=int(sys.argv[4]), harness_variant=True,
            manifest_sha256=hashlib.sha256(open(sys.argv[2] + "/MANIFEST.v2", "rb").read()).hexdigest())
json.dump(info, open(sys.argv[2] + "/RELEASE.json", "w"), indent=2, sort_keys=True)
PY
  chmod 0644 "$d/MANIFEST.v2" "$d/RELEASE.json"
  tar --sort=name --owner=0 --group=0 --numeric-owner --mtime="@$epoch" -C "$tmp" -cf - "$sha-$name" | gzip -n > "$out/language-ai-$sha-$name-$arch.tar.gz"
}
variant broken $((index + 1))
variant older $((index - 10))
variant probe $((index + 1))
variant rootunit $((index + 1))
variant tools $((index + 1))

python3 - "$out" "$sha" "$arch" <<'PY'
import io, sys, tarfile
out, sha, arch = sys.argv[1:]
def evil(kind, *members):
    top = f"{sha}-evil{kind}"
    with tarfile.open(f"{out}/evil-{kind}-{arch}.tar.gz", "w:gz") as tf:
        d = tarfile.TarInfo(top); d.type = tarfile.DIRTYPE; d.mode = 0o755; tf.addfile(d)
        for name, typ, extra in members:
            ti = tarfile.TarInfo(name.replace("TOP", top)); ti.type = typ; ti.mode = extra.get("mode", 0o644)
            ti.linkname = extra.get("link", ""); ti.devmajor, ti.devminor = extra.get("dev", (0, 0))
            data = b"evil\n" if typ == tarfile.REGTYPE else b""
            ti.size = len(data); tf.addfile(ti, io.BytesIO(data) if data else None)
R, D, S, L, C, F = tarfile.REGTYPE, tarfile.DIRTYPE, tarfile.SYMTYPE, tarfile.LNKTYPE, tarfile.CHRTYPE, tarfile.FIFOTYPE
evil("dotdot", ("TOP/../lap-evil-dotdot", R, {}))
evil("abs", ("/var/tmp/lap-evil-abs", R, {}))
evil("hardlink", ("TOP/backend", D, {"mode": 0o755}), ("TOP/backend/passwd", L, {"link": "/etc/passwd"}))
evil("device", ("TOP/backend", D, {"mode": 0o755}), ("TOP/backend/mem", C, {"dev": (1, 1), "mode": 0o600}))
evil("fifo", ("TOP/backend", D, {"mode": 0o755}), ("TOP/backend/pipe", F, {}))
evil("setuid", ("TOP/backend", D, {"mode": 0o755}), ("TOP/backend/suid", R, {"mode": 0o4755}))
evil("worldwritable", ("TOP/backend", D, {"mode": 0o755}), ("TOP/backend/ww", R, {"mode": 0o666}))
evil("symlink", ("TOP/backend", D, {"mode": 0o755}), ("TOP/backend/esc", S, {"link": "../../../../var/tmp"}))
evil("belowlink", ("TOP/backend", D, {"mode": 0o755}), ("TOP/backend/here", S, {"link": "."}),
     ("TOP/backend/here/lap-evil-belowlink", R, {}))
evil("prefix", ("other/lap-evil-prefix", R, {}))
# F-1 (review of #106): relative links that reach the allowlisted absolute
# python link through another relative link and continue past it.
py = (("TOP/venv", D, {"mode": 0o755}), ("TOP/venv/bin", D, {"mode": 0o755}),
      ("TOP/venv/bin/python3", S, {"link": "/usr/bin/python3.12"}), ("TOP/venv/l", S, {"link": "bin/python3"}))
evil("abshop", *py, ("TOP/deploy", D, {"mode": 0o755}), ("TOP/deploy/escape", S, {"link": "../venv/l/../../../var/tmp"}))
evil("absup", *py, ("TOP/venv/m", S, {"link": "l/../../.."}))
PY
ls -l "$out"
