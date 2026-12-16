"""V2-05 / C7: optional-dependency degradation for semantic retrieval and Azure
assessment, and the /api/assess no-leak contract.

These run in every environment (full install and CORE-only). An absent Python
package is simulated with ``sys.modules[name] = None`` (the same
ModuleNotFoundError a missing install raises); an absent ffmpeg is a real PATH
lookup failure (PATH points at an empty directory). Neither the failing import
nor the failing PATH lookup is mocked away.
"""
import io
import os
import subprocess
import sys
import types
import wave
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

import app as app_module
from services.api import chunk_api
from services.retrieval.chunk_store import ChunkStore
from services.retrieval.retriever import ChunkRetriever
from services.runtime.optional import OptionalDependencyMissing
from services.schemas.retrieval import StoredChunk

AZURE_MODULE = "azure.cognitiveservices.speech"
SECRET_PATH = "/srv/lap-secret/tmpQ9x8y7.webm"
SECRET_TEXT = "internal-detail-7f3a"


def _client():
    # Unhandled exceptions become the 500 a real server sends, so a regression
    # shows up as a status assertion instead of an exception in the test client.
    return TestClient(app_module.app, raise_server_exceptions=False)


def _dependency_missing(capability, module):
    return {"detail": OptionalDependencyMissing(capability, module).detail()}


# ---- retrieval.semantic: /api/chunks/search without sentence-transformers ----

def _store_with_one_chunk(tmp_path):
    store = ChunkStore(tmp_path / "chunk_bank.json")
    store.add_chunks([
        StoredChunk(
            id="chunk-1", user_id="legacy", text="Let's meet tomorrow.", meaning="",
            source_language="en", source_lesson_id="lesson-1", source_sentence_id=1,
            source_stage="lesson", created_at=datetime.now(timezone.utc),
        )
    ])
    return store


def _search(client):
    return client.post("/api/chunks/search", json={"query": "meet", "source_language": "en", "top_k": 5})


@pytest.mark.parametrize("stored", [True, False], ids=["with-chunks", "empty-store"])
def test_chunk_search_without_sentence_transformers_is_dependency_missing(monkeypatch, tmp_path, stored):
    # Before V2-05 this was RuntimeError -> 500 (and 200 [] on an empty store,
    # which disagrees with a capability reported as unavailable).
    monkeypatch.setitem(sys.modules, "sentence_transformers", None)
    store = _store_with_one_chunk(tmp_path) if stored else ChunkStore(tmp_path / "empty.json")
    monkeypatch.setattr(chunk_api, "chunk_retriever", ChunkRetriever(store))

    response = _search(_client())

    assert response.status_code == 503
    assert response.json() == _dependency_missing("retrieval.semantic", "sentence_transformers")
    assert "sentence" not in response.text  # names the capability, not the package


def test_chunk_search_with_sentence_transformers_present_keeps_ranking(monkeypatch, tmp_path):
    # Dependency present (stand-in module): unchanged 200 with the stored chunk.
    import numpy as np

    class SentenceTransformer:
        def __init__(self, name, device):
            assert device == "cpu"

        def encode(self, texts, **_kwargs):
            return np.ones((len(texts), 3), dtype=np.float32)

    monkeypatch.setitem(sys.modules, "sentence_transformers",
                        types.SimpleNamespace(SentenceTransformer=SentenceTransformer))
    monkeypatch.setattr(chunk_api, "chunk_retriever", ChunkRetriever(_store_with_one_chunk(tmp_path)))

    response = _search(_client())

    assert response.status_code == 200
    assert [item["id"] for item in response.json()["results"]] == ["chunk-1"]


def test_custom_embedder_does_not_need_sentence_transformers(monkeypatch, tmp_path):
    # A replaced embedder brings its own dependencies (existing tests rely on this).
    import numpy as np

    class FakeEmbedder:
        def embed(self, texts):
            return np.ones((len(texts), 2), dtype=np.float32)

    monkeypatch.setitem(sys.modules, "sentence_transformers", None)
    monkeypatch.setattr(chunk_api, "chunk_retriever",
                        ChunkRetriever(_store_with_one_chunk(tmp_path), FakeEmbedder()))

    assert _search(_client()).status_code == 200


