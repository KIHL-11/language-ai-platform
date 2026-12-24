"""No live keys, network or learning data. HTTP doubles exercise real wire formats."""
import base64
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from hashlib import sha256
import json
from threading import Barrier
import time
from urllib.parse import parse_qs, urlsplit

from fastapi.testclient import TestClient
import pytest
import requests

from app import app
from services.ai import connections as ai, gateway
from services.ai.contracts import Envelope, Meta
from services.ai.providers import Failure, OpenRouterProvider, retry_after
from services.ai.runtime import Runtime, cache_key
from services.api import library_api
from services.library.store import LearningLibraryStore
from services.schemas.lesson import Lesson

client = TestClient(app, base_url="http://127.0.0.1")
ORIGIN = {"Origin": "http://127.0.0.1"}
PERSONAL = ai.Session("personal", "local")
SOURCE = "I managed to break the ice."
DE = "Ich habe Zeit für das Gespräch geblockt."
KEY = "synthetic-only-fixture-key"


def connect(**body):
    return client.post("/api/v2/ai/connection", json=body, headers=ORIGIN)


def lesson(count=1, german=False):
    response = client.post("/api/lesson/create", json={
        "title": "Synthetic", "source_url": "https://example.invalid/test",
        "sentences": [DE if german else SOURCE] * count, "source_language": "de" if german else "en",
    })
    assert response.status_code == 200
    return response.json()


def reply(body, status=200, delay="15"):
    response = requests.Response()
    response.status_code = status
    response.headers["Retry-After"] = delay
    response._content = json.dumps(body).encode()
    return response


def wire(url, body, mutate=None):
    if "googleapis" in url:
        user = body["contents"][0]["parts"][0]["text"]
        system = body["systemInstruction"]["parts"][0]["text"]
    else:
        system, user = [m["content"] for m in body["messages"]]
    result = []
    for row in json.loads(user):
        de = row["text"] == DE
        if system.startswith("Translate"):
            value = {"zh-CN": "我预留了时间。" if de else "我成功打破僵局。",
                     "other": "I reserved time." if de else "Ich konnte das Eis brechen."}
        else:
            value = {"chunks": [{"pattern": "Zeit blocken" if de else "break the ice",
                                 "evidence_texts": ["Zeit", "geblockt"] if de else ["break the ice"],
                                 "meaning": "表达含义", "usage": "口语"}],
                     "keywords": [{"meaning": "提示", "evidence_texts": ["Zeit" if de else "managed"]}],
                     "grammar": "动词搭配"}
        if mutate:
            mutate(value)
        result.append({"id": row["id"], **value})
    content = json.dumps({"sentences": result})
    if "googleapis" in url:
        return reply({"candidates": [{"content": {"parts": [{"text": content}]}}]})
    if "127.0.0.1" in url:
        return reply({"message": {"content": content}})
    return reply({"choices": [{"message": {"content": content}}]})


@pytest.fixture
def http(monkeypatch):
    calls = []

    def install(handler=wire):
        def fake(session, url, **kwargs):
            assert not session.trust_env and not kwargs["allow_redirects"]
            calls.append((url, kwargs))
            return handler(url, kwargs["json"])
        monkeypatch.setattr(requests.Session, "post", fake)
        return calls
    install()
    return install


def personal(monkeypatch, groq=False):
    monkeypatch.setenv("AI_ALLOW_EXTERNAL", "1")
    monkeypatch.setenv("AI_GEMINI_FREE_KEY", KEY)
    monkeypatch.setenv("AI_VERIFIED_FREE_KEY_SHA256", ",".join(
        sha256(key.encode()).hexdigest() for key in (KEY, KEY + "-two")
    ))
    if groq:
        monkeypatch.setenv("AI_GROQ_FREE_KEY", KEY + "-two")
    assert connect(action="connect", provider="local_free_key", consent=True, free_only=True).status_code == 200


