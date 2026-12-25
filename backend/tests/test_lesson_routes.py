import json

import pytest

import app as app_module
from fastapi.testclient import TestClient
try:
    from yt_dlp.utils import DownloadError
except ModuleNotFoundError:  # CORE-only install: every test that uses it is marked `providers`
    DownloadError = None

from services.ai.llm_client import LLMRateLimitError, llm
from services.api import lesson_api


client = TestClient(app_module.app)


@pytest.fixture
def injected_client(monkeypatch):
    from functools import partial
    monkeypatch.setattr(lesson_api, "create_lesson", partial(lesson_api.create_lesson, llm_client=llm))


def extracted_media():
    return {
        "title": "Short clip",
        "audio_url": "/media/short.mp3",
        "source": "subtitles",
        "vocals": None,
        "sentences": [
            {"id": 1, "text": "Hello world.", "start": 1.25, "end": 3.5}
        ],
    }


def ai_response():
    return json.dumps(
        [
            {
                "id": 1,
                "translation": "你好，世界。",
                "keywords": [],
                "chunks": [],
                "grammar": "",
            }
        ]
    )


def test_extract_route_keeps_legacy_request_compatible(monkeypatch):
    calls = []

    def fake_extract(url, start, end, vocals, source_language):
        calls.append((url, start, end, vocals, source_language))
        return extracted_media()

    monkeypatch.setattr(app_module, "extract_media", fake_extract)
    response = client.post(
        "/api/extract", json={"url": "https://youtu.be/short", "vocals": False}
    )

    assert response.status_code == 200
    assert response.json() == extracted_media()
    assert calls == [("https://youtu.be/short", None, None, False, "en")]


def test_lesson_create_route_still_accepts_direct_sentences(monkeypatch, injected_client):
    monkeypatch.setattr(llm, "chat", lambda messages: ai_response())

    response = client.post(
        "/api/lesson/create",
        json={"title": "Direct lesson", "sentences": ["Hello world."]},
    )

    assert response.status_code == 200
    assert response.json()["title"] == "Direct lesson"
    assert response.json()["sentences"][0]["text"] == "Hello world."
    assert response.json()["sentences"][0]["translation"] == "你好，世界。"


def test_lesson_from_url_builds_structured_lesson(monkeypatch, injected_client):
    monkeypatch.setattr(
        lesson_api,
        "extract_media",
        lambda url, start, end, vocals, source_language: extracted_media(),
    )
    monkeypatch.setattr(llm, "chat", lambda messages: ai_response())

    response = client.post(
        "/api/lesson/from-url",
        json={
            "url": "https://youtu.be/short",
            "source_language": "en",
            "target_language": "zh-CN",
            "level": "B2",
            "start": None,
            "end": None,
            "vocals": False,
        },
    )

    assert response.status_code == 200
    lesson = response.json()
    assert lesson["source_url"] == "https://youtu.be/short"
    assert lesson["source_language"] == "en"
    assert lesson["sentences"][0]["start"] == 1.25
    assert lesson["sentences"][0]["end"] == 3.5
    assert lesson["sentences"][0]["translation"] == "你好，世界。"
    assert lesson["ai"]["status"] == "complete"


def test_lesson_from_url_rejects_unsupported_language():
    response = client.post(
        "/api/lesson/from-url",
        json={"url": "https://youtu.be/short", "source_language": "fr"},
    )

    assert response.status_code == 422


def test_lesson_from_url_rejects_invalid_time_range():
    response = client.post(
        "/api/lesson/from-url",
        json={
            "url": "https://youtu.be/short",
            "source_language": "de",
            "start": 5,
            "end": 5,
        },
    )

    assert response.status_code == 422


