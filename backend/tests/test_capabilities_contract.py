"""V2-05 / C7: GET /api/capabilities and the routes agree, in every environment.

For every route in ``capabilities.ENDPOINTS`` and every scenario below, the
route answers for the FIRST capability in its chain that the report calls
unavailable, with that capability's contract:

- ``dependency_missing``: 503 and exactly ``OptionalDependencyMissing(...).detail()``;
- ``disabled_by_profile``: 503 with the deployment-mode gate's own code;
- ``not_configured``: the existing 503 ``not_configured`` body;

and a route whose whole chain is reported available never answers 503.

Scenarios (each in personal and cloud mode):

- ``real``: the installed environment as it is. Only routes that the report
  says cannot run are called, so nothing reaches a model, ffmpeg or a network.
- ``present``: every optional Python package replaced by an offline stand-in
  (``sys.modules``), so each route runs past its gate without network access.
- ``absent:<capability>``: ``present`` with that capability's modules made
  absent (``sys.modules[name] = None``), or ffmpeg made absent (empty PATH).

ffmpeg is never faked: where the runner has none, the report says so and the
routes that need it answer 503 ``media.ffmpeg``.
"""
import importlib.util
import io
import shutil
import sys
import types
import wave

import pytest
from fastapi.testclient import TestClient

import app as app_module
from services.auth.identity import AuthenticatedPrincipal, InvalidAuthentication, get_trusted_identity_verifier
from services.limits import SlidingWindowLimiter
from services.runtime import capabilities
from services.runtime.optional import OptionalDependencyMissing

GATE_CODES = {"cloud_provider_controls_not_configured", "cloud_tenant_storage_not_configured"}
OPTIONAL_GROUPS = (capabilities.LOCAL_AI, capabilities.PROVIDERS)
HEAVY_PACKAGES = ("sentence_transformers", "faster_whisper", "edge_tts", "yt_dlp", capabilities.AZURE_MODULE)


# ---- probes: one minimal valid request per route ----

def _wav():
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(16000)
        handle.writeframes(b"\x00\x00" * 1600)
    return buffer.getvalue()


PROBES = [
    # (route, the part of its chain this request exercises, request)
    (("POST", "/api/tts"), None, lambda c: c.post("/api/tts", json={"text": "contract probe"})),
    (("POST", "/api/transcribe"), None,
     lambda c: c.post("/api/transcribe", files={"audio": ("a.wav", _wav(), "audio/wav")})),
    (("POST", "/api/assess"), None,
     lambda c: c.post("/api/assess", files={"audio": ("a.wav", _wav(), "audio/wav")},
                      data={"reference_text": "hello"})),
    (("POST", "/api/extract"), None, lambda c: c.post("/api/extract", json={"url": "https://youtu.be/abc"})),
    (("POST", "/api/lesson/from-url"), None,
     lambda c: c.post("/api/lesson/from-url", json={"url": "https://youtu.be/abc", "source_language": "en"})),
    (("POST", "/api/media/discover"), None, lambda c: c.post("/api/media/discover", json={"query": "lesson"})),
    (("POST", "/api/chunks/search"), None,
     lambda c: c.post("/api/chunks/search", json={"query": "meet", "source_language": "en", "top_k": 3})),
    (("POST", "/api/extract-doc"), ("document.pdf",),
     lambda c: c.post("/api/extract-doc", files={"doc": ("a.pdf", b"%PDF-1.4\n%%EOF\n", "application/pdf")})),
    (("POST", "/api/extract-doc"), ("document.docx",),
     lambda c: c.post("/api/extract-doc", files={"doc": ("a.docx", b"PK\x05\x06" + b"\x00" * 18,
                                                         "application/octet-stream")})),
]


def _chain(route, subset):
    return subset if subset is not None else capabilities.ENDPOINTS[route]


def test_probes_cover_every_route_and_every_capability_with_a_route():
    assert {route for route, _subset, _probe in PROBES} == set(capabilities.ENDPOINTS)
    covered = {name for route, subset, _probe in PROBES for name in _chain(route, subset)}
    assert covered == {name for chain in capabilities.ENDPOINTS.values() for name in chain}
    without_route = set(capabilities.BY_NAME) - covered
    assert without_route == {capabilities.SUBTITLE_ENRICHMENT}  # degrades inside discovery, no route


