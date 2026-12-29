import re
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
    ("00.100", "manual", 1),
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

@pytest.mark.parametrize("kind", ["manual", "automatic", "unknown", "mixed"])
def test_estimated_line_restart_only_changes_manual_subtitle_first(subtitle_catalog, kind):
    events = set_captions(
        subtitle_catalog, kind, "01.000",
        "Eins zwei drei vier.\nNoch ein Satz.", "Zwei drei anders.",
    )
    response = request_lesson(subtitle_first=True, source_language="de")
    assert response.status_code == 200
    if kind == "manual":
        assert lesson_rows(response)
        assert events == ["subtitles"]
    else:
        assert response.json()["source"] == "whisper"


@pytest.mark.parametrize(("start", "inline", "should_match"), [
    ("01.250", False, False),
    ("01.251", False, True),
    ("01.000", True, True),
    ("00.900", False, True),
])
def test_preservation_boundaries(tmp_path, start, inline, should_match):
    first = ("00.000", "01.000", "Eins zwei drei vier.\nNoch ein Satz.")
    second = (start, "02.500", "Zwei drei anders.")
    if inline:
        first = (*first[:2], "<00:00:00.010>Eins zwei drei vier.\nNoch ein Satz.")
    path = tmp_path / "synthetic.de.vtt"
    path.write_text(vtt(first, second))
    windows = extractor.parse_vtt_windows(path)
    reconstruct = extractor.reconstruct_caption_transcript
    old = reconstruct(windows)
    new = reconstruct(windows, preserve_separated_cues=True)
    if start == "01.251":
        assert all(d.action == "append" for d in old.reconstruction.decisions)
        assert "ambiguous_revision" not in old.quality_flags
        assert "non_monotonic_timing" in old.quality_flags
        assert "non_monotonic_timing" not in new.quality_flags
    elif should_match:
        assert new == old
    else:
        assert not new.requires_review


@pytest.mark.parametrize("touching", [False, True])
def test_manual_multiline_rolling_snapshot_keeps_legacy_deduplication(tmp_path, touching):
    path = tmp_path / "synthetic.de.vtt"
    cues = [("00.000", "02.000", "Eins zwei drei\nzwei drei vier.")]
    if touching:
        cues.append(("02.000", "03.000", "Drei vier und weiter."))
    path.write_text(vtt(*cues))
    windows = extractor.parse_vtt_windows(path)
    reconstruct = extractor.reconstruct_caption_transcript
    assert reconstruct(windows, preserve_separated_cues=True) == reconstruct(windows)


# Lines of one manual cue are displayed together. Without inline anchors they
# are relaxed from "possible revision" to plain append when a later line shares
# at most half of its own words with earlier lines.
_LETTERS = "bcdfghklmnprstvz"


def _pseudo_words():
    index = 0
    while True:
        value, word = index, ""
        for _ in range(3):
            value, digit = divmod(value, len(_LETTERS))
            word += _LETTERS[digit] + "ae"[digit % 2]
        yield word
        index += 1


def _cue_text(words, layout):
    """Build synthetic cue text from a layout of fixed words and placeholders."""
    return re.sub("_", lambda _: next(words), layout)


def _vtt_seconds(*cues):
    return "WEBVTT\n\n" + "\n\n".join(
        f"00:00:{start:06.3f} --> 00:00:{end:06.3f}\n{text}" for start, end, text in cues
    ) + "\n"


def _residuals(windows, manual=True):
    transcript = extractor.reconstruct_caption_transcript(windows, preserve_separated_cues=manual)
    decisions = transcript.reconstruction.decisions
    inside = cross = cursor = 0
    for window in windows:
        lines = decisions[cursor:cursor + len(window.line_decisions)]
        inside += sum(d.action == "preserve_ambiguous_content" for d in lines)
        cursor += len(window.line_decisions)
        cross += decisions[cursor].action == "preserve_ambiguous_content"
        cursor += 1
    assert cursor == len(decisions)
    words = [t for t in transcript.reconstruction.tokens if any(c.isalnum() for c in t.text)]
    back = [(a, b) for a, b in zip(words, words[1:]) if b.start + 0.02 < a.start]
    back_inside = sum(a.source_window == b.source_window for a, b in back)
    return (inside, cross, back_inside, len(back) - back_inside), transcript


def _parse(tmp_path, *cues):
    path = tmp_path / "synthetic.de.vtt"
    path.write_text(_vtt_seconds(*cues))
    return extractor.parse_vtt_windows(path)


