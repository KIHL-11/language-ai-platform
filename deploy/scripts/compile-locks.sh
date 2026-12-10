#!/usr/bin/env bash
# Regenerate the per-architecture lockfiles from backend/requirements.txt.
# CPU-only torch (no CUDA stack), every wheel pinned by hash, Python 3.12, Linux.
# The PyTorch CPU index is an extra index; "unsafe-best-match" is safe here
# because installs use --require-hashes: a file from any index is accepted only
# if its hash is pinned in the lockfile (no dependency confusion).
set -euo pipefail
repo="$(git rev-parse --show-toplevel)"
for arch in aarch64 x86_64; do
  uv pip compile "$repo/backend/requirements.txt" --python-version 3.12 \
    --python-platform "$arch-manylinux_2_28" \
    --index-url https://pypi.org/simple --extra-index-url https://download.pytorch.org/whl/cpu \
    --index-strategy unsafe-best-match \
    --generate-hashes --emit-index-url --no-header \
    -o "$repo/deploy/requirements/linux-$arch.lock.txt"
done
