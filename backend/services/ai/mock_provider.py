import os
from services.ai.contracts import Envelope, Meta


class MockAIProvider:
    @staticmethod
    def enabled() -> bool:
        return os.getenv("AI_MODE") == "mock"

    def preview(self) -> Envelope:
        if not self.enabled():
            raise ValueError("Explicit mock mode required")
        return Envelope(status="mock", meta=Meta(provider="mock", model="preview"))
