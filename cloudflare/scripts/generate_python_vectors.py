"""Regenerate the parity fixtures from the existing Python implementation.

Maintenance tool only: the Worker never runs it, and the unit tests only run it
against fake packages.

Importing the backend service packages creates an empty chunk bank under
``backend/storage``. The script therefore imports ``services`` only from the copy
named on the command line, which must be outside every git worktree, and adds that
copy to ``sys.path`` itself. It refuses to run while PYTHONPATH is set or while
``services`` can be found in any other way. No part of the copy's path may be a link
or junction; where /tmp is one, as on macOS, use the resolved path
(``cd -P /tmp && pwd``):

    git archive HEAD backend | tar -x -C <scratch>
    python generate_python_vectors.py <cloudflare dir> <scratch>/backend

Every input below is synthetic.
"""
import sys

sys.dont_write_bytecode = True  # Before any other import: never leave __pycache__ behind.

import os


def refuse(reason):
    print(f"refused: {reason}", file=sys.stderr)
    sys.exit(2)


# Before the remaining imports, which PYTHONPATH could redirect.
if os.environ.get("PYTHONPATH"):
    refuse("unset PYTHONPATH; name the isolated backend copy only on the command line")

import html
import html.entities
import importlib.util
import json
import random
import stat
from datetime import datetime, timezone
from pathlib import Path


IO_REPARSE_TAG_MOUNT_POINT = 0xA0000003  # A Windows junction; Path.is_junction needs 3.12.


def is_link(path):
    # By type, not by comparing with realpath: 8.3 names, letter case and other
    # reparse points such as OneDrive placeholders are not links.
    info = os.lstat(path)
    return stat.S_ISLNK(info.st_mode) or getattr(info, "st_reparse_tag", 0) == IO_REPARSE_TAG_MOUNT_POINT


def refuse_linked_path(path):
    """Check every component as written, before anything can fold ".." or resolve links."""
    drive, rest = os.path.splitdrive(os.path.join(os.getcwd(), path))
    rest = rest.replace(os.altsep or os.sep, os.sep)
    if not rest.startswith(os.sep):
        refuse("use an absolute path for the isolated backend copy")
    current = drive + os.sep
    for name in rest.split(os.sep):
        if not name:
            continue  # A trailing separator would make lstat follow the link.
        current = os.path.join(current, name)
        try:
            linked = is_link(current)
        except OSError:
            refuse("the isolated backend copy does not exist")
        if linked:
            refuse(f"{current} is a link or junction; use the resolved real path instead")


def add_isolated_services(expected):
    """Make the checked copy the only source of ``services``, without importing it."""
    if any(name.partition(".")[0] == "services" for name in sys.modules):
        refuse("services is already imported")
    # Asks every import hook, so this covers the script's directory, site-packages,
    # .pth files and editable installs alike.
    if importlib.util.find_spec("services") is not None:
        refuse("this Python finds services without the isolated backend copy")

    refuse_linked_path(expected)
    root = Path(os.path.realpath(expected))
    if not root.is_dir():
        refuse("the isolated backend copy does not exist")
    if any(os.path.lexists(parent / ".git") for parent in (root, *root.parents)):
        refuse("the isolated backend copy is inside a git worktree")
    # A link anywhere in the copy, such as storage/, could lead back to real data.
    pending = [root]
    while pending:
        for entry in pending.pop().iterdir():
            if os.path.normcase(os.path.realpath(entry)) != os.path.normcase(entry):
                refuse("the isolated backend copy contains a link or junction")
            if entry.is_dir():
                pending.append(entry)

    sys.path.insert(0, str(root))
    spec = importlib.util.find_spec("services")
    # A package without __init__ has no origin and is never the backend.
    origin = spec.origin if spec is not None else None
    if origin is None or os.path.normcase(origin) != os.path.normcase(root / "services" / "__init__.py"):
        refuse("services must resolve to the isolated backend copy")


