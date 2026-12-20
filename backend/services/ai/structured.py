"""Model output is untrusted. Only the server can attach evidence offsets."""
import re
from typing import Annotated

from pydantic import Field, StringConstraints

from services.ai.contracts import Contract, Evidence
from services.ai.providers import Failure
from services.ai_chunks.service import AiChunkProviderError

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]


class Translation(Contract):
    id: int = Field(strict=True)
    zh_CN: Text = Field(alias="zh-CN")
    other: Text


class Translations(Contract):
    sentences: list[Translation] = Field(min_length=1, max_length=8)


class Expression(Evidence):
    pattern: Text
    meaning: Text
    usage: Text


class Cue(Evidence):
    meaning: Text


class Intelligence(Contract):
    id: int = Field(strict=True)
    chunks: list[Expression] = Field(max_length=5)
    keywords: list[Cue] = Field(max_length=8)
    grammar: Text


class Insights(Contract):
    sentences: list[Intelligence] = Field(min_length=1, max_length=8)


SCHEMAS = {"translation": Translations, "language_intelligence": Insights}
PROMPTS = {
    "translation": "Translate each sentence into Simplified Chinese (zh-CN) and {other} (other). Preserve negation and context.",
    "language_intelligence": (
        "Extract reusable multi-word patterns (pattern is canonical), meaningful listening cues and explain grammar. "
        "Use concise Chinese for meaning, usage and grammar. Use empty lists when none apply. "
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
    return {"text" if chunk else "word": " … ".join(parts),
            **entry.model_dump(), "spans": [{"start": start, "end": end} for start, end in spans]}


def validate(result, batch):
    by_id = {row.id: row for row in result.sentences}
    if len(by_id) != len(result.sentences) or set(by_id) != {s["id"] for s in batch}:
        raise Failure("invalid_sentence_ids")
    output = []
    for sentence in batch:
        source = sentence["text"]
        row = by_id[sentence["id"]]
        if isinstance(row, Translation):
            if (not re.search(r"[\u3400-\u9fff]", row.zh_CN) or not norm(row.other)
                    or norm(row.other) in (norm(source), norm(row.zh_CN))
                    or norm(row.zh_CN) == norm(source)
                    or any("mock translation" in v.casefold() for v in (row.zh_CN, row.other))):
                raise Failure("invalid_translation")
            output.append({"zh-CN": row.zh_CN, "other": row.other})
        else:
            if "mock grammar" in row.grammar.casefold():
                raise Failure("invalid_grammar")
            chunks = [grounded(e, source, True) for e in row.chunks]
            keywords = [grounded(e, source, False) for e in row.keywords]
            for items, name in ((chunks, "text"), (keywords, "word")):
                if len({norm(item[name]) for item in items}) != len(items):
                    raise Failure("duplicate_evidence")
            output.append({"chunks": chunks, "keywords": keywords, "grammar": row.grammar})
    return output
