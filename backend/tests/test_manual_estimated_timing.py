import pytest

from services.media import extractor
from test_manual_caption_cues import _cue_text, _parse, _pseudo_words, _set_manual_vtt, _vtt_seconds, lesson_rows
from test_subtitle_first import request_lesson
from test_subtitle_review_diagnostics import pipeline, subtitle_catalog  # noqa: F401

# Estimated line restarts are redistributed inside one isolated manual cue
# (#135). These cases pin the same-speaker and unambiguous-append guards and
# the remaining edges.


def _words(transcript):
    return [
        token for token in transcript.reconstruction.tokens
        if any(character.isalnum() for character in token.text)
    ]


def _manual(windows):
    return extractor.reconstruct_caption_transcript(windows, preserve_separated_cues=True)


def _legacy(windows):
    return extractor.reconstruct_caption_transcript(windows)


def _restart_cue(first, second):
    return (1.0, 3.0, f"{first}Eins zwei drei vier.\n{second}Fünf sechs sieben.")


def test_same_speaker_restart_is_redistributed(tmp_path):
    windows = _parse(tmp_path, _restart_cue("<v Anna>", "<v Anna>"), (3.5, 4.0, "Ende."))

    transcript = _manual(windows)

    starts = [token.start for token in _words(transcript)[:7]]
    assert starts == sorted(starts) and starts[0] == 1.0
    assert "non_monotonic_timing" in _legacy(windows).quality_flags
    assert "non_monotonic_timing" not in transcript.quality_flags


@pytest.mark.parametrize(("first", "second"), [
    ("<v Anna>", "<v Ben>"),
    ("<v Anna>", ""),
    ("", "<v Ben>"),
])
def test_speaker_switch_inside_cue_is_not_redistributed(tmp_path, first, second):
    windows = _parse(tmp_path, _restart_cue(first, second), (3.5, 4.0, "Ende."))

    transcript = _manual(windows)

    assert transcript.reconstruction.tokens == _legacy(windows).reconstruction.tokens
    assert "non_monotonic_timing" in transcript.quality_flags
    assert transcript.requires_review


def test_speaker_switch_lesson_falls_back_to_whisper(subtitle_catalog):
    text = _vtt_seconds(_restart_cue("<v Anna>", "<v Ben>"), (3.5, 4.0, "Ende."))
    events = _set_manual_vtt(subtitle_catalog, "manual", text)

    response = request_lesson(subtitle_first=True, source_language="de")

    assert response.status_code == 200 and response.json()["source"] == "whisper"
    assert events == ["subtitles", "ffmpeg", "media", ("whisper", "de")]


def test_same_speaker_restart_lesson_keeps_cue_bounds(subtitle_catalog):
    text = _vtt_seconds(_restart_cue("<v Anna>", "<v Anna>"), (3.5, 4.0, "Ende."))
    events = _set_manual_vtt(subtitle_catalog, "manual", text)

    rows = lesson_rows(request_lesson(subtitle_first=True, source_language="de"))

    assert events == ["subtitles"]
    assert rows[0][1] == 1.0 and rows[-1][2] == 4.0
    assert [row[1] for row in rows] == sorted(row[1] for row in rows)


def _threshold_cues(layout):
    text = _cue_text(_pseudo_words(), layout)
    return (0.0, 2.0, "und erste die zeile."), (2.2, 4.2, text), (4.4, 6.4, "und letzte die zeile.")


@pytest.mark.parametrize(("layout", "ambiguous"), [
    # exactly half of the later line is shared: relaxed to append, redistributed
    ("der _ _ haus _ _.\nder _ haus _.", False),
    # more than half is shared: still ambiguous, legacy timing kept
    ("der _ _ haus _ und _.\nder _ haus und _.", True),
])
def test_ambiguous_line_blocks_redistribution(tmp_path, layout, ambiguous):
    windows = _parse(tmp_path, *_threshold_cues(layout))
    assert windows[1].line_decisions[1].action == "preserve_ambiguous_content"

    transcript = _manual(windows)
    cue = [t for t in _words(transcript) if t.source_window == windows[1].window_id]

    starts = [token.start for token in cue]
    assert (starts == sorted(starts)) is not ambiguous
    assert cue[0].start == 2.2 and cue[-1].end == 4.2
    assert ("ambiguous_revision" in transcript.quality_flags) is ambiguous
    assert transcript.requires_review is ambiguous


