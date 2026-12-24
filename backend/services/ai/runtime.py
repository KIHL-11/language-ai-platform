"""Private runtime, never attached to a learning database."""
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3

from fastapi import HTTPException

from services.ai.contracts import Dimensions, Envelope, Task
from services.schemas.lesson import Lesson


def cache_key(normalized_text: str, task_type: Task, prompt_version: str) -> str:
    # Include language pair, schema and model revision in the version namespace.
    return sha256((normalized_text + task_type + prompt_version).encode("utf-8")).hexdigest()


def fingerprint(lesson: Lesson) -> str:
    payload = lesson.model_dump(mode="json", exclude={"analysis"})
    return sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


class Runtime:
    def __init__(self, owner_scope: str, root: Path | None = None):
        if not owner_scope.strip():
            raise ValueError("Missing server owner")
        self.owner = owner_scope
        base = root or Path(os.environ.get("AI_RUNTIME_BASE", Path.home() / ".local/share/language-ai"))
        directory = base / "ai-runtime-v2"
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.path = directory / "analysis.sqlite3"
        if directory.is_symlink() or self.path.is_symlink():
            raise ValueError("Unsafe runtime location")
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS states (
                    owner TEXT NOT NULL, lesson_id TEXT NOT NULL, digest TEXT NOT NULL,
                    result TEXT NOT NULL, PRIMARY KEY(owner, lesson_id)
                );
                CREATE TABLE IF NOT EXISTS retry_sources (
                    owner TEXT NOT NULL, lesson_id TEXT NOT NULL, digest TEXT NOT NULL,
                    PRIMARY KEY(owner, lesson_id)
                );
                CREATE TABLE IF NOT EXISTS cache (
                    owner TEXT NOT NULL, key TEXT NOT NULL, result TEXT NOT NULL,
                    PRIMARY KEY(owner, key)
                );
            """)

    def record(self, lesson: Lesson, analysis: dict[int, Dimensions]):
        # Persist only server-produced dimensions. Demo output stays in memory.
        if lesson.ai.provider == "mock" or any(
            v.status == "mock" for dims in analysis.values() for v in dims.values()
        ):
            return
        payload = json.dumps({key: value.model_dump(mode="json") for key, value in analysis.items()})
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("INSERT OR REPLACE INTO states VALUES (?,?,?,?)",
                       (self.owner, lesson.id, fingerprint(lesson), payload))

    def snapshot(self, lesson: Lesson):
        """Read only the exact current snapshot or its immutable Library source."""
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute("""
                SELECT s.digest, s.result FROM states s
                LEFT JOIN retry_sources r ON r.owner=s.owner AND r.lesson_id=s.lesson_id
                WHERE s.owner=? AND s.lesson_id=? AND ? IN (s.digest, r.digest)
            """, (self.owner, lesson.id, fingerprint(lesson))).fetchone()
        if not row:
            return None
        dims = {int(k): Dimensions.model_validate(v) for k, v in json.loads(row[1]).items()}
        if set(dims) != {s.id for s in lesson.sentences}:
            return None
        return row[0], row[1], dims

    def replace_analysis(self, lesson, previous, analysis):
        digest, raw, _ = previous
        payload = json.dumps({k: v.model_dump(mode="json") for k, v in analysis.items()})
        with closing(sqlite3.connect(self.path)) as db, db:
            updated = db.execute("""
                UPDATE states SET digest=?, result=?
                WHERE owner=? AND lesson_id=? AND digest=? AND result=?
            """, (fingerprint(lesson), payload, self.owner, lesson.id, digest, raw))
            if updated.rowcount != 1:
                raise HTTPException(409, "Analysis changed. Reload before retrying.")
            db.execute("INSERT OR IGNORE INTO retry_sources VALUES (?,?,?)", (self.owner, lesson.id, digest))

    def matches(self, lesson: Lesson, claims: dict[int, Dimensions]) -> bool:
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute("SELECT result FROM states WHERE owner=? AND lesson_id=? AND digest=?",
                             (self.owner, lesson.id, fingerprint(lesson))).fetchone()
        return bool(row) and json.loads(row[0]) == {
            str(k): v.model_dump(mode="json") for k, v in claims.items()
        }

    def verified(self, lesson: Lesson) -> bool:
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute("SELECT result FROM states WHERE owner=? AND lesson_id=? AND digest=?",
                             (self.owner, lesson.id, fingerprint(lesson))).fetchone()
        if not row or not lesson.sentences or lesson.ai.provider == "mock":
            return False
        results = json.loads(row[0])
        providers = set()
        for sentence in lesson.sentences:
            if str(sentence.id) not in results:
                return False
            dims = Dimensions.model_validate(results[str(sentence.id)])
            other = "de" if lesson.source_language == "en" else "en"
            if other not in dims.translations:
                return False
            if any(v.status != "real_success" for v in dims.values()):
                return False
            providers.update(v.meta.provider for v in dims.values())
        return "+".join(sorted(providers)) == lesson.ai.provider

    def put(self, key: str, result: Envelope):
        if result.status != "real_success":
            raise ValueError("Refusing non-real cache entry")
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("INSERT OR REPLACE INTO cache VALUES (?,?,?)",
                       (self.owner, key, result.model_dump_json()))

    def get(self, key: str):
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute("SELECT result FROM cache WHERE owner=? AND key=?", (self.owner, key)).fetchone()
        if row:
            try:
                result = Envelope.model_validate_json(row[0])
            except ValueError:
                return None
            if result.status != "real_success":
                return None
            return result.model_copy(update={"meta": result.meta.model_copy(update={"cached": True})})

    def clear_cache(self):
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("DELETE FROM cache WHERE owner=?", (self.owner,))


def require_source(lesson: Lesson, scope: str = "personal"):
    # Client envelopes are never authority, even when attached to a bare transcript.
    claims = getattr(lesson, "analysis", None)
    if lesson.ai.provider == "mock":
        raise HTTPException(422, detail={"code": "unverified_ai_source"})
    if claims and any(v.status in ("real_success", "mock")
                      for dims in claims.values() for v in dims.values()):
        if not Runtime(scope).matches(lesson, claims):
            raise HTTPException(422, detail={"code": "unverified_ai_source"})
    # Transcript-only lessons carry no generated material.
    if (lesson.ai.provider == "none" and lesson.ai.status == "failed"
            and all(s.ai_status == "failed" and not any((s.chunks, s.keywords, s.translation, s.grammar))
                    for s in lesson.sentences)):
        return
    if Runtime(scope).verified(lesson):
        return
    raise HTTPException(422, detail={"code": "unverified_ai_source"})
