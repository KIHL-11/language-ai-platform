import uuid

from services.ai.lesson_analyzer import analyze_with_status
from services.ai.mock_provider import MockAIProvider
from services.ai.runtime import Runtime
from services.schemas.lesson import Lesson


def _normalize_sentences(sentences: list[dict] | list[str]) -> list[dict]:
    normalized = []
    for index, sentence in enumerate(sentences, start=1):
        if isinstance(sentence, str):
            normalized.append(
                {"id": index, "text": sentence, "start": 0.0, "end": 0.0}
            )
            continue

        normalized.append(
            {
                "id": sentence.get("id", index),
                "text": sentence.get("text", ""),
                "start": sentence.get("start", 0.0),
                "end": sentence.get("end", 0.0),
            }
        )
    return normalized


def _lesson_ai_status(sentences: list[dict]) -> str:
    statuses = [sentence["ai_status"] for sentence in sentences]
    if statuses and all(status == "ok" for status in statuses):
        return "complete"
    if any(status == "ok" for status in statuses):
        return "partial"
    return "failed"


def create_lesson(
    title,
    sentences,
    *,
    source_url="",
    source_language="en",
    target_language="zh-CN",
    level="B2",
    audio_url=None,
    source="subtitles",
    llm_client=None,
    owner_scope=None,
):
    normalized = _normalize_sentences(sentences)
    if len({s["id"] for s in normalized}) != len(normalized):
        raise ValueError("Duplicate sentence ID")
    analyzed, analysis = analyze_with_status(
        normalized,
        target_language=target_language,
        source_language=source_language,
        llm_client=llm_client,
    )

    provider = getattr(llm_client, "provider", None) or ("mock" if MockAIProvider.enabled() else "none")

    lesson = Lesson.model_validate(
        {
            "id": uuid.uuid4().hex,
            "title": title,
            "source_url": source_url,
            "source_language": source_language,
            "target_language": target_language,
            "level": level,
            "audio_url": audio_url,
            "source": source,
            "sentences": analyzed,
            "ai": {
                "provider": provider,
                "status": _lesson_ai_status(analyzed),
            },
        }
    )
    if owner_scope and provider != "mock":
        Runtime(owner_scope).record(lesson, analysis)
    return {**lesson.model_dump(), "analysis": {k: v.model_dump(mode="json") for k, v in analysis.items()}}
