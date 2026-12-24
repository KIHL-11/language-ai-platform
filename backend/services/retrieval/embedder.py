from collections.abc import Sequence

import numpy as np

from services.runtime import capabilities
from services.runtime.optional import require

SEMANTIC_RETRIEVAL_CAPABILITY = capabilities.SEMANTIC_RETRIEVAL

DEFAULT_MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"


class Embedder:
    """Lazy CPU-only wrapper around a local sentence-transformers model."""

    def __init__(self, model_name: str = DEFAULT_MODEL_NAME):
        self.model_name = model_name
        self._model = None

    def ensure_installed(self) -> None:
        """Answer 503 ``dependency_missing`` up front, even before any text is embedded."""
        capabilities.ensure_installed(SEMANTIC_RETRIEVAL_CAPABILITY)

    def embed(self, texts: Sequence[str]) -> np.ndarray:
        if not texts:
            return np.empty((0, 0), dtype=np.float32)
        embeddings = self._get_model().encode(
            list(texts),
            convert_to_numpy=True,
            normalize_embeddings=True,
            show_progress_bar=False,
        )
        return np.asarray(embeddings, dtype=np.float32)

    def _get_model(self):
        if self._model is None:
            # Not installed (CORE-only): OptionalDependencyMissing, the stable 503.
            # A broken install (one of ITS imports fails) still raises as a real error.
            SentenceTransformer = require(
                "sentence_transformers", SEMANTIC_RETRIEVAL_CAPABILITY
            ).SentenceTransformer
            self._model = SentenceTransformer(self.model_name, device="cpu")
        return self._model

