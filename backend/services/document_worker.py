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
import tempfile
import zipfile
from pathlib import Path

log = logging.getLogger(__name__)
# Bound at import: tests that fake ffmpeg replace subprocess.run globally, and
# that stub must never stand in for the document sandbox.
_run_child = subprocess.run
_CHILD_ARGS = ("-E", "-s", "-m", "services.document_worker")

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


class DocumentDependencyMissing(RuntimeError):
    """The parser library for ``capability`` is not installed (CORE-only install).

    Same contract as V2-R1's ``OptionalDependencyMissing``: 503 with
    ``detail.code == "dependency_missing"`` and the capability, never the
    package name or a path.
    """

    CODE = "dependency_missing"

    def __init__(self, capability: str):
        super().__init__(f"Optional dependency for {capability} is not installed")
        self.capability = capability

    def detail(self) -> dict[str, str]:
        return {
            "code": self.CODE,
            "capability": self.capability,
            "message": "This feature is not installed on this server.",
        }


CAPABILITIES = {".pdf": ("pypdf", "document.pdf"), ".docx": ("docx", "document.docx")}
# Child stdout is UTF-8 JSON: at most 4 bytes per character, 6 for an escaped
# control character, plus the envelope.
_JSON_BYTES_PER_CHAR = 6
_JSON_ENVELOPE_BYTES = 4096


def max_output_bytes(max_chars: int) -> int:
    return max_chars * _JSON_BYTES_PER_CHAR + _JSON_ENVELOPE_BYTES


def _import_parser(ext: str):
    module, capability = CAPABILITIES[ext]
    try:
        return __import__(module)
    except ImportError as exc:
        # Only the parser package itself being absent means "not installed";
        # anything else (a broken transitive import) is a real error.
        if getattr(exc, "name", None) == module:
            raise DocumentDependencyMissing(capability) from exc
        raise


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


def extract_text(raw: bytes, ext: str, *, pdf_max_pages: int, docx_max_uncompressed: int,
                 max_chars: int | None = None) -> str:
    """Parse one document. Runs inside the child process.

    Stops as soon as the text exceeds ``max_chars`` (``document_too_large``),
    so a small upload cannot expand into an unbounded response.
    """
    budget = [max_chars if max_chars is not None else sys.maxsize]

    def take(text: str) -> str:
        budget[0] -= len(text)
        if budget[0] < 0:
            raise DocumentLimitError("document_too_large")
        return text

    def within_cap(text: str) -> str:  # separators count too
        if max_chars is not None and len(text) > max_chars:
            raise DocumentLimitError("document_too_large")
        return text

    if ext in CAPABILITIES:
        parser = _import_parser(ext)
    if ext == ".pdf":
        reader = parser.PdfReader(io.BytesIO(raw))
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
            parts.append(take(page.extract_text() or ""))
        return within_cap("\n\n".join(parts).strip())
    if ext == ".docx":
        check_docx_archive(raw, docx_max_uncompressed)
        document = parser.Document(io.BytesIO(raw))
        parts = []
        for paragraph in document.paragraphs:
            text = paragraph.text
            if text.strip():
                parts.append(take(text))
        return within_cap("\n".join(parts).strip())
    raise DocumentLimitError("document_unreadable")


def _apply_rlimits(memory_bytes: int, cpu_seconds: int, file_bytes: int | None = None) -> None:
    try:
        import resource
    except ImportError:  # Windows: timeout + concurrency slot only
        return
    limits = [("RLIMIT_AS", memory_bytes), ("RLIMIT_CPU", cpu_seconds),
              # stdin is already read; stdout/stderr are the parent's temp
              # files, so no file may grow past the output cap (SIGXFSZ).
              ("RLIMIT_NOFILE", 64)]
    if file_bytes is not None:
        limits.append(("RLIMIT_FSIZE", file_bytes))
    for name, value in limits:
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
    _apply_rlimits(config["memory_bytes"], config["cpu_seconds"],
                   max_output_bytes(config["max_chars"]))
    try:
        result = {"ok": True, "text": extract_text(
            raw, config["ext"],
            pdf_max_pages=config["pdf_max_pages"],
            docx_max_uncompressed=config["docx_max_uncompressed"],
            max_chars=config["max_chars"],
        )}
    except DocumentLimitError as exc:
        result = {"ok": False, "code": exc.code}
    except DocumentDependencyMissing as exc:
        result = {"ok": False, "code": DocumentDependencyMissing.CODE,
                  "capability": exc.capability}
    except MemoryError:
        result = {"ok": False, "code": "document_too_complex"}
    except ImportError as exc:  # parser present but its install is broken
        result = {"ok": False, "code": "document_worker_unavailable", "error": type(exc).__name__}
    except Exception as exc:  # untrusted input: parsers raise anything
        # lxml reports a failed allocation as a generic XMLSyntaxError; a peak
        # RSS at half the address-space cap means the limit, not bad syntax.
        code = ("document_too_complex" if _peak_rss_bytes() * 2 >= config["memory_bytes"]
                else "document_unreadable")
        result = {"ok": False, "code": code, "error": type(exc).__name__}
    sys.stdout.buffer.write(json.dumps(result, ensure_ascii=False).encode("utf-8"))
    sys.stdout.buffer.flush()  # a write past RLIMIT_FSIZE must fail loudly, not at exit
    return 0


