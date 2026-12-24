"""Capability registry and ``GET /api/capabilities`` report (V2-05 / C7).

One table says, for every optional capability, which Python modules and system
binaries it needs and which deployment-mode gate closes it. The same table is
used twice:

- endpoints call ``ensure_installed(name)`` (or ``missing_dependency(name)``)
  before doing any work, and answer the stable 503 ``dependency_missing``
  contract from ``services.runtime.optional``;
- ``report()`` derives each capability's ``{state, reason}`` from the same
  checks, so the report cannot say "available" while the endpoint answers 503,
  or the other way round (``tests/test_capabilities_contract.py`` proves it).

``state`` is ``available`` or ``unavailable``. ``reason`` (``None`` when
available) is one of:

- ``disabled_by_profile``: the deployment mode closes the route (the same
  ``require_personal_storage`` / ``require_provider_cost_controls`` gate the
  route depends on decides it);
- ``dependency_missing``: a module or binary is not installed;
- ``not_configured``: installed, but the operator has not configured it
  (only Azure assessment, which needs a key). An extension of spec 14 C7's
  reason list: the route already answers 503 ``not_configured`` for it;
- ``offline``: reserved by spec 14 C7 for providers whose reachability is
  probed. No capability probes the network today, so it is never reported.

Precedence follows the order a request meets the checks: profile gate first
(a FastAPI dependency), then installation, then configuration.

The report never contains module names, paths, versions, regions or keys:
only the capability names, their group and the state/reason codes.
"""
from __future__ import annotations

import shutil
from collections.abc import Callable, Mapping
from dataclasses import dataclass

from fastapi import HTTPException

from services.auth.identity import (
    DeploymentMode,
    RequestIdentity,
    require_personal_storage,
    require_provider_cost_controls,
)
from services.document_worker import CAPABILITIES as DOCUMENT_PARSERS
from services.runtime import optional
from services.runtime.optional import OptionalDependencyMissing

REPORT_VERSION = 1

AVAILABLE = "available"
UNAVAILABLE = "unavailable"
DEPENDENCY_MISSING = optional.DEPENDENCY_MISSING
DISABLED_BY_PROFILE = "disabled_by_profile"
NOT_CONFIGURED = "not_configured"
OFFLINE = "offline"
REASONS = (DISABLED_BY_PROFILE, DEPENDENCY_MISSING, NOT_CONFIGURED, OFFLINE)

# Install groups (backend/requirements-*.txt); "system" is an OS package.
CORE, LOCAL_AI, PROVIDERS, SYSTEM = "core", "local_ai", "providers", "system"

TTS_EDGE = "tts.edge"
LOCAL_WHISPER = "transcription.local_whisper"
FFMPEG = "media.ffmpeg"
AZURE_ASSESSMENT = "pronunciation.azure"
URL_EXTRACTION = "media.url_extraction"
MEDIA_DISCOVERY = "media.discovery"
SUBTITLE_ENRICHMENT = "media.subtitle_enrichment"
SEMANTIC_RETRIEVAL = "retrieval.semantic"
AZURE_MODULE = "azure.cognitiveservices.speech"


@dataclass(frozen=True)
class Capability:
    name: str
    group: str
    modules: tuple[str, ...] = ()
    binaries: tuple[str, ...] = ()
    # The route dependency that closes this capability in some deployment modes.
    profile_gate: Callable[[RequestIdentity], RequestIdentity] | None = None
    # True when the route also needs operator configuration (not_configured).
    configurable: bool = False


