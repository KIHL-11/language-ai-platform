"""V2-R1: optional runtime dependencies (C5) and their 503 contract (C6).

These tests run in every environment (full install and CORE-only). An absent
package is simulated with ``sys.modules[name] = None``, which makes Python
raise the same ModuleNotFoundError a missing install raises.
"""
import os
import sys

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import app as app_module
from services.runtime import optional
from services.runtime.optional import OptionalDependencyMissing, available, require

ABSENT = "lap_v2_r1_definitely_absent_module"


def test_require_returns_the_imported_module():
    assert require("json", "test.capability") is sys.modules["json"]


def test_require_raises_stable_error_for_absent_module():
    with pytest.raises(OptionalDependencyMissing) as caught:
        require(ABSENT, "test.capability")
    error = caught.value
    assert isinstance(error, ImportError)  # existing `except ImportError` keeps working
    assert error.capability == "test.capability"
    assert error.module == ABSENT
    assert error.detail() == {
        "code": "dependency_missing",
        "capability": "test.capability",
        "message": "This feature is not installed on this server.",
    }


def test_require_treats_blocked_module_as_missing(monkeypatch):
    monkeypatch.setitem(sys.modules, ABSENT, None)
    with pytest.raises(OptionalDependencyMissing):
        require(ABSENT, "test.capability")


def test_require_does_not_hide_a_broken_install(monkeypatch, tmp_path):
    # A package that is installed but fails on one of ITS imports is a real
    # error, never reported as an optional feature that is not installed.
    package = tmp_path / "lap_v2_r1_broken_pkg"
    package.mkdir()
    (package / "__init__.py").write_text(f"import {ABSENT}\n", encoding="utf-8")
    monkeypatch.syspath_prepend(str(tmp_path))
    with pytest.raises(ModuleNotFoundError) as caught:
        require("lap_v2_r1_broken_pkg", "test.capability")
    assert not isinstance(caught.value, OptionalDependencyMissing)
    assert caught.value.name == ABSENT


def test_available_does_not_import(monkeypatch, tmp_path):
    (tmp_path / "lap_v2_r1_probe.py").write_text("raise RuntimeError('imported')\n", encoding="utf-8")
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.delitem(sys.modules, "lap_v2_r1_probe", raising=False)
    assert available("lap_v2_r1_probe") is True
    assert "lap_v2_r1_probe" not in sys.modules
    assert available(ABSENT) is False
    assert available(ABSENT + ".child") is False


def test_available_reports_blocked_and_loaded_modules(monkeypatch):
    assert available("json") is True
    monkeypatch.setitem(sys.modules, ABSENT, None)
    assert available(ABSENT) is False


def _client_with_route(raiser) -> TestClient:
    probe = FastAPI()
    probe.add_exception_handler(OptionalDependencyMissing, app_module.optional_dependency_missing)
    probe.add_api_route("/probe", raiser, methods=["GET"])
    return TestClient(probe)


@pytest.mark.parametrize("sync", [True, False])
def test_handler_maps_missing_dependency_to_stable_503(sync):
    if sync:
        def raiser():
            require(ABSENT, "test.capability")
    else:
        async def raiser():
            require(ABSENT, "test.capability")

    response = _client_with_route(raiser).get("/probe")

    assert response.status_code == 503
    assert response.json() == {"detail": optional.OptionalDependencyMissing("test.capability", ABSENT).detail()}
    assert ABSENT not in response.text  # names the capability, not the package


def test_app_registers_the_handler():
    assert app_module.app.exception_handlers[OptionalDependencyMissing] is app_module.optional_dependency_missing


# ---- T-503-contract: URL extraction and discovery without yt-dlp (C2-C4) ----

def _without_yt_dlp(monkeypatch):
    """Make yt-dlp absent for this test, in any environment."""
    from services.media import extractor

    for name in ("yt_dlp", "yt_dlp.utils"):
        monkeypatch.setitem(sys.modules, name, None)
    for name in ("YoutubeDL", "DownloadError", "download_range_func"):
        monkeypatch.delitem(vars(extractor), name, raising=False)


def _expected(capability):
    return {"detail": OptionalDependencyMissing(capability, "yt_dlp").detail()}


def test_extract_without_yt_dlp_returns_dependency_missing(monkeypatch):
    _without_yt_dlp(monkeypatch)
    response = TestClient(app_module.app).post("/api/extract", json={"url": "https://youtu.be/abc"})
    assert response.status_code == 503
    assert response.json() == _expected("media.url_extraction")


