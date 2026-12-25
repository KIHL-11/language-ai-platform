"""Synthetic workbench tests. No account, subprocess or live inference."""
import json

import pytest

from services.api import chunk_api, library_api, study_bank_api
from services.library.store import LearningLibraryStore
from services.retrieval.chunk_memory import ChunkMemoryService
from services.retrieval.chunk_store import ChunkStore
from services.study_bank.store import StudyBankStore
from test_ai_p0c import DE, client, connect, http, lesson, reply, wire


@pytest.fixture
def stores(tmp_path, monkeypatch):
    snapshot = tmp_path / "library.json"
    monkeypatch.setattr(library_api, "library_store", LearningLibraryStore(snapshot, media_root=tmp_path / "media"))
    monkeypatch.setattr(study_bank_api, "study_bank_store", StudyBankStore(tmp_path / "study.json"))
    monkeypatch.setattr(chunk_api, "chunk_memory_service", ChunkMemoryService(ChunkStore(tmp_path / "memory.json")))
    return snapshot


def save(data):
    response = client.post("/api/library/items", json={"lesson": data})
    assert response.status_code == 200, response.text
    return response.json()["id"]


def single(body, value):
    return reply({"model": body["model"],
                  "message": {"content": json.dumps({"sentences": [{"id": 1, "value": value}]})}})


def test_partial_independent_target_retry_and_replay(http, stores):
    calls = http(lambda url, body: wire(url, body, lambda row: row.pop("other", None)))
    connect(action="connect", provider="ollama")
    data = lesson(2, german=True)
    before = data.pop("analysis")
    dims = before["1"]
    assert dims["translations"]["zh-CN"]["status"] == "real_success"
    failed = dims["translations"]["en"]
    assert failed["status"] == "failed"
    payload = dict(lesson_id=data["id"], lesson=data, sentence_id=1,
                   dimension="en", request_id=failed["meta"]["request_id"])
    path = "/api/v2/ai/retry"
    assert client.post(path, json={**payload, "dimension": "zh-CN"}).status_code == 409
    assert client.post(path, json={**payload, "lesson": {**data, "title": "Tampered"}}).status_code == 422
    http(lambda url, body: single(body, "I reserved time."))
    response = client.post(path, json=payload)
    assert response.status_code == 200, response.text
    new = response.json()
    assert len(calls) == 3
    messages = calls[-1][1]["json"]["messages"]
    assert "ONLY into en" in messages[0]["content"]
    assert json.loads(messages[1]["content"]) == [{"id": 1, "text": DE}]
    assert new["analysis"]["1"]["translations"]["en"]["data"] == "I reserved time."
    assert new["analysis"]["2"] == before["2"]
    assert new["analysis"]["1"]["chunks"] == dims["chunks"]
    assert new["analysis"]["1"]["translations"]["zh-CN"] == dims["translations"]["zh-CN"]
    assert client.post(path, json=payload).status_code == 409
    assert client.post("/api/library/items", json={"lesson": new}).status_code == 422
    assert library_api.library_store.list_summaries() == []


def test_ac08_reopen_transcript_retry_preserves_original(http, stores):
    data = lesson()
    item = save(data)
    original = stores.read_bytes()
    path = f"/api/library/items/{item}"
    current = client.get(path).json()["lesson"]
    assert current["analysis"] == data["analysis"]
    old = current["analysis"]["1"]["translations"]["zh-CN"]
    assert old["status"] == "unconfigured"
    calls = http(lambda url, body: single(body, "我打破了僵局。"))
    payload = dict(lesson_id=data["id"], library_item_id=item, sentence_id=1,
                   dimension="zh-CN", request_id=old["meta"]["request_id"])
    assert client.post("/api/v2/ai/retry", json=payload).status_code == 422
    connect(action="connect", provider="ollama")
    response = client.post("/api/v2/ai/retry", json=payload)
    assert response.status_code == 200, response.text
    fresh = client.get(path).json()["lesson"]
    assert fresh["analysis"] == response.json()["analysis"]
    assert fresh["sentences"][0]["translation"] == "我打破了僵局。"
    assert len(calls) == 1 and stores.read_bytes() == original


def test_german_partial_library_retry_does_not_authorize_ai_study_candidates(http, stores):
    data = lesson(german=True)
    item = save(data)
    path = f"/api/library/items/{item}"
    chunk = {"pattern": "Zeit blocken", "evidence_texts": ["Zeit", "geblockt"],
             "meaning": "预留时间", "usage": "口语"}
    calls = http(lambda url, body: single(body, [chunk]))
    assert connect(action="connect", provider="ollama").status_code == 200
    before = data["analysis"]["1"]["chunks"]
    response = client.post("/api/v2/ai/retry", json=dict(
        lesson_id=data["id"], library_item_id=item, sentence_id=1,
        dimension="chunks", request_id=before["meta"]["request_id"],
    ))
    assert response.status_code == 200 and len(calls) == 1
    partial = client.get(path).json()["lesson"]
    assert partial["ai"]["status"] == "partial"
    assert partial["analysis"]["1"]["chunks"]["status"] == "real_success"
    assert partial["analysis"]["1"]["chunks"]["data"][0]["text"] == "Zeit … geblockt"
    params = {"user_id": "learner-one"}
    listing = client.get(path + "/study-candidates", params=params)
    assert listing.status_code == 422 and listing.json()["detail"]["code"] == "unverified_ai_source"
    source = {"source_type": "media", "library_item_id": item, "lesson_id": data["id"],
              "source_url": data["source_url"], "media_title": data["title"], "sentence_id": 1,
              "sentence_text": DE, "sentence_translation": "", "start": 0.0, "end": 0.0}
    study = "/api/study-bank/items"
    bulk = client.post(study + "/bulk", json={"items": [{
        **params, "kind": "chunk", "source_language": "de", "target_language": "zh-CN",
        "text": "Zeit … geblockt", "meaning": "预留时间", "provenance": [source],
    }]})
    assert bulk.status_code == 422 and bulk.json()["detail"]["code"] == "unverified_ai_source"
    assert client.get(study, params=params).json()["items"] == []