def test_registry_routes_exist_and_carry_the_declared_profile_gate():
    # disabled_by_profile is computed from the gate function the route itself depends on.
    from fastapi.routing import APIRoute

    def dependency_calls(dependant):
        for sub in dependant.dependencies:
            yield sub.call
            yield from dependency_calls(sub)

    routes = {(method, route.path): route for route in app_module.app.routes
              if isinstance(route, APIRoute) for method in route.methods}
    for key, chain in capabilities.ENDPOINTS.items():
        assert key in routes, key
        calls = set(dependency_calls(routes[key].dependant))
        for name in chain:
            gate = capabilities.BY_NAME[name].profile_gate
            if gate is not None:
                assert gate in calls, (key, name)
        # A gated route's chain declares that gate (no silently closed capability).
        for gate in (capabilities.require_personal_storage, capabilities.require_provider_cost_controls):
            if gate in calls:
                assert any(capabilities.BY_NAME[name].profile_gate is gate for name in chain), (key, gate)


# ---- scenarios ----

def _identity(monkeypatch, mode):
    if mode == "cloud":
        monkeypatch.setenv("LANGUAGE_AI_DEPLOYMENT_MODE", "cloud")
        principal = AuthenticatedPrincipal(user_id="owner-a", session_id="session-a",
                                           authentication_method="synthetic-test")
        monkeypatch.setitem(app_module.app.dependency_overrides, get_trusted_identity_verifier,
                            lambda: (lambda _request: principal))
    else:
        monkeypatch.setenv("LANGUAGE_AI_DEPLOYMENT_MODE", "personal")


YT_DLP_EXPORTS = ("YoutubeDL", "DownloadError", "download_range_func")


@pytest.fixture(autouse=True)
def _restore_extractor_exports():
    # extractor caches the yt_dlp names it imports lazily (LazyExports). A stand-in
    # cached during a scenario must not outlive it: other test modules compare the
    # real DownloadError against the cached one. monkeypatch.delitem(raising=False)
    # cannot undo a name that was first cached during the test, so restore by hand.
    from services.media import extractor

    namespace = vars(extractor)
    before = {name: namespace[name] for name in YT_DLP_EXPORTS if name in namespace}
    yield
    for name in YT_DLP_EXPORTS:
        namespace.pop(name, None)
    namespace.update(before)


def _forget_cached_yt_dlp(monkeypatch):
    from services.media import extractor

    for name in YT_DLP_EXPORTS:
        monkeypatch.delitem(vars(extractor), name, raising=False)


def _stand_ins(monkeypatch, tmp_path):
    """Offline stand-ins for every optional package; the gates still run for real."""
    import numpy as np

    from services.api import chunk_api
    from services.retrieval.chunk_store import ChunkStore
    from services.retrieval.retriever import ChunkRetriever

    class Communicate:
        def __init__(self, *_args, **_kwargs):
            pass

        async def stream(self):
            yield {"type": "audio", "data": b"audio"}

    class WhisperModel:
        def __init__(self, *_args, **_kwargs):
            pass

        def transcribe(self, _path, **_kwargs):
            return [types.SimpleNamespace(text=" hi ")], None

    class YoutubeDL:
        def __init__(self, *_args, **_kwargs):
            raise RuntimeError("offline stand-in")

    class DownloadError(Exception):
        pass

    class SentenceTransformer:
        def __init__(self, *_args, **_kwargs):
            pass

        def encode(self, texts, **_kwargs):
            return np.ones((len(texts), 2), dtype=np.float32)

    modules = {
        "edge_tts": types.SimpleNamespace(Communicate=Communicate),
        "faster_whisper": types.SimpleNamespace(WhisperModel=WhisperModel),
        "yt_dlp": types.SimpleNamespace(YoutubeDL=YoutubeDL),
        "yt_dlp.utils": types.SimpleNamespace(DownloadError=DownloadError, download_range_func=lambda *a: None),
        "sentence_transformers": types.SimpleNamespace(SentenceTransformer=SentenceTransformer),
        capabilities.AZURE_MODULE: types.ModuleType(capabilities.AZURE_MODULE),
    }
    for name, module in modules.items():
        monkeypatch.setitem(sys.modules, name, module)
    _forget_cached_yt_dlp(monkeypatch)
    monkeypatch.setattr(app_module, "_whisper", None)
    # The Azure SDK is a stand-in, so the recogniser call is too (after every gate).
    monkeypatch.setattr(app_module, "_assess", lambda *_a: {"ok": True, "recognized": "hello"})
    monkeypatch.setattr(chunk_api, "chunk_retriever", ChunkRetriever(ChunkStore(tmp_path / "chunks.json")))


