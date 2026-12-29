import re
import sys
from io import BytesIO

import pytest
from fastapi.testclient import TestClient

from app import app
from services.media import extractor
from test_subtitle_first import URL, VTT, assert_redacted, pipeline, request_lesson  # noqa: F401


FAILURE_LINE = re.compile(
    r"yt-dlp phase=subtitle_first_failure cause=(%s) http_status=(0|[1-5]\d\d) expected=(0|1)"
    % "|".join(extractor._SUBTITLE_FIRST_FAILURE_CAUSES)
)
LEAKS = ("fakeVid1234", "https://leak.invalid/watch?v=fakeVid1234", "fake-leak-token",
         "free text from upstream")


def yt_dlp_errors():
    from yt_dlp.networking import Response
    from yt_dlp.networking.exceptions import HTTPError, TransportError
    from yt_dlp.utils import DownloadError, ExtractorError, GeoRestrictedError, YoutubeDLError

    def http(status):
        return HTTPError(Response(BytesIO(b""), "https://example.invalid/", {}, status=status))

    def wrapped(error):
        # What YoutubeDL raises with ignoreerrors unset: DownloadError(msg, exc_info).
        return DownloadError(f"ERROR: {error}", (type(error), error, None))

    def reason(message, **options):
        return wrapped(ExtractorError(message, video_id="fakeVid1234", **options))

    return [
        (wrapped(GeoRestrictedError("Not available from your location", countries=["DE"])),
         ("geo_blocked", 0, 1)),
        (wrapped(ExtractorError("Unable to download", cause=http(403))), ("http_403", 403, 0)),
        (wrapped(ExtractorError("Unable to download", cause=http(429))), ("http_429", 429, 0)),
        (wrapped(ExtractorError("Unable to download", cause=http(500))), ("http_error", 500, 0)),
        (wrapped(ExtractorError("Video unavailable", cause=http(404))), ("http_error", 404, 0)),
        (wrapped(ExtractorError("Unable to download", cause=TransportError())),
         ("network_error", 0, 0)),
        (reason("Requested format is not available. Use --list-formats for a list of available "
                "formats", expected=True), ("no_formats", 0, 1)),
        (reason("No video formats found!"), ("no_formats", 0, 0)),
        (reason("This video is DRM protected", expected=True), ("no_formats", 0, 1)),
        (reason("The following content isn’t available, try again later", expected=True),
         ("rate_limited", 0, 1)),
        (reason("Your account has been rate-limited by YouTube"), ("rate_limited", 0, 0)),
        (reason("Sign in to confirm your age", expected=True), ("age_restricted", 0, 1)),
        (reason("This video may be inappropriate for some users."), ("age_restricted", 0, 0)),
        (reason("Private video. Sign in if you've been granted access", expected=True),
         ("private_video", 0, 1)),
        (reason("This video is private"), ("private_video", 0, 0)),
        (reason("Sign in to confirm you’re not a bot", expected=True), ("login_required", 0, 1)),
        (reason("Join this channel to get access to members-only content"),
         ("login_required", 0, 0)),
        (reason("Video unavailable. This video has been removed by the uploader", expected=True),
         ("video_unavailable", 0, 1)),
        (reason("This live event will begin in a few moments."), ("video_unavailable", 0, 0)),
        (reason("Premieres in 3 hours"), ("video_unavailable", 0, 0)),
        (reason("Something entirely new happened", expected=True), ("extractor_error", 0, 1)),
        (ExtractorError("Unwrapped and unmatched"), ("extractor_error", 0, 0)),
        (DownloadError("ERROR: postprocessing failed"), ("unknown", 0, 0)),
        (YoutubeDLError("bare"), ("unknown", 0, 0)),
        (RuntimeError("not from yt-dlp"), ("internal_error", 0, 0)),
    ]


@pytest.mark.providers
def test_cause_covers_every_label_in_precedence_order():
    seen = []
    for error, expected in yt_dlp_errors():
        assert extractor._subtitle_first_failure_cause(error) == expected, expected
        if expected[0] not in seen:
            seen.append(expected[0])
    assert tuple(seen) == extractor._SUBTITLE_FIRST_FAILURE_CAUSES


@pytest.mark.providers
def test_types_and_status_win_over_message_wording():
    from yt_dlp.networking import Response
    from yt_dlp.networking.exceptions import HTTPError, TransportError
    from yt_dlp.utils import ExtractorError, GeoRestrictedError

    forbidden = HTTPError(Response(BytesIO(b""), "https://example.invalid/", {}, status=403))
    cases = [
        (GeoRestrictedError("This video is private, sign in"), "geo_blocked"),
        (ExtractorError("No video formats found", cause=forbidden), "http_403"),
        (ExtractorError("Private video", cause=TransportError()), "network_error"),
        (ExtractorError("Requested format is not available, sign in"), "no_formats"),
        (ExtractorError("Content isn't available, try again later. Sign in"), "rate_limited"),
        (ExtractorError("Sign in to confirm your age. Private video"), "age_restricted"),
        (ExtractorError("PRIVATE VIDEO. SIGN IN"), "private_video"),
        (ExtractorError("Sign in. Video unavailable"), "login_required"),
    ]
    for error, cause in cases:
        assert extractor._subtitle_first_failure_cause(error)[0] == cause, cause
    # orig_msg only: wording that exists only in str(error) never decides the label.
    error = ExtractorError("Something new", video_id="Private video", ie="Video unavailable")
    assert "private video" in str(error).casefold()
    assert extractor._subtitle_first_failure_cause(error) == ("extractor_error", 0, 0)


