#!/usr/bin/env python3
"""Every astral-sh/setup-uv step must pin uv's version AND its archive sha256.

  check-uv-pins.py [<repo-root>]

The expected values live in deploy/scripts/compile-locks.sh:
  UV_EXPECTED          the uv version the locks are compiled with
  UV_SHA256_X86_64     sha256 of uv-x86_64-unknown-linux-gnu.tar.gz
  UV_SHA256_AARCH64    sha256 of uv-aarch64-unknown-linux-gnu.tar.gz
(the published checksums of that GitHub release; setup-uv's `checksum` input
verifies the downloaded archive against it before uv runs).

Scans .github/workflows/*.yml and *.yaml and composite actions
(.github/actions/**/action.yml|yaml). A setup-uv step is found in block style
("- uses:" or "uses:" after "- name:") and as a one-line flow mapping
("- {uses: ..., with: {...}}"); the owner/repo match is case-insensitive, as
GitHub resolves it. For each setup-uv step:
  version:  must equal UV_EXPECTED (unquoted, '...' or "..." all accepted);
  checksum: a literal sha256 that is one of the two pinned values, or
            ${{ matrix.<key> }}, in which case EVERY `include` entry of that
            job's matrix must set `arch` and a non-empty <key> equal to the
            checksum of that arch (an entry without it would hand setup-uv an
            empty checksum, which silently skips verification: U-1).
Also refused: uv installed any other way in a run step (pip/pipx install uv,
the astral.sh install script), since that would bypass both pins. Out of
scope (not detected): uv from a container image, cargo, or a binary fetched
by other means; a review of such a change has to catch it.
Exit 1 on any unpinned or different value (prints each finding).
"""
import glob
import os
import re
import sys

_REPO = r"['\"]?astral-sh/setup-uv@"
_USES = re.compile(r"^(\s*)(-\s+)?uses:\s*" + _REPO, re.I)
_FLOW = re.compile(r"^(\s*)-\s*\{.*\buses:\s*" + _REPO, re.I)
_KEY = r"^\s*{}:\s*(.*?)\s*(\s#.*)?$"
_HEX = re.compile(r"[0-9a-f]{64}")
_MATRIX = re.compile(r"\$\{\{\s*matrix\.([A-Za-z0-9_-]+)\s*\}\}")
_OTHER_INSTALL = re.compile(
    r"\b(?:pip3?|pipx|python3?\s+-m\s+pip)\s+install\b[^#\n]*?(?:^|\s)['\"]?uv(?:[=<>!~]=?[\w.*]+)?['\"]?(?=\s|$)"
    r"|astral\.sh/uv", re.I)


def expected(root: str) -> tuple:
    with open(os.path.join(root, "deploy/scripts/compile-locks.sh"), encoding="utf-8") as f:
        text = f.read()
    get = lambda k: re.search(rf"^{k}=(\S+)", text, re.M).group(1)  # noqa: E731
    return get("UV_EXPECTED"), {"x86_64": get("UV_SHA256_X86_64"), "aarch64": get("UV_SHA256_AARCH64")}


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip())


def _unquote(v: str):
    v = v.strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "'\"":
        v = v[1:-1]  # any quoting
    return v or None


def step_block(lines: list, i: int) -> list:
    """The lines of the step that starts (or has its uses key) at line i."""
    m = _USES.match(lines[i])
    base = len(m.group(1))  # column of "-" or of "uses:"
    out = []
    for line in lines[i + 1:]:
        if not line.strip():
            continue
        indent = _indent(line)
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
            return _unquote(m.group(1))
    return None


def flow_value(line: str, key: str):
    m = re.search(rf"[{{,\s]{key}:\s*('[^']*'|\"[^\"]*\"|[^,}}\s]+)", line)
    return _unquote(m.group(1)) if m else None


def job_range(lines: list, i: int) -> tuple:
    """(start, end) line indexes of the job that contains line i (the whole
    file for a composite action, which has no jobs: mapping)."""
    jobs = next((j for j, ln in enumerate(lines) if re.match(r"^jobs:\s*(#.*)?$", ln)), None)
    if jobs is None or jobs > i:
        return 0, len(lines)
    child = next((_indent(ln) for ln in lines[jobs + 1:] if ln.strip() and not ln.lstrip().startswith("#")), None)
    is_job = lambda ln: ln.strip() and _indent(ln) == child and re.match(r"^\s*[\w-]+:\s*(#.*)?$", ln)  # noqa: E731
    start = next((j for j in range(i, jobs, -1) if is_job(lines[j])), jobs)
    end = next((j for j in range(i + 1, len(lines)) if is_job(lines[j]) or (lines[j].strip() and _indent(lines[j]) < child)),
               len(lines))
    return start, end