def _sample3_replica(include_nested_opening):
    """Sanitized structural copy of sample 3's manual track; no real caption text.

    It keeps the recorded structure: two-line cues without inline anchors, one
    cue whose lines share one short function word and one content word in two
    runs (both lines end a sentence), and a touching chain whose middle cue
    shares two function words in one run across a wrapped sentence. The opening
    optionally keeps a 1.24 s cue that starts at 1.967 s inside a 5 s two-line
    cue (3.033 s before it ends), so the whole inner cue overlaps the outer one.
    """
    words = _pseudo_words()
    two_line = "und _ die _.\n_ _ _ _."
    plan = [(two_line, 0.12, 2.0)] * 3 + [
        ("der _ _ haus _ _.\nder _ haus _.", 0.2, 2.08),
    ] + [(two_line, 0.12, 2.0)] * 3 + [
        (two_line, 0.24, 5.04),
        ("und _ die ich habe _\nich habe _ _", 0.0, 4.32),
        ("und _ die _ _.", 0.0, 1.96),
    ] + [(two_line, 6.6, 2.0)] * 3
    cues = []
    if include_nested_opening:
        cues += [(0.0, 5.0, _cue_text(words, two_line)), (1.967, 3.207, _cue_text(words, "und _ _ _."))]
    clock = 5.0
    for layout, gap, duration in plan:
        start = clock + gap
        clock = start + duration
        cues.append((round(start, 3), round(clock, 3), _cue_text(words, layout)))
    return cues


def _set_manual_vtt(fixture, provenance, text):
    scenario, events, _, metadata = fixture
    track = {"ext": "vtt", "url": "https://synthetic.invalid/captions"}
    scenario.update(tracks={"de": track}, files={"de": text})
    if provenance in {"manual", "mixed"}:
        metadata["subtitles"] = {"de": [track]}
    if provenance in {"automatic", "mixed"}:
        metadata["automatic_captions"] = {"de": [dict(track)]}
    return events


def test_sample3_replica_keeps_review_only_for_nested_opening_cue(tmp_path):
    windows = _parse(tmp_path, *_sample3_replica(include_nested_opening=True))
    raw_line_ambiguity = sum(
        d.action == "preserve_ambiguous_content" for w in windows for d in w.line_decisions
    )

    residuals, transcript = _residuals(windows)

    assert raw_line_ambiguity == 2
    assert residuals == (0, 0, 1, 1)
    assert transcript.requires_review
    assert "non_monotonic_timing" in transcript.quality_flags
    assert "ambiguous_revision" not in transcript.quality_flags


def test_sample3_replica_without_nested_cue_is_clean(tmp_path):
    windows = _parse(tmp_path, *_sample3_replica(include_nested_opening=False))

    residuals, transcript = _residuals(windows)

    assert residuals == (0, 0, 0, 0)
    assert not transcript.requires_review


@pytest.mark.parametrize("include_nested_opening", [True, False])
def test_sample3_replica_lesson_gate(subtitle_catalog, include_nested_opening):
    text = _vtt_seconds(*_sample3_replica(include_nested_opening))
    events = _set_manual_vtt(subtitle_catalog, "manual", text)

    response = request_lesson(subtitle_first=True, source_language="de")

    if include_nested_opening:
        assert response.status_code == 200 and response.json()["source"] == "whisper"
        assert events == ["subtitles", "ffmpeg", "media", ("whisper", "de")]
    else:
        assert lesson_rows(response)
        assert events == ["subtitles"]


@pytest.mark.parametrize("provenance", ["automatic", "unknown", "mixed"])
def test_sample3_replica_relaxation_never_applies_outside_manual_tracks(subtitle_catalog, provenance):
    text = _vtt_seconds(*_sample3_replica(include_nested_opening=False))
    events = _set_manual_vtt(subtitle_catalog, provenance, text)

    response = request_lesson(subtitle_first=True, source_language="de")

    assert response.status_code == 200 and response.json()["source"] == "whisper"
    assert events == ["subtitles", "ffmpeg", "media", ("whisper", "de")]


def test_automatic_path_is_unchanged_by_line_relaxation(tmp_path):
    windows = _parse(tmp_path, *_sample3_replica(include_nested_opening=False))

    residuals, transcript = _residuals(windows, manual=False)

    assert residuals[0] == 2
    assert transcript == extractor.reconstruct_caption_transcript(windows)
    assert "ambiguous_revision" in transcript.quality_flags


