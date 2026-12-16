"""SEC-01..SEC-04: input and compute resource limits (V2-04).

Every input here is synthetic and generated in memory: tiny WAV headers, a
DOCX whose central directory declares a large uncompressed size, blank-page
PDFs. No network, no real ASR model, no real TTS endpoint.
"""
from __future__ import annotations

import io
import subprocess
import sys
import threading
import time
import wave
import zipfile

import pytest
from fastapi.testclient import TestClient

import app as app_module
from services.auth.identity import (
    AuthenticatedPrincipal,
    get_request_identity,
    get_trusted_identity_verifier,
)

MIB = 1024 * 1024
client = TestClient(app_module.app)


@pytest.fixture(autouse=True)
def clean_identity(monkeypatch):
    app_module.app.dependency_overrides.pop(get_request_identity, None)
    app_module.app.dependency_overrides.pop(get_trusted_identity_verifier, None)
    monkeypatch.delenv("LANGUAGE_AI_DEPLOYMENT_MODE", raising=False)
    app_module._cache.clear()
    yield
    app_module.app.dependency_overrides.pop(get_trusted_identity_verifier, None)
    app_module._cache.clear()


def _principal(user_id: str) -> AuthenticatedPrincipal:
    return AuthenticatedPrincipal(
        user_id=user_id,
        session_id=f"session-{user_id}",
        authentication_method="synthetic-test",
    )


def _use_mode(monkeypatch, mode: str, user_id: str = "owner-a") -> None:
    """personal: no identity; cloud: a trusted verifier for one synthetic user."""
    if mode == "cloud":
        monkeypatch.setenv("LANGUAGE_AI_DEPLOYMENT_MODE", "cloud")
        principal = _principal(user_id)
        app_module.app.dependency_overrides[get_trusted_identity_verifier] = (
            lambda: (lambda _request: principal)
        )
    else:
        monkeypatch.setenv("LANGUAGE_AI_DEPLOYMENT_MODE", "personal")


MODES = pytest.mark.parametrize("mode", ["personal", "cloud"])


def _wav_bytes(seconds: float, rate: int = 8000) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(1)
        handle.setframerate(rate)
        handle.writeframes(b"\x80" * int(seconds * rate))
    return buffer.getvalue()


def _fake_ffmpeg(monkeypatch, seconds: float, calls: list | None = None):
    """Replace ffmpeg: write a 16 kHz mono WAV of ``seconds`` to the output path.

    Honors ``-t`` exactly like ffmpeg does, so a capped transcode stays capped.
    """

    def run(command, **kwargs):
        if calls is not None:
            calls.append(list(command))
        duration = seconds
        if "-t" in command:
            duration = min(duration, float(command[command.index("-t") + 1]))
        with wave.open(command[-1], "wb") as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(16000)
            handle.writeframes(b"\x00\x00" * int(duration * 16000))
        return subprocess.CompletedProcess(command, 0, b"", b"")

    monkeypatch.setattr(app_module.subprocess, "run", run)


def _no_whisper(monkeypatch, text: str = "hello"):
    monkeypatch.setattr(app_module, "_transcribe_text", lambda _path: text)


# ----------------------------------------------------------------- SEC-01 ---


@MODES
def test_transcribe_rejects_upload_over_25_mib(monkeypatch, mode):
    _use_mode(monkeypatch, mode)
    _fake_ffmpeg(monkeypatch, 1)
    _no_whisper(monkeypatch)
    payload = b"\0" * (25 * MIB + 1)

    response = client.post(
        "/api/transcribe", files={"audio": ("big.wav", payload, "audio/wav")}
    )

    assert response.status_code == 413
    assert response.json()["detail"]["code"] == "upload_too_large"


@MODES
def test_transcribe_rejects_audio_longer_than_10_minutes(monkeypatch, mode):
    _use_mode(monkeypatch, mode)
    calls: list = []
    _fake_ffmpeg(monkeypatch, 601, calls)
    transcribed = []
    monkeypatch.setattr(
        app_module, "_transcribe_text", lambda path: transcribed.append(path) or "x"
    )

    response = client.post(
        "/api/transcribe",
        files={"audio": ("long.wav", _wav_bytes(0.5), "audio/wav")},
    )

    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "audio_too_long"
    assert transcribed == []  # the model never sees over-long audio


@MODES
def test_transcribe_accepts_short_audio(monkeypatch, mode):
    _use_mode(monkeypatch, mode)
    _fake_ffmpeg(monkeypatch, 3)
    _no_whisper(monkeypatch, "short answer")

    response = client.post(
        "/api/transcribe", files={"audio": ("a.wav", _wav_bytes(0.5), "audio/wav")}
    )

    assert response.status_code == 200
    assert response.json() == {"ok": True, "text": "short answer"}


