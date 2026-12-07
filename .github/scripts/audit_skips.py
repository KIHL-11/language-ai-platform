"""Fail the CI job if the backend suite skipped anything outside a short allowlist.

A skipped test is not a pass. The only skips CI accepts are tests that are
deliberately opt-in and need data CI must not have (the installed dictionary).
Everything else (a missing PostgreSQL, mismatched PostgreSQL client tools, an
unset drill flag, a new unexplained skip) fails the job, so a check cannot go
green by quietly not running.

    python audit_skips.py <junit.xml> [--expect-tests N]

Prints counts and skip reasons only. Exit 1 on any unexpected skip, on zero
tests, or when the junit report is missing or unreadable.
"""
from __future__ import annotations

import sys
import xml.etree.ElementTree as ElementTree

# (test file, skip reason prefix) pairs that are allowed to skip in CI.
ALLOWED_SKIPS = (
    ("backend/tests/test_dictionary_real_data.py", "set RUN_REAL_DICTIONARY_SMOKE=1"),
)


def audit(junit_path: str) -> tuple[dict[str, int], list[str], list[str]]:
    root = ElementTree.parse(junit_path).getroot()
    counts = {"tests": 0, "skipped": 0, "allowed": 0, "failures": 0, "errors": 0}
    allowed: list[str] = []
    unexpected: list[str] = []
    for case in root.iter("testcase"):
        counts["tests"] += 1
        if case.find("failure") is not None:
            counts["failures"] += 1
        if case.find("error") is not None:
            counts["errors"] += 1
        skipped = case.find("skipped")
        if skipped is None:
            continue
        counts["skipped"] += 1
        classname = case.get("classname", "")
        path = "backend/tests/" + classname.split(".")[-1] + ".py" if classname else ""
        reason = (skipped.get("message") or "").strip()
        # pytest reports "file.py:LINE: reason" for module- and fixture-level skips.
        reason = reason.split(": ", 1)[1] if reason[:1].isalnum() and ".py:" in reason.split(" ")[0] else reason
        label = f"{case.get('classname')}::{case.get('name')}: {reason}"
        if any(path == file and reason.startswith(prefix) for file, prefix in ALLOWED_SKIPS):
            counts["allowed"] += 1
            allowed.append(label)
        else:
            unexpected.append(label)
    return counts, allowed, unexpected


def main(argv: list[str]) -> int:
    if not argv or argv[0].startswith("-"):
        print(__doc__)
        return 2
    expect = None
    if "--expect-tests" in argv:
        expect = int(argv[argv.index("--expect-tests") + 1])
    try:
        counts, allowed, unexpected = audit(argv[0])
    except (OSError, ElementTree.ParseError) as exc:
        print(f"::error::Cannot read the junit report ({type(exc).__name__}); refusing to treat the run as passing.")
        return 1
    print("backend tests: " + ", ".join(f"{key}={value}" for key, value in counts.items()))
    for label in allowed:
        print(f"allowed skip: {label}")
    status = 0
    if counts["tests"] == 0:
        print("::error::The junit report contains no tests.")
        status = 1
    if expect is not None and counts["tests"] != expect:
        print(f"::error::Expected exactly {expect} backend tests, the report has {counts['tests']}.")
        status = 1
    for label in unexpected:
        print(f"::error::Unexpected skip (a skip is not a pass): {label}")
        status = 1
    return status


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
