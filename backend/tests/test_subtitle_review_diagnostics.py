from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from app import app
from services.media import extractor
from test_subtitle_first import PRIVATE, URL, VTT, assert_redacted, pipeline, request_lesson  # noqa: F401


def vtt(*cues):
    return "WEBVTT\n\n" + "\n\n".join(
        f"00:00:{start} --> 00:00:{end}\n{text}" for start, end, text in cues
    ) + "\n"


HARD_FLAGS = (
    "ambiguous_revision",
    "non_monotonic_timing",
    "invalid_utterance_timing",
    "excessive_utterance_duration",
    "adjacent_card_carryover",
)
AMBIGUOUS = vtt(
    ("00.000", "03.000", "Eins zwei drei vier"),
    ("02.500", "04.000", "zwei drei anders"),
)
BACKWARDS = vtt(
    ("00.000", "03.000", "Eins zwei drei"),
    ("01.000", "04.000", "vier funf sechs"),
)
ZERO_AFTER_ROUNDING = vtt(("00.001", "00.004", "Eins."))
LONG = vtt(("00.000", "30.010", "Eins zwei"))
CARRYOVER = vtt(
    ("00.000", "03.000", "<v first>Wir gehen nach Hause.</v>"),
    ("02.500", "05.000", "<v second>Nach Hause und weiter.</v>"),
)
MULTIPLE = vtt(
    ("00.000", "03.000", "Eins zwei drei vier"),
    ("01.000", "04.000", "zwei drei anders"),
)


@pytest.fixture
def subtitle_catalog(pipeline, monkeypatch):
    scenario, events, jobs = pipeline
    metadata = {}
    base = vars(extractor)["YoutubeDL"]

    class WithCatalog(base):
        def extract_info(self, url, download):
            result = super().extract_info(url, download)
            return {**result, **metadata} if self.options.get("skip_download") else result

    monkeypatch.setitem(vars(extractor), "YoutubeDL", WithCatalog)
    return scenario, events, jobs, metadata


def review_summary(caplog):
    record, = [
        record for record in caplog.records
        if record.name == extractor.subtitle_review_logger.name
    ]
    assert record.exc_info is None
    prefix, *fields = record.getMessage().split()
    assert prefix == "yt-dlp"
    return dict(field.split("=", 1) for field in fields)


def expected_counts(tracks, manual=0, automatic=0, unknown=0, **flags):
    return {
        "phase": "subtitle_first_review",
        "language_match": "matched",
        "rejected_tracks": str(tracks),
        "manual": str(manual),
        "automatic": str(automatic),
        "unknown": str(unknown),
        **{flag: str(flags.get(flag, 0)) for flag in HARD_FLAGS},
    }


@pytest.mark.parametrize(("flag", "captions"), zip(HARD_FLAGS, (
    AMBIGUOUS, BACKWARDS, ZERO_AFTER_ROUNDING, LONG, CARRYOVER,
)))
def test_subtitle_review_counts_each_production_flag(pipeline, caplog, flag, captions):
    scenario, events, _ = pipeline
    scenario["files"]["en"] = captions

    response = request_lesson(subtitle_first=True)

    assert response.status_code == 200 and response.json()["source"] == "whisper"
    assert events == ["subtitles", "ffmpeg", "media", ("whisper", "en")]
    assert review_summary(caplog) == expected_counts(1, unknown=1, **{flag: 1})
    prior, = [record.message for record in caplog.records if record.name == extractor.__name__]
    assert prior == "yt-dlp phase=subtitle_first reason=requires_review"