if len(sys.argv) != 3:
    refuse("usage: generate_python_vectors.py <cloudflare dir> <isolated backend copy>")
add_isolated_services(sys.argv[2])

from pydantic import ValidationError

from services.ai_chunks.adapter import ProposedChunk
from services.ai_chunks.service import AiChunkOrganizerService
from services.review.scheduler import schedule_review
from services.schemas.ai_chunks import CandidateDecisionRequest, ChunkSuggestionRequest
from services.schemas.review import ReviewRatingRequest
from services.schemas.study_bank import ReviewState, StudyItemInput, StudyItemPatch
from services.study_bank.store import normalized_identity

ROOT = Path(sys.argv[1])
NOW = datetime(2026, 3, 4, 5, 6, 7, 89000, tzinfo=timezone.utc)

AI_TEXT = {"source_type": "ai_text", "source_label": "Synthetic", "source_text": "abc", "evidence_start": 0, "evidence_end": 3}
MEDIA = {
    "source_type": "media", "library_item_id": "lib-1", "lesson_id": "les-1",
    "source_url": "https://example.test/v", "media_title": "Synthetic", "sentence_id": 1,
    "sentence_text": "abc", "sentence_translation": "", "start": 0, "end": 1.5,
}
SPEAKING = {
    "source_type": "speaking", "speaking_session_id": "s-1", "suggestion_index": 0,
    "originating_turn": 1, "provider": "gemini-live", "mode": "custom",
}
ITEM = {
    "user_id": "u", "kind": "chunk", "source_language": "en", "target_language": "zh-CN",
    "text": "abc", "provenance": [AI_TEXT],
}


def without(value, *keys):
    return {key: item for key, item in value.items() if key not in keys}


def casefold_vectors():
    special = [
        chr(c) for c in range(0x110000)
        if not 0xD800 <= c < 0xE000 and chr(c).casefold() != chr(c).lower()
    ]
    words = ["Straße", "STRASSE", "GROẞ", "ΟΔΥΣΣΕΥΣ", "İstanbul", "ısı", "ﬁn", "Ǆ", "ŉ", "Éclair", "日本語", "ÄÖÜ äöü ß"]
    return [[value, value.casefold()] for value in special + words]


def unescape_vectors():
    values = [
        "Tom &amp; Jerry", "a&nbsp;b", "it&#39;s", "it&#x27;s", "&ltfoo", "&notit;", "&notin;",
        "&unknown;", "&#0;", "&#128;", "&#x110000;", "&#xD800;", "&#1;", "&#65", "&#x41 b",
        "&amp;amp;", "&", "&;", "&uuml;ber", "&uumlber", "&#;", "&NotEqualTilde;", "AT&T",
        "&copy2026", "&#11;", "&#xFDD0;", "&#13;", "&" + "a" * 40 + ";",
    ]
    return [[value, html.unescape(value)] for value in values]


