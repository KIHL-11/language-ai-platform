"""Fixed endpoints, no SDK retries, redirects, proxy inheritance or paid fallback."""
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import hashlib
import os
import json
import math
import re

import requests
from pydantic import SecretStr

from services.ai.contracts import Mode, T, Task


class Failure(Exception):
    def __init__(self, reason: str, delay: int | None = None):
        super().__init__(reason)
        self.reason, self.delay = reason, delay


def retry_after(value: str) -> int:
    try:
        if value.isdecimal() and len(value) < 12:
            return max(1, int(value))
        date = parsedate_to_datetime(value)
        return max(1, math.ceil((date - datetime.now(timezone.utc)).total_seconds()))
    except (TypeError, ValueError, OverflowError):
        return 60


def post(url, payload, headers=None):
    try:
        with requests.Session() as session:
            session.trust_env = False
            response = session.post(url, json=payload, headers=headers or {},
                                    timeout=(4, 60), allow_redirects=False)
        if response.status_code == 429:
            raise Failure("rate_limited", retry_after(response.headers.get("Retry-After", "")))
        if response.status_code in (401, 403):
            raise Failure("authorization_failed")
        if response.status_code == 402:
            raise Failure("quota_exhausted")
        if response.status_code != 200:
            raise Failure("provider_error")
        if len(response.content) > 1_000_000:
            raise Failure("response_too_large")
        return response.json()
    except requests.Timeout:
        raise Failure("timeout") from None
    except (ValueError, requests.RequestException):
        raise Failure("provider_error") from None


def approved_key(key: SecretStr) -> bool:
    # Gemini/Groq identifiers are shared by free and billed projects. Pin only
    # administrator-verified, billing-disabled credentials (never store the key).
    digest = hashlib.sha256(key.get_secret_value().encode()).hexdigest()
    return digest in os.getenv("AI_VERIFIED_FREE_KEY_SHA256", "").split(",")


def schema_prompt(prompt, schema):
    return prompt + "\nJSON schema: " + json.dumps(schema)


class Provider:
    provider: str
    model: str
    url: str
    sampling_cache_version = ""

    def __init__(self, owner_scope: str, mode: Mode, key: SecretStr | None = None, *,
                 external=False, free_only=False):
        self.owner_scope, self.mode = owner_scope, mode
        self._key = key
        self.external, self.free_only = external, free_only

    def is_configured(self):
        personal = self.mode == "personal"
        if not (self.owner_scope == "personal" if personal else self.owner_scope.startswith("cloud:")):
            return False
        return bool(self.external and self.free_only and self._key and
                    (not personal if self.provider == "openrouter" else approved_key(self._key))
                    and self.model in FREE_MODELS[self.provider])

    def health_check(self):
        # Passive readiness only. Never spend an inference on a probe.
        return self.is_configured()

    def generate_structured(self, task_type: Task, system_prompt: str, user_prompt: str,
                            response_model: type[T], max_retries: int = 0) -> T:
        if not self.is_configured() or max_retries or task_type not in ("translation", "language_intelligence"):
            raise Failure("policy_denied")
        schema = response_model.model_json_schema()
        messages = [{"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt}]
        try:
            content = self._generate(messages, schema)
            if not isinstance(content, str) or (self._key and self._key.get_secret_value() in content):
                raise Failure("invalid_schema")
            return response_model.model_validate_json(content)
        except (ValueError, IndexError, KeyError, TypeError):
            raise Failure("invalid_schema") from None

    def _generate(self, messages, schema):
        messages[0]["content"] = schema_prompt(messages[0]["content"], schema)
        body = {"model": self.model, "messages": messages, "temperature": 0, "max_tokens": 4096,
                "response_format": {"type": "json_object"}}
        if self.provider == "openrouter":
            body["provider"] = {"allow_fallbacks": False, "max_price": {"prompt": 0, "completion": 0, "request": 0}}
        headers = {"Authorization": "Bearer " + self._key.get_secret_value()}
        return post(self.url, body, headers)["choices"][0]["message"]["content"]


class OllamaProvider(Provider):
    provider = "ollama"
    url = "http://127.0.0.1:11434/api/chat"
    sampling_cache_version = "sampling-v3"

    def __init__(self, owner_scope: str, mode: Mode, *, model: str):
        super().__init__(owner_scope, mode)
        # Permit a simple local name and optional tag, with no registry or path.
        component = r"[A-Za-z0-9]+(?:[._-][A-Za-z0-9]+)*"
        if (len(model) > 128 or not re.fullmatch(rf"{component}(?::{component})?", model)
                or re.search(r"(?:^|[.:_-])cloud(?:$|[.:_-])", model, re.IGNORECASE)):
            raise Failure("invalid_ollama_model")
        self._model = model

    @property
    def model(self) -> str:
        return self._model

    def is_configured(self):
        return self.mode == "personal" and self.owner_scope == "personal"

    def _generate(self, messages, schema):
        messages[0]["content"] = schema_prompt(messages[0]["content"], schema)
        result = post(self.url, {"model": self.model, "stream": False, "messages": messages,
                                 "format": schema, "options": {"temperature": 0, "num_predict": 4096,
                                                               "repeat_penalty": 1.1}})
        # Exact identity keeps the existing adapter model cache and proof attribution valid.
        if not isinstance(result, dict) or result.get("model") != self.model:
            raise Failure("invalid_response_model")
        return result["message"]["content"]


class GeminiFreeProvider(Provider):
    provider = "gemini"
    model = "gemini-2.5-flash-lite"
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"

    def _generate(self, messages, schema):
        body = {
            "systemInstruction": {"parts": [{"text": messages[0]["content"]}]},
            "contents": [{"role": "user", "parts": [{"text": messages[1]["content"]}]}],
            "generationConfig": {"responseMimeType": "application/json", "responseJsonSchema": schema,
                                 "temperature": 0, "maxOutputTokens": 4096},
        }
        result = post(self.url, body, {"x-goog-api-key": self._key.get_secret_value()})
        return result["candidates"][0]["content"]["parts"][0]["text"]


class GroqFreeProvider(Provider):
    provider = "groq"
    model = "llama-3.1-8b-instant"
    url = "https://api.groq.com/openai/v1/chat/completions"


class OpenRouterProvider(Provider):
    provider = "openrouter"
    model = "openrouter/free"
    url = "https://openrouter.ai/api/v1/chat/completions"


FREE_MODELS = {"openrouter": ("openrouter/free",), "groq": ("llama-3.1-8b-instant",),
               "gemini": ("gemini-2.5-flash-lite",)}
