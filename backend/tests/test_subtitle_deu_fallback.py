"""ZDF tags German manual subtitles "deu": a second attempt, never part of the first one."""
from pathlib import Path

import pytest

from services.media import extractor
from test_subtitle_first import URL, VTT, pipeline, request_lesson  # noqa: F401


DE = ["de", "de-DE", "de-orig"]
DEU = ["deu"]
MEDIA = "media"
FAILS = None
DEU_VTT = VTT.replace("A complete sentence.", "Ein ganzer Satz.")
REVIEW = VTT.replace("04.500", "59.500")
MODES = pytest.mark.parametrize("subtitle_first", [True, False], ids=["subtitle_first", "default"])


@pytest.fixture
def site(pipeline, monkeypatch):  # noqa: F811
    """Model yt-dlp: every requested track is downloaded, and one failure fails the whole call."""
    _, events, _ = pipeline
    tracks, calls = {}, []
    downloader = vars(extractor)["YoutubeDL"]
    DownloadError = vars(extractor)["DownloadError"]

    class SiteDownloader(downloader):
        def extract_info(self, url, download):
            catalog = {tag: [{"ext": "vtt", "url": f"https://media.invalid/{tag}.vtt"}]
                       for tag in tracks}
            info = {"title": "Title", "subtitles": catalog, "automatic_captions": {}}
            if not self.options.get("writesubtitles"):
                calls.append(MEDIA)
                return {**super().extract_info(url, download), **info}
            assert self.options["skip_download"] is True
            languages = self.options["subtitleslangs"]
            calls.append(list(languages))
            requested = {tag: catalog[tag][0] for tag in languages if tag in catalog}
            for tag in requested:
                if tracks[tag] is FAILS:
                    raise DownloadError("Unable to download video subtitles")
                Path(self.options["outtmpl"].replace("%(ext)s", f"{tag}.vtt")).write_text(tracks[tag])
            return {**info, "requested_subtitles": requested or None}

    monkeypatch.setitem(vars(extractor), "YoutubeDL", SiteDownloader)

    def run(subtitle_first, available, **options):
        tracks.update(available)
        response = request_lesson(subtitle_first=subtitle_first, source_language="de", **options)
        assert response.status_code == 200
        lesson = response.json()
        whisper = [event for event in events if event == ("whisper", "de")]
        assert len(whisper) == (lesson["source"] == "whisper")
        assert not list(extractor.MEDIA.glob("*.vtt*"))
        assert len(list(extractor.MEDIA.glob("*.mp3"))) == (lesson["audio_url"] is not None)
        return lesson, calls

    return run


def texts(lesson):
    return [row["text"] for row in lesson["sentences"]]


@MODES
def test_failing_deu_track_never_costs_a_usable_de_track(site, subtitle_first):
    lesson, calls = site(subtitle_first, {"de": VTT, "deu": FAILS})

    assert lesson["source"] == "subtitles" and texts(lesson) == ["A complete sentence."]
    assert calls == ([DE] if subtitle_first else [DE, MEDIA])


@MODES
@pytest.mark.parametrize("german", [{}, {"de": "WEBVTT"}, {"de": REVIEW}],
                         ids=["missing", "empty", "requires_review"])
def test_deu_is_used_when_no_de_track_is_usable(site, subtitle_first, german, caplog):
    lesson, calls = site(subtitle_first, {**german, "deu": DEU_VTT})

    assert lesson["source"] == "subtitles" and texts(lesson) == ["Ein ganzer Satz."]
    assert calls == ([DE, DEU] if subtitle_first else [DE, MEDIA, DEU])
    assert (lesson["audio_url"] is None) is subtitle_first
    assert "reason=" not in caplog.text


def test_default_path_clips_deu_like_any_other_track(site):
    lesson, calls = site(False, {"deu": DEU_VTT}, start=2, end=5)

    assert [(row["start"], row["end"]) for row in lesson["sentences"]] == [(0.5, 2.5)]
    assert calls == [DE, MEDIA, DEU]


@MODES
@pytest.mark.parametrize("available", [{}, {"de": REVIEW}, {"en": VTT}])
def test_no_second_attempt_without_a_deu_track(site, subtitle_first, available):
    lesson, calls = site(subtitle_first, available)

    assert lesson["source"] == "whisper"
    assert calls == [DE, MEDIA]


@MODES
def test_no_second_attempt_when_the_first_returned_no_metadata(site, subtitle_first):
    lesson, calls = site(subtitle_first, {"de": FAILS, "deu": DEU_VTT})

    assert lesson["source"] == "whisper"
    assert calls == [DE, MEDIA]


@MODES
@pytest.mark.parametrize("deu", [FAILS, "WEBVTT", REVIEW], ids=["download", "empty", "requires_review"])
def test_unusable_deu_falls_back_to_whisper_with_one_media_download(site, subtitle_first, deu):
    lesson, calls = site(subtitle_first, {"deu": deu})

    assert lesson["source"] == "whisper" and lesson["audio_url"].endswith(".mp3")
    assert texts(lesson) == ["From local Whisper."]
    assert calls == ([DE, DEU, MEDIA] if subtitle_first else [DE, MEDIA, DEU])


def test_subtitle_first_logs_the_deu_failure_in_the_existing_format(site, caplog):
    site(True, {"deu": FAILS})

    assert [record.getMessage() for record in caplog.records
            if record.name == extractor.__name__] == [
        "yt-dlp phase=subtitle_first reason=download_failed"]
    line, = (record.getMessage() for record in caplog.records
             if record.name == extractor.subtitle_first_failure_logger.name)
    # The fake error is not a yt-dlp type: "unknown" without yt-dlp installed.
    assert line in {f"yt-dlp phase=subtitle_first_failure cause={cause} http_status=0 expected=0"
                    for cause in ("internal_error", "unknown")}


def test_default_path_keeps_the_original_quality_flags_when_deu_fails(site):
    site(False, {"de": REVIEW, "deu": FAILS})

    result = extractor.extract_media(URL, None, None, source_language="de")

    assert result["source"] == "whisper"
    assert {"excessive_utterance_duration", "subtitle_fallback_to_whisper"} <= set(
        result["transcript_quality_flags"])