@MODES
def test_second_concurrent_transcription_is_rejected_with_retry_after(
    monkeypatch, mode
):
    _use_mode(monkeypatch, mode)
    _fake_ffmpeg(monkeypatch, 1)
    entered = threading.Event()
    release = threading.Event()

    def blocking_transcribe(_path):
        entered.set()
        release.wait(10)
        return "first"

    monkeypatch.setattr(app_module, "_transcribe_text", blocking_transcribe)
    results: dict = {}

    def post(name):
        results[name] = client.post(
            "/api/transcribe",
            files={"audio": ("a.wav", _wav_bytes(0.2), "audio/wav")},
        )

    first = threading.Thread(target=post, args=("first",))
    first.start()
    try:
        assert entered.wait(10)
        second = threading.Thread(target=post, args=("second",))
        second.start()
        second.join(5)
        second_finished_while_busy = not second.is_alive()
    finally:
        release.set()
        first.join(10)
    second.join(10)

    assert second_finished_while_busy
    assert results["first"].status_code == 200
    assert results["second"].status_code == 429
    assert results["second"].json()["detail"]["code"] == "asr_busy"
    assert int(results["second"].headers["retry-after"]) > 0


@pytest.mark.local_ai  # V2-R1: the built-in recogniser's capability is checked before ffmpeg
@MODES
def test_transcribe_failures_do_not_leak_paths_or_exception_text(monkeypatch, mode):
    _use_mode(monkeypatch, mode)

    def failing_ffmpeg(command, **kwargs):
        raise subprocess.CalledProcessError(
            1, command, stderr=b"/tmp/secret-input-path.webm: Invalid data"
        )

    monkeypatch.setattr(app_module.subprocess, "run", failing_ffmpeg)
    response = client.post(
        "/api/transcribe", files={"audio": ("a.webm", b"junk", "audio/webm")}
    )
    assert response.status_code == 400
    assert "secret" not in response.text and "/tmp" not in response.text

    _fake_ffmpeg(monkeypatch, 1)

    def broken_model(_path):
        raise RuntimeError("/srv/secret/model/path exploded")

    monkeypatch.setattr(app_module, "_transcribe_text", broken_model)
    response = client.post(
        "/api/transcribe", files={"audio": ("a.wav", _wav_bytes(0.2), "audio/wav")}
    )
    assert response.status_code == 500
    assert "secret" not in response.text and "/srv" not in response.text


# ----------------------------------------------------------------- SEC-02 ---


def _docx_bytes(text: str = "Hello limits.", extra_entry_bytes: int = 0) -> bytes:
    import docx

    document = docx.Document()
    document.add_paragraph(text)
    buffer = io.BytesIO()
    document.save(buffer)
    if not extra_entry_bytes:
        return buffer.getvalue()
    # Re-pack with one highly compressible entry: small on the wire, large
    # declared uncompressed size in the central directory (zip-bomb shape).
    source = zipfile.ZipFile(io.BytesIO(buffer.getvalue()))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as target:
        for item in source.infolist():
            target.writestr(item, source.read(item.filename))
        target.writestr("word/media/padding.bin", b"\0" * extra_entry_bytes)
    return out.getvalue()


def _pdf_bytes(pages: int, text: str | None = None) -> bytes:
    from pypdf import PdfWriter

    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=72, height=72)
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


@MODES
def test_extract_doc_rejects_upload_over_10_mib(monkeypatch, mode):
    _use_mode(monkeypatch, mode)
    response = client.post(
        "/api/extract-doc",
        files={"doc": ("big.pdf", b"%PDF-1.4\n" + b"\0" * (10 * MIB), "application/pdf")},
    )
    assert response.status_code == 413
    assert response.json()["detail"]["code"] == "upload_too_large"


@MODES
def test_extract_doc_rejects_docx_zip_bomb_before_parsing(monkeypatch, mode):
    _use_mode(monkeypatch, mode)
    bomb = _docx_bytes(extra_entry_bytes=51 * MIB)
    assert len(bomb) < 1 * MIB  # tiny on the wire

    response = client.post(
        "/api/extract-doc",
        files={"doc": ("bomb.docx", bomb, "application/octet-stream")},
    )

    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "document_too_large"


@MODES
def test_extract_doc_rejects_pdf_with_too_many_pages(monkeypatch, mode):
    _use_mode(monkeypatch, mode)
    response = client.post(
        "/api/extract-doc",
        files={"doc": ("many.pdf", _pdf_bytes(201), "application/pdf")},
    )
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "document_too_many_pages"


@MODES
def test_extract_doc_still_extracts_small_docx(monkeypatch, mode):
    _use_mode(monkeypatch, mode)
    response = client.post(
        "/api/extract-doc",
        files={"doc": ("ok.docx", _docx_bytes("Hello limits."), "application/octet-stream")},
    )
    assert response.status_code == 200
    assert response.json()["text"] == "Hello limits."


@MODES
def test_extract_doc_corrupt_file_returns_stable_code_without_details(
    monkeypatch, mode
):
    _use_mode(monkeypatch, mode)
    for name in ("broken.pdf", "broken.docx"):
        response = client.post(
            "/api/extract-doc",
            files={"doc": (name, b"this is not a document", "application/octet-stream")},
        )
        assert response.status_code == 422, name
        body = response.json()
        assert body["detail"]["code"] == "document_unreadable"
        assert "Error" not in response.text and "/" not in body["detail"]["message"]