def identity_vectors():
    cases = [
        ("word", "de", "Straße", None), ("word", "de", "STRASSE!", None), ("word", "de", "Häuser", "Haus"),
        ("word", "en", "Running", "run"), ("word", "en", "  Well ,  then. ", None), ("word", "en", "...", None),
        ("word", "en", "[Music]", None), ("word", "en", "[MUSİC]", None), ("word", "en", "(Lachen)", None),
        ("word", "en", "(singing)", None), ("word", "en", "Ｆｕｌｌ！", None), ("word", "en", "don&#39;t", None),
        ("word", "en", "word", "!!!"), ("word", "en", "word", ""), ("word", "en", "3rd", None),
        ("word", "en", "½", None), ("word", "en", "a\x1cb", None), ("word", "en", "\x1cfoo\x1c", None),
        ("word", "de", "Füße。", None), ("word", "en", "foo.\u200b", None), ("word", "en", "[music] hello", None),
        ("chunk", "en", "Look Forward To!", None), ("chunk", "de", "Auf jeden Fall.", None),
        ("chunk", "de", "Im Großen und Ganzen", None), ("chunk", "en", "STRASSE vs Straße", None),
        ("chunk", "en", "♪ take it easy ♪", None), ("chunk", "en", ">> [Applause] as far as I know (laughter)", None),
        ("chunk", "en", "[audience   cheering]", None), ("chunk", "en", "uh um", None), ("chunk", "en", "uh", None),
        ("chunk", "en", "MIKE, oh oh", None), ("chunk", "en", "MIKE, oh well", None), ("chunk", "de", "ÄHM, äh äh", None),
        ("chunk", "en", "[ Musik ]", None), ("chunk", "en", "( inaudible )", None), ("chunk", "en", "hello [music] world", None),
        ("chunk", "en", "!!!", None), ("chunk", "en", "a\u00a0 b\u3000c", None), ("chunk", "de", "Ich&nbsp;weiß &amp; du", None),
        ("chunk", "en", "ﬁnd out", None), ("chunk", "en", "ÉTÉ", None), ("chunk", "en", "it's İ", None),
        ("chunk", "en", "[INAUDıBLE]", None), ("chunk", "en", "ſo ſo", None), ("chunk", "en", "foo ?!. ", None),
        ("chunk", "en", "[singing] la la", None), ("chunk", "en", "[music][singing]", None),
        ("chunk", "en", "\u0308 x", None), ("chunk", "en", "_ _", None), ("chunk", "en", "x" * 500, None),
        ("word", "en", "ﷺ" * 30, None), ("chunk", "en", "ﷺ" * 30, None),
    ]
    output = []
    for kind, language, text, lemma in cases:
        payload = {**ITEM, "kind": kind, "source_language": language, "text": text, "lemma": lemma}
        try:
            result = normalized_identity(StudyItemInput.model_validate(payload))
            # Identical bound to StudyItem.text / StudyItem.normalized_text.
            expected = list(result) if all(1 <= len(part) <= 500 for part in result) else None
        except ValueError:
            expected = None
        output.append({"kind": kind, "language": language, "text": text, "lemma": lemma, "expected": expected})
    return output


STATE_FIELDS = (
    "interval_seconds", "ease_factor", "repetition_count", "lapse_count",
    "again_count", "hard_count", "good_count", "easy_count",
)


def dump_state(state):
    """Compact row; due_at/last_reviewed_at/review_count are asserted here instead."""
    if state.last_reviewed_at is not None and state.due_at != NOW:
        assert (state.due_at - state.last_reviewed_at).total_seconds() == state.interval_seconds
    return [getattr(state, field) for field in STATE_FIELDS]


def scheduler_vectors():
    rng = random.Random(20260304)
    output = []
    ratings = ("again", "hard", "good", "easy")
    intervals = [0, 1, 599, 600, 86399, 86400, 86401, 86405, 86415, 172800, 172805, 259200, 345599, 345600, 345602, 345610, 31535999, 31536000]
    eases = [1.3, 1.35, 1.45, 1.5, 1.7, 2.3, 2.35, 2.5, 2.65, 2.9, 2.95, 3.0]
    for interval in intervals:
        for ease in eases:
            for rating in ratings:
                counts = [rng.randint(0, 4) for _ in range(4)]
                counts[rng.randrange(4)] += 1
                output.append(one_review(interval, ease, counts, rating))
    for rating in ratings:
        output.append(one_review(0, 2.5, [0, 0, 0, 0], rating))
    for _ in range(150):
        counts = [rng.randint(0, 9) for _ in range(4)]
        counts[0] += 1
        output.append(one_review(rng.randint(0, 31536000), rng.uniform(1.3, 3.0), counts, rng.choice(ratings)))
    # A long chain exercises accumulated floating-point ease values.
    state = ReviewState.new(NOW)
    for _ in range(100):
        rating = rng.choice(ratings)
        before = dump_state(state)
        state = schedule_review(state, rating, NOW)
        output.append([before, rating, dump_state(state)])
    return output


