import glob
import logging
import math
import os
import shutil
import subprocess
import sys
import tempfile
import uuid
from collections import Counter
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from services.media.subtitles import get_subtitle_languages, parse_vtt_windows
from services.transcription.local_whisper import get_local_whisper_model, model_name_for_language
from services.transcript.rolling_captions import (
    cues_to_utterances,
    reconstruct_caption_transcript,
)
from services.transcript.utterances import whisper_words_to_utterances
from services.runtime import capabilities
from services.runtime.optional import LazyExports

# yt-dlp is a PROVIDERS dependency: imported on first use, not with this module.
# ``extractor.YoutubeDL`` and friends stay module attributes (and patchable).
_yt_dlp = LazyExports(
    globals(),
    "media.url_extraction",
    {
        "YoutubeDL": ("yt_dlp", "YoutubeDL"),
        "DownloadError": ("yt_dlp.utils", "DownloadError"),
        "download_range_func": ("yt_dlp.utils", "download_range_func"),
    },
)
__getattr__ = _yt_dlp.__getattr__


BACKEND_DIR = Path(__file__).resolve().parents[2]
MEDIA = BACKEND_DIR / "media"
MEDIA.mkdir(exist_ok=True)

UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)

logger = logging.getLogger(__name__)
subtitle_review_logger = logger.getChild("subtitle_review")

# Log vocabulary only. Reconstruction remains the authority for rejection.
_SUBTITLE_REVIEW_FLAGS = (
    "ambiguous_revision",
    "non_monotonic_timing",
    "invalid_utterance_timing",
    "excessive_utterance_duration",
    "adjacent_card_carryover",
)


class _DiscardYtDlpLogs:
    # Dependency messages can contain signed URLs, cookies, or command lines.
    def debug(self, message):
        pass

    warning = error = debug


def _is_requested_format_unavailable(error: Exception) -> bool:
    # The pinned yt-dlp wraps its format-selection ExtractorError in DownloadError.
    # Check the original message before yt-dlp adds the extractor name and video ID.
    exc_info = getattr(error, "exc_info", None)
    original = exc_info[1] if exc_info else error
    return getattr(original, "orig_msg", None) == (
        "Requested format is not available. Use --list-formats for a list of available formats"
    )


def get_whisper_model(source_language: str) -> str:
    return model_name_for_language(source_language)


def normalize_sentences(sentences: list[dict]) -> list[dict]:
    normalized = []
    for index, sentence in enumerate(sentences, start=1):
        normalized.append(
            {
                "id": index,
                "text": str(sentence.get("text", "")).strip(),
                "start": float(sentence.get("start", 0.0)),
                "end": float(sentence.get("end", 0.0)),
            }
        )
    return normalized


def cues_to_sentences(
    cues: list[tuple[float, float, str]], offset: float = 0.0
) -> list[dict]:
    return cues_to_utterances(cues, offset=offset)


def whisper_transcribe(path: str, source_language: str) -> list[dict]:
    model = get_local_whisper_model(source_language)

    segments, _ = model.transcribe(
        path,
        language=source_language,
        beam_size=1,
        condition_on_previous_text=False,
        word_timestamps=True,
    )
    return whisper_words_to_utterances(list(segments))


def separate_vocals(audio_path: str) -> str:
    base = os.path.splitext(os.path.basename(audio_path))[0]
    output_root = MEDIA / "_demucs"
    output_root.mkdir(parents=True, exist_ok=True)
    outdir = Path(tempfile.mkdtemp(prefix=f"{base}-", dir=output_root))
    try:
        subprocess.run(
            [
                sys.executable,
                "-m",
                "demucs",
                "--two-stems=vocals",
                "--mp3",
                "-o",
                str(outdir),
                audio_path,
            ],
            check=True,
            capture_output=True,
        )
        found = glob.glob(str(outdir / "*" / base / "vocals.mp3"))
        if not found:
            raise RuntimeError("Demucs did not produce a vocals file")
        destination = MEDIA / f"{base}.vocals.mp3"
        if destination.exists():
            destination.unlink()
        shutil.move(found[0], destination)
        return str(destination)
    finally:
        shutil.rmtree(outdir, ignore_errors=True)


