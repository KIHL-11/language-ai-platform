"""Edge TTS provider (PROVIDERS group), imported lazily (V2-R1 C1).

``edge_tts`` and ``aiohttp`` are no longer imported with ``app``. ``synthesize``
imports edge-tts on first use and raises ``OptionalDependencyMissing``
(503 ``dependency_missing``, capability ``tts.edge``) when it is not installed.

The upstream exception types that ``/api/tts`` maps to its stable error codes
are module attributes resolved on first access. When the package that defines
one is not installed, the attribute is a local placeholder class: nothing can
raise the real type then, so the ``except`` clauses in ``api_tts`` simply never
match, and the error-mapping order stays exactly as it was.
"""
from __future__ import annotations

from services.runtime.optional import OptionalDependencyMissing, require

CAPABILITY = "tts.edge"

# name -> (module, attribute, placeholder base name or None)
_EXCEPTIONS = {
    "ClientError": ("aiohttp", "ClientError", None),
    "ClientResponseError": ("aiohttp", "ClientResponseError", "ClientError"),
    "EdgeTTSException": ("edge_tts.exceptions", "EdgeTTSException", None),
    "NoAudioReceived": ("edge_tts.exceptions", "NoAudioReceived", "EdgeTTSException"),
    "WebSocketError": ("edge_tts.exceptions", "WebSocketError", "EdgeTTSException"),
}
EXCEPTION_NAMES = tuple(_EXCEPTIONS)


class _ProviderNotInstalled(Exception):
    """Base of the placeholders. Accepts any constructor arguments."""

    def __init__(self, *args, status=None, **_kwargs):
        super().__init__(*args)
        self.status = status


def _placeholder(name: str) -> type:
    base_name = _EXCEPTIONS[name][2]
    if base_name is None:
        base = _ProviderNotInstalled
    else:
        # The cached base, so every placeholder shares one EdgeTTSException / ClientError.
        base = globals()[base_name] if base_name in globals() else __getattr__(base_name)
    return type(name, (base,), {"__module__": __name__, "__qualname__": name})


def __getattr__(name: str):
    if name not in _EXCEPTIONS:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module, attribute, _base = _EXCEPTIONS[name]
    try:
        value = getattr(require(module, CAPABILITY), attribute)
    except OptionalDependencyMissing:
        value = _placeholder(name)
    globals()[name] = value
    return value


async def synthesize(text: str, voice: str, rate: str):
    """合成音频，同时收集每个词的时间点（WordBoundary）。``rate`` 是 edge-tts 的百分比字符串。"""
    edge_tts = require("edge_tts", CAPABILITY)
    communicate = edge_tts.Communicate(text, voice, rate=rate, boundary="WordBoundary")
    audio = bytearray()
    marks = []
    async for chunk in communicate.stream():
        if chunk["type"] == "audio":
            audio.extend(chunk["data"])
        elif chunk["type"] == "WordBoundary":
            # offset / duration 单位是 100 纳秒（tick），换算成秒
            marks.append({
                "t": chunk["offset"] / 1e7,
                "d": chunk["duration"] / 1e7,
                "w": chunk["text"],
            })
    return bytes(audio), marks