def test_embedder_broken_install_is_not_reported_as_missing(monkeypatch):
    # The package is there but one of ITS imports fails: a real error, not a 503.
    import importlib

    from services.retrieval.embedder import Embedder
    from services.runtime import optional

    real = importlib.import_module

    def broken(name, *args):
        if name == "sentence_transformers":
            raise ModuleNotFoundError("No module named 'torch'", name="torch")
        return real(name, *args)

    monkeypatch.delitem(sys.modules, "sentence_transformers", raising=False)
    monkeypatch.setattr(optional.importlib, "import_module", broken)
    with pytest.raises(ModuleNotFoundError) as caught:
        Embedder()._get_model()
    assert not isinstance(caught.value, OptionalDependencyMissing)


# ---- pronunciation.azure: /api/assess without the Azure SDK, without ffmpeg ----

def _wav_bytes():
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(16000)
        handle.writeframes(b"\x00\x00" * 1600)
    return buffer.getvalue()


def _assess(client, filename="a.wav"):
    return client.post(
        "/api/assess",
        files={"audio": (filename, _wav_bytes(), "audio/wav")},
        data={"reference_text": "hello", "accent": "en-US"},
    )


def _configured(monkeypatch):
    monkeypatch.setattr(app_module, "AZURE_KEY", "synthetic-test-key-0000")


def _without_azure(monkeypatch):
    monkeypatch.setitem(sys.modules, AZURE_MODULE, None)


def _with_stand_in_azure(monkeypatch):
    # "Installed": a stand-in module object (no real SDK, no network).
    monkeypatch.setitem(sys.modules, AZURE_MODULE, types.ModuleType(AZURE_MODULE))


def _without_ffmpeg(monkeypatch, tmp_path):
    empty = tmp_path / "empty-path"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))


def _no_transcode(*_args, **_kwargs):
    raise AssertionError("ffmpeg must not run when the assessment cannot happen")


def test_assess_without_azure_sdk_is_dependency_missing_before_any_transcode(monkeypatch):
    # Before V2-05: ffmpeg ran, then `import azure...` failed inside the generic
    # handler -> 500 with the ImportError text.
    _configured(monkeypatch)
    _without_azure(monkeypatch)
    monkeypatch.setattr(app_module, "_to_wav16k", _no_transcode)

    response = _assess(_client())

    assert response.status_code == 503
    assert response.json() == _dependency_missing("pronunciation.azure", AZURE_MODULE)
    assert "azure" not in response.text.lower().replace("pronunciation.azure", "")


def test_assess_without_azure_sdk_and_without_key_reports_dependency_missing(monkeypatch):
    # Installing the package is the first thing the operator has to do.
    monkeypatch.setattr(app_module, "AZURE_KEY", None)
    _without_azure(monkeypatch)
    response = _assess(_client())
    assert response.status_code == 503
    assert response.json() == _dependency_missing("pronunciation.azure", AZURE_MODULE)


def test_assess_not_configured_contract_is_unchanged(monkeypatch):
    monkeypatch.setattr(app_module, "AZURE_KEY", None)
    _with_stand_in_azure(monkeypatch)
    response = _assess(_client())
    assert response.status_code == 503
    assert response.json()["error"] == "not_configured"


def test_assess_without_ffmpeg_is_dependency_missing(monkeypatch, tmp_path):
    # Before V2-05: FileNotFoundError -> 500 "[Errno 2] No such file or directory: 'ffmpeg'".
    _configured(monkeypatch)
    _with_stand_in_azure(monkeypatch)
    _without_ffmpeg(monkeypatch, tmp_path)

    response = _assess(_client())

    assert response.status_code == 503
    assert response.json() == _dependency_missing("media.ffmpeg", "ffmpeg")
    assert "Errno" not in response.text


def test_assess_cloud_provider_gate_still_comes_first(monkeypatch):
    # Provider safety gate: in cloud mode the route stays closed whatever is installed.
    from services.auth.identity import AuthenticatedPrincipal, get_trusted_identity_verifier

    _without_azure(monkeypatch)
    monkeypatch.setenv("LANGUAGE_AI_DEPLOYMENT_MODE", "cloud")
    principal = AuthenticatedPrincipal(user_id="owner-a", session_id="s-a", authentication_method="synthetic-test")
    monkeypatch.setitem(app_module.app.dependency_overrides, get_trusted_identity_verifier,
                        lambda: (lambda _request: principal))
    response = _assess(_client())
    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "cloud_provider_controls_not_configured"