@pytest.mark.parametrize(("layout", "source"), [
    ("der _ _ haus _ _.\nder _ haus _.", "subtitles"),
    ("der _ _ haus _ und _.\nder _ haus und _.", "whisper"),
])
def test_ambiguous_line_lesson_still_fails_review(subtitle_catalog, layout, source):
    events = _set_manual_vtt(subtitle_catalog, "manual", _vtt_seconds(*_threshold_cues(layout)))

    response = request_lesson(subtitle_first=True, source_language="de")

    assert response.status_code == 200 and response.json()["source"] == source
    assert events == (["subtitles"] if source == "subtitles" else ["subtitles", "ffmpeg", "media", ("whisper", "de")])


@pytest.mark.parametrize(("second", "repaired"), [
    # The second line restarts at the cue start: redistributed.
    ("00:00:01.000", True),
    # Two non-overlapping cues end-to-start: nothing runs backwards.
    ("00:00:03.000", False),
])
def test_rounding_boundary_keeps_exact_cue_bounds(tmp_path, second, repaired):
    # A 7-word cue over 1/3 s gives boundaries that are not exact in binary.
    text = "Eins zwei drei.\nVier fünf sechs sieben."
    if not repaired:
        text = "Eins zwei drei vier fünf sechs sieben."
    windows = _parse(tmp_path, (1.0, 1.0 + 1 / 3, text), (3.0, 3.5, "Ende."))

    transcript = _manual(windows)
    words = _words(transcript)[:7]

    assert words[0].start == 1.0 and words[-1].end == windows[0].end
    assert all(a.end == b.start for a, b in zip(words, words[1:]))
    assert "non_monotonic_timing" not in transcript.quality_flags
    assert (transcript == _legacy(windows)) is not repaired


def test_punctuation_stays_on_word_boundaries(tmp_path):
    windows = _parse(tmp_path, (0.0, 2.0, "Eins, zwei.\nDrei vier!"), (2.5, 3.0, "Ende."))

    tokens = [t for t in _manual(windows).reconstruction.tokens if t.source_window == windows[0].window_id]

    assert [(t.text, t.start, t.end) for t in tokens] == [
        ("Eins", 0.0, 0.5), (",", 0.5, 0.5), ("zwei", 0.5, 1.0), (".", 1.0, 1.0),
        ("Drei", 1.0, 1.5), ("vier", 1.5, 2.0), ("!", 2.0, 2.0),
    ]


def test_long_three_line_cue_keeps_word_order(tmp_path):
    words = _pseudo_words()
    lines = [" ".join(next(words) for _ in range(20)) + "." for _ in range(3)]
    windows = _parse(tmp_path, (0.0, 12.0, "\n".join(lines)), (12.5, 13.0, "Ende."))

    transcript = _manual(windows)
    words = _words(transcript)[:60]

    assert [token.text for token in words] == " ".join(lines).replace(".", "").split()
    assert [token.start for token in words] == pytest.approx([index * 0.2 for index in range(60)])
    assert words[-1].end == 12.0
    assert not transcript.requires_review


def test_default_off_path_ignores_speaker_guard(tmp_path):
    windows = _parse(tmp_path, _restart_cue("<v Anna>", "<v Anna>"), (3.5, 4.0, "Ende."))

    legacy = _legacy(windows)

    assert legacy == extractor.reconstruct_caption_transcript(windows, preserve_separated_cues=False)
    assert "non_monotonic_timing" in legacy.quality_flags


@pytest.mark.parametrize("provenance", ["automatic", "unknown", "mixed"])
def test_same_speaker_restart_outside_manual_tracks_is_unchanged(subtitle_catalog, provenance):
    text = _vtt_seconds(_restart_cue("<v Anna>", "<v Anna>"), (3.5, 4.0, "Ende."))
    events = _set_manual_vtt(subtitle_catalog, provenance, text)

    response = request_lesson(subtitle_first=True, source_language="de")

    assert response.status_code == 200 and response.json()["source"] == "whisper"
    assert events == ["subtitles", "ffmpeg", "media", ("whisper", "de")]
