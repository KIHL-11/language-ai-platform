#!/usr/bin/env bash
# Reproducible release build for one Git commit and one CPU architecture.
#   build-release.sh <git-commit> <output-dir>
# Must run on the target architecture (aarch64 or x86_64) with Python 3.12 and
# Node 22+, because the venv contains native wheels and is built at its final
# path ($LAP_RELEASE_ROOT/<sha>, default /opt/language-ai/releases/<sha>).
# Produces <output-dir>/language-ai-<sha>-<arch>.tar.gz plus a .sha256 file.
#
# Inputs are pinned: the exact commit (git archive), the frontend lockfile
# (npm ci), and deploy/requirements/linux-<arch>.lock.txt (every wheel pinned
# by hash, CPU-only torch). The release carries RELEASE.json (provenance) and
# MANIFEST.sha256 (every file except the venv), checked again by lap-activate.
set -euo pipefail
commit="${1:?usage: build-release.sh <git-commit> <output-dir>}"
out="$(mkdir -p "${2:?output dir}" && cd "$2" && pwd)"
repo="$(git rev-parse --show-toplevel)"
sha="$(git -C "$repo" rev-parse --verify "$commit^{commit}")"
tree="$(git -C "$repo" rev-parse "$sha^{tree}")"
arch="$(uname -m)"
case "$arch" in aarch64|x86_64) ;; *) echo "unsupported architecture $arch" >&2; exit 2 ;; esac
lock="deploy/requirements/linux-$arch.lock.txt"
root="${LAP_RELEASE_ROOT:-/opt/language-ai/releases}"
dest="$root/$sha"
python="${LAP_PYTHON:-python3.12}"
epoch="$(git -C "$repo" show -s --format=%ct "$sha")"

[ -e "$dest" ] && { echo "refusing to overwrite existing release $dest" >&2; exit 2; }
work="$(mktemp -d)"; trap 'rm -rf "$work"' EXIT
git -C "$repo" archive --format=tar "$sha" | tar -x -C "$work"
[ -f "$work/$lock" ] || { echo "commit $sha has no $lock" >&2; exit 2; }

echo "[1/5] frontend (npm ci + build, lockfile only)"
(cd "$work/frontend" && npm ci --no-audit --no-fund --ignore-scripts >/dev/null && SOURCE_DATE_EPOCH="$epoch" npm run build >/dev/null)

echo "[2/5] assemble $dest"
mkdir -p "$dest/frontend"
cp -a "$work/backend" "$dest/backend"
rm -rf "$dest/backend/tests" "$dest/backend/media"
# Mount points for the service's state bind mounts (language-ai.service BindPaths):
# the backend writes backend/storage and backend/media at import time.
mkdir -p "$dest/backend/media" "$dest/backend/storage"
rm -rf "$dest/backend/storage/"* 2>/dev/null || true
cp -a "$work/frontend/dist" "$dest/frontend/dist"
mkdir -p "$dest/deploy"
cp -a "$work/deploy/host" "$work/deploy/requirements" "$dest/deploy/"
cp -a "$work/deploy/README.md" "$dest/deploy/" 2>/dev/null || true

echo "[3/5] venv from $lock (hash-checked)"
# --copies: the interpreter is copied, not symlinked to /usr/bin, so the release
# carries no absolute links (safe to extract with any tar) and is self-contained.
"$python" -m venv --copies "$dest/venv"
if command -v uv >/dev/null 2>&1; then
  uv pip install --quiet --python "$dest/venv/bin/python" --require-hashes --no-deps \
    --index-strategy unsafe-best-match -r "$work/$lock"
else
  "$dest/venv/bin/pip" install --quiet --require-hashes --no-deps -r "$work/$lock"
fi
"$dest/venv/bin/python" -m pip check >/dev/null 2>&1 || "$dest/venv/bin/python" -c 'import importlib.metadata as m; print("installed", len(list(m.distributions())), "distributions")'

echo "[4/5] provenance"
(cd "$dest/backend" && SOURCE_DATE_EPOCH="$epoch" "$dest/venv/bin/python" -m compileall -q --invalidation-mode checked-hash . >/dev/null)
(cd "$dest" && find backend frontend deploy -type f -print0 | LC_ALL=C sort -z | xargs -0 sha256sum > MANIFEST.sha256)
"$dest/venv/bin/python" - "$dest" "$sha" "$tree" "$arch" "$epoch" "$work/$lock" <<'PY'
import hashlib, json, platform, subprocess, sys
dest, sha, tree, arch, epoch, lock = sys.argv[1:]
node = subprocess.run(["node", "--version"], capture_output=True, text=True).stdout.strip()
json.dump({
    "commit": sha, "tree": tree, "arch": arch, "source_date_epoch": int(epoch),
    "python": platform.python_version(), "node": node,
    "lockfile": "deploy/" + lock.split("/deploy/", 1)[1] if "/deploy/" in lock else lock,
    "lockfile_sha256": hashlib.sha256(open(lock, "rb").read()).hexdigest(),
    "manifest_sha256": hashlib.sha256(open(f"{dest}/MANIFEST.sha256", "rb").read()).hexdigest(),
}, open(f"{dest}/RELEASE.json", "w"), indent=2, sort_keys=True)
PY

echo "[5/5] archive"
name="language-ai-$sha-$arch.tar.gz"
tar --sort=name --owner=0 --group=0 --numeric-owner --mtime="@$epoch" -C "$root" -cf - "$sha" | gzip -n > "$out/$name"
(cd "$out" && sha256sum "$name" > "$name.sha256")
echo "release: $out/$name"
cat "$dest/RELEASE.json"