# ---- /api/assess no-leak: stable codes, details only in server logs ----

def _leaks(text):
    lowered = text.lower()
    return [needle for needle in (SECRET_PATH, SECRET_TEXT, "/tmp", "traceback", "errno", "ffmpeg version")
            if needle.lower() in lowered]


@pytest.mark.parametrize("mode", ["personal"])
def test_assess_internal_failure_does_not_leak_exception_text(monkeypatch, caplog, mode):
    _configured(monkeypatch)
    _with_stand_in_azure(monkeypatch)
    monkeypatch.setattr(app_module, "_to_wav16k", lambda *_a, **_k: SECRET_PATH)

    def explode(*_args):
        raise RuntimeError(f"recognizer crashed reading {SECRET_PATH}: {SECRET_TEXT}")

    monkeypatch.setattr(app_module, "_assess", explode)
    caplog.set_level("ERROR")

    response = _assess(_client())

    assert response.status_code == 500
    assert response.json() == {"ok": False, "error": "assess", "message": "发音评测失败，请稍后重试。"}
    assert _leaks(response.text) == []
    assert SECRET_TEXT in caplog.text  # the detail is kept server-side


def test_assess_transcode_failure_does_not_echo_ffmpeg_stderr(monkeypatch, caplog):
    # Before V2-05 the last 300 bytes of ffmpeg's stderr (temp paths, build info) went to the client.
    _configured(monkeypatch)
    _with_stand_in_azure(monkeypatch)
    stderr = (f"ffmpeg version 6.1 Copyright (c)\n{SECRET_PATH}: Invalid data found "
              f"when processing input {SECRET_TEXT}\n").encode()

    def failing_ffmpeg(command, **_kwargs):
        raise subprocess.CalledProcessError(1, command, output=b"", stderr=stderr)

    monkeypatch.setattr(app_module.subprocess, "run", failing_ffmpeg)
    caplog.set_level("WARNING")

    response = _assess(_client(), filename="a.webm")

    assert response.status_code == 400
    assert response.json() == {"ok": False, "error": "transcode", "message": "音频转码失败。"}
    assert _leaks(response.text) == []
    assert SECRET_TEXT in caplog.text


def test_assess_failures_clean_up_the_decoded_wav(monkeypatch, tmp_path):
    _configured(monkeypatch)
    _with_stand_in_azure(monkeypatch)
    wav = tmp_path / "decoded.wav"

    def fake_transcode(*_args, **_kwargs):
        wav.write_bytes(b"RIFF")
        return str(wav)

    def explode(*_args):
        raise RuntimeError(SECRET_TEXT)

    monkeypatch.setattr(app_module, "_to_wav16k", fake_transcode)
    monkeypatch.setattr(app_module, "_assess", explode)

    assert _assess(_client()).status_code == 500
    assert not wav.exists()


def test_assess_success_path_is_unchanged(monkeypatch, tmp_path):
    _configured(monkeypatch)
    _with_stand_in_azure(monkeypatch)
    wav = tmp_path / "decoded.wav"
    seen = {}

    def fake_transcode(raw, suffix, *_rest):
        seen["suffix"] = suffix
        wav.write_bytes(raw)
        return str(wav)

    def fake_assess(path, reference_text, language):
        seen.update(path=path, reference_text=reference_text, language=language)
        return {"ok": True, "recognized": "hello", "scores": {}, "words": []}

    monkeypatch.setattr(app_module, "_to_wav16k", fake_transcode)
    monkeypatch.setattr(app_module, "_assess", fake_assess)

    response = _assess(_client())

    assert response.status_code == 200
    assert response.json() == {"ok": True, "recognized": "hello", "scores": {}, "words": []}
    assert seen == {"suffix": ".wav", "path": str(wav), "reference_text": "hello", "language": "en-US"}
    assert not wav.exists()


def test_assess_body_limit_still_applies(monkeypatch):
    # SEC-01: the body-size middleware answers 413 before the route (and before any gate).
    _without_azure(monkeypatch)
    limit = app_module.RESOURCE_LIMITS.transcribe_max_bytes
    response = _client().post(
        "/api/assess",
        files={"audio": ("a.wav", b"\x00" * (limit + app_module._MULTIPART + 1), "audio/wav")},
        data={"reference_text": "hello"},
    )
    assert response.status_code == 413