def test_lesson_from_url_without_yt_dlp_returns_dependency_missing(monkeypatch):
    _without_yt_dlp(monkeypatch)
    response = TestClient(app_module.app).post(
        "/api/lesson/from-url", json={"url": "https://youtu.be/abc", "source_language": "en"}
    )
    assert response.status_code == 503
    assert response.json() == _expected("media.url_extraction")


def test_media_discovery_without_yt_dlp_returns_dependency_missing(monkeypatch):
    _without_yt_dlp(monkeypatch)
    response = TestClient(app_module.app).post("/api/media/discover", json={"query": "Language lesson"})
    assert response.status_code == 503
    assert response.json() == _expected("media.discovery")


def test_subtitle_enrichment_without_yt_dlp_raises_dependency_missing(monkeypatch):
    from services.media.subtitle_enrichment import _default_ydl_factory, _is_download_error

    _without_yt_dlp(monkeypatch)
    with pytest.raises(OptionalDependencyMissing) as caught:
        _default_ydl_factory({})
    assert caught.value.capability == "media.subtitle_enrichment"
    assert _is_download_error(RuntimeError("x")) is False



# ---- T-503-contract: Edge TTS without edge-tts / aiohttp (C1) ----

def _without_edge_tts(monkeypatch):
    from services.tts import edge

    for name in edge.EXCEPTION_NAMES:
        getattr(edge, name)  # cache the current type so monkeypatch restores it afterwards
    for name in ("edge_tts", "edge_tts.exceptions", "aiohttp"):
        monkeypatch.setitem(sys.modules, name, None)
    for name in edge.EXCEPTION_NAMES:
        monkeypatch.delitem(vars(edge), name)
    return edge


def test_tts_without_edge_tts_returns_dependency_missing_and_caches_nothing(monkeypatch):
    _without_edge_tts(monkeypatch)
    app_module._cache.clear()
    response = TestClient(app_module.app).post("/api/tts", json={"text": "hello", "accent": "en-US"})
    assert response.status_code == 503
    assert response.json() == {"detail": OptionalDependencyMissing("tts.edge", "edge_tts").detail()}
    assert app_module._cache == {}


def test_voices_do_not_need_edge_tts(monkeypatch):
    _without_edge_tts(monkeypatch)
    response = TestClient(app_module.app).get("/api/voices")
    assert response.status_code == 200
    assert response.json() == app_module.VOICE_LIST


def test_upstream_exception_names_stay_on_app_without_the_packages(monkeypatch):
    edge = _without_edge_tts(monkeypatch)
    # The shapes the existing /api/tts error-mapping tests construct.
    rejected = app_module.ClientResponseError(None, (), status=403, message="m")
    assert rejected.status == 403
    assert isinstance(rejected, app_module.ClientError)
    assert issubclass(app_module.NoAudioReceived, app_module.EdgeTTSException)
    assert issubclass(app_module.WebSocketError, app_module.EdgeTTSException)
    # Resolving a later name must not replace a shared base already handed out.
    assert issubclass(app_module.NoAudioReceived, app_module.EdgeTTSException)
    assert issubclass(app_module.ClientResponseError, app_module.ClientError)
    assert app_module.NoAudioReceived is edge.NoAudioReceived
    with pytest.raises(AttributeError):
        app_module.not_an_edge_tts_name


def test_synthesize_collects_audio_and_word_marks(monkeypatch):
    # The logic moved from app.synth unchanged; a stand-in edge_tts module drives it.
    import asyncio
    import types

    from services.tts import edge

    captured = {}

    class Communicate:
        def __init__(self, text, voice, *, rate, boundary):
            captured.update(text=text, voice=voice, rate=rate, boundary=boundary)

        async def stream(self):
            yield {"type": "audio", "data": b"ab"}
            yield {"type": "WordBoundary", "offset": 5_000_000, "duration": 2_500_000, "text": "hi"}
            yield {"type": "SentenceBoundary", "offset": 0, "duration": 0, "text": "hi"}
            yield {"type": "audio", "data": b"c"}

    monkeypatch.setitem(sys.modules, "edge_tts", types.SimpleNamespace(Communicate=Communicate))
    audio, marks = asyncio.run(app_module.synth("hi", "en-US-AvaNeural", 1.2))

    assert audio == b"abc"
    assert marks == [{"t": 0.5, "d": 0.25, "w": "hi"}]
    assert captured == {"text": "hi", "voice": "en-US-AvaNeural", "rate": "+20%", "boundary": "WordBoundary"}