def _absent(monkeypatch, tmp_path, name):
    capability = capabilities.BY_NAME[name]
    for module in capability.modules:
        monkeypatch.setitem(sys.modules, module, None)
    if capability.binaries:
        empty = tmp_path / "empty-path"
        empty.mkdir(exist_ok=True)
        monkeypatch.setenv("PATH", str(empty))
    _forget_cached_yt_dlp(monkeypatch)


SCENARIOS = ["real", "present", *[f"absent:{c.name}" for c in capabilities.CAPABILITIES]]


@pytest.fixture
def client_for(monkeypatch, tmp_path):
    def build(scenario, mode):
        app_module._cache.clear()
        monkeypatch.setattr(app_module, "TTS_CLOUD_LIMITER", SlidingWindowLimiter(1000))
        monkeypatch.setattr(app_module, "AZURE_KEY", "synthetic-test-key-0000")
        if scenario != "real":
            _stand_ins(monkeypatch, tmp_path)
        if scenario.startswith("absent:"):
            _absent(monkeypatch, tmp_path, scenario.split(":", 1)[1])
        _identity(monkeypatch, mode)
        return TestClient(app_module.app, raise_server_exceptions=False)
    yield build
    app_module._cache.clear()


def _expected_reason(name, mode):
    """Independent of the registry's own functions: find_spec, PATH and the mode."""
    capability = capabilities.BY_NAME[name]
    if mode == "cloud" and capability.profile_gate is not None:
        return capabilities.DISABLED_BY_PROFILE
    for module in capability.modules:
        if module in sys.modules:
            present = sys.modules[module] is not None
        else:
            try:
                present = importlib.util.find_spec(module) is not None
            except (ImportError, ValueError):
                present = False
        if not present:
            return capabilities.DEPENDENCY_MISSING
    if any(shutil.which(binary) is None for binary in capability.binaries):
        return capabilities.DEPENDENCY_MISSING
    return None  # the key is configured in every scenario


@pytest.mark.parametrize("mode", ["personal", "cloud"])
@pytest.mark.parametrize("scenario", SCENARIOS)
def test_report_and_routes_agree(client_for, scenario, mode):
    client = client_for(scenario, mode)
    response = client.get("/api/capabilities")
    assert response.status_code == 200
    report = response.json()["capabilities"]
    assert set(report) == set(capabilities.BY_NAME)

    # T-cap: the report matches what is installed.
    for name, entry in report.items():
        reason = _expected_reason(name, mode)
        assert entry == {
            "group": capabilities.BY_NAME[name].group,
            "state": "available" if reason is None else "unavailable",
            "reason": reason,
        }, (scenario, mode, name)
    if scenario.startswith("absent:"):
        absent = scenario.split(":", 1)[1]
        assert report[absent]["state"] == "unavailable"

    # T-503-contract, both directions.
    for route, subset, probe in PROBES:
        chain = _chain(route, subset)
        first = next((name for name in chain if report[name]["state"] == "unavailable"), None)
        if scenario == "real" and first is None:
            continue  # would do real work (model, network); covered by "present"
        reply = probe(client)
        where = (scenario, mode, route, subset, reply.status_code, reply.text[:300])
        if first is None:
            assert reply.status_code != 503, where
            continue
        assert reply.status_code == 503, where
        reason = report[first]["reason"]
        if reason == capabilities.DEPENDENCY_MISSING:
            module = capabilities.missing_dependency(first)
            assert reply.json() == {"detail": OptionalDependencyMissing(first, module).detail()}, where
        elif reason == capabilities.DISABLED_BY_PROFILE:
            assert reply.json()["detail"]["code"] in GATE_CODES, where
        else:
            assert reason == capabilities.NOT_CONFIGURED
            assert reply.json()["error"] == "not_configured", where


def test_unconfigured_azure_is_reported_and_answered_as_not_configured(client_for, monkeypatch):
    client = client_for("present", "personal")
    monkeypatch.setattr(app_module, "AZURE_KEY", None)
    entry = client.get("/api/capabilities").json()["capabilities"][capabilities.AZURE_ASSESSMENT]
    assert entry == {"group": "providers", "state": "unavailable", "reason": "not_configured"}
    reply = PROBES[2][2](client)
    assert reply.status_code == 503 and reply.json()["error"] == "not_configured"


