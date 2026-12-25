"""P0-A/B contract tests. No credentials, real learning data or provider calls."""
from datetime import datetime, timezone
from unittest.mock import Mock

import pytest
import requests
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app import app
from services.ai.contracts import Envelope, Evidence, Meta
from services.ai.runtime import Runtime, cache_key
from services.api import ai_chunk_api, library_api, study_bank_api
from services.auth.identity import AuthenticatedPrincipal, DeploymentMode, RequestIdentity, get_request_identity
from services.library.store import LearningLibraryStore
from services.ai_chunks.service import AiChunkProviderError
from services.schemas.lesson import Lesson
from services.schemas.study_bank import StudyItemInput, AiTextStudyProvenance
from services.study_bank.store import StudyBankStore
from services.training.lesson import create_lesson
from analysis_fixtures import trusted_snapshot

client = TestClient(app)


def generate():
    response = client.post("/api/lesson/create", json={
        "title": "Synthetic", "sentences": ["Hello world."],
        "source_url": "https://example.org/demo", "owner_scope": "cloud:someone",
    })
    assert response.status_code == 200
    return response.json()


def assert_blocked(lesson):
    for path, body in [
        ("library/items", {"lesson": lesson}),
        ("chunks/from-lesson", lesson),
        ("chunks/memory/from-lesson", {"user_id": "test", "lesson": lesson}),
    ]:
        response = client.post("/api/" + path, json=body)
        assert response.status_code == 422
        assert response.json()["detail"]["code"] == "unverified_ai_source"


def real():
    return Envelope(status="real_success", data="示例",
                    meta=Meta(provider="fixture", model="v1", analyzed_at=datetime.now(timezone.utc)))


@pytest.mark.parametrize("mode,status", [(None, "unconfigured"), ("mock", "mock"), ("MOCK", "unconfigured")])
def test_ac01_ac02_ac07_no_implicit_provider_or_mock_write(mode, status, monkeypatch, tmp_path):
    if mode:
        monkeypatch.setenv("AI_MODE", mode)
    monkeypatch.delenv("AI_API_KEY", raising=False)
    monkeypatch.setattr(requests.Session, "request", lambda *a, **k: pytest.fail("outbound"))
    lesson = generate()
    d = lesson["analysis"]["1"]
    assert set(d["translations"]) == {"zh-CN", "de"}
    for value in [*d["translations"].values(), d["chunks"], d["keywords"], d["grammar"]]:
        assert Envelope.model_validate(value).status == status
        assert not value["meta"]["cached"]
        assert value["data"] is None
    assert lesson["ai"]["status"] == "failed"
    assert lesson["sentences"][0]["ai_status"] == "failed"
    if mode == "mock":
        assert_blocked(lesson)
        assert not (tmp_path / "ai-runtime-v2").exists()
    caps = client.get("/api/v2/ai/capabilities").json()
    assert caps["mode"] == "personal" and not caps["external_requests"]
    assert caps["tasks"] == ["translation", "language_intelligence"] and caps["batch_size"] == 6


@pytest.mark.parametrize("error,reason", [(TimeoutError("secret"), "timeout"), (None, "invalid_schema")])
def test_ac06_ac09_failure_never_falls_back_to_demo(monkeypatch, error, reason):
    monkeypatch.setenv("AI_MODE", "mock")
    provider = Mock(provider="fixture", model="v1")
    provider.chat.side_effect = error
    provider.chat.return_value = '[{"id":1}]'
    result = create_lesson("Sample", ["Hello."], llm_client=provider)
    d = result["analysis"][1]["chunks"]
    assert d["status"] == "failed" and d["failure_reason"] == reason
    assert "secret" not in str(result) and result["ai"]["status"] == "failed"


def test_ac16_ac29_owner_and_content_bound():
    snapshot = trusted_snapshot(generate(), "cloud:alice")
    lesson = Lesson.model_validate(snapshot)
    assert Runtime("cloud:alice").verified(lesson)
    assert not Runtime("cloud:bob").verified(lesson)
    assert_blocked(snapshot)
    forged = trusted_snapshot(snapshot)
    forged["sentences"][0]["translation"] = "forged"
    forged["ai"]["status"] = "complete"
    forged["analysis"] = generate()["analysis"]
    forged["analysis"]["1"]["chunks"] = real().model_dump(mode="json")
    bare = generate()
    bare["analysis"] = forged["analysis"]
    assert_blocked(bare)
    assert_blocked(forged)


def test_ac24_legacy_read_does_not_promote_or_rewrite(tmp_path):
    legacy = generate()
    del legacy["analysis"]
    legacy["ai"] = {"provider": "mock", "status": "complete"}
    legacy["sentences"][0].update(ai_status="ok", translation="Mock translation: old")
    snapshot = tmp_path / "legacy.json"
    snapshot.write_text(Lesson.model_validate(legacy).model_dump_json())
    original = snapshot.read_bytes()
    assert Lesson.model_validate_json(original).model_dump(mode="json") == legacy
    assert_blocked(legacy)
    assert snapshot.read_bytes() == original