def test_cause_is_unknown_without_yt_dlp(monkeypatch):
    for name in ("YoutubeDLError", "ExtractorError", "GeoRestrictedError", "HTTPError",
                 "TransportError"):
        monkeypatch.delitem(vars(extractor), name, raising=False)
    for module in ("yt_dlp", "yt_dlp.utils", "yt_dlp.networking", "yt_dlp.networking.exceptions"):
        monkeypatch.setitem(sys.modules, module, None)

    assert extractor._subtitle_first_failure_cause(RuntimeError("x")) == ("unknown", 0, 0)
    assert "ExtractorError" not in vars(extractor)


def fail_subtitle_probe(monkeypatch, error):
    downloader = vars(extractor)["YoutubeDL"]

    class FailingProbe(downloader):
        def extract_info(self, url, download):
            if self.options.get("skip_download"):
                raise error
            return super().extract_info(url, download)

    monkeypatch.setitem(vars(extractor), "YoutubeDL", FailingProbe)


def failure_lines(caplog):
    return [record.getMessage() for record in caplog.records
            if record.name == extractor.subtitle_first_failure_logger.name]


@pytest.mark.providers
@pytest.mark.parametrize("label", ["geo_blocked", "http_429", "private_video", "unknown",
                                   "internal_error"])
def test_endpoint_logs_one_fixed_cause_without_changing_the_fallback(
    pipeline, monkeypatch, caplog, capsys, label
):
    scenario, events, _ = pipeline
    error, (cause, status, expected) = next(
        case for case in yt_dlp_errors() if case[1][0] == label)
    fail_subtitle_probe(monkeypatch, error)
    scenario["media_error"] = True

    response = request_lesson(subtitle_first=True)

    assert response.status_code == 400
    assert response.json() == {"detail": "Media extraction failed"}
    assert events == ["ffmpeg", "media"]
    prior = [record.getMessage() for record in caplog.records if record.name == extractor.__name__]
    assert prior == ["yt-dlp phase=subtitle_first reason=download_failed",
                     "yt-dlp phase=media_download reason=download_failed"]
    line, = failure_lines(caplog)
    assert FAILURE_LINE.fullmatch(line)
    assert line == (f"yt-dlp phase=subtitle_first_failure cause={cause} "
                    f"http_status={status} expected={expected}")
    assert all(record.exc_info is None for record in caplog.records)
    output = capsys.readouterr()
    assert_redacted(response.text + caplog.text + output.out + output.err)


@pytest.mark.providers
def test_endpoint_failure_line_never_carries_upstream_text(pipeline, monkeypatch, caplog, capsys):
    from yt_dlp.utils import DownloadError, ExtractorError

    scenario, _, _ = pipeline
    upstream = " ".join(LEAKS)
    original = ExtractorError(upstream, expected=True, video_id=LEAKS[0])
    fail_subtitle_probe(monkeypatch, DownloadError(upstream, (ExtractorError, original, None)))
    scenario["tracks"] = {"en": {"ext": "vtt"}}

    response = request_lesson(subtitle_first=True)

    assert response.status_code == 200 and response.json()["source"] == "whisper"
    assert failure_lines(caplog) == [
        "yt-dlp phase=subtitle_first_failure cause=extractor_error http_status=0 expected=1"]
    output = capsys.readouterr()
    logged = caplog.text + output.out + output.err + "".join(
        repr(record.args) + record.getMessage() for record in caplog.records)
    for fragment in LEAKS:
        assert fragment not in logged


@pytest.mark.parametrize("route", ["/api/lesson/from-url", "/api/extract"])
def test_default_off_paths_never_log_a_failure_cause(pipeline, caplog, route):
    scenario, _, _ = pipeline
    scenario["probe_error"] = "download"
    body = {"url": URL, "subtitle_first": True} if route == "/api/extract" else {"url": URL}

    assert TestClient(app).post(route, json=body).status_code == 200
    assert failure_lines(caplog) == []
    assert "subtitle_first" not in caplog.text


def test_review_line_is_unchanged_and_no_failure_cause_without_download_failure(pipeline, caplog):
    scenario, _, _ = pipeline
    scenario["files"] = {"en": VTT.replace("04.500", "59.500")}

    assert request_lesson(subtitle_first=True).status_code == 200
    assert failure_lines(caplog) == []
    assert [record.getMessage() for record in caplog.records
            if record.name == extractor.subtitle_review_logger.name] == [
        "yt-dlp phase=subtitle_first_review language_match=matched rejected_tracks=1 "
        "manual=0 automatic=0 unknown=1 ambiguous_revision=0 non_monotonic_timing=0 "
        "invalid_utterance_timing=0 excessive_utterance_duration=1 adjacent_card_carryover=0"]