def test_lesson_from_url_returns_fallback_lesson_on_ai_429(monkeypatch, injected_client):
    monkeypatch.setattr(
        lesson_api,
        "extract_media",
        lambda url, start, end, vocals, source_language: extracted_media(),
    )
    monkeypatch.setattr(
        llm, "chat", lambda messages: (_ for _ in ()).throw(LLMRateLimitError("HTTP 429"))
    )

    response = client.post(
        "/api/lesson/from-url",
        json={"url": "https://youtu.be/short", "source_language": "en"},
    )

    assert response.status_code == 200
    assert response.json()["sentences"][0]["text"] == "Hello world."
    assert response.json()["sentences"][0]["ai_status"] == "failed"
    assert response.json()["ai"]["status"] == "failed"


def test_lesson_from_url_accepts_whisper_fallback_transcript(monkeypatch, injected_client):
    extracted = extracted_media()
    extracted["source"] = "whisper"
    extracted["sentences"][0]["text"] = "Fallback transcript."
    monkeypatch.setattr(
        lesson_api,
        "extract_media",
        lambda url, start, end, vocals, source_language: extracted,
    )
    monkeypatch.setattr(llm, "chat", lambda messages: ai_response())

    response = client.post(
        "/api/lesson/from-url",
        json={"url": "https://youtu.be/short", "source_language": "en"},
    )

    assert response.status_code == 200
    assert response.json()["source"] == "whisper"
    assert response.json()["sentences"][0]["text"] == "Fallback transcript."


@pytest.mark.providers
def test_lesson_from_url_returns_controlled_error_for_media_failure(
    monkeypatch, tmp_path, caplog, capsys
):
    from urllib.error import HTTPError

    from yt_dlp.utils import ExtractorError

    from services.media import extractor

    url = "https://fake-user:fake-password@example.invalid/video?token=fake-query-token"
    signed_url = "https://media.example.invalid/stream?signature=fake-signature"
    raw_message = f"{url} Cookie: fake-cookie {signed_url}"
    format_error = ExtractorError(
        "Requested format is not available. Use --list-formats for a list of available formats",
        expected=True,
        video_id="fake-upstream-id",
    )
    cases = (
        (True, RuntimeError(raw_message), "subtitle_extraction", "Subtitle extraction failed"),
        (
            False,
            DownloadError(raw_message, (ExtractorError, format_error, None)),
            "format_selection",
            "Requested media format is unavailable",
        ),
        (
            False,
            DownloadError(f"Upstream mentioned Requested format is not available: {raw_message}"),
            "media_download",
            "Media download failed",
        ),
        (
            False,
            HTTPError(signed_url, 403, raw_message, {}, None),
            "media_download",
            "Media download failed",
        ),
    )

    class FailingDownloader:
        def __init__(self, options):
            self.options = options

        def __enter__(self):
            return self

        def __exit__(self, *exc_info):
            return False

        def extract_info(self, url, download):
            if bool(self.options.get("skip_download")) == subtitle_phase:
                dependency_logger = self.options["logger"]
                dependency_logger.debug(raw_message)
                dependency_logger.warning(raw_message)
                dependency_logger.error(raw_message)
                raise error
            return {}

    monkeypatch.setattr(extractor, "YoutubeDL", FailingDownloader)
    monkeypatch.setattr(extractor, "MEDIA", tmp_path)
    monkeypatch.setattr(extractor, "ensure_runnable", lambda: None)
    for subtitle_phase, error, phase, detail in cases:
        for route, error_key in (("/api/lesson/from-url", "detail"), ("/api/extract", "error")):
            caplog.clear()
            response = client.post(route, json={"url": url, "source_language": "en"})

            assert response.status_code == 400
            assert response.json() == {error_key: detail}
            phases = [record for record in caplog.records if record.name == extractor.__name__]
            assert len(phases) == 1
            assert f"phase={phase} " in phases[0].getMessage()
            assert phases[0].exc_info is None
            captured = capsys.readouterr()
            output = response.text + caplog.text + captured.out + captured.err
            for secret in (
                "fake-user", "fake-password", "fake-query-token", "fake-cookie",
                "fake-signature", "fake-upstream-id", "Traceback",
            ):
                assert secret not in output
