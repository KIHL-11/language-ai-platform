from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import app
from services.media import extractor
from services.runtime import capabilities
from services.runtime.optional import OptionalDependencyMissing


URL = "https://fake-user:fake-password@example.invalid/video?token=fake-query-token"
PRIVATE = "fake-cookie https://media.invalid/?sig=fake-signature fake-upstream-id"
VTT = "WEBVTT\n\n00:00:02.500 --> 00:00:04.500\nA complete sentence.\n"


@pytest.fixture
def pipeline(monkeypatch, tmp_path):
    class DownloadError(Exception):
        pass

    events = []
    scenario = {
        "tracks": {"en": {"ext": "vtt"}},
        "files": {"en": VTT},
        "whisper": [{"text": "From local Whisper.", "start": 0.1, "end": 1.0}],
    }
    jobs = []

    class Downloader:
        def __init__(self, options):
            self.options = options

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def extract_info(self, url, download):
            assert url == URL and download
            output = self.options["outtmpl"]
            jobs.append(output)
            if self.options.get("skip_download"):
                events.append("subtitles")
                self.options["logger"].warning(PRIVATE)
                for tag, text in scenario["files"].items():
                    Path(output.replace("%(ext)s", f"{tag}.vtt")).write_text(text)
                if scenario.get("probe_error"):
                    error = DownloadError if scenario["probe_error"] == "download" else RuntimeError
                    raise error(PRIVATE)
                return {"title": "Caption title", "requested_subtitles": scenario["tracks"]}
            events.append("media")
            Path(output.replace("%(ext)s", "mp3")).write_bytes(b"synthetic audio")
            if scenario.get("media_error"):
                raise RuntimeError(PRIVATE)
            return {"title": "Audio title"}

    def ffmpeg(capability):
        assert capability == capabilities.FFMPEG
        events.append("ffmpeg")
        if scenario.get("no_ffmpeg"):
            raise OptionalDependencyMissing(capability, "ffmpeg")

    def whisper(path, language):
        events.append(("whisper", language))
        assert Path(path).read_bytes() == b"synthetic audio"
        if scenario.get("whisper_error"):
            raise RuntimeError(PRIVATE)
        return scenario["whisper"]

    def vocals(path):
        events.append("vocals")
        return path

    monkeypatch.setattr(extractor, "MEDIA", tmp_path)
    monkeypatch.setitem(vars(extractor), "YoutubeDL", Downloader)
    monkeypatch.setitem(vars(extractor), "DownloadError", DownloadError)
    monkeypatch.setitem(vars(extractor), "download_range_func", lambda *_: events.append("clip"))
    monkeypatch.setattr(extractor, "whisper_transcribe", whisper)
    monkeypatch.setattr(extractor, "separate_vocals", vocals)
    monkeypatch.setattr(capabilities, "ensure_installed", ffmpeg)
    monkeypatch.setenv("AI_MODE", "mock")
    return scenario, events, jobs


def request_lesson(**options):
    return TestClient(app).post("/api/lesson/from-url", json={"url": URL, **options})


@pytest.mark.parametrize(("language", "tag"), [
    ("en", "en"), ("en", "en-US"), ("en", "EN-gb"), ("en", "en-orig"),
    ("de", "de"), ("de", "de-DE"), ("de", "de-orig"),
])
def test_subtitle_first_builds_lesson_without_audio(pipeline, tmp_path, language, tag):
    scenario, events, _ = pipeline
    scenario.update(tracks={tag: {"ext": "vtt"}}, files={tag: VTT}, no_ffmpeg=True)

    response = request_lesson(subtitle_first=True, source_language=language)

    assert response.status_code == 200
    lesson = response.json()
    assert lesson["title"] == "Caption title"
    assert lesson["source"] == "subtitles" and lesson["audio_url"] is None
    assert lesson["source_url"] == URL and lesson["source_language"] == language
    assert lesson["ai"]["provider"] == "mock" and lesson["analysis"]
    row, = lesson["sentences"]
    assert row["text"] == "A complete sentence."
    assert (row["id"], row["start"], row["end"]) == (1, 2.5, 4.5)
    assert events == ["subtitles"]
    assert not list(tmp_path.glob("*.vtt"))
    assert not list(tmp_path.glob("*.mp3"))


def test_subtitle_first_uses_manual_deu_track(pipeline, monkeypatch, caplog):
    # yt-dlp's ZDF extractor tags German manual subtitles as "deu".
    scenario, events, _ = pipeline
    track = {"ext": "vtt", "url": "https://media.invalid/subtitles.vtt"}
    downloader = extractor.YoutubeDL

    class ZdfDownloader(downloader):
        def extract_info(self, url, download):
            # Like yt-dlp, only request tracks whose tag is in subtitleslangs.
            requested = "deu" in self.options.get("subtitleslangs", [])
            scenario.update(tracks={"deu": track} if requested else {},
                            files={"deu": VTT} if requested else {})
            info = super().extract_info(url, download)
            return {**info, "subtitles": {"deu": [track]}, "automatic_captions": {}}

    monkeypatch.setattr(extractor, "YoutubeDL", ZdfDownloader)

    response = request_lesson(subtitle_first=True, source_language="de")

    assert response.status_code == 200
    lesson = response.json()
    assert lesson["source"] == "subtitles" and lesson["audio_url"] is None
    assert [row["text"] for row in lesson["sentences"]] == ["A complete sentence."]
    assert events == ["subtitles"]
    assert "missing_track" not in caplog.text


