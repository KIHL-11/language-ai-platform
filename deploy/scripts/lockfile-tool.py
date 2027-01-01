#!/usr/bin/env python3
"""Offline checks on the hashed lockfiles in deploy/requirements (V2-R1 step 7).

  lockfile-tool.py subset <full.lock> <core.lock>
      The CORE lock must be a strict subset of the FULL lock of the same
      architecture: every CORE package is in FULL with the same version and the
      identical set of --hash values, and both use the same index options. Prints
      one summary line; exit 1 on any difference.
  lockfile-tool.py test-overlay <full.lock> <core.lock>
      Prints a hashed requirements file with pytest and its dependency closure
      (taken from the FULL lock's "# via" annotations), minus the packages the
      CORE lock already pins. CI installs it with --require-hashes --no-deps into
      a directory OUTSIDE the release (PYTHONPATH) to run the backend suite with
      the CORE release venv; it is never part of a release.
  lockfile-tool.py split <lock> <name[,name...]> <binary.lock> <sdist.lock>
      Writes two hashed requirements files with the lock's index options:
      <sdist.lock> with exactly the named packages (published only as an sdist,
      e.g. eng-to-ipa) and <binary.lock> with every other package, unchanged.
      build-release.sh builds the named sdists ONCE with a hash-pinned build
      backend (deploy/requirements/build-tools.lock.txt, --no-build-isolation)
      and installs <binary.lock> wheels-only, so no unpinned build dependency
      is ever fetched. Exit 1 if a named package is not in the lock.
  lockfile-tool.py comments-only <git-diff-file>
      Exit 1 unless every changed line of a unified diff of lockfiles is a
      comment (# ...): used to report lockfile drift as annotation-only or not.
"""
import re
import sys

_ENTRY = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)==(\S+)")
_HASH = re.compile(r"--hash=(sha256:[0-9a-f]{64})")


def _read(path: str) -> str:
    with open(path, encoding="utf-8") as f:
        return f.read()


def parse(path: str) -> tuple:
    """-> ({name: {"version", "hashes", "via", "text"}}, [index option lines])"""
    entries, options, cur = {}, [], None
    for raw in _read(path).splitlines():
        m = _ENTRY.match(raw)
        if m:
            name = m.group(1).lower().replace("_", "-")
            if name in entries:
                raise SystemExit(f"{path}: {name} listed twice")
            cur = entries[name] = {"version": m.group(2), "hashes": set(), "via": set(), "text": [raw]}
            continue
        if raw.startswith("--"):
            options.append(raw.strip())
            cur = None
            continue
        if cur is None:
            continue
        cur["text"].append(raw)
        cur["hashes"].update(_HASH.findall(raw))
        note = raw.strip().lstrip("#").strip()
        if note.startswith("via "):
            note = note[4:]
        if note and note != "via" and raw.strip().startswith("#"):
            cur["via"].add(note.lower())
    for name, e in entries.items():
        if not e["hashes"]:
            raise SystemExit(f"{path}: {name} has no --hash (lockfiles must be fully hashed)")
    return entries, options


def subset(full_path: str, core_path: str) -> int:
    full, full_opts = parse(full_path)
    core, core_opts = parse(core_path)
    problems = []
    if full_opts != core_opts:
        problems.append(f"index options differ: {core_opts} vs {full_opts}")
    for name, e in sorted(core.items()):
        f = full.get(name)
        if f is None:
            problems.append(f"{name}=={e['version']} is not in the full lock")
        elif f["version"] != e["version"]:
            problems.append(f"{name}: core {e['version']} != full {f['version']}")
        elif f["hashes"] != e["hashes"]:
            problems.append(f"{name}=={e['version']}: hash sets differ "
                            f"(core {len(e['hashes'])}, full {len(f['hashes'])}, "
                            f"common {len(e['hashes'] & f['hashes'])})")
    for p in problems:
        print(f"FAIL  {core_path}: {p}")
    hashes = sum(len(e["hashes"]) for e in core.values())
    print(f"{'FAIL' if problems else 'OK'}    {core_path} is "
          f"{'NOT ' if problems else ''}a subset of {full_path}: "
          f"{len(core)} of {len(full)} packages, {hashes} hashes identical")
    return 1 if problems else 0


def test_overlay(full_path: str, core_path: str) -> int:
    full, opts = parse(full_path)
    core, _ = parse(core_path)
    closure, grew = {"pytest"}, True
    while grew:
        grew = False
        for name, e in full.items():
            if name not in closure and e["via"] & closure:
                closure.add(name)
                grew = True
    print("\n".join(opts))
    for name in sorted(closure - set(core)):
        print("\n".join(full[name]["text"]))
    return 0


def split(lock_path: str, names: str, binary_out: str, sdist_out: str) -> int:
    entries, opts = parse(lock_path)
    wanted = {n.strip().lower().replace("_", "-") for n in names.split(",") if n.strip()}
    missing = sorted(wanted - set(entries))
    if not wanted or missing:
        print(f"FAIL  {lock_path}: not in the lock: {missing or names!r}")
        return 1
    for path, keep in ((binary_out, lambda n: n not in wanted), (sdist_out, lambda n: n in wanted)):
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(opts) + "\n\n")
            for name in sorted(entries):
                if keep(name):
                    f.write("\n".join(entries[name]["text"]) + "\n")
    print(f"OK    {lock_path}: {len(entries) - len(wanted)} wheel-only entries -> {binary_out}, "
          f"{len(wanted)} sdist build(s) -> {sdist_out}")
    return 0


def comments_only(diff_path: str) -> int:
    changed = code = 0
    for line in _read(diff_path).splitlines():
        if line.startswith(("+++", "---")) or not line.startswith(("+", "-")):
            continue
        changed += 1
        if not line[1:].lstrip().startswith("#"):
            code += 1
            print(f"non-comment change: {line}")
    print(f"{changed} changed lines, {changed - code} comment-only, {code} pin/hash/option")
    return 1 if code else 0


def main(argv: list) -> int:
    if len(argv) == 3 and argv[0] == "subset":
        return subset(argv[1], argv[2])
    if len(argv) == 3 and argv[0] == "test-overlay":
        return test_overlay(argv[1], argv[2])
    if len(argv) == 5 and argv[0] == "split":
        return split(*argv[1:])
    if len(argv) == 2 and argv[0] == "comments-only":
        return comments_only(argv[1])
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
