"""Model output is untrusted. Only the server can attach evidence offsets."""
import re
from typing import Annotated, Generic, TypeVar

from pydantic import Field, StringConstraints

from services.ai.contracts import Contract, Evidence
from services.ai.providers import Failure
from services.ai_chunks.service import AiChunkProviderError

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]


class Translation(Contract):
    id: int = Field(strict=True)
    zh_CN: str | None = Field(default=None, alias="zh-CN", max_length=4000)
    other: str | None = Field(default=None, max_length=4000)


class Translations(Contract):
    sentences: list[Translation] = Field(min_length=1, max_length=8)


class Expression(Evidence):
    pattern: Text
    meaning: Text
    usage: Text
    example: Text | None = None


class Cue(Evidence):
    meaning: Text


class Intelligence(Contract):
    id: int = Field(strict=True)
    chunks: list[Expression] | None = Field(default=None, max_length=5)
    keywords: list[Cue] | None = Field(default=None, max_length=8)
    grammar: Text | None = None


class Insights(Contract):
    sentences: list[Intelligence] = Field(min_length=1, max_length=8)


SCHEMAS = {"translation": Translations, "language_intelligence": Insights}
PROMPTS = {
    "translation": "Translate each sentence into Simplified Chinese (zh-CN) and {other} (other). Preserve negation and context.",
    "language_intelligence": (
        "Extract reusable multi-word patterns (pattern is canonical), meaningful listening cues and explain grammar. "
        "Include an optional original example sentence for each pattern. Use concise Chinese for meaning, usage and grammar. Use empty lists when none apply. "
        "For each cue or expression provide ordered, verbatim evidence_texts from that sentence. "
        "Never provide offsets, an entire sentence as a chunk or invented quotations."
    ),
}


def norm(value):
    return " ".join(re.findall(r"\w+", value.casefold()))


def grounded(entry, source, chunk):
    try:
        spans = entry.locate(source)
    except (ValueError, AiChunkProviderError):
        raise Failure("ungrounded_evidence") from None
    parts = [source[start:end] for start, end in spans]
    phrase = norm(" ".join(parts))
    if not phrase or (chunk and (len(phrase.split()) < 2 or phrase == norm(source)
                                or norm(entry.pattern) == norm(source))):
        raise Failure("invalid_expression")
    if len(phrase) > 250 or re.fullmatch(r"(music|applause|musik|noise|laughter)", phrase):
        raise Failure("invalid_evidence")
    offsets = [{"start": start, "end": end} for start, end in spans]
    return {"text" if chunk else "word": " … ".join(parts),
            **entry.model_dump(exclude_none=True), "evidence_texts": parts,
            "spans": offsets, "evidence_spans": offsets,
            **({"canonical_form": entry.pattern} if chunk else {})}


T = TypeVar("T")


class SingleRow(Contract, Generic[T]):
    id: int = Field(strict=True)
    value: T


class SingleBatch(Contract, Generic[T]):
    sentences: list[SingleRow[T]] = Field(min_length=1, max_length=1)


RETRY_SCHEMAS = {
    "chunks": SingleBatch[Annotated[list[Expression], Field(max_length=5)]],
    "keywords": SingleBatch[Annotated[list[Cue], Field(max_length=8)]],
    "grammar": SingleBatch[Text],
    **{lang: SingleBatch[Text] for lang in ("zh-CN", "de", "en")},
}


def check_field(field, value, source):
    if field in ("chunks", "keywords"):
        items = [grounded(e, source, field == "chunks") for e in value]
        name = "text" if field == "chunks" else "word"
        if len({norm(item[name]) for item in items}) != len(items):
            raise Failure("duplicate_evidence")
        return items
    if field == "grammar":
        if "mock grammar" in value.casefold():
            raise Failure("invalid_grammar")
    elif (not value or not norm(value) or norm(value) == norm(source)
          or "mock translation" in value.casefold()
          or (field == "zh-CN" and not re.search(r"[\u3400-\u9fff]", value))):
        raise Failure("invalid_translation")
    return value


def validate(result, batch, field=None, sibling=None):
    by_id = {row.id: row for row in result.sentences}
    if len(by_id) != len(result.sentences) or set(by_id) != {s["id"] for s in batch}:
        raise Failure("invalid_sentence_ids")
    output = []
    for sentence in batch:
        source = sentence["text"]
        row = by_id[sentence["id"]]
        if field:
            checked = check_field(field, row.value, source)
            if sibling and norm(checked) == norm(sibling):
                raise Failure("invalid_translation")
            output.append({field: checked})
        elif isinstance(row, Translation):
            # Preserve a valid sibling if a provider omits or copies one target.
            valid = {}
            for name, value in (("zh-CN", row.zh_CN), ("other", row.other)):
                try:
                    valid[name] = check_field(name, value, source)
                except Failure:
                    continue
            if "zh-CN" in valid and norm(valid["zh-CN"]) == norm(valid.get("other", "")):
                valid.pop("other", None)
            output.append(valid)
        else:
            valid = {}
            for name in ("chunks", "keywords", "grammar"):
                value = getattr(row, name)
                if value is not None:
                    try:
                        valid[name] = check_field(name, value, source)
                    except Failure:
                        continue
            output.append(valid)
    # Keep one slot per input so a rejected sentence cannot shift valid results.
    # A wholly invalid task still follows the existing provider failure path.
    if not any(output):
        raise Failure("invalid_translation" if isinstance(result, Translations) else "invalid_intelligence")
    return output
