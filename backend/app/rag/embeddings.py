"""Local embedding generation service powered by sentence-transformers."""

from __future__ import annotations

import logging
import threading
from typing import TYPE_CHECKING, Sequence

from app.config import get_settings

if TYPE_CHECKING:
    from sentence_transformers import SentenceTransformer

logger = logging.getLogger("nexusdesk.rag.embeddings")

_MODEL_LOCK = threading.Lock()
_MODEL_CACHE: dict[str, "SentenceTransformer"] = {}


class EmbeddingError(RuntimeError):
    """Raised when loading the embedding model or generating embeddings fails."""


def _load_model(model_name: str) -> "SentenceTransformer":
    """Load and cache a SentenceTransformer model instance safely."""
    with _MODEL_LOCK:
        cached = _MODEL_CACHE.get(model_name)
        if cached is not None:
            return cached

        try:
            from sentence_transformers import SentenceTransformer

            logger.info("Loading embedding model: %s", model_name)
            model = SentenceTransformer(model_name)
            _MODEL_CACHE[model_name] = model
            return model
        except Exception as exc:
            logger.exception("Failed to load embedding model '%s'", model_name)
            raise EmbeddingError(
                f"Failed to load embedding model '{model_name}': {exc}"
            ) from exc


class EmbeddingService:
    """Reusable wrapper around a local sentence-transformers embedding model."""

    def __init__(self, model_name: str | None = None) -> None:
        settings = get_settings()
        self.model_name = (model_name or settings.embedding_model).strip()
        if not self.model_name:
            raise EmbeddingError("Embedding model name must not be empty.")

    def _get_model(self) -> "SentenceTransformer":
        return _load_model(self.model_name)

    @property
    def dimension(self) -> int:
        """Return the embedding vector dimension for the configured model."""
        model = self._get_model()
        dim = model.get_sentence_embedding_dimension()
        if dim is None:
            raise EmbeddingError(
                f"Could not determine embedding dimension for '{self.model_name}'."
            )
        return int(dim)

    def embed_texts(
        self,
        texts: Sequence[str],
        batch_size: int = 32,
    ) -> list[list[float]]:
        """Generate L2-normalized embeddings for a batch of texts.

        Returns an empty list when given an empty sequence.
        """
        if not texts:
            return []

        cleaned: list[str] = []
        for idx, text in enumerate(texts):
            if not isinstance(text, str) or not text.strip():
                raise ValueError(f"Text at index {idx} must be a non-empty string.")
            cleaned.append(text.strip())

        try:
            model = self._get_model()
            vectors = model.encode(
                cleaned,
                batch_size=max(1, batch_size),
                normalize_embeddings=True,
                convert_to_numpy=True,
                show_progress_bar=False,
            )
            return vectors.tolist()
        except EmbeddingError:
            raise
        except Exception as exc:
            logger.exception("Failed to generate embeddings for %d texts", len(cleaned))
            raise EmbeddingError(f"Embedding generation failed: {exc}") from exc

    def embed_query(self, query: str) -> list[float]:
        """Generate a normalized embedding for a single search query."""
        if not isinstance(query, str) or not query.strip():
            raise ValueError("Query must be a non-empty string.")
        return self.embed_texts([query.strip()])[0]


_SERVICE_CACHE: dict[str, EmbeddingService] = {}


def get_embedding_service(model_name: str | None = None) -> EmbeddingService:
    """Return a cached EmbeddingService instance for the requested model."""
    resolved_name = (model_name or get_settings().embedding_model).strip()
    service = _SERVICE_CACHE.get(resolved_name)
    if service is None:
        service = EmbeddingService(model_name=resolved_name)
        _SERVICE_CACHE[resolved_name] = service
    return service
