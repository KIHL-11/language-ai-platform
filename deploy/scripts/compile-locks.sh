#!/usr/bin/env bash
# Regenerate the per-architecture lockfiles (CPU-only torch, every wheel pinned
# by hash, Python 3.12, Linux, manylinux_2_28):
#   deploy/requirements/linux-<arch>.lock.txt       FULL profile (the release
#       default) from backend/requirements.txt, which includes the four groups
#       requirements-{core,local-ai,providers,dev}.txt
#   deploy/requirements/linux-<arch>.core.lock.txt  CORE profile from
#       backend/requirements-core.txt only, resolved with the FULL lock of the
#       same architecture as a constraint, so CORE never picks a version the
#       FULL lock does not pin. lockfile-tool.py subset then proves the CORE lock
#       is a subset of the FULL lock (same versions, identical hash sets).
#   deploy/requirements/build-tools.lock.txt  the release BUILD tools (pip and
#       the setuptools build backend, exact pins in build-tools.in, pure-Python
#       wheels, the same file for both architectures); never in a runtime venv.
# The PyTorch CPU index is an extra index; "unsafe-best-match" is safe here
# because installs use --require-hashes: a file from any index is accepted only
# if its hash is pinned in the lockfile (no dependency confusion). CORE uses the
# same index options so that shared packages resolve to the same files.
# The resolver is pinned in CI: astral-sh/setup-uv "version: 0.13.17" in
# deploy-validate.yml (this script, "Lockfiles are current") and in
# release-build.yml (the attested build); use the same uv version locally
# (UV_EXPECTED below). deploy-validate.yml checks that every pin matches.
set -euo pipefail
repo="$(git rev-parse --show-toplevel)"
UV_EXPECTED=0.13.17
# sha256 of the uv $UV_EXPECTED release archives that astral-sh/setup-uv
# downloads (its `checksum` input; deploy/scripts/check-uv-pins.py requires
# them in every setup-uv step). Source: the release's published checksums,
# https://github.com/astral-sh/uv/releases/download/0.13.17/<asset>.sha256 and
# .../sha256.sum (both agree), re-computed over the downloaded archives.
# shellcheck disable=SC2034  # read by check-uv-pins.py, not by this script
UV_SHA256_X86_64=aed32e5d7f83da8d91dc5cd266791282eb2c4d0393ae825d26786d1cf72ac55c   # uv-x86_64-unknown-linux-gnu.tar.gz
# shellcheck disable=SC2034
UV_SHA256_AARCH64=2eefc2d3869caf3d37b709ac7c06b5edf41fedae286a0c0d98f62ee20f8980b4  # uv-aarch64-unknown-linux-gnu.tar.gz
have="$(uv --version | awk '{print $2}')"
[ "$have" = "$UV_EXPECTED" ] || echo "warning: uv $have, the lockfiles are generated with uv $UV_EXPECTED" >&2
common=(--python-version 3.12
  --index-url https://pypi.org/simple --extra-index-url https://download.pytorch.org/whl/cpu
  --index-strategy unsafe-best-match --generate-hashes --emit-index-url --no-header)
cd "$repo"   # relative paths keep the "# via" annotations machine-independent
for arch in aarch64 x86_64; do
  full="deploy/requirements/linux-$arch.lock.txt"
  core="deploy/requirements/linux-$arch.core.lock.txt"
  uv pip compile backend/requirements.txt --python-platform "$arch-manylinux_2_28" "${common[@]}" -o "$full"
  uv pip compile backend/requirements-core.txt -c "$full" --python-platform "$arch-manylinux_2_28" "${common[@]}" -o "$core"
  python3 deploy/scripts/lockfile-tool.py subset "$full" "$core"
done
uv pip compile deploy/requirements/build-tools.in --python-version 3.12 --python-platform x86_64-manylinux_2_28 \
  --index-url https://pypi.org/simple --generate-hashes --emit-index-url --no-header -o deploy/requirements/build-tools.lock.txt