def one_review(interval, ease, counts, rating):
    total = sum(counts)
    state = ReviewState(
        due_at=NOW, interval_seconds=interval, ease_factor=ease, repetition_count=3 if total else 0,
        lapse_count=counts[0], review_count=total, again_count=counts[0], hard_count=counts[1],
        good_count=counts[2], easy_count=counts[3],
        last_reviewed_at=NOW if total else None, last_rating="good" if total else None,
    )
    return [dump_state(state), rating, dump_state(schedule_review(state, rating, NOW))]


def grounding_vectors():
    cases = [
        ("As far as I know, it works.", "as far as I know"), ("As far as I know, it works.", "far as"),
        ("As far as I know, it works.", "ar as"), ("Die Straße ist lang.", "STRASSE"),
        ("Die Straße ist lang.", "die strasse ist"), ("😀 auf jeden Fall 😀", "auf jeden fall"),
        ("It&amp;s", "it"), ("Ｆｕｌｌ ｗｉｄｔｈ text", "full width"), ("don't stop", "don't"), ("don't stop", "don"),
        ("a  --  b c", "a b"), ("foo_bar baz", "foo"), ("foo_bar baz", "foo_bar"), ("u\u0308ber alles", "über"),
        ("über alles", "u\u0308ber"), ("ﬁnd out", "find out"), ("ﬁnd out", "fi"), ("x", "x"), ("x", "!!!"),
        ("…und so weiter", "und so weiter"), ("end ½ cup", "1⁄2 cup"), ("end ½ cup", "½ cup"), ("the the cat", "the cat"),
        ("It's 'quoted' here", "quoted"), ("It's 'quoted' here", "'quoted'"),
    ]
    output = []
    for source, phrase in cases:
        try:
            expected = list(AiChunkOrganizerService._ground_phrase(source, phrase, provider_output=False))
        except ValueError:
            expected = None
        output.append({"source": source, "phrase": phrase, "expected": expected})
    return output