def test_ac23_ac25_ac30_srs_and_cache_isolation(tmp_path, monkeypatch):
    bank = StudyBankStore(tmp_path / "study.json")

    monkeypatch.setattr(study_bank_api, "study_bank_store", bank)

    def card(index):
        text = f"synthetic learning phrase {index}"
        return StudyItemInput(user_id="learner", kind="chunk", source_language="en",
                              target_language="zh-CN", text=text, meaning="合成",
                              provenance=[AiTextStudyProvenance(source_text=text, evidence_start=0,
                                                                evidence_end=len(text))])

    items, count = bank.save_items([card(i) for i in range(620)])
    assert count == 620
    rated, _ = bank.rate_item("learner", items[0].id, "good", 0)
    duplicate, added = bank.save_items([card(0)])
    assert added == 0 and duplicate[0] == rated
    before = bank.path.read_bytes()
    alice, bob = Runtime("cloud:alice"), Runtime("cloud:bob")
    assert alice.path.parent.name == "ai-runtime-v2"
    key = cache_key("Hello", "translation", "2.1")
    assert key != cache_key("Hello", "language_intelligence", "2.1")
    alice.put(key, real())
    assert bob.get(key) is None
    bob.put(key, real())
    snapshot = Lesson.model_validate(trusted_snapshot(generate(), "cloud:alice"))
    monkeypatch.setenv("AI_MODE", "mock")
    demo = generate()
    assert_blocked(demo)
    with pytest.raises(ValueError):
        alice.put(key, Envelope.model_validate(demo["analysis"]["1"]["chunks"]))
    alice.clear_cache()
    assert alice.get(key) is None and bob.get(key).meta.cached
    assert alice.verified(snapshot)
    assert len(bank.list_items("learner", active=None)) == 620 and bank.path.read_bytes() == before


def test_evidence_grounded_by_backend():
    evidence = Evidence(evidence_texts=["Zeit", "geblockt"])
    assert evidence.locate("Zeit ist geblockt.") == [(0, 4), (9, 17)]
    with pytest.raises(ValidationError):
        Evidence(evidence_texts=["Zeit"], start=0, end=4)
    with pytest.raises(AiChunkProviderError):
        evidence.locate("Zeit ist kostbar.")


def test_ac16_cloud_identity_controls_runtime(monkeypatch, tmp_path):
    import sqlite3
    from contextlib import closing

    principal = AuthenticatedPrincipal("alice", "local-test", "test")
    identity = RequestIdentity(DeploymentMode.CLOUD, principal)
    monkeypatch.setitem(app.dependency_overrides, get_request_identity, lambda: identity)
    caps = client.get("/api/v2/ai/capabilities").json()
    assert caps["mode"] == "user_connected" and not caps["enabled"]
    assert caps["connection_options"] == ["openrouter_pkce", "byok"]
    assert caps["credential_scope"] == caps["quota_scope"] == "owner_scope"
    lesson = generate()
    with closing(sqlite3.connect(tmp_path / "ai-runtime-v2/analysis.sqlite3")) as db:
        assert db.execute("SELECT owner, lesson_id FROM states").fetchall() == [("cloud:alice", lesson["id"])]


def test_ac07_ac24_legacy_mock_readable_but_not_eligible_for_study(tmp_path, monkeypatch):
    store = LearningLibraryStore(tmp_path / "library.json", media_root=tmp_path / "media")
    monkeypatch.setattr(library_api, "library_store", store)
    legacy = generate()
    legacy["ai"] = {"provider": "mock", "status": "complete"}
    legacy["sentences"][0].update(ai_status="ok", chunks=[{"text": "Hello world", "meaning": "example"}])
    item = store.save_item(Lesson.model_validate(legacy))
    original = (tmp_path / "library.json").read_bytes()
    path = "/api/library/items/" + item.id
    assert client.get(path).status_code == 200
    assert client.post("/api/library/items", json={"lesson": generate()}).status_code == 409
    assert client.get(path + "/study-candidates?user_id=test").status_code == 422
    provenance = {
        "source_type": "media", "library_item_id": item.id, "lesson_id": legacy["id"],
        "source_url": legacy["source_url"], "media_title": legacy["title"], "sentence_id": 1,
        "sentence_text": "Hello world.", "start": 0, "end": 0,
    }
    value = {"user_id": "test", "kind": "chunk", "source_language": "en", "target_language": "zh-CN",
             "text": "Hello world", "provenance": [provenance]}
    response = client.post("/api/study-bank/items/bulk", json={"items": [value]})
    assert response.status_code == 422 and response.json()["detail"]["code"] == "unverified_ai_source"
    assert (tmp_path / "library.json").read_bytes() == original


def test_organizer_never_implicitly_generates(monkeypatch):
    monkeypatch.setattr(ai_chunk_api, "_service", None)
    response = client.post("/api/ai/chunk-suggestions", json={
        "user_id": "test", "source_language": "en", "idempotency_key": "test-request-0001",
        "source": {"source_type": "manual_text", "text": "As far as I know."},
    })
    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "no_provider_configured"


def test_invalid_status_and_fake_success_are_rejected():
    assert Envelope(status="pending").data is None
    for status in ("complete", "real_success", "mock", "failed"):
        with pytest.raises(ValidationError):
            Envelope(status=status)