def matrix_entries(lines: list, start: int, end: int, key: str) -> tuple:
    """([entry dict], problems) for every list entry under an `include:` in
    lines[start:end]; an axis named <key> (a value list) is a problem."""
    entries, problems, k = [], [], start
    while k < end:
        line = lines[k]
        if re.match(rf"^\s*{re.escape(key)}:\s*\[", line) or (
                re.match(rf"^\s*{re.escape(key)}:\s*(#.*)?$", line) and k + 1 < end and lines[k + 1].lstrip().startswith("-")):
            problems.append(f"line {k + 1}: matrix axis {key} (set it per include entry, with its arch)")
        m = re.match(r"^(\s*)include:\s*(#.*)?$", line)
        if not m:
            k += 1
            continue
        base, cur, k = len(m.group(1)), None, k + 1
        while k < end and (not lines[k].strip() or _indent(lines[k]) > base):
            ln = lines[k]
            if ln.strip() and not ln.lstrip().startswith("#"):
                dm = re.match(r"^(\s*)-\s+(.*)$", ln)
                if dm:
                    cur = {"_line": k + 1}
                    entries.append(cur)
                    ln = dm.group(1) + "  " + dm.group(2)
                km = re.match(r"^\s*([\w-]+):\s*(.*?)\s*(\s#.*)?$", ln)
                if km and cur is not None:
                    cur[km.group(1)] = _unquote(km.group(2))
            k += 1
    return entries, problems


def check(root: str) -> list:
    version, sums = expected(root)
    findings, seen = [], 0
    files = sorted(glob.glob(os.path.join(root, ".github/workflows/*.yml"))
                   + glob.glob(os.path.join(root, ".github/workflows/*.yaml"))
                   + glob.glob(os.path.join(root, ".github/actions/**/action.yml"), recursive=True)
                   + glob.glob(os.path.join(root, ".github/actions/**/action.yaml"), recursive=True))
    for f in files:
        with open(f, encoding="utf-8") as fh:
            lines = fh.read().splitlines()
        rel = os.path.relpath(f, root)
        for i, line in enumerate(lines):
            where = f"{rel}:{i + 1}"
            code = line.split(" #", 1)[0] if not line.lstrip().startswith("#") else ""
            if _OTHER_INSTALL.search(code):
                findings.append(f"{where}: uv installed outside astral-sh/setup-uv (neither version nor checksum "
                                f"pinned): {line.strip()}")
            if _FLOW.match(line):
                if "}" not in line.split("uses:", 1)[1]:
                    findings.append(f"{where}: multi-line flow-mapping setup-uv step (use block style)")
                    seen += 1
                    continue
                v, c = flow_value(line, "version"), flow_value(line, "checksum")
            elif _USES.match(line):
                block = step_block(lines, i)
                v, c = value(block, "version"), value(block, "checksum")
            else:
                continue
            seen += 1
            print(f"{where}: setup-uv version={v} checksum={c}")
            if v != version:
                findings.append(f"{where}: version {v!r}, expected {version!r}")
            if c is None:
                findings.append(f"{where}: no checksum (the uv archive would not be verified)")
                continue
            mm = _MATRIX.fullmatch(c)
            if mm:
                key = mm.group(1)
                entries, problems = matrix_entries(lines, *job_range(lines, i), key)
                findings += [f"{where}: {p}" for p in problems]
                if not entries:
                    findings.append(f"{where}: checksum from matrix.{key}, but the job's matrix has no include entries")
                for e in entries:
                    arch, val = e.get("arch"), e.get(key)
                    if not val:
                        findings.append(f"{where}: matrix entry at line {e['_line']} (arch={arch}) does not set {key}: "
                                        "setup-uv would get an empty checksum and skip verification")
                    elif arch not in sums or val != sums[arch]:
                        findings.append(f"{where}: matrix entry arch={arch} {key}={val}, expected "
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
