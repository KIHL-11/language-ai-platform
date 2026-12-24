"""Public lesson analysis contract. Transport selection stays server-side."""
from typing import Literal, Protocol, TypeVar
from uuid import uuid4

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

Mode = Literal["personal", "user_connected"]
Status = Literal["unconfigured", "pending", "real_success", "mock", "failed"]
Task = Literal["translation", "language_intelligence"]
T = TypeVar("T", bound=BaseModel)


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Capabilities(Contract):
    mode: Mode
    connection_options: tuple[str, ...]
    credential_scope: Literal["owner_scope"] = "owner_scope"
    enabled: bool = False
    external_requests: bool = False
    disabled_reason: str | None = "provider_not_enabled"
    quota_scope: Literal["owner_scope"] = "owner_scope"
    batch_size: int = Field(default=6, ge=5, le=8)
    providers: tuple[str, ...] = ()
    external_allowed: bool = False
    tasks: tuple[Task, Task] = ("translation", "language_intelligence")


class BaseAIProvider(Protocol):
    mode: Mode
    owner_scope: str
    provider: str
    model: str

    def is_configured(self) -> bool: ...
    def health_check(self) -> bool: ...
    def generate_structured(
        self, task_type: Task, system_prompt: str, user_prompt: str,
        response_model: type[T], max_retries: int = 0,
    ) -> T: ...


class Meta(Contract):
    provider: str | None = None
    model: str | None = None
    prompt_version: str = "2.1"
    latency_ms: int = Field(default=0, ge=0)
    cached: bool = False
    retry_after_sec: int | None = Field(default=None, ge=0)
    analyzed_at: AwareDatetime | None = None
    request_id: str = Field(default_factory=lambda: uuid4().hex)


class Envelope(Contract):
    status: Status
    data: str | list[dict] | None = None
    failure_reason: str | None = None
    error_message: str | None = None
    meta: Meta = Field(default_factory=Meta)

    @model_validator(mode="after")
    def consistent(self):
        real = self.status == "real_success"
        if self.meta.cached and not real:
            raise ValueError("Only real results can be cached")
        if real and (self.data is None or (isinstance(self.data, str) and not self.data.strip())
                     or not self.meta.provider
                     or self.meta.provider.casefold().startswith("mock") or not self.meta.model
                     or self.meta.analyzed_at is None):
            raise ValueError("Incomplete provider evidence")
        if (self.status == "mock") != (self.meta.provider == "mock"):
            raise ValueError("Mock source mismatch")
        if not real and self.status != "mock" and self.data is not None:
            raise ValueError("Unexpected payload")
        error = self.status in ("failed", "unconfigured")
        if error != bool(self.failure_reason) or error != bool(self.error_message):
            raise ValueError("Invalid error fields")
        return self


class Dimensions(Contract):
    translations: dict[Literal["zh-CN", "en", "de"], Envelope]
    chunks: Envelope
    keywords: Envelope
    grammar: Envelope

    @model_validator(mode="after")
    def targets(self):
        if len(self.translations) != 2 or "zh-CN" not in self.translations:
            raise ValueError("Both translation targets are required")
        return self

    def values(self):
        return (*self.translations.values(), self.chunks, self.keywords, self.grammar)


class Evidence(Contract):
    evidence_texts: list[str] = Field(min_length=1, max_length=16)

    def locate(self, source: str) -> list[tuple[int, int]]:
        from services.ai_chunks.service import AiChunkOrganizerService

        spans = []
        cursor = 0
        for phrase in self.evidence_texts:
            start, end = AiChunkOrganizerService._ground_phrase(
                source[cursor:], phrase, provider_output=True
            )
            spans.append((cursor + start, cursor + end))
            cursor += end
        return spans
