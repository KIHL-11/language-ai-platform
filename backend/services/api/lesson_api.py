from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, StrictInt, model_validator

from services.ai.contracts import Capabilities, Dimensions
from services.auth.identity import DeploymentMode, IdentityDependency, PersonalStorageDependency
from services.media.extractor import extract_media
from services.runtime.optional import OptionalDependencyMissing
from services.schemas.lesson import Lesson, LessonLevel, SourceLanguage
from services.schemas.requests import LessonFromUrlRequest
from services.training.lesson import create_lesson


router = APIRouter()


class AnalyzedLesson(Lesson):
    analysis: dict[int, Dimensions]


@router.get("/v2/ai/capabilities")
def ai_capabilities(identity: IdentityDependency) -> Capabilities:
    if identity.mode == DeploymentMode.CLOUD:
        return Capabilities(mode="user_connected", connection_options=("openrouter_pkce", "byok"))
    return Capabilities(mode="personal", connection_options=("ollama", "local_free_key"))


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
    scope = "personal" if identity.mode == DeploymentMode.PERSONAL else f"cloud:{identity.authenticated_user_id}"
    return create_lesson(**data.model_dump(exclude_none=True), owner_scope=scope)


@router.post("/lesson/from-url", response_model=AnalyzedLesson)
def generate_lesson_from_url(
    request: LessonFromUrlRequest, _storage: PersonalStorageDependency
):
    try:
        extracted = extract_media(
            str(request.url),
            request.start,
            request.end,
            request.vocals,
            request.source_language,
        )
    except OptionalDependencyMissing:
        raise
    except Exception as exc:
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
        source_url=str(request.url),
        source_language=request.source_language,
        target_language=request.target_language,
        level=request.level,
        audio_url=extracted.get("audio_url"),
        source=extracted["source"],
    )
