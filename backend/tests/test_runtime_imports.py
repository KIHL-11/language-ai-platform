"""V2-R1 guard tests: importing the backend never loads LOCAL AI / PROVIDERS packages.

T-import-full: in whatever environment runs the suite (the required job has
the full install), `import app` leaves every optional heavy package unloaded,
which proves the imports are lazy.

T-import-core: the same import with those packages made unimportable (a meta
path finder raises ModuleNotFoundError, exactly what a CORE-only install
does) still succeeds. The non-required core-only CI job additionally runs the
whole suite in a real venv built from requirements-core.txt.

Both run in a fresh interpreter (`python -I`, cwd=backend) so modules the
test session already imported cannot hide a regression.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
OPTIONAL_HEAVY = (
    "torch",
    "sentence_transformers",
    "faster_whisper",
    "ctranslate2",
    "edge_tts",
    "aiohttp",
    "yt_dlp",
    "azure",
)

_PROBE = r"""
import importlib.abc, json, sys
heavy = set(json.loads(sys.argv[1]))
block = sys.argv[2] == "block"
blocked = []

class Block(importlib.abc.MetaPathFinder):
    def find_spec(self, name, path, target=None):
        if name.split(".")[0] in heavy:
            blocked.append(name)
            raise ModuleNotFoundError(f"No module named {name!r}", name=name)
        return None

if block:
    sys.meta_path.insert(0, Block())
sys.path.insert(0, ".")
import app
loaded = sorted({m.split(".")[0] for m in sys.modules} & heavy)
print(json.dumps({"loaded": loaded, "blocked": blocked, "routes": len(app.app.routes)}))
"""


def _import_app(mode):
    env = {key: value for key, value in os.environ.items() if not key.startswith("PYTHON")}
    env["AI_MODE"] = "mock"
    completed = subprocess.run(
        [sys.executable, "-I", "-c", _PROBE, json.dumps(OPTIONAL_HEAVY), mode],
        cwd=BACKEND,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert completed.returncode == 0, completed.stderr[-3000:]
    return json.loads(completed.stdout.strip().splitlines()[-1])


def test_import_full_loads_no_optional_heavy_package():
    result = _import_app("plain")
    assert result["loaded"] == []
    assert result["routes"] > 0


def test_import_core_succeeds_without_optional_packages():
    result = _import_app("block")
    assert result["loaded"] == []
    assert result["blocked"] == []  # nothing even tried to import them
    assert result["routes"] == _import_app("plain")["routes"]  # no route lost


# ---- Marker drift (review #120 MINOR-4) ----

REPO = BACKEND.parent
MARKER_LIST = BACKEND / "tests" / "optional_dependency_markers.txt"


def _audit_module():
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "audit_core_selection", REPO / ".github" / "scripts" / "audit_core_selection.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _collect(expression):
    env = {key: value for key, value in os.environ.items() if key != "PYTEST_ADDOPTS"}
    completed = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider",
         "-m", expression, "backend/tests"],
        cwd=REPO, env=env, capture_output=True, text=True, timeout=300,
    )
    assert completed.returncode == 0, completed.stdout[-3000:] + completed.stderr[-3000:]
    return {line.strip() for line in completed.stdout.splitlines() if "::" in line}


def test_marked_tests_equal_the_committed_list():
    # Runs in the required full job too, so a new or dropped marker fails there.
    audit = _audit_module()
    assert _collect("local_ai or providers") == audit.load_expected(str(MARKER_LIST))


def test_reconcile_rejects_wrongly_marked_and_unmarked_tests():
    audit = _audit_module()
    expected = {"tests/test_a.py::needs_yt_dlp"}
    everything = {"tests/test_a.py::needs_yt_dlp", "tests/test_a.py::core"}

    exact = audit.reconcile(everything, expected, everything - expected, expected)
    assert exact == []

    # A core test marked `providers` to hide a core failure.
    hidden = {"tests/test_a.py::needs_yt_dlp", "tests/test_a.py::core"}
    errors = audit.reconcile(everything, hidden, everything - hidden, expected)
    assert any("unreviewed deselection" in error and "::core" in error for error in errors)

    # A marker dropped from a test that needs the optional package.
    errors = audit.reconcile(everything, set(), everything, expected)
    assert any("not marked" in error and "needs_yt_dlp" in error for error in errors)