def test_ac26_de_evidence_manual_study_and_reopen(http, stores):
    def example(row):
        if "chunks" in row:
            row["chunks"][0]["example"] = "Bitte blocke dir Zeit."
            row["chunks"][0]["evidence_texts"] = ["zeit", "geblockt"]
    http(lambda url, body: wire(url, body, example))
    connect(action="connect", provider="ollama")
    data = lesson(german=True)
    item = save(data)
    original = stores.read_bytes()
    path = f"/api/library/items/{item}"
    restored = client.get(path).json()["lesson"]
    assert restored["analysis"] == data["analysis"]
    chunk = restored["analysis"]["1"]["chunks"]["data"][0]
    assert chunk["canonical_form"] == "Zeit blocken"
    assert chunk["evidence_texts"] == ["Zeit", "geblockt"]
    assert [DE[s["start"]:s["end"]] for s in chunk["evidence_spans"]] == ["Zeit", "geblockt"]
    params = {"user_id": "learner-one"}
    candidates = client.get(path + "/study-candidates", params=params).json()["candidates"]
    selected = next(c for c in candidates if c["kind"] == "chunk")
    assert not selected["already_saved"] and selected["quality"] != "rejected"
    bank = "/api/study-bank/items"
    assert client.get(bank, params=params).json()["items"] == []
    fields = ("kind", "source_language", "target_language", "text", "meaning", "usage")
    request = {**params, **{k: selected[k] for k in fields}, "provenance": [selected["provenance"]]}
    saved = client.post(bank + "/bulk", json={"items": [request]})
    assert saved.status_code == 200, saved.text
    assert saved.json()["created"] == 1
    assert client.post(bank + "/bulk", json={"items": [request]}).json()["created"] == 0
    assert len(client.get(bank, params=params).json()["items"]) == 1
    queue = client.get("/api/review/queue", params=params).json()["items"]
    assert len(queue) == 1 and queue[0]["text"] == selected["text"]
    card = queue[0]["id"]
    rated = client.post(f"/api/review/items/{card}/rate", json={
        **params, "rating": "good", "expected_review_count": 0,
    })
    assert rated.status_code == 200 and rated.json()["interval_seconds"] > 0
    assert client.post(bank + "/bulk", json={"items": [request]}).json()["created"] == 0
    assert client.get(bank, params=params).json()["items"][0]["review"]["review_count"] == 1
    replacement = lesson(german=True)
    assert client.post("/api/library/items", json={"lesson": replacement}).status_code == 409
    del replacement["analysis"]
    assert client.post("/api/library/items", json={"lesson": replacement}).status_code == 409
    assert stores.read_bytes() == original


def test_retry_intelligence_does_not_repeat_valid_fields(http, stores):
    calls = http(lambda url, body: wire(url, body, lambda row: row.pop("grammar", None)))
    connect(action="connect", provider="ollama")
    data = lesson()
    dims = data.pop("analysis")["1"]
    assert dims["grammar"]["status"] == "failed"
    assert dims["chunks"]["status"] == "real_success"
    http(lambda url, body: single(body, "一般过去时"))
    response = client.post("/api/v2/ai/retry", json=dict(
        lesson_id=data["id"], lesson=data, sentence_id=1,
        dimension="grammar", request_id=dims["grammar"]["meta"]["request_id"]))
    assert response.status_code == 200 and len(calls) == 3
    assert response.json()["ai"]["status"] == "complete"
    assert response.json()["analysis"]["1"]["chunks"] == dims["chunks"]
    assert response.json()["sentences"][0]["grammar"] == "一般过去时"
    save(response.json())


def test_retry_rejects_duplicate_translation_before_cache(http):
    calls = http(lambda url, body: wire(url, body, lambda row: row.pop("other", None)))
    connect(action="connect", provider="ollama")
    data = lesson()
    http(lambda url, body: single(body, "我成功打破僵局。"))
    for status in ("failed", "real_success"):
        translations = data.pop("analysis")["1"]["translations"]
        response = client.post("/api/v2/ai/retry", json=dict(
            lesson_id=data["id"], lesson=data, sentence_id=1,
            dimension="de", request_id=translations["de"]["meta"]["request_id"]))
        assert response.status_code == 200
        data = response.json()
        assert data["analysis"]["1"]["translations"]["de"]["status"] == status
        assert data["analysis"]["1"]["translations"]["zh-CN"] == translations["zh-CN"]
        http(lambda url, body: single(body, "Ich konnte das Eis brechen."))
    assert len(calls) == 4