# ----------------------------------------------------------------- SEC-03 ---


@MODES
def test_tts_rejects_text_over_2000_chars(monkeypatch, mode):
    _use_mode(monkeypatch, mode)
    calls = []

    async def fake_synth(text, voice, rate):
        calls.append(text)
        return b"audio", []

    monkeypatch.setattr(app_module, "synth", fake_synth)
    response = client.post("/api/tts", json={"text": "a" * 2001})
    assert response.status_code == 422
    assert calls == []
    assert client.post("/api/tts", json={"text": "a" * 2000}).status_code == 200


# ----------------------------------------------------------------- SEC-04 ---


def test_segment_rejects_text_over_2000_chars():
    assert client.post("/api/segment", json={"text": "a" * 2001}).status_code == 422
    assert client.post(
        "/api/segment", json={"text": "ab", "answer": "a" * 2001}
    ).status_code == 422
    assert client.post("/api/segment", json={"text": "longday", "answer": "long day"}).json() == {
        "words": ["long", "day"]
    }


def test_ipa_rejects_word_over_64_chars():
    assert client.get("/api/ipa", params={"word": "a" * 65}).status_code == 422
    assert client.get("/api/ipa", params={"word": "a" * 64}).status_code == 200


# ------------------------------------------- body guard ahead of identity ---


def test_unauthenticated_oversize_upload_is_refused_before_body_is_read(monkeypatch):
    # Cloud mode with no verifier: identity would fail closed (503), but
    # FastAPI parses multipart bodies before dependencies, so the size guard
    # must answer first from the declared Content-Length.
    monkeypatch.setenv("LANGUAGE_AI_DEPLOYMENT_MODE", "cloud")
    response = client.post(
        "/api/transcribe",
        files={"audio": ("big.wav", b"\0" * (26 * MIB), "audio/wav")},
    )
    assert response.status_code == 413
    assert response.json()["detail"]["code"] == "upload_too_large"


@pytest.mark.parametrize("path", ["/api/transcribe", "/api/extract-doc"])
def test_chunked_body_without_length_is_cut_off_at_the_cap(monkeypatch, path):
    _use_mode(monkeypatch, "cloud")
    _fake_ffmpeg(monkeypatch, 1)
    _no_whisper(monkeypatch)
    sent = 0
    boundary = "limitboundary"
    field = "audio" if path == "/api/transcribe" else "doc"

    def body():
        nonlocal sent
        yield (
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"{field}\"; "
            f"filename=\"x.pdf\"\r\nContent-Type: application/octet-stream\r\n\r\n"
        ).encode()
        for _ in range(40):  # up to 40 MiB if nothing stops it
            sent += 1
            yield b"\0" * MIB
        yield f"\r\n--{boundary}--\r\n".encode()

    response = client.post(
        path,
        content=body(),
        headers={"content-type": f"multipart/form-data; boundary={boundary}"},
    )
    assert response.status_code == 413
    assert response.json()["detail"]["code"] == "upload_too_large"


def test_body_guard_stops_reading_at_first_chunk_over_cap():
    import asyncio

    from fastapi import HTTPException

    from services.limits import BodySizeLimitMiddleware

    pulled = 0
    inner_called = []

    async def endless_receive():
        nonlocal pulled
        pulled += 1
        return {"type": "http.request", "body": b"\0" * 10, "more_body": True}

    async def reads_forever(scope, receive, send):
        inner_called.append(True)
        while True:
            await receive()

    sent: list = []

    async def send(message):
        sent.append(message)

    guard = BodySizeLimitMiddleware(reads_forever, {"/x": 25})
    with pytest.raises(HTTPException) as raised:
        asyncio.run(guard({"type": "http", "path": "/x", "headers": []}, endless_receive, send))
    assert raised.value.status_code == 413
    assert pulled == 3  # 30 bytes > 25: nothing read past the first byte over

    inner_called.clear()
    asyncio.run(guard(
        {"type": "http", "path": "/x", "headers": [(b"content-length", b"26")]},
        endless_receive, send,
    ))
    assert inner_called == [] and sent[0]["status"] == 413


def test_json_body_guard_rejects_oversize_tts_and_segment_bodies():
    for path in ("/api/tts", "/api/segment"):
        response = client.post(
            path,
            content=b'{"text": "' + b"a" * (70 * 1024) + b'"}',
            headers={"content-type": "application/json"},
        )
        assert response.status_code == 413, path


# --------------------------------------------- runtime-configured limits ---