@pytest.mark.parametrize("german", [False, True])
def test_ac03_ac04_six_sentences_two_calls_offsets_and_verified_storage(german, http, tmp_path, monkeypatch):
    calls = http()
    assert connect(action="connect", provider="ollama").status_code == 200
    data = lesson(7, german)
    assert len(calls) == 4 and all("127.0.0.1" in url for url, _ in calls)
    assert [len(json.loads(k["json"]["messages"][1]["content"])) for _, k in calls] == [6, 6, 1, 1]
    assert data["ai"] == {"provider": "ollama", "status": "complete"}
    dims = data["analysis"]["1"]
    assert set(dims["translations"]) == {"zh-CN", "en" if german else "de"}
    chunk = dims["chunks"]["data"][0]
    source = DE if german else SOURCE
    assert [source[s["start"]:s["end"]] for s in chunk["spans"]] == chunk["evidence_texts"]
    assert dims["grammar"]["status"] == dims["keywords"]["status"] == "real_success"
    assert Runtime("personal").verified(Lesson.model_validate(data))
    store = LearningLibraryStore(tmp_path / "synthetic.json", media_root=tmp_path / "media")
    monkeypatch.setattr(library_api, "library_store", store)
    assert client.post("/api/library/items", json={"lesson": data}).status_code == 200
    data["analysis"]["1"]["chunks"]["data"][0]["spans"][0]["end"] += 1
    assert client.post("/api/library/items", json={"lesson": data}).status_code == 422


def test_ac05_ac17_cache_and_dimensions(http, monkeypatch):
    calls = http()
    monkeypatch.setenv("LESSON_AI_BATCH_SIZE", "8")
    connect(action="connect", provider="ollama")
    first = lesson(8)
    second = lesson(8)
    assert len(calls) == 2
    assert not first["analysis"]["1"]["chunks"]["meta"]["cached"]
    assert second["analysis"]["1"]["chunks"]["meta"]["cached"]
    assert second["analysis"]["8"]["translations"]["de"]["meta"]["cached"]
    lesson(8, True)
    assert len(calls) == 4
    Runtime("personal").clear_cache()
    lesson(8)
    assert len(calls) == 6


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


def test_ac18_ac19_retry_after_fallback_chain_and_cooldown(http, monkeypatch):
    personal(monkeypatch, groq=True)

    def serve(url, body):
        if "127.0.0.1" in url:
            return reply({}, 429)
        if "googleapis" in url:
            raise requests.Timeout("do not expose")
        return wire(url, body)
    calls = http(serve)
    result = lesson()
    assert result["ai"] == {"provider": "groq", "status": "complete"}
    assert len(calls) == 5
    assert lesson()["analysis"]["1"]["chunks"]["meta"]["cached"]
    assert len(calls) == 5
    assert calls[1][1]["headers"]["x-goog-api-key"] == KEY
    assert calls[2][1]["headers"]["Authorization"] == "Bearer " + KEY + "-two"
    assert sum("127.0.0.1" in url for url, _ in calls) == 1
    assert retry_after("invalid") == 60 and retry_after("Wed, 21 Oct 2015 07:28:00 GMT") == 1


def test_ac19_all_limited_never_mock(http, monkeypatch):
    personal(monkeypatch)
    calls = http(lambda url, body: reply({}, 429, "120"))
    for _ in range(2):
        result = lesson()
        item = result["analysis"]["1"]["chunks"]
        assert item["status"] == "failed" and item["failure_reason"] == "rate_limited"
        assert 115 <= item["meta"]["retry_after_sec"] <= 120
    assert len(calls) == 2
    assert KEY not in str(result)


def test_ac20_single_flight(http):
    connect(action="connect", provider="ollama")
    ready = Barrier(6)

    def run(_):
        ready.wait(timeout=10)
        return lesson()

    def delayed(url, body):
        time.sleep(0.1)
        return wire(url, body)
    calls = http(delayed)
    with ThreadPoolExecutor(6) as pool:
        results = list(pool.map(run, range(6)))
    assert all(r["ai"]["status"] == "complete" for r in results)
    assert len(calls) == 2 and not gateway._flights


@pytest.mark.parametrize("bad", [
    {"start": 1}, {"end": 2}, {"evidence_texts": ["made up"]},
    {"evidence_texts": [SOURCE]}, {"evidence_texts": ["ice"]}, {"meaning": ""},
])
def test_ac21_reject_bad_evidence_without_poisoning_other_task(http, bad):
    connect(action="connect", provider="ollama")

    def change(row):
        if "chunks" in row:
            row["chunks"][0].update(bad)
    calls = http(lambda url, body: wire(url, body, change))
    result = lesson()
    assert result["ai"]["status"] == "partial"
    dims = result["analysis"]["1"]
    assert dims["chunks"]["status"] == "failed"
    assert dims["translations"]["zh-CN"]["status"] == "real_success"
    http()
    assert lesson()["ai"]["status"] == "complete" and len(calls) == 3


def test_schema_fallback_mixed_providers_are_verifiable(http, monkeypatch):
    personal(monkeypatch)

    def serve(url, body):
        if "127.0.0.1" in url and "Extract" in body["messages"][0]["content"]:
            return reply({"message": {"content": "{}"}})
        return wire(url, body)
    calls = http(serve)
    result = lesson()
    assert len(calls) == 3 and result["ai"]["provider"] == "gemini+ollama"
    assert Runtime("personal").verified(Lesson.model_validate(result))


