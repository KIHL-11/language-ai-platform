"""Reconcile the CORE-only backend run with the optional-dependency markers (V2-R1).

The core-only job installs requirements-core.txt + requirements-dev.txt and runs
    pytest -m "not local_ai and not providers"
A deselected test is not a pass either, so this script proves that the only
tests left out are exactly the ones carrying those markers:

1. none of the LOCAL AI / PROVIDERS packages is importable here (a real core env);
2. collected(all) == selected + marked, and the two sets are disjoint;
3. the junit report contains exactly the selected set, with no failure or error
   (skips are checked separately by audit_skips.py, same allowlist as the
   required job).

    python audit_core_selection.py <junit.xml> <tests-dir>

Run from the repository root with PYTHONPATH=backend, like the suite. Prints
the counts and the marked tests so the full job's count can be reconciled.
"""
from __future__ import annotations

import importlib.util
import subprocess
import sys
import xml.etree.ElementTree as ElementTree

OPTIONAL_PACKAGES = (
    "torch", "sentence_transformers", "faster_whisper", "ctranslate2",
    "edge_tts", "aiohttp", "yt_dlp", "azure",
)
MARKED = "local_ai or providers"
SELECTED = "not local_ai and not providers"


def collect(tests_dir: str, expression: str | None) -> set[str]:
    command = [sys.executable, "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider", tests_dir]
    if expression:
        command += ["-m", expression]
    completed = subprocess.run(command, capture_output=True, text=True)
    if completed.returncode not in (0, 5):  # 5 = nothing selected
        print(completed.stdout[-4000:])
        print(completed.stderr[-4000:])
        raise SystemExit(f"::error::Test collection failed ({expression or 'all'}).")
    return {line.strip() for line in completed.stdout.splitlines() if "::" in line}


def junit_key(nodeid: str) -> tuple[str, str]:
    path, *rest = nodeid.split("::")
    module = path[:-3] if path.endswith(".py") else path
    return ".".join([module.replace("/", "."), *rest[:-1]]), rest[-1]


def junit_cases(junit_path: str) -> tuple[set[tuple[str, str]], int]:
    root = ElementTree.parse(junit_path).getroot()
    cases, broken = set(), 0
    for case in root.iter("testcase"):
        cases.add((case.get("classname", ""), case.get("name", "")))
        if case.find("failure") is not None or case.find("error") is not None:
            broken += 1
    return cases, broken


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__)
        return 2
    junit_path, tests_dir = argv
    status = 0
    present = [name for name in OPTIONAL_PACKAGES if importlib.util.find_spec(name) is not None]
    if present:
        print(f"::error::Not a CORE-only environment, these are installed: {', '.join(present)}")
        status = 1

    everything = collect(tests_dir, None)
    marked = collect(tests_dir, MARKED)
    selected = collect(tests_dir, SELECTED)
    print(f"collected={len(everything)} selected={len(selected)} deselected(marked)={len(marked)}")
    for nodeid in sorted(marked):
        print(f"deselected (marker): {nodeid}")
    if selected & marked:
        print(f"::error::{len(selected & marked)} tests are both selected and marked.")
        status = 1
    if selected | marked != everything:
        for nodeid in sorted(everything - (selected | marked)):
            print(f"::error::Collected but neither selected nor marked: {nodeid}")
        status = 1

    try:
        ran, broken = junit_cases(junit_path)
    except (OSError, ElementTree.ParseError) as exc:
        print(f"::error::Cannot read the junit report ({type(exc).__name__}).")
        return 1
    expected = {junit_key(nodeid) for nodeid in selected}
    if ran != expected:
        for classname, name in sorted(expected - ran):
            print(f"::error::Selected but not in the report: {classname}::{name}")
        for classname, name in sorted(ran - expected):
            print(f"::error::In the report but not selected: {classname}::{name}")
        status = 1
    if broken:
        print(f"::error::{broken} tests failed or errored.")
        status = 1
    print(f"core run: reported={len(ran)} expected={len(expected)}")
    return status


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
