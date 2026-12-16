"""V2-R1 step 4: the requirements split stays a split, never a second source of pins.

The resolved set of `pip install -r requirements.txt` must stay identical to
the pre-split file (acceptance A1, checked with `pip install --dry-run
--report` in the PR). These offline checks keep the structure that makes that
true: every requirement is pinned in exactly one group file and the default
install includes every group.
"""
import re
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
GROUPS = (
    "requirements-core.txt",
    "requirements-local-ai.txt",
    "requirements-providers.txt",
    "requirements-dev.txt",
)
# Packages that must never be needed by a CORE-only install.
NOT_CORE = {
    "edge-tts", "yt-dlp", "azure-cognitiveservices-speech", "aiohttp",
    "faster-whisper", "ctranslate2", "sentence-transformers", "torch", "pytest",
}


def _lines(name):
    for raw in (BACKEND / name).read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if line:
            yield line


def _requirements(name):
    names = []
    for line in _lines(name):
        if line.startswith("-"):
            continue
        names.append(re.split(r"[\[<>=!~; ]", line, maxsplit=1)[0].lower().replace("_", "-"))
    return names


def test_default_install_is_exactly_the_four_groups():
    assert list(_lines("requirements.txt")) == [f"-r {group}" for group in GROUPS]


def test_optional_groups_build_on_core_and_core_stands_alone():
    assert [line for line in _lines("requirements-core.txt") if line.startswith("-")] == []
    assert [line for line in _lines("requirements-dev.txt") if line.startswith("-")] == []
    for group in ("requirements-local-ai.txt", "requirements-providers.txt"):
        assert [line for line in _lines(group) if line.startswith("-")] == ["-r requirements-core.txt"]


def test_every_requirement_is_pinned_in_exactly_one_group():
    seen = {}
    for group in GROUPS:
        for name in _requirements(group):
            assert name not in seen, f"{name} is listed in both {seen[name]} and {group}"
            seen[name] = group
    assert len(seen) == 19  # the pre-split requirements.txt had 19 entries


def test_core_group_has_no_local_ai_provider_or_dev_packages():
    assert not set(_requirements("requirements-core.txt")) & NOT_CORE