def test_cloud_tts_without_edge_tts_does_not_spend_the_rate_limit(monkeypatch):
    # Review #120 MINOR-1: a dependency_missing 503 must not consume TTS quota,
    # and an exhausted budget must never turn the stable 503 into a 429.
    from services.auth.identity import AuthenticatedPrincipal, get_trusted_identity_verifier
    from services.limits import SlidingWindowLimiter

    _without_edge_tts(monkeypatch)
    limiter = SlidingWindowLimiter(1)
    monkeypatch.setattr(app_module, "TTS_CLOUD_LIMITER", limiter)
    monkeypatch.setenv("LANGUAGE_AI_DEPLOYMENT_MODE", "cloud")
    principal = AuthenticatedPrincipal(
        user_id="owner-a", session_id="session-owner-a", authentication_method="synthetic-test"
    )
    monkeypatch.setitem(
        app_module.app.dependency_overrides, get_trusted_identity_verifier, lambda: (lambda _request: principal)
    )
    app_module._cache.clear()
    client = TestClient(app_module.app)
    for text in ("one", "two", "three"):
        response = client.post("/api/tts", json={"text": text})
        assert response.status_code == 503
        assert response.json() == {"detail": OptionalDependencyMissing("tts.edge", "edge_tts").detail()}
    assert limiter.check("owner-a") is None  # the whole budget is still available


def _block_parser_in_document_worker(monkeypatch, module):
    from services import document_worker

    code = (
        "import runpy, sys; sys.modules[%r] = None; "
        "runpy.run_module('services.document_worker', run_name='__main__')" % module
    )
    monkeypatch.setattr(document_worker, "_CHILD_ARGS", ("-E", "-s", "-c", code))


@pytest.mark.parametrize(
    ("name", "payload", "module", "capability"),
    [
        ("a.pdf", b"%PDF-1.4\n%%EOF\n", "pypdf", "document.pdf"),
        ("a.docx", b"PK\x05\x06" + b"\x00" * 18, "docx", "document.docx"),
    ],
)
def test_extract_doc_missing_parser_uses_the_same_503_contract(monkeypatch, name, payload, module, capability):
    # V2-04's DocumentDependencyMissing (parser import fails in the worker child)
    # answers with exactly the OptionalDependencyMissing body.
    from services.document_worker import DocumentDependencyMissing

    assert DocumentDependencyMissing(capability).detail() == OptionalDependencyMissing(capability, module).detail()
    _block_parser_in_document_worker(monkeypatch, module)
    response = TestClient(app_module.app).post(
        "/api/extract-doc", files={"doc": (name, payload, "application/octet-stream")}
    )
    assert response.status_code == 503
    assert response.json() == {"detail": OptionalDependencyMissing(capability, module).detail()}



# ---- T-503-contract: /api/transcribe without faster-whisper / ffmpeg (no mock of the failing step) ----

def _wav_upload():
    import io
    import wave

    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(1)
        handle.setframerate(8000)
        handle.writeframes(b"\x80" * 4000)
    return {"audio": ("a.wav", buffer.getvalue(), "audio/wav")}


def _without_ffmpeg(monkeypatch, tmp_path):
    """PATH lookup of ffmpeg really fails: PATH is an empty directory."""
    empty = tmp_path / "empty-path"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))


def _asr_slot_is_free():
    if not app_module.ASR_SLOT.try_acquire():
        return False
    app_module.ASR_SLOT.release()
    return True


def _temp_files():
    import glob
    import tempfile

    return set(glob.glob(os.path.join(tempfile.gettempdir(), "tmp*")))


def _fake_whisper_module(monkeypatch, model_class):
    import types

    monkeypatch.setitem(sys.modules, "faster_whisper", types.SimpleNamespace(WhisperModel=model_class))
    monkeypatch.setattr(app_module, "_whisper", None)


def test_transcribe_without_whisper_or_ffmpeg_returns_whisper_dependency_missing(monkeypatch, tmp_path):
    # Review #120 MINOR-3 / Wave 1 T2 (a): the capability is checked before ffmpeg runs.
    monkeypatch.setitem(sys.modules, "faster_whisper", None)
    monkeypatch.setattr(app_module, "_whisper", None)
    _without_ffmpeg(monkeypatch, tmp_path)

    response = TestClient(app_module.app).post("/api/transcribe", files=_wav_upload())

    assert response.status_code == 503
    assert response.json() == {
        "detail": OptionalDependencyMissing("transcription.local_whisper", "faster_whisper").detail()
    }
    assert _asr_slot_is_free()