@pytest.mark.parametrize(("layout", "relaxed"), [
    # exactly half of the later line is shared: relaxed
    ("der _ _ haus _ _.\nder _ haus _.", True),
    ("_ _ _ _ ich habe _\nich habe _ _", True),
    ("die _ und _ wir _.\ndie _ und _ wir _.", True),
    # more than half of the later line is shared: still ambiguous
    ("der _ _ haus _ und _.\nder _ haus und _.", False),
    ("der _ _ haus _.\nder _ haus.", False),
    # single-line revision with one changed word
    ("wir sehen uns morgen\nwir sehen uns heute", False),
    # three of five words repeated from the earlier line
    ("ich gehe heute nach\nich gehe morgen nach hause", False),
])
def test_line_relaxation_threshold(tmp_path, layout, relaxed):
    text = _cue_text(_pseudo_words(), layout)
    windows = _parse(tmp_path, (0.0, 2.0, "und erste die zeile."), (2.2, 4.2, text), (4.4, 6.4, "und letzte die zeile."))
    assert windows[1].line_decisions[1].action == "preserve_ambiguous_content"

    residuals, transcript = _residuals(windows)

    assert residuals == ((0, 0, 0, 0) if relaxed else (1, 1, 1, 0))
    assert ("ambiguous_revision" in transcript.quality_flags) is not relaxed
    assert transcript.requires_review is not relaxed


def test_suffix_prefix_fold_keeps_legacy_deduplication(tmp_path):
    windows = _parse(tmp_path, (0.0, 2.0, "Eins zwei drei\nzwei drei vier."), (2.2, 3.0, "Fünf sechs."))

    _, transcript = _residuals(windows)

    assert [d.action for d in windows[0].line_decisions] == ["append", "append_novel_suffix"]
    assert transcript.utterances[0]["text"] == "Eins zwei drei vier."


def test_inline_anchor_cue_is_not_relaxed(tmp_path):
    text = _cue_text(_pseudo_words(), "<00:00:02.500>der _ _ haus _ _.\nder _ haus _.")
    windows = _parse(tmp_path, (0.0, 2.0, "und erste die zeile."), (2.2, 4.2, text), (4.4, 6.4, "und letzte die zeile."))

    residuals, transcript = _residuals(windows)

    assert windows[1].has_inline_timestamps
    assert residuals[0] == 1
    assert "ambiguous_revision" in transcript.quality_flags


def test_overlapping_cue_is_not_relaxed(tmp_path):
    text = _cue_text(_pseudo_words(), "der _ _ haus _ _.\nder _ haus _.")
    windows = _parse(tmp_path, (0.0, 2.5, "und erste die zeile."), (2.2, 4.2, text), (4.4, 6.4, "und letzte die zeile."))

    residuals, transcript = _residuals(windows)

    assert residuals[0] == 1
    assert transcript.requires_review


@pytest.mark.parametrize("layout", ["next_cue_overlaps", "previous_cue_overlaps"])
def test_touching_reset_requires_both_cues_free_of_other_overlaps(tmp_path, layout):
    # A and B touch, but one of them also overlaps another cue, so the pair is
    # not strictly separated and must keep the legacy deduplication.
    first = (0.0, 1.0, "Eins zwei drei.")
    second = (1.0, 3.0, "zwei drei vier.")
    if layout == "next_cue_overlaps":
        cues = (first, second, (2.0, 4.0, "Fünf sechs sieben."))
    else:
        cues = ((0.0, 0.5, "Andere Worte hier."), (0.4, 1.0, first[2]), second)
    windows = _parse(tmp_path, *cues)
    assert all(d.action == "append" for w in windows for d in w.line_decisions)
    reconstruct = extractor.reconstruct_caption_transcript

    preserved = reconstruct(windows, preserve_separated_cues=True)

    assert preserved == reconstruct(windows)
    assert "append_novel_suffix" in [d.action for d in preserved.reconstruction.decisions]


def test_touching_reset_still_applies_to_isolated_cues(tmp_path):
    windows = _parse(tmp_path, (0.0, 1.0, "Eins zwei drei."), (1.0, 3.0, "zwei drei vier."), (3.2, 4.0, "Fünf."))
    reconstruct = extractor.reconstruct_caption_transcript

    preserved = reconstruct(windows, preserve_separated_cues=True)

    assert "append_novel_suffix" in [d.action for d in reconstruct(windows).reconstruction.decisions]
    assert "append_novel_suffix" not in [d.action for d in preserved.reconstruction.decisions]