CAPABILITIES: tuple[Capability, ...] = (
    Capability(TTS_EDGE, PROVIDERS, modules=("edge_tts",)),
    Capability(LOCAL_WHISPER, LOCAL_AI, modules=("faster_whisper",)),
    Capability(FFMPEG, SYSTEM, binaries=("ffmpeg",)),
    Capability(AZURE_ASSESSMENT, PROVIDERS, modules=(AZURE_MODULE,),
               profile_gate=require_provider_cost_controls, configurable=True),
    Capability(URL_EXTRACTION, PROVIDERS, modules=("yt_dlp",), profile_gate=require_personal_storage),
    Capability(MEDIA_DISCOVERY, PROVIDERS, modules=("yt_dlp",)),
    # No route of its own: discovery runs without it (no enrichment), see subtitle_enrichment.py.
    Capability(SUBTITLE_ENRICHMENT, PROVIDERS, modules=("yt_dlp",)),
    Capability(SEMANTIC_RETRIEVAL, LOCAL_AI, modules=("sentence_transformers",),
               profile_gate=require_personal_storage),
    *(Capability(capability, CORE, modules=(module,)) for module, capability in DOCUMENT_PARSERS.values()),
)
BY_NAME: dict[str, Capability] = {capability.name: capability for capability in CAPABILITIES}

# Routes and the capabilities they need, in the order the route checks them.
# A request answers 503 for the FIRST capability in its chain that is unavailable.
ENDPOINTS: dict[tuple[str, str], tuple[str, ...]] = {
    ("POST", "/api/tts"): (TTS_EDGE,),
    ("POST", "/api/transcribe"): (LOCAL_WHISPER, FFMPEG),
    ("POST", "/api/assess"): (AZURE_ASSESSMENT, FFMPEG),
    # The media download always runs yt-dlp's FFmpegExtractAudio postprocessor.
    # The Whisper fallback (no usable subtitles) is conditional, so not a precondition.
    ("POST", "/api/extract"): (URL_EXTRACTION, FFMPEG),
    ("POST", "/api/lesson/from-url"): (URL_EXTRACTION, FFMPEG),
    ("POST", "/api/media/discover"): (MEDIA_DISCOVERY,),
    ("POST", "/api/chunks/search"): (SEMANTIC_RETRIEVAL,),
    ("POST", "/api/extract-doc"): tuple(capability for _module, capability in DOCUMENT_PARSERS.values()),
}


def missing_dependency(name: str) -> str | None:
    """The first module or binary ``name`` needs that is not installed, else None.

    Never imports anything (``optional.available`` uses find_spec); a binary is
    looked up on PATH exactly as subprocess will look it up.
    """
    capability = BY_NAME[name]
    for module in capability.modules:
        if not optional.available(module):
            return module
    for binary in capability.binaries:
        if shutil.which(binary) is None:
            return binary
    return None


def ensure_installed(name: str) -> None:
    """Raise the stable 503 ``OptionalDependencyMissing`` when ``name`` is not installed."""
    missing = missing_dependency(name)
    if missing is not None:
        raise OptionalDependencyMissing(name, missing)


def ffmpeg_not_found(exc: FileNotFoundError) -> bool:
    """Did running ffmpeg fail because ffmpeg is not installed?

    POSIX names the missing executable in ``exc.filename``; Windows (WinError 2)
    leaves it None, so fall back to the PATH lookup the report itself uses.
    Any other missing file (a temp file, say) is a real error.
    """
    if exc.filename == "ffmpeg":
        return True
    return exc.filename is None and missing_dependency(FFMPEG) is not None


def _closed_by_profile(capability: Capability, mode: DeploymentMode) -> bool:
    if capability.profile_gate is None:
        return False
    try:
        capability.profile_gate(RequestIdentity(mode=mode))
    except HTTPException:
        return True
    return False


def capability_state(name: str, mode: DeploymentMode, configured: Mapping[str, bool]) -> dict:
    capability = BY_NAME[name]
    if _closed_by_profile(capability, mode):
        reason = DISABLED_BY_PROFILE
    elif missing_dependency(name) is not None:
        reason = DEPENDENCY_MISSING
    elif capability.configurable and not configured.get(name, False):
        reason = NOT_CONFIGURED
    else:
        reason = None
    return {
        "group": capability.group,
        "state": AVAILABLE if reason is None else UNAVAILABLE,
        "reason": reason,
    }


def report(mode: DeploymentMode, configured: Mapping[str, bool]) -> dict:
    """The ``GET /api/capabilities`` body. A whitelist: names, groups, state codes."""
    return {
        "version": REPORT_VERSION,
        "deployment_mode": mode.value,
        "capabilities": {
            capability.name: capability_state(capability.name, mode, configured)
            for capability in CAPABILITIES
        },
    }