def test_installed_groups_match_the_environment():
    # CORE-only job: every LOCAL AI / PROVIDERS capability is dependency_missing and
    # every CORE capability is available. Full job: none of them is missing.
    report = capabilities.report(capabilities.DeploymentMode.PERSONAL, {})["capabilities"]
    def installed(module):
        try:
            return importlib.util.find_spec(module) is not None
        except (ImportError, ValueError):
            return False
    present = [installed(module) for module in HEAVY_PACKAGES]
    for name, entry in report.items():
        group = capabilities.BY_NAME[name].group
        if group == capabilities.CORE:
            assert entry["state"] == "available", name
        elif group in OPTIONAL_GROUPS and not any(present):
            assert entry["reason"] == "dependency_missing", name
        elif group in OPTIONAL_GROUPS and all(present):
            assert entry["reason"] != "dependency_missing", name


# ---- the endpoint itself: identity rules and no leaks ----

@pytest.mark.parametrize(("failure", "status", "code"), [
    (None, 503, "cloud_identity_not_configured"),
    (RuntimeError, 503, "identity_verifier_unavailable"),
    (InvalidAuthentication, 401, "authentication_invalid"),
])
def test_capabilities_in_cloud_require_a_working_verifier(monkeypatch, failure, status, code):
    monkeypatch.setenv("LANGUAGE_AI_DEPLOYMENT_MODE", "cloud")
    monkeypatch.delenv("CLOUD_SESSION_DATABASE_URL", raising=False)
    monkeypatch.delenv("CLOUD_SESSION_ORIGIN", raising=False)
    if failure is None:
        monkeypatch.delattr(app_module.app.state, "identity_verifier", raising=False)
    else:
        def verifier(_request):
            raise failure("synthetic verifier failure")

        monkeypatch.setattr(app_module.app.state, "identity_verifier", verifier, raising=False)
    response = TestClient(app_module.app).get("/api/capabilities")
    assert response.status_code == status
    assert response.json()["detail"]["code"] == code
    assert "synthetic verifier failure" not in response.text
    assert "X-Authenticated-User" not in response.headers


def test_capabilities_in_cloud_require_an_authenticated_session(monkeypatch):
    monkeypatch.setenv("LANGUAGE_AI_DEPLOYMENT_MODE", "cloud")
    monkeypatch.setitem(app_module.app.dependency_overrides, get_trusted_identity_verifier,
                        lambda: (lambda _request: None))
    response = TestClient(app_module.app).get("/api/capabilities")
    assert response.status_code == 401
    assert response.json()["detail"]["code"] == "authentication_required"


@pytest.mark.parametrize("mode", ["personal", "cloud"])
def test_capabilities_report_is_a_whitelist_without_config_or_package_names(client_for, monkeypatch, mode):
    client = client_for("real", mode)
    monkeypatch.setattr(app_module, "AZURE_KEY", "synthetic-key-SECRET-1234")
    monkeypatch.setattr(app_module, "AZURE_REGION", "synthetic-region-zz")
    body = client.get("/api/capabilities")
    assert set(body.json()) == {"version", "deployment_mode", "capabilities"}
    assert body.json()["deployment_mode"] == mode
    for entry in body.json()["capabilities"].values():
        assert set(entry) == {"group", "state", "reason"}
        assert entry["reason"] in (None, *capabilities.REASONS)
    text = body.text
    for needle in ("SECRET", "1234", "synthetic-region", "yt_dlp", "sentence_transformers", "faster_whisper",
                   "edge_tts", "cognitiveservices", "bin/ffmpeg", "/", "\\\\"):
        assert needle not in text, needle


def test_capabilities_never_imports_an_optional_package():
    # find_spec imports the namespace parents of "azure.cognitiveservices.speech"
    # (empty namespace packages); the SDK itself and every heavy package stay unloaded.
    import json
    import os
    import subprocess
    from pathlib import Path

    backend = Path(app_module.__file__).parent
    code = (
        "import json, sys; sys.path.insert(0, '.'); from fastapi.testclient import TestClient; import app; "
        "r = TestClient(app.app).get('/api/capabilities'); assert r.status_code == 200, r.text; "
        "print(json.dumps(sorted(m for m in sys.modules if m.split('.')[0] in sys.argv[1:] "
        "or m == 'azure.cognitiveservices.speech')))"
    )
    heavy = ["torch", "sentence_transformers", "faster_whisper", "ctranslate2", "edge_tts", "aiohttp", "yt_dlp"]
    env = {key: value for key, value in os.environ.items() if not key.startswith("PYTHON")}
    env.update(AI_MODE="mock", LANGUAGE_AI_DEPLOYMENT_MODE="personal")
    completed = subprocess.run([sys.executable, "-I", "-c", code, *heavy], cwd=backend, env=env,
                               capture_output=True, text=True, timeout=120)
    assert completed.returncode == 0, completed.stderr[-3000:]
    assert json.loads(completed.stdout.strip().splitlines()[-1]) == []
