from dataclasses import replace

import pytest

from services.media import extractor
from test_subtitle_first import request_lesson
from test_subtitle_review_diagnostics import (
    expected_counts,
    pipeline,  # noqa: F401
    review_summary,
    subtitle_catalog,
    vtt,
)


def set_captions(fixture, provenance, second_start, first, second):
    scenario, events, _, metadata = fixture
    track = {"ext": "vtt", "url": "https://synthetic.invalid/captions"}
    scenario.update(
        tracks={"de": track},
        files={"de": vtt(("00.000", "01.000", first), (second_start, "02.500", second))},
    )
    if provenance in {"manual", "mixed"}:
        metadata["subtitles"] = {"de": [track]}
    if provenance in {"automatic", "mixed"}:
        metadata["automatic_captions"] = {"de": [dict(track)]}
    return events


def lesson_rows(response):
    assert response.status_code == 200
    lesson = response.json()
    assert lesson["source"] == "subtitles" and lesson["audio_url"] is None
    return [(s["text"], s["start"], s["end"]) for s in lesson["sentences"]]


@pytest.mark.parametrize("provenance", ["manual", "automatic", "unknown", "mixed"])
def test_short_gap_repeated_speech_is_preserved_only_with_verified_manual_cues(
    subtitle_catalog, caplog, provenance,
):
    events = set_captions(
        subtitle_catalog, provenance, "01.100", "Wir gehen nach Hause.", "Nach Hause und weiter.",
    )
    rows = lesson_rows(request_lesson(subtitle_first=True, source_language="de"))

    assert events == ["subtitles"]
    assert rows[0] == ("Wir gehen nach Hause.", 0.0, 1.0)
    assert rows[1] == (
        ("Nach Hause und weiter.", 1.1, 2.5) if provenance == "manual" else ("und weiter.", 1.8, 2.5)
    )
    assert "subtitle_first_review" not in caplog.text


@pytest.mark.parametrize(("start", "kind", "backwards"), [
    ("01.100", "automatic", 0), ("01.100", "unknown", 0), ("01.100", "mixed", 0),
    ("01.000", "manual", 0), ("00.100", "manual", 1),
])
def test_unproven_boundaries_still_reject_interior_matches(subtitle_catalog, caplog, start, kind, backwards):
    events = set_captions(subtitle_catalog, kind, start, "Eins zwei drei vier.", "Zwei drei anders.")

    response = request_lesson(subtitle_first=True, source_language="de")

    assert response.status_code == 200 and response.json()["source"] == "whisper"
    assert events == ["subtitles", "ffmpeg", "media", ("whisper", "de")]
    assert review_summary(caplog) == expected_counts(
        1, **{"unknown" if kind == "mixed" else kind: 1},
        ambiguous_revision=1, non_monotonic_timing=backwards,
    )


def test_ordered_manual_cues_can_still_form_complete_sentences(subtitle_catalog, caplog):
    events = set_captions(subtitle_catalog, "manual", "01.100", "Eins zwei drei vier", "zwei drei anders.")

    assert lesson_rows(request_lesson(subtitle_first=True, source_language="de")) == [
        ("Eins zwei drei vier zwei drei anders.", 0.0, 2.5),
    ]
    assert events == ["subtitles"]
    assert "subtitle_first_review" not in caplog.text


def test_manual_cue_with_contradictory_token_bounds_keeps_review_gate(subtitle_catalog, monkeypatch, caplog):
    events = set_captions(subtitle_catalog, "manual", "01.100", "Eins zwei drei vier.", "Zwei drei anders.")
    parse = extractor.parse_vtt_windows

    def parse_with_inconsistent_bounds(path):
        first, second = parse(path)
        # Keep the cue ranges valid but move the first lexical token backwards.
        misplaced = replace(second.tokens[0], start=0.1)
        return [first, replace(second, tokens=(misplaced, *second.tokens[1:]))]

    monkeypatch.setattr(extractor, "parse_vtt_windows", parse_with_inconsistent_bounds)

    response = request_lesson(subtitle_first=True, source_language="de")

    assert response.status_code == 200 and response.json()["source"] == "whisper"
    assert events == ["subtitles", "ffmpeg", "media", ("whisper", "de")]
    assert review_summary(caplog) == expected_counts(1, manual=1, ambiguous_revision=1, non_monotonic_timing=1)


@pytest.mark.parametrize("layout", ["out_of_order", "earlier_cue_overlaps"])
def test_manual_preservation_defers_to_legacy_for_contradictory_window_order(tmp_path, layout):
    first = ("00.000", "01.000", "Eins zwei drei vier.")
    second = ("01.100", "02.500", "Zwei drei anders.")
    cues = (second, first) if layout == "out_of_order" else (
        ("00.000", "02.000", "Andere Worte."), ("00.200", *first[1:]), second,
    )
    path = tmp_path / "synthetic.de.vtt"
    path.write_text(vtt(*cues))
    windows = extractor.parse_vtt_windows(path)
    reconstruct = extractor.reconstruct_caption_transcript

    assert reconstruct(windows, preserve_separated_cues=True) == reconstruct(windows)
