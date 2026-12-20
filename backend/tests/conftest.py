import pytest


@pytest.fixture(autouse=True)
def isolate_development_ai_mode(monkeypatch):
    monkeypatch.delenv("AI_MODE", raising=False)


@pytest.fixture(autouse=True)
def isolate_ai_runtime(tmp_path, monkeypatch):
    monkeypatch.setenv("AI_RUNTIME_BASE", str(tmp_path))


@pytest.fixture
def offline_chunk_source(monkeypatch):
    """Storage tests use an explicitly injected source, never the default router."""
    from services.ai_chunks import service
    from services.ai_chunks.adapter import DeterministicMockChunkAdapter

    class FixtureSource(DeterministicMockChunkAdapter):
        model_id = "synthetic-storage-fixture"

        def propose(self, **kwargs):
            return [item.model_copy(update={"quality_flags": ["synthetic"]})
                    for item in super().propose(**kwargs)]

    monkeypatch.setattr(service, "configured_adapter", FixtureSource)
