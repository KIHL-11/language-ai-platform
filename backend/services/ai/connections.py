"""Ephemeral grants. Cloud keys never fall back to personal environment values."""
import base64
from dataclasses import dataclass, field
import hashlib
import os
import secrets
from threading import RLock
import time
from urllib.parse import urlencode, urlsplit

from pydantic import SecretStr

from services.ai.contracts import Capabilities
from services.ai.mock_provider import MockAIProvider
from services.ai.providers import (
    Failure, GeminiFreeProvider, GroqFreeProvider, OllamaProvider, OpenRouterProvider, post,
)
from services.auth.identity import DeploymentMode, RequestIdentity


def batch_size():
    try:
        n = int(os.getenv("LESSON_AI_BATCH_SIZE", "6"))
        return n if 5 <= n <= 8 else 6
    except ValueError:
        return 6


def external_allowed():
    return os.getenv("AI_ALLOW_EXTERNAL") == "1" and not MockAIProvider.enabled()


@dataclass(frozen=True)
class Session:
    scope: str
    sid: str = field(repr=False)

    @property
    def personal(self):
        return self.scope == "personal"


def session_for(identity: RequestIdentity):
    if identity.mode == DeploymentMode.PERSONAL:
        return Session("personal", "local")
    if not identity.principal:
        raise Failure("authentication_required")
    return Session("cloud:" + identity.principal.user_id, identity.principal.session_id)


@dataclass(frozen=True, repr=False)
class Grant:
    providers: tuple
    expires: float = field(default_factory=lambda: time.monotonic() + 1800)
    nonce: str = field(default_factory=lambda: secrets.token_hex(16))


_lock = RLock()
_grants: dict[Session, Grant] = {}
_pending: dict[Session, tuple[str, SecretStr, float]] = {}
ADAPTERS = {"gemini": GeminiFreeProvider, "groq": GroqFreeProvider, "openrouter": OpenRouterProvider}


def _expire():
    for table in (_grants, _pending):
        for session, value in list(table.items()):
            until = value.expires if isinstance(value, Grant) else value[2]
            if until <= time.monotonic():
                table.pop(session)


def disconnect(session, everywhere=False):
    with _lock:
        for table in (_grants, _pending):
            for entry in list(table):
                if entry == session or (everywhere and entry.scope == session.scope):
                    table.pop(entry)


def current(session):
    with _lock:
        _expire()
        if MockAIProvider.enabled():
            return None
        return _grants.get(session)


def connect(session, provider, key=None, *, consent=False, free=False):
    if MockAIProvider.enabled():
        raise Failure("mock_mode")
    if provider != "ollama" and not (external_allowed() and consent and free):
        raise Failure("explicit_free_consent_required")
    with _lock:
        _expire()
        if session.personal:
            if provider not in ("ollama", "local_free_key") or key:
                raise Failure("account_mode_mismatch")
            # Read once per grant. Only an unset variable takes the default.
            chain = [OllamaProvider(session.scope, "personal",
                                    model=os.getenv("LESSON_AI_OLLAMA_MODEL", "qwen2.5:7b"))]
            if provider == "local_free_key":
                for name in ("gemini", "groq"):
                    raw = os.getenv("AI_" + name.upper() + "_FREE_KEY", "").strip()
                    if raw:
                        chain.append(ADAPTERS[name](session.scope, "personal", SecretStr(raw),
                                                    external=True, free_only=True))
                if len(chain) == 1:
                    raise Failure("missing_local_key")
        else:
            if provider not in ADAPTERS or not isinstance(key, str) or not valid_secret(key):
                raise Failure("invalid_connection")
            adapter = ADAPTERS[provider](session.scope, "user_connected", SecretStr(key),
                                         external=True, free_only=True)
            existing = current(session)
            chain = [adapter] + [p for p in (existing.providers if existing else ()) if p.provider != provider]
        if not all(p.is_configured() for p in chain):
            raise Failure("unverified_free_account")
        _pending.pop(session, None)
        _grants[session] = Grant(tuple(chain))


def valid_secret(value):
    return isinstance(value, str) and 12 <= len(value) <= 1024 and value.isascii() and all(32 < ord(c) < 127 for c in value)


def start_pkce(session, consent):
    origin = os.getenv("CLOUD_SESSION_ORIGIN", "")
    parsed = urlsplit(origin)
    if (session.personal or not consent or not external_allowed() or parsed.scheme != "https"
            or not parsed.hostname or parsed.username or origin != "https://" + parsed.netloc):
        raise Failure("oauth_disabled")
    state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    with _lock:
        _expire()
        _pending[session] = (state, SecretStr(verifier), time.monotonic() + 300)
    return "https://openrouter.ai/auth?" + urlencode({
        "callback_url": origin + "/ai-connect?state=" + state,
        "code_challenge": challenge, "code_challenge_method": "S256",
    })


def finish_pkce(session, state, code):
    with _lock:
        _expire()
        pending = _pending.get(session)
        if (not pending or not external_allowed() or not valid_secret(state) or not valid_secret(code)
                or not secrets.compare_digest(pending[0], state)):
            raise Failure("invalid_oauth_state")
        # Consume before I/O. Disconnect during exchange invalidates this reservation.
        reservation = ("", SecretStr(""), pending[2])
        _pending[session] = reservation
    result = post("https://openrouter.ai/api/v1/auth/keys", {
        "code": code, "code_verifier": pending[1].get_secret_value(), "code_challenge_method": "S256",
    })
    with _lock:
        _expire()
        if _pending.get(session) is not reservation or not isinstance(result, dict):
            raise Failure("invalid_exchange")
        connect(session, "openrouter", result.get("key"), consent=True, free=True)


def capabilities(session):
    grant = current(session)
    providers = tuple(p.provider for p in grant.providers if p.is_configured()
                      and (p.provider == "ollama" or external_allowed())) if grant else ()
    return Capabilities(
        mode="personal" if session.personal else "user_connected",
        connection_options=("ollama", "local_free_key") if session.personal else ("openrouter_pkce", "byok"),
        providers=providers, enabled=bool(providers), external_allowed=external_allowed(),
        external_requests=any(p != "ollama" for p in providers), batch_size=batch_size(),
        disabled_reason=None if providers else ("mock_mode" if MockAIProvider.enabled() else "provider_not_enabled"),
    )
