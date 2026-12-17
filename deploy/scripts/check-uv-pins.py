#!/usr/bin/env python3
"""Every astral-sh/setup-uv step must pin uv's version AND its archive sha256.

  check-uv-pins.py [<repo-root>]

The expected values live in deploy/scripts/compile-locks.sh:
  UV_EXPECTED          the uv version the locks are compiled with
  UV_SHA256_X86_64     sha256 of uv-x86_64-unknown-linux-gnu.tar.gz
  UV_SHA256_AARCH64    sha256 of uv-aarch64-unknown-linux-gnu.tar.gz
(the published checksums of that GitHub release; setup-uv's `checksum` input
verifies the downloaded archive against it before uv runs).

Scans .github/workflows/*.yml and *.yaml. For each setup-uv step:
  version:  must equal UV_EXPECTED (unquoted, '...' or "..." all accepted);
  checksum: a literal sha256 that is one of the two pinned values, or
            ${{ matrix.<key> }}, in which case every matrix entry of that file
            that sets <key> must also set `arch` and pin exactly the checksum
            of that arch.
Exit 1 on any unpinned or different value (prints each finding).
"""
import glob
import os
import re
import sys

_USES = re.compile(r"^(\s*)(-\s+)?uses:\s*['\"]?astral-sh/setup-uv@")
_KEY = r"^\s*{}:\s*(.*?)\s*(\s#.*)?$"
_HEX = re.compile(r"[0-9a-f]{64}")
_MATRIX = re.compile(r"\$\{\{\s*matrix\.([A-Za-z0-9_-]+)\s*\}\}")


def expected(root: str) -> tuple:
    text = open(os.path.join(root, "deploy/scripts/compile-locks.sh"), encoding="utf-8").read()
    get = lambda k: re.search(rf"^{k}=(\S+)", text, re.M).group(1)  # noqa: E731
    return get("UV_EXPECTED"), {"x86_64": get("UV_SHA256_X86_64"), "aarch64": get("UV_SHA256_AARCH64")}


def step_block(lines: list, i: int) -> list:
    """The lines of the step that starts (or has its uses key) at line i."""
    m = _USES.match(lines[i])
    base = len(m.group(1))  # column of "-" or of "uses:"
    out = []
    for line in lines[i + 1:]:
        if not line.strip():
            continue
        indent = len(line) - len(line.lstrip())
        # "- uses:" -> the step's keys are indented past the dash;
        # "  uses:" (after "- name:") -> its sibling keys share its column
        if indent < base or (m.group(2) is not None and indent == base):
            break
        out.append(line)
    return out


def value(block: list, key: str):
    for line in block:
        m = re.match(_KEY.format(key), line)
        if m:
            v = m.group(1)
            if len(v) >= 2 and v[0] == v[-1] and v[0] in "'\"":
                v = v[1:-1]  # any quoting
            return v or None
    return None


def matrix_entries(text: str, key: str) -> list:
    """[(arch, value)] for each `- ...` list entry that sets <key>."""
    entries, cur = [], None
    for line in text.splitlines():
        m = re.match(r"^(\s*)-\s+(\w[\w-]*):\s*(.*)$", line)
        if m:
            cur = {"_indent": len(m.group(1))}
            entries.append(cur)
            k, v = m.group(2), m.group(3)
        else:
            m = re.match(r"^(\s*)(\w[\w-]*):\s*(.*)$", line)
            if not m or cur is None or len(m.group(1)) <= cur["_indent"]:
                cur = None if m else cur
                continue
            k, v = m.group(2), m.group(3)
        v = re.sub(r"\s+#.*$", "", v).strip().strip("'\"")
        cur[k] = v
    return [(e.get("arch"), e[key]) for e in entries if key in e]


def check(root: str) -> list:
    version, sums = expected(root)
    findings, seen = [], 0
    files = sorted(glob.glob(os.path.join(root, ".github/workflows/*.yml"))
                   + glob.glob(os.path.join(root, ".github/workflows/*.yaml")))
    for f in files:
        text = open(f, encoding="utf-8").read()
        lines = text.splitlines()
        rel = os.path.relpath(f, root)
        for i, line in enumerate(lines):
            if not _USES.match(line):
                continue
            seen += 1
            where = f"{rel}:{i + 1}"
            block = step_block(lines, i)
            v, c = value(block, "version"), value(block, "checksum")
            print(f"{where}: setup-uv version={v} checksum={c}")
            if v != version:
                findings.append(f"{where}: version {v!r}, expected {version!r}")
            if c is None:
                findings.append(f"{where}: no checksum (the uv archive would not be verified)")
                continue
            mm = _MATRIX.fullmatch(c)
            if mm:
                pairs = matrix_entries(text, mm.group(1))
                if not pairs:
                    findings.append(f"{where}: checksum from matrix.{mm.group(1)}, but no matrix entry sets it")
                for arch, val in pairs:
                    if arch not in sums or val != sums[arch]:
                        findings.append(f"{where}: matrix entry arch={arch} {mm.group(1)}={val}, expected "
                                        f"{sums.get(arch, '<unknown arch>')}")
            elif not _HEX.fullmatch(c) or c not in sums.values():
                findings.append(f"{where}: checksum {c} is not a pinned uv {version} archive checksum")
    if not seen:
        findings.append("no setup-uv step found (the check would be vacuous)")
    return findings


def main(argv: list) -> int:
    root = argv[0] if argv else os.getcwd()
    findings = check(root)
    for x in findings:
        print(f"FAIL  {x}")
    print("OK    every setup-uv pins version and checksum" if not findings else f"{len(findings)} finding(s)")
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