def validation_vectors():
    suggestion = {
        "user_id": "u", "source_language": "de", "idempotency_key": "abcdefgh",
        "source": {"source_type": "manual_text", "text": "Hallo Welt"},
    }
    decision = {"user_id": "u", "candidate_id": "c", "action": "accept", "expected_version": 1, "idempotency_key": "abcdefgh"}
    edit = {"text": "abc"}
    chunk = {"text": "abc", "evidence_segment_id": "manual:0"}
    rating = {"user_id": "u", "rating": "good", "expected_review_count": 0}
    cases = [
        (StudyItemInput, [
            ITEM, {**ITEM, "extra": 1}, without(ITEM, "text"), {**ITEM, "text": "   "}, {**ITEM, "text": " abc\u0085"},
            {**ITEM, "text": "\x1cabc\ufeff"}, {**ITEM, "text": "x" * 500}, {**ITEM, "text": "x" * 501}, {**ITEM, "text": "😀" * 500},
            {**ITEM, "text": 5}, {**ITEM, "kind": "phrase"}, {**ITEM, "kind": " word "}, {**ITEM, "source_language": "fr"},
            {**ITEM, "target_language": ""}, {**ITEM, "target_language": "x" * 65}, {**ITEM, "meaning": None},
            {**ITEM, "meaning": "x" * 1001}, {**ITEM, "lemma": None, "note": "", "usage": " u "}, {**ITEM, "part_of_speech": "x" * 129},
            {**ITEM, "provenance": []}, {**ITEM, "provenance": [AI_TEXT] * 100}, {**ITEM, "provenance": [AI_TEXT] * 101},
            {**ITEM, "provenance": None}, {**ITEM, "provenance": {}}, {**ITEM, "provenance": ["x"]},
            {**ITEM, "provenance": [without(AI_TEXT, "source_type")]}, {**ITEM, "provenance": [{**AI_TEXT, "source_type": "other"}]},
            {**ITEM, "provenance": [{**AI_TEXT, "x": 1}]}, {**ITEM, "provenance": [without(AI_TEXT, "source_label")]},
            {**ITEM, "provenance": [{**AI_TEXT, "evidence_end": 4}]}, {**ITEM, "provenance": [{**AI_TEXT, "evidence_end": 0}]},
            {**ITEM, "provenance": [{**AI_TEXT, "evidence_start": 3}]}, {**ITEM, "provenance": [{**AI_TEXT, "source_text": "😀😀", "evidence_end": 3}]},
            {**ITEM, "provenance": [{**AI_TEXT, "evidence_end": "3"}]}, {**ITEM, "provenance": [{**AI_TEXT, "evidence_end": 3.0}]},
            {**ITEM, "provenance": [{**AI_TEXT, "evidence_end": 2.5}]}, {**ITEM, "provenance": [{**AI_TEXT, "evidence_end": True}]},
            {**ITEM, "provenance": [{**AI_TEXT, "evidence_end": None}]},
            {**ITEM, "provenance": [MEDIA]}, {**ITEM, "provenance": [without(MEDIA, "sentence_translation")]},
            {**ITEM, "provenance": [{**MEDIA, "end": -1}]}, {**ITEM, "provenance": [{**MEDIA, "start": 2}]},
            {**ITEM, "provenance": [{**MEDIA, "start": "0.5"}]}, {**ITEM, "provenance": [{**MEDIA, "sentence_id": 0}]},
            {**ITEM, "provenance": [{**MEDIA, "source_url": ""}]}, {**ITEM, "provenance": [{**MEDIA, "start": None}]},
            {**ITEM, "provenance": [SPEAKING]}, {**ITEM, "provenance": [{**SPEAKING, "suggestion_index": 8}]},
            {**ITEM, "provenance": [{**SPEAKING, "originating_turn": 0}]}, {**ITEM, "provenance": [{**SPEAKING, "provider": "other"}]},
            {**ITEM, "provenance": [{**SPEAKING, "evidence_text": "", "media_title_snapshot": None}]},
        ]),
        (StudyItemPatch, [
            {}, {"active": None}, {"active": False}, {"active": "off"}, {"active": "maybe"}, {"active": 1}, {"active": 2},
            {"note": ""}, {"note": None, "meaning": " m "}, {"meaning": "x" * 1001}, {"note": "x" * 2001}, {"text": "x", "note": "n"},
            {"note": "n", "expected_revision": 1}, {"note": "n", "expected_revision": 0}, {"note": "n", "expected_revision": "2"},
            {"note": "n", "expected_revision": None}, {"expected_revision": 1}, [], None,
        ]),
        (ReviewRatingRequest, [
            rating, {**rating, "rating": "ok"}, {**rating, "expected_review_count": -1}, without(rating, "expected_review_count"),
            {**rating, "expected_review_count": "3"}, {**rating, "expected_review_count": "x"}, {**rating, "x": 1}, {**rating, "expected_review_count": None},
        ]),
        (ChunkSuggestionRequest, [
            suggestion, {**suggestion, "max_candidates": 0}, {**suggestion, "max_candidates": 1}, {**suggestion, "max_candidates": 8},
            {**suggestion, "max_candidates": 9}, {**suggestion, "max_candidates": None}, {**suggestion, "idempotency_key": "short"},
            {**suggestion, "idempotency_key": "-bcdefgh"}, {**suggestion, "idempotency_key": "a" * 128}, {**suggestion, "idempotency_key": "a" * 129},
            {**suggestion, "idempotency_key": " abcdefgh "}, {**suggestion, "idempotency_key": "abcdefgh\n"}, {**suggestion, "model": "x"}, {**suggestion, "source_language": "zh"},
            {**suggestion, "source": {"text": "Hallo"}}, {**suggestion, "source": {"source_type": "manual_text", "text": " "}},
            {**suggestion, "source": {"source_type": "manual_text", "text": "x" * 2000}}, {**suggestion, "source": {"source_type": "manual_text", "text": "x" * 2001}},
            {**suggestion, "source": {"source_type": "manual_text", "text": "x", "label": ""}}, {**suggestion, "source": {"source_type": "manual_text", "text": "x", "url": "y"}},
            {**suggestion, "source": None},
        ]),
        (CandidateDecisionRequest, [
            decision, {**decision, "edit": None}, {**decision, "edit": edit}, {**decision, "action": "edit_and_accept"},
            {**decision, "action": "edit_and_accept", "edit": edit}, {**decision, "action": "edit_and_accept", "edit": {**edit, "x": 1}},
            {**decision, "action": "edit_and_accept", "edit": {"text": ""}}, {**decision, "action": "reject"}, {**decision, "action": "reject", "edit": edit},
            {**decision, "action": "skip"}, {**decision, "expected_version": 0}, {**decision, "candidate_id": ""}, {**decision, "candidate_id": "x" * 65},
        ]),
        (ProposedChunk, [
            chunk, {**chunk, "x": 1}, without(chunk, "evidence_segment_id"), {**chunk, "quality_flags": ["a", " b "]}, {**chunk, "quality_flags": [""]},
            {**chunk, "quality_flags": ["a"] * 21}, {**chunk, "quality_flags": None}, {**chunk, "usage_note": None}, {**chunk, "text": "x" * 501},
            {**chunk, "explanation_of_value": "x" * 1001}, {**chunk, "text": None}, "abc",
        ]),
    ]
    output = []
    for model, payloads in cases:
        for payload in payloads:
            try:
                dumped = model.model_validate(payload).model_dump(mode="json")
                dumped.pop("user_id", None)
            except ValidationError:
                dumped = None
            output.append({"model": model.__name__, "payload": payload, "expected": dumped})
    return output


