"""Rehydrate independent envelopes without rewriting stored lessons or progress."""
from typing import Literal
from uuid import uuid4

from fastapi import HTTPException
from pydantic import Field

from services.ai.connections import Session, current
from services.ai.contracts import Dimensions
from services.ai.gateway import project, route
from services.ai.runtime import Runtime, fingerprint
from services.schemas.lesson import Lesson
from services.schemas.library import LibraryItem

FieldName = Literal["zh-CN", "de", "en", "chunks", "keywords", "grammar"]


class ViewedLesson(Lesson):
    analysis: dict[int, Dimensions] | None = Field(default=None, exclude_if=lambda value: value is None)


class ViewedItem(LibraryItem):
    lesson: ViewedLesson


def rebuild(lesson: Lesson, dims: dict[int, Dimensions]) -> ViewedLesson:
    payload = lesson.model_dump(exclude={"analysis"})
    providers = set()
    for row in payload["sentences"]:
        d = dims[row["id"]]
        providers.update(e.meta.provider for e in d.values() if e.status == "real_success")
        row.update(translation=d.translations.get(lesson.target_language, d.translations["zh-CN"]).data or "",
                   chunks=d.chunks.data or [], keywords=d.keywords.data or [], grammar=d.grammar.data or "",
                   ai_status="ok" if all(e.status == "real_success" for e in d.values()) else "failed")
    complete = all(row["ai_status"] == "ok" for row in payload["sentences"])
    payload["ai"] = {"provider": "+".join(sorted(providers)) or "none",
                     "status": "complete" if complete else "partial" if providers else "failed"}
    return ViewedLesson(**payload, analysis=dims)


def view(lesson: Lesson, scope: str) -> ViewedLesson:
    original = ViewedLesson(**lesson.model_dump(exclude={"analysis"}))
    if lesson.ai.provider.startswith("mock"):
        return original
    snapshot = Runtime(scope).snapshot(lesson)
    if not snapshot:
        return original
    digest, _, dims = snapshot
    if fingerprint(lesson) == digest:
        return original.model_copy(update={"analysis": dims})
    restored = rebuild(lesson, dims)
    return restored if fingerprint(restored) == digest else original


def retry(session: Session, lesson: Lesson, sentence_id: int,
          field: FieldName, request_id: str) -> ViewedLesson:
    runtime = Runtime(session.scope)
    snapshot = runtime.snapshot(lesson)
    if not snapshot or lesson.ai.provider.startswith("mock"):
        raise HTTPException(422, "Unverified analysis")
    _, _, dimensions = snapshot
    d = dimensions.get(sentence_id)
    translation = field in ("en", "de", "zh-CN")
    old = (d.translations.get(field) if translation else getattr(d, field)) if d else None
    if not old or old.status not in ("failed", "unconfigured") or old.meta.request_id != request_id:
        raise HTTPException(409, "Stale or ineligible dimension")
    grant = current(session)
    if not grant:
        raise HTTPException(422, detail={"code": "no_provider_configured"})
    sentence = next(s for s in lesson.sentences if s.id == sentence_id)
    sibling = next((v.data for name, v in d.translations.items()
                    if name != field and v.status == "real_success"), None) if translation else None
    result = route(session, grant, runtime, "translation" if translation else "language_intelligence",
                   lesson.source_language, [{"id": sentence.id, "text": sentence.text}],
                   field=field, sibling=sibling)
    selected = project(result, 0, field)
    # A cached result can be replayed, but the revision for the selected field is new.
    selected = selected.model_copy(update={"meta": selected.meta.model_copy(update={"request_id": uuid4().hex})})
    update = {"translations": {**d.translations, field: selected}} if translation else {field: selected}
    dimensions[sentence_id] = d.model_copy(update=update)
    rebuilt = rebuild(lesson, dimensions)
    runtime.replace_analysis(rebuilt, snapshot, dimensions)
    return rebuilt
