"""Optional runtime dependencies (V2-R1, ADR-R-03).

The default install (``requirements.txt``) still has everything. A CORE-only
install (``requirements-core.txt``) leaves out the LOCAL AI and PROVIDERS
packages, and the features that need them answer 503 with a stable contract
instead of failing at import time.

Exactly one entry point, no plugin system:

- ``require(module, capability)`` imports ``module`` or raises
  ``OptionalDependencyMissing``.
- ``available(module)`` answers whether ``module`` could be imported, without
  importing it (so asking about torch never loads torch).
"""
from __future__ import annotations

import importlib
import importlib.util
import sys
from types import ModuleType

DEPENDENCY_MISSING = "dependency_missing"


class OptionalDependencyMissing(ImportError):
    """An optional dependency for ``capability`` is not installed.

    Subclasses ImportError so existing ``except ImportError`` handling keeps
    working exactly as it did before the split.
    """

    def __init__(self, capability: str, module: str):
        super().__init__(
            f"Optional dependency for {capability} is not installed",
            name=module,
        )
        self.capability = capability
        self.module = module

    def detail(self) -> dict[str, str]:
        """The stable 503 ``detail`` body. Names the capability, not the package."""
        return {
            "code": DEPENDENCY_MISSING,
            "capability": self.capability,
            "message": "This feature is not installed on this server.",
        }


def _is_missing(exc: ImportError, module: str) -> bool:
    # Only the requested module (or one of its parents) being absent counts as
    # "not installed". A broken install that fails on some other import is a
    # real error and must not be reported as an optional feature.
    missing = getattr(exc, "name", None)
    if not missing:
        return False
    return module == missing or module.startswith(missing + ".")


def require(module: str, capability: str) -> ModuleType:
    """Import ``module``; raise ``OptionalDependencyMissing`` if it is not installed."""
    try:
        return importlib.import_module(module)
    except ModuleNotFoundError as exc:
        if _is_missing(exc, module):
            raise OptionalDependencyMissing(capability, module) from exc
        raise


def available(module: str) -> bool:
    """True when ``module`` can be found. Never imports it (parents excepted)."""
    if module in sys.modules:
        return sys.modules[module] is not None
    try:
        return importlib.util.find_spec(module) is not None
    except (ImportError, ValueError):
        # find_spec imports parent packages for dotted names; a missing parent
        # means the module is not available.
        return False


class LazyExports:
    """Module attributes that come from an optional package, imported on first use.

    Use it as a module's PEP 562 ``__getattr__`` so ``module.Name`` keeps
    working (and stays patchable in tests), while importing the module itself
    no longer imports the optional package::

        _exports = LazyExports(globals(), "media.url_extraction",
                               {"YoutubeDL": ("yt_dlp", "YoutubeDL")})
        __getattr__ = _exports.__getattr__

    ``get(name)`` returns the current module attribute (a test's monkeypatch
    included) or imports and caches the real one.
    """

    def __init__(self, module_globals: dict, capability: str, exports: dict[str, tuple[str, str]]):
        self._globals = module_globals
        self.capability = capability
        self._exports = dict(exports)

    def __getattr__(self, name: str):
        try:
            module, attribute = self._exports[name]
        except KeyError:
            raise AttributeError(
                f"module {self._globals.get('__name__')!r} has no attribute {name!r}"
            ) from None
        value = getattr(require(module, self.capability), attribute)
        self._globals[name] = value
        return value

    def get(self, name: str):
        if name in self._globals:
            return self._globals[name]
        return self.__getattr__(name)