def write_entities():
    # "name=hex[ hex]" records, packed into lines; names keep their trailing ";".
    records = [
        name + "=" + " ".join(format(ord(c), "x") for c in value)
        for name, value in sorted(html.entities.html5.items())
    ]
    lines, line = [], ""
    for record in records:
        if line and len(line) + len(record) > 150:
            lines.append(line)
            line = ""
        line += ("," if line else "") + record
    lines.append(line)
    body = "\n".join(f"  {json.dumps(value)}," for value in lines)
    invalid = ", ".join(f"[{k}, {ord(v)}]" for k, v in html._invalid_charrefs.items())
    target = ROOT / "src" / "html-entities.ts"
    target.write_text(
        "// Generated by scripts/generate_python_vectors.py from Python's html.entities. Do not edit.\n"
        "export const HTML5_ENTITY_RECORDS: readonly string[] = [\n" + body + "\n]\n\n"
        "export const INVALID_CHARREFS: ReadonlyMap<number, number> = new Map([" + invalid + "])\n",
        encoding="utf-8", newline="\n",
    )


rounding = [[value, round(value)] for value in (0.5, 1.5, 2.5, 3.5, 86402.5, 86403.5, 103681.2, 2.4999999999999996, 1e7 + 0.5, 7.0)]
fixture = {
    "casefold": casefold_vectors(), "unescape": unescape_vectors(), "rounding": rounding,
    "identity": identity_vectors(), "scheduler": scheduler_vectors(),
    "grounding": grounding_vectors(), "validation": validation_vectors(),
}
# ASCII-only output with one vector per line keeps diffs reviewable and encoding-proof.
parts = [
    json.dumps(key) + ": [\n" + ",\n".join(json.dumps(row, separators=(",", ":")) for row in rows) + "\n]"
    for key, rows in fixture.items()
]
(ROOT / "test" / "fixtures" / "python-vectors.json").write_text(
    "{\n" + ",\n".join(parts) + "\n}\n", encoding="ascii", newline="\n"
)
write_entities()
print({key: len(rows) for key, rows in fixture.items()})