def test_handlers_use_configured_limits(monkeypatch):
    from dataclasses import replace

    _use_mode(monkeypatch, "cloud")
    monkeypatch.setattr(
        app_module,
        "RESOURCE_LIMITS",
        replace(app_module.RESOURCE_LIMITS, transcribe_max_bytes=1024,
                transcribe_max_seconds=2, extract_doc_max_bytes=2048, pdf_max_pages=3),
    )
    calls: list = []
    _fake_ffmpeg(monkeypatch, 5, calls)
    _no_whisper(monkeypatch)

    assert client.post(
        "/api/transcribe", files={"audio": ("a.wav", b"\0" * 1025, "audio/wav")}
    ).status_code == 413
    response = client.post(
        "/api/transcribe", files={"audio": ("a.wav", b"\0" * 1024, "audio/wav")}
    )
    assert response.status_code == 422
    assert calls[-1][calls[-1].index("-t") + 1] == "3"  # decode capped at limit + 1 s
    assert client.post(
        "/api/extract-doc", files={"doc": ("a.pdf", b"\0" * 2049, "application/pdf")}
    ).status_code == 413
    assert client.post(
        "/api/extract-doc", files={"doc": ("a.pdf", _pdf_bytes(4), "application/pdf")}
    ).json()["detail"]["code"] == "document_too_many_pages"


def test_asr_slot_is_released_after_failures(monkeypatch):
    _use_mode(monkeypatch, "personal")
    _fake_ffmpeg(monkeypatch, 601)
    _no_whisper(monkeypatch)
    for _ in range(3):  # over-long audio raises inside the slot
        assert client.post(
            "/api/transcribe", files={"audio": ("a.wav", b"x", "audio/wav")}
        ).status_code == 422
    _fake_ffmpeg(monkeypatch, 1)
    assert client.post(
        "/api/transcribe", files={"audio": ("a.wav", b"x", "audio/wav")}
    ).status_code == 200


# ------------------------------------------------- SEC-03 cloud rate limit --


def _fresh_tts_limiter(monkeypatch, limit: int):
    from services.limits import SlidingWindowLimiter

    monkeypatch.setattr(app_module, "TTS_CLOUD_LIMITER", SlidingWindowLimiter(limit))


def _count_synth(monkeypatch) -> list:
    calls: list = []

    async def fake_synth(text, voice, rate):
        calls.append(text)
        return b"audio", []

    monkeypatch.setattr(app_module, "synth", fake_synth)
    return calls


def test_cloud_tts_rate_limit_is_per_identity(monkeypatch):
    _fresh_tts_limiter(monkeypatch, 2)
    calls = _count_synth(monkeypatch)

    _use_mode(monkeypatch, "cloud", "owner-a")
    assert client.post("/api/tts", json={"text": "one"}).status_code == 200
    assert client.post("/api/tts", json={"text": "two"}).status_code == 200
    # A cache hit costs no upstream call and is not counted.
    assert client.post("/api/tts", json={"text": "one"}).status_code == 200
    limited = client.post("/api/tts", json={"text": "three"})
    assert limited.status_code == 429
    assert limited.json()["detail"]["code"] == "tts_rate_limited"
    assert int(limited.headers["retry-after"]) > 0

    _use_mode(monkeypatch, "cloud", "owner-b")  # the other tenant is unaffected
    assert client.post("/api/tts", json={"text": "three"}).status_code == 200
    assert calls == ["one", "two", "three"]


def test_personal_tts_has_no_rate_limit(monkeypatch):
    _fresh_tts_limiter(monkeypatch, 1)
    _count_synth(monkeypatch)
    _use_mode(monkeypatch, "personal")
    for index in range(5):
        assert client.post("/api/tts", json={"text": f"w{index}"}).status_code == 200


def test_sliding_window_expires_and_bounds_keys():
    from services.limits import SlidingWindowLimiter

    now = [0.0]
    limiter = SlidingWindowLimiter(1, window_seconds=60, max_keys=2, clock=lambda: now[0])
    assert limiter.check("a") is None
    assert limiter.check("a") == 61
    now[0] = 59.5
    assert limiter.check("a") == 1
    now[0] = 60.0
    assert limiter.check("a") is None
    limiter.check("b")
    limiter.check("c")
    assert len(limiter._hits) == 2 and "a" not in limiter._hits


# --------------------------------------------------- startup validation ----


def test_limits_defaults_and_env_overrides():
    from services.limits import ResourceLimits, load_resource_limits

    assert load_resource_limits({}) == ResourceLimits()
    defaults = ResourceLimits()
    assert (defaults.transcribe_max_bytes, defaults.transcribe_max_seconds) == (25 * MIB, 600)
    assert defaults.asr_concurrency == 1
    assert (defaults.extract_doc_max_bytes, defaults.pdf_max_pages) == (10 * MIB, 200)
    assert defaults.docx_max_uncompressed_bytes == 50 * MIB
    assert (defaults.tts_max_chars, defaults.segment_max_chars, defaults.ipa_max_chars) == (
        2000, 2000, 64)
    loaded = load_resource_limits({"LANGUAGE_AI_LIMIT_PDF_MAX_PAGES": " 50 "})
    assert loaded.pdf_max_pages == 50


@pytest.mark.parametrize("value", ["0", "-1", "ten", "1.5", "99999999999"])
def test_invalid_limit_env_fails_fast(value):
    from services.limits import load_resource_limits

    with pytest.raises(ValueError, match="LANGUAGE_AI_LIMIT_TRANSCRIBE_MAX_SECONDS"):
        load_resource_limits({"LANGUAGE_AI_LIMIT_TRANSCRIBE_MAX_SECONDS": value})


