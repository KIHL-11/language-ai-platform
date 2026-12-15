"""Isolated PDF/DOCX text extraction (V2-04 SEC-02, review r1 F1/F2).

The parent (``run_extraction``) sends the upload to a fresh child interpreter
(``python -m services.document_worker``) on stdin and reads one JSON object
from stdout. The child lowers its own RLIMIT_AS / RLIMIT_CPU before it
imports any parser, and the parent kills it after a wall-clock timeout, so a
small document that amplifies into gigabytes of XML or minutes of CPU costs
one bounded child, never the server process.

On platforms without ``resource`` (Windows) or where RLIMIT_AS is not
enforced (macOS), only the wall-clock timeout and the caller's concurrency
slot bound the child; that fallback is documented in
docs/V2-04-RESOURCE-LIMITS.md.

This module must stay importable without FastAPI so the child starts fast.
"""
from __future__ import annotations

import io
import json
import logging
import os
import subprocess
import sys
import zipfile
from pathlib import Path

log = logging.getLogger(__name__)
# Bound at import: tests that fake ffmpeg replace subprocess.run globally, and
# that stub must never stand in for the document sandbox.
_run_child = subprocess.run

BACKEND_DIR = Path(__file__).resolve().parent.parent
# Only what an interpreter needs to start; no credentials reach the child.
_CHILD_ENV_KEYS = ("PATH", "LANG", "LC_ALL", "LC_CTYPE", "SYSTEMROOT", "TEMP", "TMP", "TMPDIR")


DOCUMENT_ERROR_CODES = frozenset({
    "document_too_many_pages", "document_too_large", "document_too_complex", "document_unreadable",
})


class DocumentLimitError(ValueError):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


class DocumentWorkerUnavailable(RuntimeError):
    """The extraction child could not be started."""


def check_docx_archive(raw: bytes, max_uncompressed: int) -> None:
    """Refuse a DOCX whose central directory declares too much data.

    A cheap pre-check only (no decompression). It bounds neither peak memory
    (``ZipExtFile.read()`` inflates in one call before truncating to the
    declared size, so a lying header still costs memory) nor XML
    amplification; the child's rlimits and wall-clock timeout bound those.
    """
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            total = sum(item.file_size for item in archive.infolist())
    except (zipfile.BadZipFile, zipfile.LargeZipFile, ValueError, OSError) as exc:
        raise DocumentLimitError("document_unreadable") from exc
    if total > max_uncompressed:
        raise DocumentLimitError("document_too_large")


def extract_text(raw: bytes, ext: str, *, pdf_max_pages: int, docx_max_uncompressed: int) -> str:
    """Parse one document. Runs inside the child process."""
    if ext == ".pdf":
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(raw))
        pages = reader.pages
        if len(pages) > pdf_max_pages:
            raise DocumentLimitError("document_too_many_pages")
        if len(pages):
            pages[0]  # makes pypdf flatten the real page tree
        # For encrypted files len(reader.pages) is the unverified /Count, so
        # count the pages that were actually flattened and parsed.
        flattened = getattr(reader, "flattened_pages", None) or list(pages)
        parts = []
        for index, page in enumerate(flattened):
            if index >= pdf_max_pages:
                raise DocumentLimitError("document_too_many_pages")
            parts.append(page.extract_text() or "")
        return "\n\n".join(parts).strip()
    if ext == ".docx":
        import docx

        check_docx_archive(raw, docx_max_uncompressed)
        document = docx.Document(io.BytesIO(raw))
        return "\n".join(p.text for p in document.paragraphs if p.text.strip()).strip()
    raise DocumentLimitError("document_unreadable")


