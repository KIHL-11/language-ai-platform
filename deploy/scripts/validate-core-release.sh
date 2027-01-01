#!/usr/bin/env bash
# CORE profile release check on ONE disposable host (CI VM, as root). Never
# touches AWS. Uses the production verifier paths (/usr/local/sbin,
# /etc/language-ai/trust, /var/lib/lap-trust, /opt/language-ai/releases), so
# only run it on a throwaway machine.
#
#   sudo -E validate-core-release.sh <core-release.tar.gz> <full-lock> <core-lock>
#
# The FULL profile gets the complete systemd + Caddy + PostgreSQL validation
# (validate-deployment.sh). The services, units and T0 tools are the same for
# both profiles; what differs is the release content. So this checks, for the
# CORE tarball, exactly the SEC-07 path that content goes through, plus the
# profile itself:
#   T0 bootstrap from the CORE tarball; the formal policy refuses this run's
#   pull-request attestation; with the labelled harness-only policy (test mode,
#   differs only in source_refs) `lap-verify-release install` accepts the signed
#   CORE tarball and `check` passes; an appended byte is refused; tampering with
#   a venv bytecode file after verification is refused by `check`;
#   RELEASE.json / deploy/PROFILE say core, RELEASE.json names the shipped CORE
#   lock and its digest equals the committed lock; the installed distributions
#   are exactly the CORE lock (names and versions), the lock is a subset of the
#   FULL lock; no pip and none of the LOCAL AI / PROVIDERS packages in the venv;
#   the venv size (MiB, disk and apparent).
# Inputs from the workflow: VALIDATE_BUNDLE (attestation bundle of this run's
# release-build.yml core job), VALIDATE_HARNESS_SOURCE_REF (this run's ref).
set -uo pipefail
tarball="$(readlink -f "${1:?core release tarball}")"
full_lock="$(readlink -f "${2:?full lock}")"; core_lock="$(readlink -f "${3:?core lock}")"
bundle="${VALIDATE_BUNDLE:?attestation bundle}"; href="${VALIDATE_HARNESS_SOURCE_REF:?source ref}"
here="$(cd "$(dirname "$0")" && pwd)"
pass=0; fail=0; failures=()
ok() { pass=$((pass + 1)); echo "PASS  $*"; }
bad() { fail=$((fail + 1)); failures+=("$*"); echo "FAIL  $*"; }
check() { local name="$1"; shift; if "$@" >/dev/null 2>&1; then ok "$name"; else bad "$name"; fi; }
verdict() { if [ "$2" = 1 ]; then ok "$1"; else bad "$1"; fi; }   # verdict <name> <1 if it held>
work="$(mktemp -d)"; chmod 0755 "$work"
arch="$(uname -m)"
sbin=/usr/local/sbin; V="$sbin/lap-verify-release"
t0_tools=(lap-verify-release lap-activate lap-install-host lap-preflight lap-healthcheck lap-check-media lap-fetch-secrets lap-recovery-point lap-migrate lap-prepare-media)

