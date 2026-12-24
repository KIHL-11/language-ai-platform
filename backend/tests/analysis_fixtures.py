"""Server-side fixture creation for tests of authenticated persistence."""
from datetime import datetime, timezone

from services.ai.contracts import Dimensions, Envelope, Meta
from services.ai.runtime import Runtime
from services.schemas.lesson import Lesson


def trusted_snapshot(lesson, scope="personal"):
    snapshot = Lesson.model_validate(lesson).model_copy(deep=True)
    snapshot.ai.provider = "synthetic-storage-fixture"
    meta = Meta(provider=snapshot.ai.provider, model="fixture-v1", analyzed_at=datetime.now(timezone.utc))

    def result(data):
        return Envelope(status="real_success", data=data, meta=meta)

    dimensions = {
        row.id: Dimensions(
            translations={"zh-CN": result(row.translation or "示例"),
                          ("de" if snapshot.source_language == "en" else "en"): result("Example")},
            chunks=result([item.model_dump() for item in row.chunks]),
            keywords=result([item.model_dump() for item in row.keywords]),
            grammar=result(row.grammar or []),
        )
        for row in snapshot.sentences
    }
    Runtime(scope).record(snapshot, dimensions)
    return snapshot.model_dump(mode="json")