def test_subtitle_first_tries_next_eligible_variant(pipeline):
    scenario, events, _ = pipeline
    scenario.update(tracks={"en": {"ext": "vtt"}, "en-GB": {"ext": "vtt"}},
                    files={"en": "WEBVTT", "en-GB": VTT})
    assert request_lesson(subtitle_first=True).json()["audio_url"] is None
    assert events == ["subtitles"]


@pytest.mark.parametrize(("overrides", "parser_issue", "reason"), [
    ({"tracks": {}}, None, "missing_track"),
    ({"files": {}}, None, "missing_track"),
    ({"tracks": {"de": {"ext": "vtt"}}, "files": {"de": VTT}}, None, "language_mismatch"),
    ({"tracks": {"en": {"ext": "vtt", "url": URL + "&tlang=en"}}}, None, "language_mismatch"),
    ({"tracks": {"en": {"ext": "srt"}}}, None, "invalid_track"),
    ({"tracks": {"en": None}}, None, "invalid_track"),
    ({"tracks": ["en"]}, None, "invalid_track"),
    ({"files": {"en": "WEBVTT"}}, None, "empty_transcript"),
    ({"files": {"en": VTT.replace("04.500", "01.500")}}, None, "parse_failed"),
    ({"files": {"en": VTT.replace("04.500", "59.500")}}, None, "requires_review"),
    ({}, "exception", "parse_failed"),
    ({}, "nonfinite", "invalid_timing"),
    ({"probe_error": "download"}, None, "download_failed"),
    ({"probe_error": "unexpected"}, None, "download_failed"),
])
def test_subtitle_first_rejects_bad_captions_and_reuses_same_job(
    pipeline, tmp_path, monkeypatch, caplog, capsys, overrides, parser_issue, reason
):
    from services.transcript.rolling_captions import CaptionWindow

    scenario, events, jobs = pipeline
    scenario.update(overrides)
    if parser_issue:
        def parse(_):
            if parser_issue == "exception":
                raise OSError(PRIVATE)
            return [CaptionWindow(0.0, float("inf"), "Invalid")]
        monkeypatch.setattr(extractor, "parse_vtt_windows", parse)

    response = request_lesson(subtitle_first=True)

    assert response.status_code == 200
    lesson = response.json()
    assert lesson["source"] == "whisper" and lesson["audio_url"].endswith(".mp3")
    assert lesson["title"] == "Audio title"
    assert lesson["sentences"][0]["text"] == "From local Whisper."
    assert events == ["subtitles", "ffmpeg", "media", ("whisper", "en")]
    assert len(jobs) == 2 and jobs[0] == jobs[1]
    job_prefix = Path(jobs[0]).name.removesuffix("%(ext)s")
    assert [path.suffix for path in tmp_path.glob(f"{job_prefix}*")] == [".mp3"]
    messages = [row for row in caplog.records if row.name == extractor.__name__]
    assert [row.getMessage() for row in messages] == [f"yt-dlp phase=subtitle_first reason={reason}"]
    assert messages[0].exc_info is None
    output = capsys.readouterr()
    # source_url intentionally remains part of a successful Lesson contract.
    assert_redacted(caplog.text + output.out + output.err)


def assert_redacted(value):
    for fragment in ("fake-user", "fake-password", "fake-query-token", "fake-cookie",
                     "fake-signature", "fake-upstream-id", "Traceback"):
        assert fragment not in value


@pytest.mark.parametrize(("overrides", "status", "phase"), [
    ({"no_ffmpeg": True}, 503, "subtitle_first"),
    ({"media_error": True}, 400, "media_download"),
    ({"whisper_error": True}, 400, "subtitle_first"),
    ({"whisper": []}, 400, "subtitle_first"),
])
def test_subtitle_first_failed_fallback_is_redacted_and_cleans_job(
    pipeline, tmp_path, caplog, capsys, overrides, status, phase
):
    scenario, _, _ = pipeline
    scenario.update(tracks={}, **overrides)

    response = request_lesson(subtitle_first=True)

    assert response.status_code == status
    assert not list(tmp_path.glob("*.vtt"))
    assert not list(tmp_path.glob("*.mp3"))
    assert f"phase={phase}" in caplog.text
    output = capsys.readouterr()
    assert_redacted(response.text + caplog.text + output.out + output.err)


@pytest.mark.parametrize(("options", "extra_events"), [
    ({}, []),
    ({"subtitle_first": False}, []),
    ({"subtitle_first": True, "start": 2, "end": 5}, ["clip"]),
    ({"subtitle_first": True, "start": 2}, []),
    ({"subtitle_first": True, "end": 5}, []),
    ({"subtitle_first": True, "vocals": True}, []),
])
def test_lesson_legacy_extraction_order_and_audio(pipeline, caplog, options, extra_events):
    _, events, _ = pipeline

    response = request_lesson(**options)

    assert response.status_code == 200
    lesson = response.json()
    assert lesson["source"] == "subtitles" and lesson["audio_url"].endswith(".mp3")
    assert lesson["sentences"][0]["start"] == (0.5 if extra_events else 2.5)
    assert events == ["ffmpeg", "subtitles", *extra_events, "media",
                      *(["vocals"] if options.get("vocals") else [])]
    assert "phase=subtitle_first" not in caplog.text


def test_extract_does_not_opt_in(pipeline):
    _, events, _ = pipeline
    response = TestClient(app).post("/api/extract", json={"url": URL, "subtitle_first": True})

    assert response.status_code == 200
    result = response.json()
    assert set(result) == {"title", "audio_url", "sentences", "source", "vocals", "transcript_quality_flags"}
    assert result["audio_url"].endswith(".mp3") and result["source"] == "subtitles"
    assert events == ["ffmpeg", "subtitles", "media"]
