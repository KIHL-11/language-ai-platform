from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field, StrictInt, model_validator

from services.ai.connections import session_for
from services.ai.contracts import Dimensions
from services.ai.workbench import FieldName, retry
from services.api.ai_settings import router as settings_router
from services.auth.identity import IdentityDependency, PersonalStorageDependency
from services.library.access import get_library_access
from services.media import extractor as media_extractor
from services.media.extractor import extract_media
from services.runtime.optional import OptionalDependencyMissing
from services.schemas.lesson import Lesson, LessonLevel, SourceLanguage
from services.schemas.requests import LessonFromUrlRequest
from services.training.lesson import create_lesson


router = APIRouter()
router.include_router(settings_router)


class AnalyzedLesson(Lesson):
    analysis: dict[int, Dimensions]


class Segment(BaseModel):
    id: StrictInt | None = Field(default=None, gt=0)
    text: str = Field(max_length=16_000)
    start: float = Field(default=0, ge=0, allow_inf_nan=False)
    end: float = Field(default=0, ge=0, allow_inf_nan=False)


class Transcript(BaseModel):
    title: str = "Untitled Lesson"
    sentences: list[str | Segment] = Field(min_length=1, max_length=5000)
    source_url: str = ""
    source_language: SourceLanguage = "en"
    target_language: str = Field(default="zh-CN", min_length=1, max_length=64)
    level: LessonLevel = "B2"
    audio_url: str | None = None
    source: Literal["subtitles", "whisper"] = "subtitles"

    @model_validator(mode="after")
    def validate_segments(self):
        ids = set()
        for number, row in enumerate(self.sentences, 1):
            segment = Segment(text=row) if isinstance(row, str) else row
            sid = segment.id or number
            if sid in ids or not segment.text.strip() or segment.end < segment.start:
                raise ValueError("Invalid transcript segment")
            ids.add(sid)
        return self


@router.post("/lesson/create", response_model=AnalyzedLesson)
def generate_lesson(data: Transcript, identity: IdentityDependency):
    session = session_for(identity)
    return create_lesson(**data.model_dump(exclude_none=True), owner_scope=session.scope, ai_session=session)


@router.post("/lesson/from-url", response_model=AnalyzedLesson)
def generate_lesson_from_url(
    request: LessonFromUrlRequest, _storage: PersonalStorageDependency
):
    subtitle_first = (
        request.subtitle_first
        and request.start is None
        and request.end is None
        and not request.vocals
    )
    if not subtitle_first and extract_media is media_extractor.extract_media:
        media_extractor.ensure_runnable()
    try:
        extracted = extract_media(
            str(request.url),
            request.start,
            request.end,
            request.vocals,
            request.source_language,
            **({"subtitle_first": True} if subtitle_first else {}),
        )
    except OptionalDependencyMissing:
        raise
    except Exception as exc:
        if subtitle_first:
            raise HTTPException(status_code=400, detail="Media extraction failed") from None
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if not extracted.get("sentences") or extracted.get("source") not in {
        "subtitles",
        "whisper",
    }:
        raise HTTPException(
            status_code=400,
            detail="No usable subtitles or Whisper transcription were produced",
        )

    return create_lesson(
        extracted.get("title") or "Untitled Lesson",
        extracted["sentences"],
        owner_scope="personal",
        ai_session=session_for(_storage),
        source_url=str(request.url),
        source_language=request.source_language,
        target_language=request.target_language,
        level=request.level,
        audio_url=extracted.get("audio_url"),
        source=extracted["source"],
    )


class RetryDimension(BaseModel):
    lesson_id: str = Field(min_length=1, max_length=128)
    lesson: Lesson | None = None
    library_item_id: str | None = Field(default=None, min_length=1, max_length=128)
    sentence_id: StrictInt = Field(gt=0)
    dimension: FieldName
    request_id: str = Field(min_length=1, max_length=128)


@router.post("/v2/ai/retry", response_model=AnalyzedLesson)
def retry_dimension(data: RetryDimension, identity: IdentityDependency, request: Request):
    from services.api.library_api import read_source

    if (data.lesson is None) == (data.library_item_id is None):
        raise HTTPException(422, "Supply one source")
    lesson = data.lesson
    if data.library_item_id:
        repository, item = read_source(data.library_item_id, get_library_access(request, identity))
        lesson = item.lesson
    if lesson.id != data.lesson_id:
        raise HTTPException(409, "Lesson changed")
    result = retry(session_for(identity), lesson, data.sentence_id, data.dimension, data.request_id)
    if data.library_item_id:
        result = result.model_copy(update={"audio_url": repository.item_for_response(item).lesson.audio_url})
    return result