def _select_vtt(paths: list[str], source_language: str) -> str:
    priorities = get_subtitle_languages(source_language)
    for language in priorities:
        suffix = f".{language}.vtt".lower()
        for path in paths:
            if path.lower().endswith(suffix):
                return path
    return sorted(paths)[0]


def _valid_caption_range(start: float, end: float) -> bool:
    return all(
        type(value) in (int, float) and math.isfinite(value) for value in (start, end)
    ) and 0 <= start < end


def _subtitle_track_kind(info: dict, tag: str, track: dict) -> str:
    matched_kinds = []
    url = track.get("url")
    for kind, field in (("manual", "subtitles"), ("automatic", "automatic_captions")):
        catalog = info.get(field)
        formats = catalog.get(tag) if isinstance(catalog, dict) else None
        if isinstance(formats, (list, tuple)) and any(
            candidate is track or (
                isinstance(candidate, dict)
                and isinstance(url, str)
                and bool(url)
                and candidate.get("url") == url
                and candidate.get("ext") == track["ext"]
            )
            for candidate in formats
        ):
            matched_kinds.append(kind)
    return matched_kinds[0] if len(matched_kinds) == 1 else "unknown"


def _subtitle_first_transcript(
    info: dict, video_id: str, languages: list[str], review_counts: Counter[str]
) -> tuple[dict | None, str]:
    tracks = info.get("requested_subtitles")
    title = info.get("title") or ""
    if not isinstance(title, str):
        return None, "invalid_track"
    if not tracks:
        return None, "missing_track"
    if not isinstance(tracks, dict):
        return None, "invalid_track"
    paths = {path.name: path for path in MEDIA.glob(f"{video_id}.*.vtt")}
    reason = "language_mismatch"
    for language in languages:
        for tag, track in tracks.items():
            if not isinstance(tag, str) or tag.lower() != language.lower():
                continue
            if not isinstance(track, dict) or track.get("ext") != "vtt":
                reason = "invalid_track"
                continue
            try:
                query = urlsplit(track.get("url") or "").query
            except (TypeError, ValueError, UnicodeError):
                reason = "invalid_track"
                continue
            if "tlang" in parse_qs(query, keep_blank_values=True):
                continue
            path = paths.get(f"{video_id}.{tag}.vtt")
            if path is None:
                reason = "missing_track"
                continue
            try:
                windows = parse_vtt_windows(path)
                if any(not _valid_caption_range(window.start, window.end) for window in windows):
                    reason = "invalid_timing"
                    continue
                kind = _subtitle_track_kind(info, tag, track)
                transcript = reconstruct_caption_transcript(
                    windows, preserve_separated_cues=kind == "manual"
                )
                if transcript.requires_review:
                    reason = "requires_review"
                    review_counts["rejected_tracks"] += 1
                    review_counts[kind] += 1
                    review_counts.update(
                        flag for flag in _SUBTITLE_REVIEW_FLAGS if flag in transcript.quality_flags
                    )
                    continue
                rows = transcript.utterances
                if not rows or any(
                    not isinstance(row["text"], str) or not row["text"].strip()
                    for row in rows
                ):
                    reason = "empty_transcript"
                    continue
                if any(not _valid_caption_range(row["start"], row["end"]) for row in rows):
                    reason = "invalid_timing"
                    continue
                if any(current["start"] < previous["start"] for previous, current in zip(rows, rows[1:])):
                    reason = "invalid_timing"
                    continue
                return {
                    "title": title,
                    "audio_url": None,
                    "sentences": normalize_sentences(rows),
                    "source": "subtitles",
                    "vocals": None,
                    "transcript_quality_flags": list(transcript.quality_flags),
                }, ""
            except Exception:
                reason = "parse_failed"
    return None, reason