def test_server_refuses_to_start_with_invalid_limit(tmp_path):
    import os
    import sys
    from pathlib import Path

    backend = Path(app_module.__file__).resolve().parent
    env = {**os.environ, "LANGUAGE_AI_LIMIT_TTS_MAX_CHARS": "unlimited", "PYTHONPATH": str(backend)}
    result = subprocess.run(
        [sys.executable, "-c", "import app"], cwd=tmp_path, env=env,
        capture_output=True, text=True, timeout=120,
    )
    assert result.returncode != 0
    assert "LANGUAGE_AI_LIMIT_TTS_MAX_CHARS must be a positive integer" in result.stderr


# ------------------------------------------ review r1 follow-up (F1..F10) --


def _amplifying_docx(xml_mib: int, element: bytes = b"<w:p/>") -> bytes:
    """Reviewer r1's F1 sample: a tiny upload whose XML is under the 50 MiB
    declared cap but amplifies into gigabytes of lxml/python-docx objects."""
    import docx

    base = io.BytesIO()
    docx.Document().save(base)
    source = zipfile.ZipFile(io.BytesIO(base.getvalue()))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as target:
        for item in source.infolist():
            data = source.read(item.filename)
            if item.filename == "word/document.xml":
                data = data.replace(
                    b"<w:body>", b"<w:body>" + element * (xml_mib * MIB // len(element)), 1
                )
            target.writestr(item.filename, data)
    return out.getvalue()


def _peak_rss_mib() -> int:
    import resource

    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024


@pytest.mark.skipif(
    not sys.platform.startswith("linux"),
    reason="RLIMIT_AS is enforced on Linux only; other platforms rely on the wall-clock timeout",
)
def test_f1_docx_xml_amplification_is_contained_in_the_child(monkeypatch):
    # Before r1 (e604acb): 108 KiB upload -> 114 s, +2618 MiB peak RSS in the
    # server process, then HTTP 200.
    _use_mode(monkeypatch, "cloud")
    sample = _amplifying_docx(49)
    assert len(sample) < 200 * 1024
    before = _peak_rss_mib()
    started = time.monotonic()

    response = client.post(
        "/api/extract-doc", files={"doc": ("bomb.docx", sample, "application/octet-stream")}
    )

    elapsed = time.monotonic() - started
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "document_too_complex"
    assert elapsed < app_module.RESOURCE_LIMITS.doc_parse_timeout_seconds
    # The server process never parses the document; its peak RSS stays flat.
    assert _peak_rss_mib() - before < 64


def test_f1_wall_clock_timeout_kills_the_parser(monkeypatch):
    from dataclasses import replace

    _use_mode(monkeypatch, "personal")
    monkeypatch.setattr(
        app_module, "RESOURCE_LIMITS",
        replace(app_module.RESOURCE_LIMITS, doc_parse_timeout_seconds=1),
    )
    sample = _amplifying_docx(4)  # ~10 s of python-docx CPU, little memory
    started = time.monotonic()
    response = client.post(
        "/api/extract-doc", files={"doc": ("slow.docx", sample, "application/octet-stream")}
    )
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "document_too_complex"
    assert time.monotonic() - started < 6


@pytest.mark.skipif(sys.platform == "win32", reason="RLIMIT_CPU needs the POSIX resource module")
def test_f1_cpu_rlimit_kills_the_parser(monkeypatch):
    from dataclasses import replace

    _use_mode(monkeypatch, "personal")
    monkeypatch.setattr(
        app_module, "RESOURCE_LIMITS",
        replace(app_module.RESOURCE_LIMITS, doc_parse_cpu_seconds=1),
    )
    response = client.post(
        "/api/extract-doc",
        files={"doc": ("slow.docx", _amplifying_docx(4), "application/octet-stream")},
    )
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "document_too_complex"


@MODES
def test_f1_second_concurrent_extraction_is_rejected(monkeypatch, mode):
    _use_mode(monkeypatch, mode)
    entered = threading.Event()
    release = threading.Event()

    def blocking_extraction(raw, ext, **_limits):
        entered.set()
        release.wait(10)
        return "first document"

    monkeypatch.setattr(app_module, "run_document_extraction", blocking_extraction)
    results: dict = {}

    def post(name):
        results[name] = client.post(
            "/api/extract-doc", files={"doc": ("a.pdf", _pdf_bytes(1), "application/pdf")}
        )

    first = threading.Thread(target=post, args=("first",))
    first.start()
    try:
        assert entered.wait(10)
        post("second")
    finally:
        release.set()
        first.join(10)

    assert results["first"].status_code == 200
    assert results["second"].status_code == 429
    assert results["second"].json()["detail"]["code"] == "document_busy"
    assert int(results["second"].headers["retry-after"]) > 0
    assert app_module.EXTRACT_DOC_SLOT.try_acquire()  # released afterwards
    app_module.EXTRACT_DOC_SLOT.release()


def test_f1_worker_start_failure_is_a_stable_503(monkeypatch):
    from services import document_worker

    def cannot_start(*_args, **_kwargs):
        raise OSError("/opt/secret/python: not found")

    _use_mode(monkeypatch, "personal")
    monkeypatch.setattr(document_worker, "_run_child", cannot_start)
    response = client.post(
        "/api/extract-doc", files={"doc": ("a.pdf", _pdf_bytes(1), "application/pdf")}
    )
    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "document_worker_unavailable"
    assert "secret" not in response.text


def test_f1_worker_child_gets_no_credentials(monkeypatch):
    from services import document_worker

    seen = {}

    def capture(command, **kwargs):
        seen.update(kwargs)
        kwargs["stdout"].write(b'{"ok": true, "text": "x"}')
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setenv("OPENAI_API_KEY", "synthetic-not-a-key")
    monkeypatch.setattr(document_worker, "_run_child", capture)
    assert document_worker.run_extraction(
        b"%PDF", ".pdf", pdf_max_pages=1, docx_max_uncompressed=1,
        memory_bytes=1, cpu_seconds=1, timeout_seconds=1,
    ) == "x"
    assert "OPENAI_API_KEY" not in seen["env"]
    assert seen["timeout"] == 1


def _encrypted_pdf_with_lying_count(pages: int) -> bytes:
    import re as _re

    from pypdf import PdfWriter

    writer = PdfWriter()
    for _ in range(pages):
        writer.add_blank_page(width=72, height=72)
    writer.encrypt(user_password="", owner_password="o", algorithm="RC4-128")
    buffer = io.BytesIO()
    writer.write(buffer)
    honest = buffer.getvalue()
    count = f"/Count {pages}".encode()
    lied = _re.sub(_re.escape(count), b"/Count 1".ljust(len(count)), honest)
    assert lied != honest and len(lied) == len(honest)
    return lied


@MODES
def test_f2_encrypted_pdf_cannot_lie_about_page_count(monkeypatch, mode):
    # Before r1: /Count 1 on a 3000-page encrypted PDF passed the 200-page cap.
    _use_mode(monkeypatch, mode)
    response = client.post(
        "/api/extract-doc",
        files={"doc": ("lie.pdf", _encrypted_pdf_with_lying_count(300), "application/pdf")},
    )
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "document_too_many_pages"


def test_f2_encrypted_pdf_within_cap_still_extracts():
    from services.document_worker import extract_text

    assert extract_text(
        _encrypted_pdf_with_lying_count(3), ".pdf", pdf_max_pages=3, docx_max_uncompressed=1
    ) == ""
    with pytest.raises(Exception, match="document_too_many_pages"):
        extract_text(
            _encrypted_pdf_with_lying_count(3), ".pdf", pdf_max_pages=2, docx_max_uncompressed=1
        )


def _chunked_multipart(field: str, mib: int):
    boundary = "limitboundary"

    def body():
        yield (
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"{field}\"; "
            f"filename=\"x.webm\"\r\nContent-Type: application/octet-stream\r\n\r\n"
        ).encode()
        for _ in range(mib):
            yield b"\0" * MIB
        yield f"\r\n--{boundary}--\r\n".encode()

    return body(), {"content-type": f"multipart/form-data; boundary={boundary}"}


@pytest.mark.parametrize("mode", ["personal", "cloud-unauthenticated"])
@pytest.mark.parametrize(
    ("path", "field", "mib"),
    [
        ("/api/assess", "audio", 30),
        ("/api/library/items/item-1/shadowing/attempt", "audio", 12),
    ],
)
def test_f3_sibling_upload_routes_are_capped(monkeypatch, mode, path, field, mib):
    if mode == "cloud-unauthenticated":
        monkeypatch.setenv("LANGUAGE_AI_DEPLOYMENT_MODE", "cloud")
    content, headers = _chunked_multipart(field, mib)
    response = client.post(path, content=content, headers=headers)
    assert response.status_code == 413
    assert response.json()["detail"]["code"] == "upload_too_large"


def test_f3_default_cap_covers_other_json_routes():
    cap = app_module.RESOURCE_LIMITS.api_body_max_bytes
    response = client.post(
        "/api/extract",
        content=b'{"url": "' + b"a" * (cap + 1) + b'"}',
        headers={"content-type": "application/json"},
    )
    assert response.status_code == 413
    # Paths outside /api/ are not touched by the default.
    guard = _limits().BodySizeLimitMiddleware(None, {}, default_cap=10)
    assert guard.cap_for({"path": "/assets/x.js"}) is None
    assert guard.cap_for({"path": "/api/lesson/create"}) == 10


def _limits():
    from services import limits

    return limits


def test_f4_cap_lookup_strips_root_path():
    guard = _limits().BodySizeLimitMiddleware(
        None, {"/api/transcribe": 5}, patterns=[(r"/api/x/[^/]+/y", 7)]
    )
    assert guard.cap_for({"path": "/lap/api/transcribe", "root_path": "/lap"}) == 5
    assert guard.cap_for({"path": "/api/transcribe", "root_path": ""}) == 5
    assert guard.cap_for({"path": "/lap/api/x/1/y", "root_path": "/lap"}) == 7
    assert guard.cap_for({"path": "/api/x/1/2/y"}) is None


def test_f4_middleware_cap_applies_under_root_path(monkeypatch):
    _use_mode(monkeypatch, "personal")
    rooted = TestClient(app_module.app, root_path="/lap")
    middleware_cap = app_module.RESOURCE_LIMITS.transcribe_max_bytes + 64 * 1024
    content, headers = _chunked_multipart("audio", 30)
    response = rooted.post("/lap/api/transcribe", content=content, headers=headers)
    assert response.status_code == 413
    # The middleware (not the handler, which reports the exact file cap) answered.
    assert str(middleware_cap) in response.json()["detail"]["message"]


def test_f5_streamed_413_closes_the_connection(monkeypatch):
    _use_mode(monkeypatch, "personal")
    content, headers = _chunked_multipart("audio", 30)
    response = client.post("/api/transcribe", content=content, headers=headers)
    assert response.status_code == 413
    assert response.headers["connection"] == "close"


@pytest.mark.parametrize("value", ["５", "²", "1e3", "+5", "3.0"])
def test_f7_only_ascii_digits_are_accepted(value):
    from services.limits import load_resource_limits

    with pytest.raises(ValueError, match="must be a positive integer"):
        load_resource_limits({"LANGUAGE_AI_LIMIT_PDF_MAX_PAGES": value})


def test_f7_misspelt_limit_variable_fails_fast():
    from services.limits import load_resource_limits

    with pytest.raises(ValueError, match="LANGUAGE_AI_LIMIT_TRANSCRIBE_MAX_BYTE"):
        load_resource_limits({"LANGUAGE_AI_LIMIT_TRANSCRIBE_MAX_BYTE": "10"})


def test_r1_new_limit_defaults():
    from services.limits import ResourceLimits

    limits = ResourceLimits()
    assert limits.extract_doc_concurrency == 1
    assert limits.doc_parse_memory_bytes == 512 * MIB
    assert limits.doc_parse_cpu_seconds == 20
    assert limits.doc_parse_timeout_seconds == 30
    assert limits.api_body_max_bytes == 16 * MIB
    assert limits.doc_max_chars == 1_000_000


@pytest.mark.local_ai  # V2-R1: the built-in recogniser's capability is checked before ffmpeg
@pytest.mark.parametrize(
    "failure",
    [
        subprocess.CalledProcessError(1, ["ffmpeg"], stderr=b"/tmp/x: invalid"),
        FileNotFoundError(2, "No such file", "/usr/bin/ffmpeg"),
    ],
)
def test_f10_asr_slot_released_after_transcode_failures(monkeypatch, failure):
    _use_mode(monkeypatch, "personal")

    def fail(command, **kwargs):
        raise failure

    monkeypatch.setattr(app_module.subprocess, "run", fail)
    response = client.post(
        "/api/transcribe", files={"audio": ("a.webm", b"junk", "audio/webm")}
    )
    assert response.status_code in (400, 500)
    assert "/tmp" not in response.text and "/usr" not in response.text
    assert app_module.ASR_SLOT.try_acquire()
    app_module.ASR_SLOT.release()


def test_f10_asr_slot_released_after_whisper_failure(monkeypatch):
    _use_mode(monkeypatch, "personal")
    _fake_ffmpeg(monkeypatch, 1)

    def broken(_path):
        raise RuntimeError("model exploded")

    monkeypatch.setattr(app_module, "_transcribe_text", broken)
    assert client.post(
        "/api/transcribe", files={"audio": ("a.wav", b"x", "audio/wav")}
    ).status_code == 500
    assert app_module.ASR_SLOT.try_acquire()
    app_module.ASR_SLOT.release()


# ------------------------------------------- delta review (D1, D2, D3) ---


def _cjk_docx(chars: int, per_paragraph: int = 2000) -> bytes:
    """Reviewer's D1 shape: a small upload that expands into millions of CJK
    characters (3 bytes each in UTF-8, 6 as ASCII-escaped JSON)."""
    run = "汉" * per_paragraph
    element = f"<w:p><w:r><w:t>{run}</w:t></w:r></w:p>".encode("utf-8")
    return _amplifying_docx_bytes(element * (chars // per_paragraph))


def _amplifying_docx_bytes(body: bytes) -> bytes:
    import docx

    base = io.BytesIO()
    docx.Document().save(base)
    source = zipfile.ZipFile(io.BytesIO(base.getvalue()))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as target:
        for item in source.infolist():
            data = source.read(item.filename)
            if item.filename == "word/document.xml":
                data = data.replace(b"<w:body>", b"<w:body>" + body, 1)
            target.writestr(item.filename, data)
    return out.getvalue()


@MODES
def test_d1_small_upload_expanding_to_huge_text_is_rejected(monkeypatch, mode):
    # Before: a 235 KiB DOCX returned 15.1 M characters (43 MiB response).
    _use_mode(monkeypatch, mode)
    sample = _cjk_docx(3_000_000)
    assert len(sample) < 1 * MIB
    before = _peak_rss_mib() if sys.platform.startswith("linux") else 0

    response = client.post(
        "/api/extract-doc", files={"doc": ("cjk.docx", sample, "application/octet-stream")}
    )

    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "document_too_large"
    assert len(response.content) < 4096
    if sys.platform.startswith("linux"):
        assert _peak_rss_mib() - before < 64


def test_d1_text_at_the_cap_is_still_returned(monkeypatch):
    from dataclasses import replace

    _use_mode(monkeypatch, "personal")
    monkeypatch.setattr(
        app_module, "RESOURCE_LIMITS", replace(app_module.RESOURCE_LIMITS, doc_max_chars=4001)
    )
    ok = client.post(
        "/api/extract-doc",
        files={"doc": ("ok.docx", _cjk_docx(4000), "application/octet-stream")},
    )
    assert ok.status_code == 200, ok.text
    assert ok.json()["chars"] == 4000 + 1  # two paragraphs joined by one newline
    over = client.post(
        "/api/extract-doc",
        files={"doc": ("big.docx", _cjk_docx(6000), "application/octet-stream")},
    )
    assert over.json()["detail"]["code"] == "document_too_large"


def test_d1_parent_refuses_oversized_child_output_without_reading_it(monkeypatch):
    from services import document_worker

    read_attempts = []

    def flood(command, **kwargs):
        stdout = kwargs["stdout"]
        stdout.write(b'{"ok": true, "text": "' + b"a" * (6 * 10 + 4096) + b'"}')
        original_read = stdout.read
        stdout.read = lambda *a: read_attempts.append(a) or original_read(*a)
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(document_worker, "_run_child", flood)
    with pytest.raises(document_worker.DocumentLimitError, match="document_too_large"):
        document_worker.run_extraction(
            b"%PDF", ".pdf", pdf_max_pages=1, docx_max_uncompressed=1,
            memory_bytes=1, cpu_seconds=1, timeout_seconds=1, max_chars=10,
        )
    assert read_attempts == []


def _block_import_in_child(monkeypatch, module: str):
    """Run the real child, with ``module`` made unimportable inside it."""
    from services import document_worker

    code = (
        "import runpy, sys; sys.modules[%r] = None; "
        "runpy.run_module('services.document_worker', run_name='__main__')" % module
    )
    monkeypatch.setattr(document_worker, "_CHILD_ARGS", ("-E", "-s", "-c", code))


@pytest.mark.parametrize(
    ("name", "payload", "module", "capability"),
    [
        ("a.pdf", lambda: _pdf_bytes(1), "pypdf", "document.pdf"),
        ("a.docx", lambda: _docx_bytes("hello"), "docx", "document.docx"),
    ],
)
@MODES
def test_d2_missing_parser_library_is_503_dependency_missing(
    monkeypatch, mode, name, payload, module, capability
):
    _use_mode(monkeypatch, mode)
    _block_import_in_child(monkeypatch, module)
    response = client.post(
        "/api/extract-doc", files={"doc": (name, payload(), "application/octet-stream")}
    )
    assert response.status_code == 503
    detail = response.json()["detail"]
    assert detail["code"] == "dependency_missing"
    assert detail["capability"] == capability
    body_without_capability = response.text.replace(capability, "")
    assert module not in body_without_capability and "/" not in response.text


def test_d2_unknown_capability_from_worker_is_not_trusted(monkeypatch):
    from services import document_worker

    def lie(command, **kwargs):
        kwargs["stdout"].write(b'{"ok": false, "code": "dependency_missing", "capability": "/etc"}')
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(document_worker, "_run_child", lie)
    with pytest.raises(document_worker.DocumentWorkerUnavailable):
        document_worker.run_extraction(
            b"%PDF", ".pdf", pdf_max_pages=1, docx_max_uncompressed=1,
            memory_bytes=1, cpu_seconds=1, timeout_seconds=1,
        )


@pytest.mark.skipif(sys.platform == "win32", reason="RLIMIT_FSIZE needs the POSIX resource module")
def test_d3_child_cannot_write_files_past_the_output_cap(tmp_path):
    from pathlib import Path

    backend = Path(app_module.__file__).resolve().parent
    code = (
        "from services.document_worker import _apply_rlimits\n"
        "_apply_rlimits(512 << 20, 20, 1024)\n"
        f"out = open({str(tmp_path / 'big.bin')!r}, 'wb', buffering=0)\n"
        "written = 0\n"
        "while written < 4096:\n"
        "    written += out.write(b'x' * (4096 - written))\n"  # 2nd write: EFBIG
    )
    result = subprocess.run(
        [sys.executable, "-E", "-s", "-c", code], cwd=backend, capture_output=True, timeout=60
    )
    assert result.returncode != 0  # SIGXFSZ or "File too large"
    assert (tmp_path / "big.bin").stat().st_size <= 1024
