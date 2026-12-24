"""Synthetic German tests for Ollama sampling and provider cache compatibility."""
from datetime import datetime, timezone
from hashlib import sha256
import json

import pytest

from services.ai import connections as ai, gateway
from services.ai.contracts import Envelope, Meta
from services.ai.runtime import Runtime, cache_key
from test_ai_p0c import DE, KEY, connect, http, lesson  # noqa: F401 (fixture)


def test_ollama_sampling_options_and_cache_isolation(http):
    calls = http()
    assert connect(action="connect", provider="ollama").status_code == 200
    runtime = Runtime("personal")
    text = json.dumps([{"id": 1, "text": DE}], ensure_ascii=False, separators=(",", ":"))
    namespace = f"{gateway.VERSION}|de|en|ollama|qwen2.5:7b"
    old_key = cache_key(text, "translation", namespace)
    new_key = cache_key(text, "translation", namespace + "|sampling-v2")
    old_rows = [{"id": 1, "zh-CN": "我留出了时间。", "other": "I set aside time."}]
    runtime.put(old_key, Envelope(
        status="real_success", data=old_rows,
        meta=Meta(provider="ollama", model="qwen2.5:7b", prompt_version=gateway.VERSION,
                  analyzed_at=datetime.now(timezone.utc)),
    ))
    assert runtime.get(new_key) is None

    first = lesson(german=True)["analysis"]["1"]
    assert len(calls) == 2
    assert all(call["json"]["options"] == {
        "temperature": 0, "num_predict": 4096, "repeat_penalty": 1.1,
    } for _, call in calls)
    fresh = first["translations"]["en"]
    assert fresh["status"] == "real_success" and fresh["data"] == "I reserved time."
    assert not fresh["meta"]["cached"]
    assert runtime.get(old_key).data == old_rows
    saved = runtime.get(new_key)
    assert saved.data[0]["other"] == fresh["data"]
    assert saved.meta.provider == "ollama" and saved.meta.model == "qwen2.5:7b"
    assert saved.meta.prompt_version == gateway.VERSION

    second = lesson(german=True)["analysis"]["1"]
    assert len(calls) == 2
    assert second["translations"]["en"]["data"] == fresh["data"]
    assert second["translations"]["en"]["meta"]["cached"]
    assert second["chunks"]["meta"]["cached"]


@pytest.mark.parametrize("provider", ["gemini", "groq", "openrouter"])
def test_external_provider_keeps_legacy_sampling_cache_key(provider, http, monkeypatch):
    calls = http()
    monkeypatch.setenv("AI_ALLOW_EXTERNAL", "1")
    monkeypatch.setenv("AI_VERIFIED_FREE_KEY_SHA256", sha256(KEY.encode()).hexdigest())
    session = ai.Session("cloud:synthetic", "sampling-test")
    ai.connect(session, provider, KEY, consent=True, free=True)
    grant = ai.current(session)
    runtime = Runtime(session.scope)
    batch = [{"id": 1, "text": DE}]
    text = json.dumps(batch, ensure_ascii=False, separators=(",", ":"))
    model = grant.providers[0].model
    key = cache_key(text, "translation", f"{gateway.VERSION}|de|en|{provider}|{model}")

    first = gateway.route(session, grant, runtime, "translation", "de", batch)
    assert first.status == "real_success" and not first.meta.cached
    assert runtime.get(key).meta.cached
    second = gateway.route(session, grant, runtime, "translation", "de", batch)
    assert second.status == "real_success" and second.meta.cached
    assert second.data == first.data
    assert len(calls) == 1
