"""Unified RAG orchestration service combining retrieval, grounding, and citations."""

from __future__ import annotations

import logging
from typing import Any, Literal, Sequence

from app.rag.embeddings import EmbeddingService
from app.rag.generator import GroundedAnswerGenerator
from app.rag.retriever import RetrievedChunk, SearchMode, retrieve_policy_context
from app.rag.vector_store import PolicyVectorStore

logger = logging.getLogger("nexusdesk.rag.service")

RagStatus = Literal[
    "answered",
    "insufficient_context",
    "generation_unavailable",
    "error",
]


def _extract_citations(chunks: Sequence[RetrievedChunk]) -> list[dict[str, str]]:
    """Build a deduplicated list of citations strictly from retrieved chunks."""
    seen: set[tuple[str, str, str]] = set()
    citations: list[dict[str, str]] = []

    for chunk in chunks:
        meta = chunk.metadata
        document = str(meta.get("source", "")).strip()
        policy_id = str(meta.get("policy_id", "")).strip()
        section = str(meta.get("section", "")).strip()

        if not document:
            continue

        key = (document, policy_id, section)
        if key in seen:
            continue
        seen.add(key)

        citations.append(
            {
                "document": document,
                "policy_id": policy_id,
                "section": section,
            }
        )
    return citations


def answer_policy_question(
    query: str,
    top_k: int = 3,
    relevance_threshold: float | None = None,
    vector_store: PolicyVectorStore | None = None,
    embedding_service: EmbeddingService | None = None,
    generator: GroundedAnswerGenerator | None = None,
    search_mode: SearchMode | None = None,
) -> dict[str, Any]:
    """Retrieve relevant HR/IT policy chunks and generate a cited response.

    Possible statuses: ``answered``, ``insufficient_context``,
    ``generation_unavailable``, and ``error``.
    """
    if not isinstance(query, str) or not query.strip():
        raise ValueError("Question must be a non-empty string.")

    cleaned_query = query.strip()

    try:
        retrieval = retrieve_policy_context(
            query=cleaned_query,
            top_k=top_k,
            relevance_threshold=relevance_threshold,
            vector_store=vector_store,
            embedding_service=embedding_service,
            search_mode=search_mode,
        )
    except Exception:
        logger.exception("Policy retrieval failed for query")
        return {
            "question": cleaned_query,
            "answer": "An error occurred while searching policy documents.",
            "status": "error",
            "sources": [],
            "retrieved_chunks": 0,
            "search_mode": search_mode or "hybrid",
        }

    if not retrieval.has_context or not retrieval.chunks:
        return {
            "question": cleaned_query,
            "answer": (
                "I could not find relevant information in the indexed HR and IT "
                "policy documents to answer this question."
            ),
            "status": "insufficient_context",
            "sources": [],
            "retrieved_chunks": 0,
            "search_mode": retrieval.search_mode,
        }

    sources = _extract_citations(retrieval.chunks)
    answer_generator = generator or GroundedAnswerGenerator()
    generation = answer_generator.generate(cleaned_query, retrieval.chunks)

    return {
        "question": cleaned_query,
        "answer": generation.answer,
        "status": generation.status,
        "sources": sources,
        "retrieved_chunks": len(retrieval.chunks),
        "search_mode": retrieval.search_mode,
    }