def test_subtitle_review_aggregates_track_kinds_and_simultaneous_flags(
    subtitle_catalog, monkeypatch, caplog, capsys,
):
    scenario, events, _, metadata = subtitle_catalog
    signature_url = f"https://media.invalid/?sig=fake-signature&token=fake-query-token"
    manual = {"ext": "vtt", "url": signature_url, "name": PRIVATE}
    automatic = {"ext": "vtt", "url": "https://media.invalid/automatic", "name": PRIVATE}
    ambiguous = {"ext": "vtt", "url": "https://media.invalid/both", "name": PRIVATE}
    scenario.update(
        tracks={"de": manual, "de-DE": automatic, "de-orig": ambiguous},
        files={"de": MULTIPLE, "de-DE": AMBIGUOUS, "de-orig": LONG},
    )
    metadata.update(
        subtitles={"de": [manual], "de-orig": [dict(ambiguous)], PRIVATE: []},
        automatic_captions={"de-DE": [dict(automatic)], "de-orig": [ambiguous]},
    )
    reconstruct = extractor.reconstruct_caption_transcript

    def add_untrusted_flags(*args, **kwargs):
        transcript = reconstruct(*args, **kwargs)
        return replace(transcript, quality_flags=(*transcript.quality_flags, *transcript.quality_flags, PRIVATE))

    monkeypatch.setattr(extractor, "reconstruct_caption_transcript", add_untrusted_flags)

    response = request_lesson(subtitle_first=True, source_language="de")

    assert response.status_code == 200 and response.json()["source"] == "whisper"
    assert events == ["subtitles", "ffmpeg", "media", ("whisper", "de")]
    assert review_summary(caplog) == expected_counts(
        3, manual=1, automatic=1, unknown=1, ambiguous_revision=2,
        non_monotonic_timing=1, excessive_utterance_duration=1,
    )
    body = response.json()
    assert body.pop("source_url") == URL
    output = capsys.readouterr()
    assert_redacted(caplog.text + output.out + output.err + str(body))
    assert "estimated_timing" not in caplog.text
    assert "de-orig" not in caplog.text and "de-DE" not in caplog.text


def test_subtitle_review_logs_rejected_track_when_next_succeeds(pipeline, caplog):
    scenario, events, _ = pipeline
    scenario.update(
        tracks={"en": {"ext": "vtt"}, "en-GB": {"ext": "vtt"}},
        files={"en": LONG, "en-GB": VTT},
    )

    response = request_lesson(subtitle_first=True)

    assert response.status_code == 200
    assert response.json()["source"] == "subtitles" and response.json()["audio_url"] is None
    assert events == ["subtitles"]
    assert review_summary(caplog) == expected_counts(1, unknown=1, excessive_utterance_duration=1)
    assert not [record for record in caplog.records if record.name == extractor.__name__]


def test_subtitle_review_preserves_last_failure_reason(pipeline, caplog):
    scenario, events, _ = pipeline
    scenario.update(
        tracks={"en": {"ext": "vtt"}, "en-GB": {"ext": "vtt"}},
        files={"en": LONG, "en-GB": "WEBVTT"},
    )

    response = request_lesson(subtitle_first=True)

    assert response.status_code == 200 and response.json()["source"] == "whisper"
    assert events == ["subtitles", "ffmpeg", "media", ("whisper", "en")]
    assert review_summary(caplog) == expected_counts(1, unknown=1, excessive_utterance_duration=1)
    assert "phase=subtitle_first reason=empty_transcript" in caplog.text


@pytest.mark.parametrize("route", ["lesson_default", "lesson_false", "extract"])
def test_subtitle_review_does_not_log_on_legacy_paths(pipeline, caplog, route):
    scenario, events, _ = pipeline
    scenario["files"]["en"] = LONG

    if route == "extract":
        response = TestClient(app).post("/api/extract", json={"url": URL, "subtitle_first": True})
    elif route == "lesson_false":
        response = request_lesson(subtitle_first=False)
    else:
        response = request_lesson()

    assert response.status_code == 200 and response.json()["source"] == "whisper"
    assert events == ["ffmpeg", "subtitles", "media", ("whisper", "en")]
    assert "subtitle_first" not in caplog.text


def test_subtitle_review_does_not_log_estimated_timing_only(pipeline, caplog):
    _, events, _ = pipeline

    response = request_lesson(subtitle_first=True)

    assert response.status_code == 200 and response.json()["source"] == "subtitles"
    assert events == ["subtitles"]
    assert "subtitle_first" not in caplog.text
