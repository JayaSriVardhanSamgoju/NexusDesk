"""Persistent ChromaDB vector store wrapper for HR & IT policy documents."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Sequence

import chromadb
from chromadb.api.models.Collection import Collection

from app.config import get_settings

logger = logging.getLogger("nexusdesk.rag.vector_store")

DEFAULT_COLLECTION_NAME = "nexusdesk_hr_it_policies"


class VectorStoreError(RuntimeError):
    """Raised when ChromaDB operations fail."""


@dataclass(frozen=True)
class SearchResult:
    """Structured similarity search match returned by PolicyVectorStore."""

    chunk_id: str
    text: str
    metadata: dict[str, Any]
    distance: float
    similarity: float


class PolicyVectorStore:
    """ChromaDB PersistentClient wrapper scoped to a single policy collection."""

    def __init__(
        self,
        persist_directory: str | Path | None = None,
        collection_name: str | None = None,
    ) -> None:
        settings = get_settings()
        self.persist_directory = Path(
            persist_directory
            if persist_directory is not None
            else settings.resolved_chroma_persist_directory
        ).resolve()
        self.collection_name = (
            collection_name or settings.chroma_collection_name or DEFAULT_COLLECTION_NAME
        ).strip()

        self._client: chromadb.ClientAPI | None = None
        self._collection: Collection | None = None

    def initialize(self) -> Collection:
        """Initialize PersistentClient and return the existing or new collection."""
        if self._collection is not None:
            return self._collection

        try:
            self.persist_directory.mkdir(parents=True, exist_ok=True)
            self._client = chromadb.PersistentClient(path=str(self.persist_directory))
            self._collection = self._client.get_or_create_collection(
                name=self.collection_name,
                metadata={"hnsw:space": "cosine"},
            )
            logger.info(
                "Initialized ChromaDB collection '%s' at %s",
                self.collection_name,
                self.persist_directory,
            )
            return self._collection
        except Exception as exc:
            logger.exception("Failed to initialize ChromaDB at %s", self.persist_directory)
            raise VectorStoreError(f"Failed to initialize ChromaDB: {exc}") from exc

    @property
    def collection(self) -> Collection:
        """Return the initialized ChromaDB collection."""
        return self.initialize()

    def upsert_chunks(
        self,
        ids: Sequence[str],
        documents: Sequence[str],
        embeddings: Sequence[Sequence[float]],
        metadatas: Sequence[Mapping[str, Any]],
    ) -> None:
        """Insert or update policy chunks idempotently."""
        if not ids:
            return

        if not (len(ids) == len(documents) == len(embeddings) == len(metadatas)):
            raise ValueError("ids, documents, embeddings, and metadatas must have equal length.")

        try:
            self.collection.upsert(
                ids=list(ids),
                documents=list(documents),
                embeddings=[list(vec) for vec in embeddings],
                metadatas=[dict(meta) for meta in metadatas],
            )
        except Exception as exc:
            logger.exception("Failed to upsert %d chunks into ChromaDB", len(ids))
            raise VectorStoreError(f"Failed to upsert chunks: {exc}") from exc

    def delete_by_source(self, source: str) -> None:
        """Delete all indexed chunks belonging to a specific source filename."""
        try:
            self.collection.delete(where={"source": source})
        except Exception as exc:
            logger.exception("Failed to delete chunks for source '%s'", source)
            raise VectorStoreError(
                f"Failed to delete existing chunks for '{source}': {exc}"
            ) from exc

    def get_source_hashes(self, source: str) -> set[str]:
        """Return content hashes stored for a given source document."""
        try:
            result = self.collection.get(
                where={"source": source},
                include=["metadatas"],
            )
            metadatas = result.get("metadatas") or []
            return {
                str(meta["content_hash"])
                for meta in metadatas
                if isinstance(meta, dict) and meta.get("content_hash")
            }
        except Exception as exc:
            logger.exception("Failed to inspect metadata for source '%s'", source)
            raise VectorStoreError(
                f"Failed to inspect metadata for '{source}': {exc}"
            ) from exc

    def similarity_search(
        self,
        query_embedding: Sequence[float],
        top_k: int = 3,
        where: dict[str, Any] | None = None,
    ) -> list[SearchResult]:
        """Query the collection by embedding vector with optional metadata filtering."""
        if top_k <= 0:
            raise ValueError("top_k must be a positive integer.")

        try:
            total = self.collection.count()
            if total == 0:
                return []

            n_results = min(top_k, total)
            query_kwargs: dict[str, Any] = {
                "query_embeddings": [list(query_embedding)],
                "n_results": n_results,
                "include": ["documents", "metadatas", "distances"],
            }
            if where:
                query_kwargs["where"] = where

            raw = self.collection.query(**query_kwargs)
        except Exception as exc:
            logger.exception("ChromaDB similarity search failed")
            raise VectorStoreError(f"Similarity search failed: {exc}") from exc

        ids = (raw.get("ids") or [[]])[0]
        documents = (raw.get("documents") or [[]])[0]
        metadatas = (raw.get("metadatas") or [[]])[0]
        distances = (raw.get("distances") or [[]])[0]

        results: list[SearchResult] = []
        for chunk_id, doc, meta, dist in zip(ids, documents, metadatas, distances):
            distance = float(dist)
            # For cosine distance (1 - cosine_similarity), map cleanly to [0, 1].
            similarity = max(0.0, min(1.0, 1.0 - distance))
            results.append(
                SearchResult(
                    chunk_id=str(chunk_id),
                    text=str(doc or ""),
                    metadata=dict(meta) if isinstance(meta, dict) else {},
                    distance=round(distance, 6),
                    similarity=round(similarity, 6),
                )
            )
        return results

    def get_stats(self) -> dict[str, Any]:
        """Return collection statistics without exposing sensitive paths or secrets."""
        try:
            collection = self.collection
            total_chunks = collection.count()
            sources: set[str] = set()
            if total_chunks > 0:
                raw = collection.get(include=["metadatas"])
                for meta in raw.get("metadatas") or []:
                    if isinstance(meta, dict) and meta.get("source"):
                        sources.add(str(meta["source"]))

            return {
                "collection_name": self.collection_name,
                "total_chunks": total_chunks,
                "indexed_documents": len(sources),
                "sources": sorted(sources),
                "persisted": self.persist_directory.exists(),
            }
        except Exception as exc:
            logger.exception("Failed to read ChromaDB collection statistics")
            raise VectorStoreError(f"Failed to read vector store statistics: {exc}") from exc

    def get_all_chunks(
        self,
        where: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        """Return all stored chunks (id, text, metadata) for lexical BM25 scoring."""
        try:
            collection = self.collection
            if collection.count() == 0:
                return []

            get_kwargs: dict[str, Any] = {"include": ["documents", "metadatas"]}
            if where:
                get_kwargs["where"] = where

            raw = collection.get(**get_kwargs)
        except Exception as exc:
            logger.exception("Failed to fetch chunks from ChromaDB")
            raise VectorStoreError(f"Failed to fetch chunks: {exc}") from exc

        ids = raw.get("ids") or []
        documents = raw.get("documents") or []
        metadatas = raw.get("metadatas") or []

        return [
            {
                "chunk_id": str(chunk_id),
                "text": str(doc or ""),
                "metadata": dict(meta) if isinstance(meta, dict) else {},
            }
            for chunk_id, doc, meta in zip(ids, documents, metadatas)
        ]