def test_ac27_pkce_session_authorization_and_replay(monkeypatch, http, tmp_path, caplog):
    monkeypatch.setenv("CLOUD_SESSION_ORIGIN", "https://cloud.example")
    owner = ai.Session("cloud:alice", "sid-one")
    other = ai.Session("cloud:alice", "sid-two")
    bob = ai.Session("cloud:bob", "sid-three")
    with pytest.raises(Failure):
        ai.start_pkce(owner, True)
    personal(monkeypatch)
    assert not ai.current(owner)
    with pytest.raises(Failure):
        ai.connect(owner, "groq", KEY, consent=True)
    with pytest.raises(Failure):
        ai.connect(owner, "ollama", consent=True, free=True)
    auth = parse_qs(urlsplit(ai.start_pkce(owner, True)).query)
    state = parse_qs(urlsplit(auth["callback_url"][0]).query)["state"][0]
    assert auth["code_challenge_method"] == ["S256"]
    code = "one-time-synthetic-code"
    for session in (other, bob):
        with pytest.raises(Failure):
            ai.finish_pkce(session, state, code)
    calls = http(lambda url, body: reply({"key": KEY}) if url.endswith("/auth/keys") else wire(url, body))
    ai.finish_pkce(owner, state, code)
    verifier = calls[0][1]["json"]["code_verifier"]
    assert base64.urlsafe_b64encode(sha256(verifier.encode()).digest()).decode().rstrip("=") == auth["code_challenge"][0]
    with pytest.raises(Failure):
        ai.finish_pkce(owner, state, code)
    assert ai.current(other) is ai.current(bob) is None
    grant = ai.current(owner)
    assert isinstance(grant.providers[0], OpenRouterProvider)
    batch = [{"id": 1, "text": SOURCE}]
    result = gateway.route(owner, grant, Runtime(owner.scope), "translation", "en", batch)
    assert result.status == "real_success"
    body = calls[-1][1]["json"]
    assert body["model"] == "openrouter/free" and not body["provider"]["allow_fallbacks"]
    assert not any(body["provider"]["max_price"].values())
    assert KEY not in str(ai.capabilities(owner)) + caplog.text
    assert KEY.encode() not in Runtime(owner.scope).path.read_bytes()
    ai.disconnect(owner)
    assert not ai.current(owner)
    assert gateway.route(owner, grant, Runtime(owner.scope), "translation", "en", batch).status == "failed"


def test_external_default_closed_and_disconnect(http, monkeypatch):
    calls = http()
    monkeypatch.setenv("AI_GEMINI_FREE_KEY", KEY)
    assert connect(action="connect", provider="local_free_key", consent=True, free_only=True).status_code == 422
    assert client.post("/api/v2/ai/connection", json={"action": "connect", "provider": "ollama"}).status_code == 403
    personal(monkeypatch)
    assert connect(action="disconnect").status_code == 200
    assert lesson()["analysis"]["1"]["grammar"]["status"] == "unconfigured"
    assert not calls


def test_unverified_or_revoked_key_and_paid_model_never_sent(monkeypatch, http):
    calls = http()
    monkeypatch.setenv("AI_ALLOW_EXTERNAL", "1")
    user = ai.Session("cloud:test", "session")
    with pytest.raises(Failure, match="unverified_free_account"):
        ai.connect(user, "gemini", KEY, consent=True, free=True)
    ai.connect(user, "openrouter", KEY, consent=True, free=True)
    grant = ai.current(user)
    grant.providers[0].model = "paid-model"
    result = gateway.route(user, grant, Runtime(user.scope), "translation", "en", [{"id": 1, "text": SOURCE}])
    assert result.status == "failed" and not calls


def test_expired_oauth_and_key_are_unusable(monkeypatch, http):
    calls = http()
    monkeypatch.setenv("CLOUD_SESSION_ORIGIN", "https://cloud.example")
    monkeypatch.setenv("AI_ALLOW_EXTERNAL", "1")
    owner = ai.Session("cloud:alice", "login")
    ai.connect(owner, "openrouter", KEY, consent=True, free=True)
    ai.start_pkce(owner, True)
    state = ai._pending[owner][0]
    now = time.monotonic()
    monkeypatch.setattr(ai.time, "monotonic", lambda: now + 1900)
    with pytest.raises(Failure):
        ai.finish_pkce(owner, state, "expired-code-example")
    assert not ai.current(owner) and not calls
