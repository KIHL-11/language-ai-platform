"""Server-side input and compute limits (V2-04, SEC-01..SEC-04).

One small module so every limit has one name, one env variable, one default
and one validation rule. ``load_resource_limits`` runs at import of ``app``;
an invalid value raises ``ValueError`` and the server refuses to start rather
than run with a silently ignored limit.

Only in-process state lives here (an upload size guard, one ASR slot, a TTS
sliding window). Persistent per-account quotas are deliberately out of scope:
they need storage (deferred with V2-03/P-2).
"""
from __future__ import annotations

import io
import json
import os
import threading
import time
import zipfile
from collections import OrderedDict, deque
from dataclasses import dataclass, fields
from typing import Mapping

from fastapi import HTTPException, UploadFile

MIB = 1024 * 1024
ENV_PREFIX = "LANGUAGE_AI_LIMIT_"
# Multipart framing (boundaries, part headers) around the one file part.
MULTIPART_OVERHEAD_BYTES = 64 * 1024
JSON_BODY_MAX_BYTES = 64 * 1024
ASR_RETRY_AFTER_SECONDS = 5


@dataclass(frozen=True, slots=True)
class ResourceLimits:
    transcribe_max_bytes: int = 25 * MIB
    transcribe_max_seconds: int = 10 * 60
    asr_concurrency: int = 1
    extract_doc_max_bytes: int = 10 * MIB
    pdf_max_pages: int = 200
    docx_max_uncompressed_bytes: int = 50 * MIB
    tts_max_chars: int = 2000
    tts_cloud_requests_per_minute: int = 30
    segment_max_chars: int = 2000
    ipa_max_chars: int = 64


# Upper bounds keep a typo (an extra zero or two) from disabling a limit.
_CEILINGS = {
    "transcribe_max_bytes": 512 * MIB,
    "transcribe_max_seconds": 4 * 60 * 60,
    "asr_concurrency": 16,
    "extract_doc_max_bytes": 256 * MIB,
    "pdf_max_pages": 10_000,
    "docx_max_uncompressed_bytes": 1024 * MIB,
    "tts_max_chars": 20_000,
    "tts_cloud_requests_per_minute": 10_000,
    "segment_max_chars": 20_000,
    "ipa_max_chars": 1024,
}


def env_name(field: str) -> str:
    return ENV_PREFIX + field.upper()


def load_resource_limits(environ: Mapping[str, str] | None = None) -> ResourceLimits:
    environ = os.environ if environ is None else environ
    values: dict[str, int] = {}
    for item in fields(ResourceLimits):
        name = env_name(item.name)
        raw = environ.get(name)
        if raw is None or raw.strip() == "":
            continue
        text = raw.strip()
        if not text.isdigit():
            raise ValueError(f"{name} must be a positive integer")
        value = int(text)
        if not 1 <= value <= _CEILINGS[item.name]:
            raise ValueError(f"{name} must be between 1 and {_CEILINGS[item.name]}")
        values[item.name] = value
    return ResourceLimits(**values)


def limit_error(status_code: int, code: str, message: str, headers=None) -> HTTPException:
    """Same ``detail={"code", "message"}`` contract as the existing TTS errors."""
    return HTTPException(
        status_code=status_code,
        detail={"code": code, "message": message},
        headers=headers,
    )


def upload_too_large(max_bytes: int) -> HTTPException:
    return limit_error(
        413, "upload_too_large", f"The request body exceeds the {max_bytes}-byte limit."
    )


async def read_upload_capped(upload: UploadFile, max_bytes: int) -> bytes:
    """Read at most ``max_bytes`` in chunks; one byte more is a 413."""
    chunks: list[bytes] = []
    total = 0
    while chunk := await upload.read(MIB):
        total += len(chunk)
        if total > max_bytes:
            raise upload_too_large(max_bytes)
        chunks.append(chunk)
    return b"".join(chunks)