def run_extraction(
    raw: bytes, ext: str, *, pdf_max_pages: int, docx_max_uncompressed: int,
    memory_bytes: int, cpu_seconds: int, timeout_seconds: int,
    max_chars: int = 1_000_000,
) -> str:
    """Extract text in a resource-limited child; raise DocumentLimitError."""
    config = json.dumps({
        "ext": ext, "pdf_max_pages": pdf_max_pages,
        "docx_max_uncompressed": docx_max_uncompressed,
        "memory_bytes": memory_bytes, "cpu_seconds": cpu_seconds, "max_chars": max_chars,
    })
    env = {key: os.environ[key] for key in _CHILD_ENV_KEYS if key in os.environ}
    output_cap = max_output_bytes(max_chars)
    # stdout/stderr go to temp files, not pipes: the parent checks the size
    # before reading a byte, so child output never lands in server memory
    # unbounded (and RLIMIT_FSIZE stops the child writing past the cap).
    with tempfile.TemporaryFile() as stdout, tempfile.TemporaryFile() as stderr:
        try:
            completed = _run_child(
                [sys.executable, *_CHILD_ARGS, config],
                input=raw, stdout=stdout, stderr=stderr, timeout=timeout_seconds,
                cwd=BACKEND_DIR, env=env, check=False,
            )
        except subprocess.TimeoutExpired as exc:  # run() has already killed the child
            log.warning("extract-doc: worker killed after %ss wall clock", timeout_seconds)
            raise DocumentLimitError("document_too_complex") from exc
        except OSError as exc:
            raise DocumentWorkerUnavailable("document worker could not start") from exc
        if completed.returncode != 0:
            stderr.seek(max(0, stderr.seek(0, os.SEEK_END) - 500))
            log.warning("extract-doc: worker exited %s: %r", completed.returncode, stderr.read())
            # A signal (SIGXCPU, SIGXFSZ, SIGKILL) or an interpreter abort under RLIMIT_AS.
            raise DocumentLimitError("document_too_complex")
        size = stdout.seek(0, os.SEEK_END)
        if size > output_cap:
            log.warning("extract-doc: worker output %s bytes exceeds %s", size, output_cap)
            raise DocumentLimitError("document_too_large")
        stdout.seek(0)
        payload = stdout.read()
    try:
        result = json.loads(payload.decode("utf-8"))
    except ValueError as exc:  # includes UnicodeDecodeError
        raise DocumentLimitError("document_unreadable") from exc
    if not isinstance(result, dict):
        raise DocumentLimitError("document_unreadable")
    if result.get("ok") is True and isinstance(result.get("text"), str):
        if len(result["text"]) > max_chars:
            raise DocumentLimitError("document_too_large")
        return result["text"]
    if result.get("code") == DocumentDependencyMissing.CODE:
        capability = result.get("capability")
        if capability in {cap for _module, cap in CAPABILITIES.values()}:
            raise DocumentDependencyMissing(capability)
        raise DocumentWorkerUnavailable("document worker reported an unknown capability")
    if result.get("code") == "document_worker_unavailable":
        log.error("extract-doc: parser import failed in the worker: %s", result.get("error"))
        raise DocumentWorkerUnavailable("document parser could not be imported")
    if result.get("error"):
        log.warning("extract-doc: parser raised %s", result["error"])
    code = result.get("code")
    raise DocumentLimitError(code if code in DOCUMENT_ERROR_CODES else "document_unreadable")


if __name__ == "__main__":
    sys.exit(_child_main())