def _cleanup_job_files(video_id: str, keep: str | None = None) -> None:
    keep_path = Path(keep).resolve() if keep else None
    for path in MEDIA.glob(f"{video_id}*"):
        try:
            if keep_path is not None and path.resolve() == keep_path:
                continue
            if path.is_file() or path.is_symlink():
                path.unlink(missing_ok=True)
        except OSError:
            pass


def ensure_runnable() -> None:
    """503 before any work when URL extraction cannot run on this server.

    yt-dlp first (``media.url_extraction``; a patched ``YoutubeDL`` counts as
    installed), then ffmpeg (``media.ffmpeg``): every media download runs the
    FFmpegExtractAudio postprocessor, which otherwise fails late as a 400.
    """
    _yt_dlp.get("YoutubeDL")
    capabilities.ensure_installed(capabilities.FFMPEG)


def extract_media(
    url: str,
    start: float | None,
    end: float | None,
    vocals: bool = False,
    source_language: str = "en",
    *,
    subtitle_first: bool = False,
) -> dict:
    # Resolved before any work: without yt-dlp this raises OptionalDependencyMissing (503).
    YoutubeDL = _yt_dlp.get("YoutubeDL")
    DownloadError = _yt_dlp.get("DownloadError")
    download_range_func = _yt_dlp.get("download_range_func")
    subtitle_languages = get_subtitle_languages(source_language)
    video_id = uuid.uuid4().hex[:10]
    is_bilibili = "bilibili.com" in url or "b23.tv" in url
    accept_language = (
        "de-DE,de;q=0.9,en;q=0.8" if source_language == "de" else "en-US,en;q=0.9,zh-CN;q=0.8"
    )
    common_options = {
        "outtmpl": str(MEDIA / f"{video_id}.%(ext)s"),
        "quiet": True,
        "noprogress": True,
        "logger": _DiscardYtDlpLogs(),
        "noplaylist": True,
        "socket_timeout": 30,
        "http_headers": {
            "User-Agent": UA,
            "Accept-Language": accept_language,
            "Referer": "https://www.bilibili.com/" if is_bilibili else url,
        },
    }
    if node_path := shutil.which("node"):
        common_options["js_runtimes"] = {"deno": {}, "node": {"path": node_path}}

    cookie_file = os.getenv("YT_COOKIES_FILE")
    if not cookie_file:
        candidate = BACKEND_DIR / "cookies.txt"
        if candidate.exists():
            cookie_file = str(candidate)
    if cookie_file and os.path.exists(cookie_file):
        common_options["cookiefile"] = cookie_file

    cookie_browser = os.getenv("YT_COOKIES_BROWSER")
    if cookie_browser:
        common_options["cookiesfrombrowser"] = (cookie_browser,)

    subtitle_options = {
        **common_options,
        "writesubtitles": True,
        "writeautomaticsub": True,
        "subtitleslangs": subtitle_languages,
        "subtitlesformat": "vtt",
        "skip_download": True,
        "retries": 0,
        "fragment_retries": 0,
    }
    if subtitle_first:
        review_counts: Counter[str] = Counter()
        try:
            try:
                with YoutubeDL(subtitle_options) as downloader:
                    subtitle_info = downloader.extract_info(url, download=True)
            except Exception:
                reason = "download_failed"
            else:
                try:
                    result, reason = _subtitle_first_transcript(
                        subtitle_info, video_id, subtitle_languages, review_counts
                    )
                except Exception:
                    reason = "invalid_track"
                else:
                    if result is not None:
                        return result
            logger.warning("yt-dlp phase=subtitle_first reason=%s", reason)
        finally:
            _cleanup_job_files(video_id)
            if review_counts["rejected_tracks"]:
                subtitle_review_logger.warning(
                    "yt-dlp phase=subtitle_first_review language_match=matched rejected_tracks=%d "
                    "manual=%d automatic=%d unknown=%d ambiguous_revision=%d "
                    "non_monotonic_timing=%d invalid_utterance_timing=%d "
                    "excessive_utterance_duration=%d adjacent_card_carryover=%d",
                    review_counts["rejected_tracks"],
                    review_counts["manual"],
                    review_counts["automatic"],
                    review_counts["unknown"],
                    *(review_counts[flag] for flag in _SUBTITLE_REVIEW_FLAGS),
                )
        capabilities.ensure_installed(capabilities.FFMPEG)
    else:
        try:
            with YoutubeDL(subtitle_options) as downloader:
                downloader.extract_info(url, download=True)
        except DownloadError:
            logger.warning("yt-dlp phase=subtitle_extraction reason=download_failed")
            _cleanup_job_files(video_id)
        except Exception:
            logger.warning("yt-dlp phase=subtitle_extraction reason=extraction_failed")
            _cleanup_job_files(video_id)
            raise RuntimeError("Subtitle extraction failed") from None

    media_options = {
        **common_options,
        "format": "18/bestaudio/best",
        "postprocessors": [
            {
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": "128",
            }
        ],
        "retries": 5,
        "fragment_retries": 5,
    }

    keep_audio = None
    try:
        try:
            if start is not None and end is not None and end > start:
                media_options["download_ranges"] = download_range_func(
                    None, [(start, end)]
                )
                media_options["force_keyframes_at_cuts"] = True
            with YoutubeDL(media_options) as downloader:
                info = downloader.extract_info(url, download=True)
        except Exception as error:
            if isinstance(error, DownloadError) and _is_requested_format_unavailable(error):
                logger.warning("yt-dlp phase=format_selection reason=format_unavailable")
                raise DownloadError("Requested media format is unavailable") from None
            logger.warning("yt-dlp phase=media_download reason=download_failed")
            raise DownloadError("Media download failed") from None

        mp3_paths = glob.glob(str(MEDIA / f"{video_id}*.mp3"))
        audio_file = os.path.basename(mp3_paths[0]) if mp3_paths else None
        offset = start if start is not None and end is not None else 0.0
        vocals_ok = None

        if vocals and audio_file:
            try:
                vocals_path = separate_vocals(str(MEDIA / audio_file))
                audio_file = os.path.basename(vocals_path)
                vocals_ok = True
            except Exception:
                vocals_ok = False

        sentences = []
        source = None
        transcript_quality_flags: list[str] = []
        vtt_paths = [] if subtitle_first else glob.glob(str(MEDIA / f"{video_id}*.vtt"))
        if vtt_paths:
            windows = parse_vtt_windows(_select_vtt(vtt_paths, source_language))
            if start is not None and end is not None:
                windows = [window for window in windows if window.end > start and window.start < end]
            transcript = reconstruct_caption_transcript(windows, offset=offset)
            transcript_quality_flags = list(transcript.quality_flags)
            sentences = [] if transcript.requires_review else list(transcript.utterances)
            if sentences:
                source = "subtitles"

        if not sentences and audio_file:
            sentences = whisper_transcribe(str(MEDIA / audio_file), source_language)
            if sentences:
                source = "whisper"
                if transcript_quality_flags:
                    transcript_quality_flags.append("subtitle_fallback_to_whisper")

        if source and audio_file:
            keep_audio = str(MEDIA / audio_file)

        return {
            "title": info.get("title", ""),
            "audio_url": f"/media/{audio_file}" if keep_audio else None,
            "sentences": normalize_sentences(sentences),
            "source": source,
            "vocals": vocals_ok,
            "transcript_quality_flags": sorted(set(transcript_quality_flags)),
        }
    finally:
        _cleanup_job_files(video_id, keep=keep_audio)


run_extract = extract_media
