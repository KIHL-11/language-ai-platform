import json
import os
import re
from datetime import datetime, timezone
from typing import Any

import requests
from pydantic import BaseModel, ConfigDict, Field

from services.ai.contracts import Dimensions, Envelope, Meta
from services.ai.errors import LLMRateLimitError
from services.ai.mock_provider import MockAIProvider
from services.schemas.lesson import Chunk, Keyword


_CODE_FENCE = re.compile(r"^\s*```(?:json)?\s*(.*?)\s*```\s*$", re.DOTALL | re.IGNORECASE)


def _as_analysis_list(value: Any) -> list[dict]:
    if isinstance(value, list):
        return [item for item in value if isinstance(item, dict)]
    if isinstance(value, dict):
        for key in ("sentences", "analyses", "results", "items"):
            items = value.get(key)
            if isinstance(items, list):
                return [item for item in items if isinstance(item, dict)]
        if "id" in value:
            return [value]
    raise ValueError("AI response must contain a JSON array of sentence analyses")


def parse_analysis_json(content: str) -> list[dict]:
    if not isinstance(content, str) or not content.strip():
        raise ValueError("AI response is empty")

    cleaned = content.strip()
    fenced = _CODE_FENCE.match(cleaned)
    if fenced:
        cleaned = fenced.group(1).strip()

    try:
        return _as_analysis_list(json.loads(cleaned))
    except (json.JSONDecodeError, ValueError):
        pass

    decoder = json.JSONDecoder()
    for index, char in enumerate(cleaned):
        if char not in "[{":
            continue
        try:
            value, _ = decoder.raw_decode(cleaned[index:])
            return _as_analysis_list(value)
        except (json.JSONDecodeError, ValueError):
            continue

    raise ValueError("AI response does not contain valid JSON analysis")


def get_batch_size() -> int:
    raw_value = os.getenv("LESSON_AI_BATCH_SIZE", "6")
    try:
        value = int(raw_value)
    except ValueError:
        return 6
    return min(value, 6) if value > 0 else 6


def _empty_analysis(sentence: dict) -> dict:
    return {
        "id": sentence["id"],
        "text": sentence["text"],
        "translation": "",
        "start": sentence["start"],
        "end": sentence["end"],
        "keywords": [],
        "chunks": [],
        "grammar": "",
        "ai_status": "failed",
    }


class LegacyResult(BaseModel):
    """Compatibility for the explicit, injected single-target client only."""
    model_config = ConfigDict(strict=True)
    id: int
    translation: str = Field(min_length=1)
    grammar: str
    chunks: list[Chunk]
    keywords: list[Keyword]


def _failed(reason: str):
    return Envelope(status="failed", failure_reason=reason, error_message="分析失败，原文仍可用。")


def _dimensions(language: str, state: Envelope):
    other = "de" if language == "en" else "en"
    return Dimensions(translations={"zh-CN": state, other: state},
                      chunks=state, keywords=state, grammar=state)


def _legacy_batch(client, batch, source_language, target_language):
    content = client.chat([{"role": "user", "content": json.dumps({
        "source_language": source_language, "target_language": target_language,
        "sentences": [{"id": s["id"], "text": s["text"]} for s in batch],
    })}])
    items = [LegacyResult.model_validate(v) for v in parse_analysis_json(content)]
    if sorted(x.id for x in items) != sorted(s["id"] for s in batch):
        raise ValueError("Invalid source IDs")
    return {x.id: x for x in items}


def analyze_with_status(sentences, source_language, target_language="zh-CN",
                        batch_size=None, llm_client=None):
    """No implicit network provider. P0-C will supply the two structured calls."""
    rows = []
    results = {}
    size = batch_size if batch_size is not None else get_batch_size()
    if size <= 0:
        raise ValueError("Invalid batch size")
    for offset in range(0, len(sentences), size):
        batch = sentences[offset:offset + size]
        items = {}
        if llm_client is None:
            state = (MockAIProvider().preview() if MockAIProvider.enabled() else
                     Envelope(status="unconfigured", failure_reason="no_provider_configured",
                              error_message="尚未配置可用的 AI 分析服务。"))
        else:
            state = _failed("invalid_schema")
            try:
                items = _legacy_batch(llm_client, batch, source_language, target_language)
            except (TimeoutError, requests.Timeout):
                state = _failed("timeout")
            except LLMRateLimitError:
                state = _failed("rate_limited")
            except (ValueError, TypeError):
                state = _failed("invalid_schema")
            except Exception:
                state = _failed("provider_error")
        for sentence in batch:
            row = _empty_analysis(sentence)
            rows.append(row)
            dims = _dimensions(source_language, state)
            results[row["id"]] = dims
            item = items.get(row["id"])
            if item is None:
                continue
            provider = getattr(llm_client, "provider", "")
            if (not isinstance(provider, str) or not provider.strip() or provider.casefold().startswith("mock")
                    or target_language not in dims.translations
                    or not item.translation.strip()
                    or item.translation.strip().casefold() == row["text"].strip().casefold()
                    or "mock translation:" in item.translation.casefold()
                    or "mock grammar" in item.grammar.casefold()
                    or any(not c.text.strip() or not c.meaning.strip() for c in item.chunks)
                    or any(not k.word.strip() for k in item.keywords)):
                results[row["id"]] = _dimensions(source_language, _failed("invalid_semantics"))
                continue
            row.update(item.model_dump(exclude={"id"}), ai_status="ok")
            meta = Meta(provider=provider, model=getattr(llm_client, "model", "legacy"),
                        analyzed_at=datetime.now(timezone.utc))

            def success(data):
                return Envelope(status="real_success", data=data, meta=meta)

            results[row["id"]] = Dimensions(
                translations={**dims.translations, target_language: success(row["translation"])},
                chunks=success(row["chunks"]),
                keywords=success(row["keywords"]),
                grammar=success(row["grammar"] or []),
            )
    return rows, results


def analyze_sentences(sentences, source_language, target_language="zh-CN",
                      batch_size=None, llm_client=None):
    return analyze_with_status(sentences, source_language, target_language,
                               batch_size, llm_client)[0]