def test_transcribe_without_ffmpeg_returns_ffmpeg_dependency_missing(monkeypatch, tmp_path):
    # (b) whisper present (stub), ffmpeg absent for real: stable 503, slot released, no temp files left.
    class NeverLoaded:
        def __init__(self, *_args, **_kwargs):
            raise AssertionError("the model must not load when the audio cannot be decoded")

    _fake_whisper_module(monkeypatch, NeverLoaded)
    _without_ffmpeg(monkeypatch, tmp_path)
    before = _temp_files()

    response = TestClient(app_module.app).post("/api/transcribe", files=_wav_upload())

    assert response.status_code == 503
    assert response.json() == {"detail": OptionalDependencyMissing("media.ffmpeg", "ffmpeg").detail()}
    assert _asr_slot_is_free()
    assert _temp_files() - before == set()


def test_transcribe_with_whisper_import_error_inside_the_package_is_500(monkeypatch):
    # (d) a broken dependency is a real failure, never "not installed": 500 asr_failed
    # as before, slot released, decoded WAV removed. ffmpeg is replaced by a stub
    # writer here (CI runners have none); the failure under test is the model.
    import subprocess as subprocess_module
    import wave

    class BrokenModel:
        def __init__(self, *_args, **_kwargs):
            raise RuntimeError("model file is corrupt")

    produced = []

    def fake_ffmpeg(command, **_kwargs):
        with wave.open(command[-1], "wb") as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(16000)
            handle.writeframes(b"\x00\x00" * 8000)
        produced.append(command[-1])
        return subprocess_module.CompletedProcess(command, 0, b"", b"")

    _fake_whisper_module(monkeypatch, BrokenModel)
    monkeypatch.setattr(app_module.subprocess, "run", fake_ffmpeg)

    response = TestClient(app_module.app).post("/api/transcribe", files=_wav_upload())

    assert response.status_code == 500
    assert response.json() == {"ok": False, "code": "asr_failed", "message": "本地识别失败。"}
    assert _asr_slot_is_free()
    assert produced and not os.path.exists(produced[0])


def test_transcribe_with_a_broken_whisper_package_is_500_not_dependency_missing(monkeypatch):
    # (d) the package exists but one of ITS imports fails: not reported as missing.
    import subprocess as subprocess_module
    import wave

    def fake_ffmpeg(command, **_kwargs):
        with wave.open(command[-1], "wb") as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(16000)
            handle.writeframes(b"\x00\x00" * 8000)
        return subprocess_module.CompletedProcess(command, 0, b"", b"")

    import importlib

    real_import_module = importlib.import_module

    def broken_import(name, *args):
        if name == "faster_whisper":
            raise ModuleNotFoundError("No module named 'ctranslate2'", name="ctranslate2")
        return real_import_module(name, *args)

    monkeypatch.delitem(sys.modules, "faster_whisper", raising=False)
    monkeypatch.setattr(app_module, "_whisper", None)
    monkeypatch.setattr(app_module, "available", lambda module: True)  # the package "is installed"
    monkeypatch.setattr(optional.importlib, "import_module", broken_import)
    monkeypatch.setattr(app_module.subprocess, "run", fake_ffmpeg)

    response = TestClient(app_module.app).post("/api/transcribe", files=_wav_upload())

    assert response.status_code == 500
    assert response.json()["code"] == "asr_failed"
    assert _asr_slot_is_free()


def test_transcribe_with_full_whisper_stub_keeps_the_existing_success_path(monkeypatch):
    # (c) dependencies present: unchanged 200 {"ok": True, "text": ...}.
    import subprocess as subprocess_module
    import types
    import wave

    class Model:
        def __init__(self, *_args, **_kwargs):
            pass

        def transcribe(self, _path, **_kwargs):
            return [types.SimpleNamespace(text=" hello ")], None

    def fake_ffmpeg(command, **_kwargs):
        with wave.open(command[-1], "wb") as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(16000)
            handle.writeframes(b"\x00\x00" * 8000)
        return subprocess_module.CompletedProcess(command, 0, b"", b"")

    _fake_whisper_module(monkeypatch, Model)
    monkeypatch.setattr(app_module.subprocess, "run", fake_ffmpeg)

    response = TestClient(app_module.app).post("/api/transcribe", files=_wav_upload())

    assert response.status_code == 200
    assert response.json() == {"ok": True, "text": "hello"}
    assert _asr_slot_is_free()