class BodySizeLimitMiddleware:
    """Reject over-size request bodies on selected paths while they stream in.

    FastAPI parses (and spools) a multipart body before it resolves route
    dependencies, so without this an unauthenticated client could make the
    server read and spool an arbitrarily large body. A declared
    ``Content-Length`` over the cap is refused before reading anything; a
    chunked or understated body is cut off at the first byte over the cap.
    """

    def __init__(self, app, caps: Mapping[str, int]):
        self.app = app
        self.caps = dict(caps)

    async def __call__(self, scope, receive, send):
        cap = self.caps.get(scope.get("path", "")) if scope["type"] == "http" else None
        if cap is None:
            await self.app(scope, receive, send)
            return
        for key, value in scope.get("headers", ()):
            if key == b"content-length":
                try:
                    declared = int(value)
                except ValueError:
                    declared = -1
                if declared < 0 or declared > cap:
                    await _send_413(send, cap)
                    return
        received = 0

        async def limited_receive():
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > cap:
                    # FastAPI re-raises HTTPException from body parsing and
                    # the exception middleware renders it.
                    raise upload_too_large(cap)
            return message

        await self.app(scope, limited_receive, send)


async def _send_413(send, cap: int) -> None:
    body = json.dumps(
        {"detail": upload_too_large(cap).detail}, ensure_ascii=False
    ).encode("utf-8")
    await send(
        {
            "type": "http.response.start",
            "status": 413,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode("ascii")),
                (b"connection", b"close"),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})


class ConcurrencySlot:
    """Non-blocking per-process slot for local ASR (ffmpeg + Whisper).

    A second request gets 429 + Retry-After instead of queueing: a queued
    request would keep its upload in memory and a threadpool worker parked,
    so waiting requests would themselves become the resource exhaustion.
    """

    def __init__(self, size: int):
        self._semaphore = threading.BoundedSemaphore(size)

    def try_acquire(self) -> bool:
        return self._semaphore.acquire(blocking=False)

    def release(self) -> None:
        self._semaphore.release()


def asr_busy() -> HTTPException:
    return limit_error(
        429,
        "asr_busy",
        "Speech recognition is busy. Please retry shortly.",
        headers={"Retry-After": str(ASR_RETRY_AFTER_SECONDS)},
    )


class SlidingWindowLimiter:
    """In-process per-key request limiter (cloud TTS), bounded in memory.

    Process-local only: it resets on restart and is not shared between
    workers. Persistent per-account daily quotas are deferred work.
    """

    def __init__(self, limit: int, window_seconds: float = 60.0, max_keys: int = 10_000,
                 clock=time.monotonic):
        self.limit = limit
        self.window = window_seconds
        self.max_keys = max_keys
        self._clock = clock
        self._hits: OrderedDict[str, deque] = OrderedDict()
        self._lock = threading.Lock()

    def check(self, key: str) -> int | None:
        """Record one hit; return None if allowed, else seconds to wait."""
        now = self._clock()
        with self._lock:
            hits = self._hits.pop(key, None) or deque()
            while hits and now - hits[0] >= self.window:
                hits.popleft()
            retry_after = None
            if len(hits) >= self.limit:
                retry_after = max(1, int(self.window - (now - hits[0])) + 1)
            else:
                hits.append(now)
            self._hits[key] = hits
            while len(self._hits) > self.max_keys:
                self._hits.popitem(last=False)
            return retry_after


class DocumentLimitError(ValueError):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def check_docx_archive(raw: bytes, max_uncompressed: int) -> None:
    """Refuse a DOCX whose central directory declares too much data.

    Python's zipfile never inflates an entry past its declared ``file_size``,
    so the declared total bounds what python-docx can decompress.
    """
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            total = sum(item.file_size for item in archive.infolist())
    except (zipfile.BadZipFile, zipfile.LargeZipFile, ValueError, OSError) as exc:
        raise DocumentLimitError("document_unreadable") from exc
    if total > max_uncompressed:
        raise DocumentLimitError("document_too_large")