# Throwaway host layout, as validate-deployment.sh prepares it (T0 requires
# root-owned parents all the way up).
rm -rf /opt/language-ai/releases/* /var/lib/lap-trust /etc/language-ai/trust /etc/language-ai/test-mode
install -d -m 0755 /opt/language-ai /opt/language-ai/releases /etc/language-ai
chown root:root /opt /opt/language-ai /opt/language-ai/releases; chmod go-w /opt; chmod 0755 /opt/language-ai /opt/language-ai/releases

sha="$(python3 -I -c 'import sys,tarfile; print(tarfile.open(sys.argv[1]).next().name.split("/")[0])' "$tarball")"
rel="/opt/language-ai/releases/$sha"

# T0 bootstrap from the CORE tarball (same helper as the Owner's workstation).
python3 -I "$here/t0-bootstrap.py" extract "$tarball" "$work/t0" > "$work/t0-bootstrap.txt" \
  && ok "T0 bootstrap accepts the CORE tarball (T0 files match its MANIFEST.v2)" \
  || { cat "$work/t0-bootstrap.txt"; bad "T0 bootstrap accepts the CORE tarball"; }
for t in "${t0_tools[@]}"; do install -o root -g root -m 0755 "$work/t0/$t" "$sbin/$t"; done
install -d -m 0755 -o root -g root /etc/language-ai/trust
install -o root -g root -m 0644 "$work/t0/policy.json" /etc/language-ai/trust/policy.json
install -d -m 0700 -o root -g root /var/lib/lap-trust
check "the shipped trust policy is the formal policy" "$V" lint-policy --formal /etc/language-ai/trust/policy.json
out="$("$V" install "$tarball" --bundle "$bundle" 2>&1)"; rc=$?
echo "  formal policy: $(tail -1 <<<"$out")"
verdict "formal policy refuses this run's pull-request attestation of the CORE tarball (nothing unpacked)" \
  "$([ "$rc" -ne 0 ] && grep -Eq "source ref '?refs/pull/" <<<"$out" && [ ! -e "$rel" ] && echo 1)"

# HARNESS ONLY: test-mode marker + a policy that differs ONLY in source_refs.
install -o root -g root -m 0644 /dev/null /etc/language-ai/test-mode
python3 -I - /etc/language-ai/trust/policy.json "$href" "$work/policy.harness-only.json" <<'PY'
import json, sys
p = json.load(open(sys.argv[1])); p["source_refs"] = [sys.argv[2]]
json.dump(p, open(sys.argv[3], "w"), indent=2, sort_keys=True)
PY
install -o root -g root -m 0644 "$work/policy.harness-only.json" /etc/language-ai/trust/policy.json
export LAP_TEST_MODE=1

cp "$tarball" "$work/appended.tar.gz"; printf '\0' >> "$work/appended.tar.gz"
out="$("$V" install "$work/appended.tar.gz" --bundle "$bundle" 2>&1)"; rc=$?
echo "  appended byte: $(tail -1 <<<"$out")"
verdict "signed CORE tarball with one appended byte refused (digest mismatch), nothing unpacked" \
  "$([ "$rc" -ne 0 ] && [ ! -e "$rel" ] && echo 1)"
out="$("$V" install "$tarball" --bundle "$bundle" 2>&1)"; rc=$?
echo "  install: $(tail -1 <<<"$out")"
verdict "lap-verify-release install accepts the signed CORE tarball (F1 signature, F6 unpack, F3 manifest)" \
  "$([ "$rc" -eq 0 ] && [ "$(tail -1 <<<"$out")" = "$rel" ] && echo 1)"
check "lap-verify-release check passes for the installed CORE release" "$V" check "$rel"

# The profile is recorded and consistent with the shipped and the committed lock.
python3 -I - "$rel" "$arch" "$core_lock" <<'PY' && ok "RELEASE.json and deploy/PROFILE record profile core; lock digest = committed CORE lock" || bad "CORE profile metadata"
import hashlib, json, sys
rel, arch, committed = sys.argv[1:]
info = json.load(open(f"{rel}/RELEASE.json"))
lock = f"deploy/requirements/linux-{arch}.core.lock.txt"
digest = lambda p: hashlib.sha256(open(p, "rb").read()).hexdigest()
print("  RELEASE.json:", {k: info.get(k) for k in ("profile", "requirements", "lockfile", "python", "arch")})
assert info["profile"] == "core" and info["requirements"] == "backend/requirements-core.txt", info
assert info["lockfile"] == lock, info["lockfile"]
assert info["lockfile_sha256"] == digest(f"{rel}/{lock}") == digest(committed)
assert open(f"{rel}/deploy/PROFILE").read() == "core\n"
assert any(line.endswith("\tdeploy/PROFILE") for line in open(f"{rel}/MANIFEST.v2").read().splitlines())
PY
check "the CORE lock is a subset of the FULL lock (same versions, identical hash sets)" \
  python3 -I "$here/lockfile-tool.py" subset "$full_lock" "$core_lock"
python3 -I - "$rel" "$core_lock" <<'PY' && ok "installed distributions are exactly the CORE lock (names and versions)" || bad "installed distributions differ from the CORE lock"
import glob, os, re, sys
rel, lock = sys.argv[1:]
want = {m.group(1).lower().replace("_", "-"): m.group(2)
        for m in re.finditer(r"^([A-Za-z0-9][A-Za-z0-9._-]*)==(\S+)", open(lock).read(), re.M)}
have = {}
for meta in glob.glob(f"{rel}/venv/lib/python3.12/site-packages/*.dist-info/METADATA"):
    fields = dict(l.split(": ", 1) for l in open(meta, encoding="utf-8").read().split("\n\n")[0].splitlines() if ": " in l)
    have[re.sub(r"[-_.]+", "-", fields["Name"]).lower()] = fields["Version"]
print(f"  {len(have)} installed, {len(want)} locked")
for n in sorted(set(want) | set(have)):
    if want.get(n) != have.get(n):
        print(f"  differs: {n} lock={want.get(n)} installed={have.get(n)}")
sys.exit(want != have)
PY
check "no pip in the CORE venv (no venv/bin/pip*, no pip distribution)" \
  bash -c "! compgen -G '$rel/venv/bin/pip*' && ! compgen -G '$rel/venv/lib/python3.12/site-packages/pip*'"
check "none of the LOCAL AI / PROVIDERS packages is importable from the CORE venv" \
  "$rel/venv/bin/python" -I -c 'import importlib.util as u, sys; sys.exit(any(u.find_spec(m) for m in ("torch","sentence_transformers","faster_whisper","ctranslate2","edge_tts","aiohttp","yt_dlp","azure","pip","pytest")))'
check "venv interpreter links only to the policy's system python3.12" \
  bash -c "[ \"\$(readlink '$rel/venv/bin/python3.12')\" = /usr/bin/python3.12 ] && [ \"\$(readlink -f '$rel/venv/bin/python')\" = \"\$(readlink -f /usr/bin/python3.12)\" ]"
echo "  CORE venv size ($arch): $(du -s --block-size=1M "$rel/venv" | cut -f1) MiB disk, $(du -s --apparent-size --block-size=1M "$rel/venv" | cut -f1) MiB apparent, $(find "$rel/venv" -name '*.pyc' | wc -l) .pyc"

# Tampering after verification: a changed venv bytecode file is refused.
pyc="$(find "$rel/venv/lib/python3.12/site-packages/fastapi" -name '*.pyc' | sort | head -1)"
cp -p "$pyc" "$work/orig.pyc"; printf 'x' >> "$pyc"
out="$("$V" check "$rel" 2>&1)"; rc=$?
echo "  tampered pyc: $(tail -1 <<<"$out")"
verdict "lap-verify-release check refuses the CORE release after a venv .pyc is changed" "$([ "$rc" -ne 0 ] && echo 1)"
cp -p "$work/orig.pyc" "$pyc"
check "lap-verify-release check passes again once the original .pyc is back" "$V" check "$rel"

echo
echo "CORE release validation ($arch, $sha): $pass passed, $fail failed"
for f in "${failures[@]}"; do echo "  FAILED: $f"; done
rm -rf "$work"
[ "$fail" -eq 0 ]