def _apply_rlimits(memory_bytes: int, cpu_seconds: int) -> None:
    try:
        import resource
    except ImportError:  # Windows: timeout + concurrency slot only
        return
    for name, value in (("RLIMIT_AS", memory_bytes), ("RLIMIT_CPU", cpu_seconds)):
        limit = getattr(resource, name, None)
        if limit is None:
            continue
        try:
            _soft, hard = resource.getrlimit(limit)
            if hard != resource.RLIM_INFINITY:
                value = min(value, hard)
            resource.setrlimit(limit, (value, hard))
        except (ValueError, OSError):  # e.g. not supported on this kernel
            pass


def _peak_rss_bytes() -> int:
    """This interpreter's own RSS high-water mark (Linux /proc; else 0).

    Not getrusage(): on Linux ru_maxrss survives fork+exec, so it would
    report the parent server's peak.
    """
    try:
        with open("/proc/self/status", encoding="ascii") as status:
            for line in status:
                if line.startswith("VmHWM:"):
                    return int(line.split()[1]) * 1024
    except (OSError, ValueError):
        pass
    return 0


def _child_main() -> int:
    config = json.loads(sys.argv[1])
    raw = sys.stdin.buffer.read()
    _apply_rlimits(config["memory_bytes"], config["cpu_seconds"])
    try:
        result = {"ok": True, "text": extract_text(
            raw, config["ext"],
            pdf_max_pages=config["pdf_max_pages"],
            docx_max_uncompressed=config["docx_max_uncompressed"],
        )}
    except DocumentLimitError as exc:
        result = {"ok": False, "code": exc.code}
    except MemoryError:
        result = {"ok": False, "code": "document_too_complex"}
    except Exception as exc:  # untrusted input: parsers raise anything
        # lxml reports a failed allocation as a generic XMLSyntaxError; a peak
        # RSS at half the address-space cap means the limit, not bad syntax.
        code = ("document_too_complex" if _peak_rss_bytes() * 2 >= config["memory_bytes"]
                else "document_unreadable")
        result = {"ok": False, "code": code, "error": type(exc).__name__}
    sys.stdout.buffer.write(json.dumps(result).encode("ascii"))
    return 0


def run_extraction(
    raw: bytes, ext: str, *, pdf_max_pages: int, docx_max_uncompressed: int,
    memory_bytes: int, cpu_seconds: int, timeout_seconds: int,
) -> str:
    """Extract text in a resource-limited child; raise DocumentLimitError."""
    config = json.dumps({
        "ext": ext, "pdf_max_pages": pdf_max_pages,
        "docx_max_uncompressed": docx_max_uncompressed,
        "memory_bytes": memory_bytes, "cpu_seconds": cpu_seconds,
    })
    env = {key: os.environ[key] for key in _CHILD_ENV_KEYS if key in os.environ}
    try:
        completed = _run_child(
            [sys.executable, "-E", "-s", "-m", "services.document_worker", config],
            input=raw, capture_output=True, timeout=timeout_seconds,
            cwd=BACKEND_DIR, env=env, check=False,
        )
    except subprocess.TimeoutExpired as exc:  # run() has already killed the child
        log.warning("extract-doc: worker killed after %ss wall clock", timeout_seconds)
        raise DocumentLimitError("document_too_complex") from exc
    except OSError as exc:
        raise DocumentWorkerUnavailable("document worker could not start") from exc
    if completed.returncode != 0:
        log.warning("extract-doc: worker exited %s: %r", completed.returncode,
                    completed.stderr[-500:])
        # A signal (SIGXCPU, SIGKILL) or an interpreter abort under RLIMIT_AS.
        raise DocumentLimitError("document_too_complex")
    try:
        result = json.loads(completed.stdout)
    except ValueError as exc:
        raise DocumentLimitError("document_unreadable") from exc
    if result.get("ok") is True and isinstance(result.get("text"), str):
        return result["text"]
    if result.get("error"):
        log.warning("extract-doc: parser raised %s", result["error"])
    code = result.get("code")
    raise DocumentLimitError(code if code in DOCUMENT_ERROR_CODES else "document_unreadable")


if __name__ == "__main__":
    sys.exit(_child_main())
