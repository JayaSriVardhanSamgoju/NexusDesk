"""Hybrid (semantic + BM25 keyword) retrieval pipeline for HR & IT policies.

Supports three modes via ``search_mode`` (configurable via ``RAG_SEARCH_MODE``):
- ``hybrid`` (default): combines ChromaDB cosine similarity with BM25 Okapi
  lexical scoring using weighted Reciprocal Rank Fusion (RRF).
- ``semantic``: dense vector similarity search only.
- ``keyword``: BM25 Okapi lexical search only.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Literal, Sequence

from app.config import get_settings
from app.rag.embeddings import EmbeddingService, get_embedding_service
from app.rag.keyword_search import IndexedChunk, KeywordSearchResult, bm25_search
from app.rag.vector_store import PolicyVectorStore, SearchResult

logger = logging.getLogger("nexusdesk.rag.retriever")

SearchMode = Literal["hybrid", "semantic", "keyword"]
MatchType = Literal["hybrid", "semantic", "keyword"]


@dataclass(frozen=True)
class RetrievedChunk:
    """Single policy chunk that passed relevance gating."""

    chunk_id: str
    text: str
    metadata: dict[str, Any]
    distance: float
    similarity: float
    bm25_score: float = 0.0
    rrf_score: float = 0.0
    match_type: MatchType = "semantic"


@dataclass(frozen=True)
class RetrievalResult:
    """Result returned by retrieve_policy_context."""

    query: str
    has_context: bool
    chunks: list[RetrievedChunk] = field(default_factory=list)
    best_similarity: float | None = None
    best_bm25_score: float | None = None
    threshold: float = 0.35
    search_mode: SearchMode = "hybrid"


def reciprocal_rank_fusion(
    semantic_results: Sequence[SearchResult],
    keyword_results: Sequence[KeywordSearchResult],
    *,
    rrf_k: int = 60,
    semantic_weight: float = 0.6,
    keyword_weight: float = 0.4,
) -> list[RetrievedChunk]:
    """Fuse dense semantic and BM25 lexical rankings using weighted RRF.

    Formula:
        RRF(doc) = semantic_weight / (k + rank_semantic)
                 + keyword_weight  / (k + rank_keyword)
    """
    semantic_by_id: dict[str, tuple[int, SearchResult]] = {
        res.chunk_id: (rank, res)
        for rank, res in enumerate(semantic_results, start=1)
    }
    keyword_by_id: dict[str, tuple[int, KeywordSearchResult]] = {
        res.chunk_id: (rank, res)
        for rank, res in enumerate(keyword_results, start=1)
    }

    all_ids = set(semantic_by_id.keys()) | set(keyword_by_id.keys())
    fused: list[RetrievedChunk] = []

    for chunk_id in all_ids:
        sem_entry = semantic_by_id.get(chunk_id)
        kw_entry = keyword_by_id.get(chunk_id)

        rrf_score = 0.0
        if sem_entry is not None:
            rrf_score += semantic_weight / (rrf_k + sem_entry[0])
        if kw_entry is not None:
            rrf_score += keyword_weight / (rrf_k + kw_entry[0])

        if sem_entry is not None and kw_entry is not None:
            match_type: MatchType = "hybrid"
            text = sem_entry[1].text
            metadata = sem_entry[1].metadata
            distance = sem_entry[1].distance
            similarity = sem_entry[1].similarity
            bm25_score = kw_entry[1].bm25_score
        elif sem_entry is not None:
            match_type = "semantic"
            text = sem_entry[1].text
            metadata = sem_entry[1].metadata
            distance = sem_entry[1].distance
            similarity = sem_entry[1].similarity
            bm25_score = 0.0
        else:
            assert kw_entry is not None
            match_type = "keyword"
            text = kw_entry[1].text
            metadata = kw_entry[1].metadata
            distance = 1.0
            similarity = 0.0
            bm25_score = kw_entry[1].bm25_score

        fused.append(
            RetrievedChunk(
                chunk_id=chunk_id,
                text=text,
                metadata=metadata,
                distance=distance,
                similarity=similarity,
                bm25_score=bm25_score,
                rrf_score=round(rrf_score, 6),
                match_type=match_type,
            )
        )

    fused.sort(
        key=lambda item: (
            -item.rrf_score,
            -item.similarity,
            -item.bm25_score,
            item.chunk_id,
        )
    )
    return fused


def retrieve_policy_context(
    query: str,
    top_k: int = 3,
    relevance_threshold: float | None = None,
    where: dict[str, Any] | None = None,
    vector_store: PolicyVectorStore | None = None,
    embedding_service: EmbeddingService | None = None,
    search_mode: SearchMode | None = None,
    min_bm25_score: float | None = None,
) -> RetrievalResult:
    """Retrieve policy chunks using hybrid (RRF), semantic-only, or keyword-only search.

    Returns an explicit ``RetrievalResult(has_context=False, chunks=[])`` when
    no candidate meets the relevance criteria for the selected mode.
    """
    if not isinstance(query, str) or not query.strip():
        raise ValueError("Query must be a non-empty string.")
    if top_k <= 0:
        raise ValueError("top_k must be a positive integer.")

    settings = get_settings()
    cleaned_query = query.strip()
    resolved_mode: SearchMode = (
        search_mode if search_mode is not None else settings.rag_search_mode  # type: ignore[assignment]
    )
    if resolved_mode not in {"hybrid", "semantic", "keyword"}:
        raise ValueError(f"Unsupported search_mode '{resolved_mode}'. Use hybrid, semantic, or keyword.")

    threshold = (
        settings.rag_relevance_threshold
        if relevance_threshold is None
        else float(relevance_threshold)
    )
    bm25_threshold = (
        settings.rag_min_bm25_score
        if min_bm25_score is None
        else float(min_bm25_score)
    )

    store = vector_store or PolicyVectorStore()
    candidate_k = max(top_k * 3, 10) if resolved_mode == "hybrid" else top_k

    # 1. Semantic search (for hybrid & semantic modes).
    semantic_matches: list[SearchResult] = []
    if resolved_mode in {"hybrid", "semantic"}:
        embedder = embedding_service or get_embedding_service()
        query_embedding = embedder.embed_query(cleaned_query)
        semantic_matches = store.similarity_search(
            query_embedding=query_embedding,
            top_k=candidate_k,
            where=where,
        )

    # 2. Keyword BM25 search (for hybrid & keyword modes).
    keyword_matches: list[KeywordSearchResult] = []
    if resolved_mode in {"hybrid", "keyword"}:
        raw_chunks = store.get_all_chunks(where=where)
        indexed = [
            IndexedChunk(
                chunk_id=row["chunk_id"],
                text=row["text"],
                metadata=row["metadata"],
            )
            for row in raw_chunks
        ]
        keyword_matches = bm25_search(
            query=cleaned_query,
            chunks=indexed,
            top_k=candidate_k,
        )

    best_similarity = (
        max(match.similarity for match in semantic_matches) if semantic_matches else None
    )
    best_bm25 = (
        max(match.bm25_score for match in keyword_matches) if keyword_matches else None
    )

    if resolved_mode == "semantic":
        relevant = [
            RetrievedChunk(
                chunk_id=match.chunk_id,
                text=match.text,
                metadata=match.metadata,
                distance=match.distance,
                similarity=match.similarity,
                bm25_score=0.0,
                rrf_score=0.0,
                match_type="semantic",
            )
            for match in semantic_matches
            if match.similarity >= threshold
        ][:top_k]
    elif resolved_mode == "keyword":
        relevant = [
            RetrievedChunk(
                chunk_id=match.chunk_id,
                text=match.text,
                metadata=match.metadata,
                distance=1.0,
                similarity=0.0,
                bm25_score=match.bm25_score,
                rrf_score=0.0,
                match_type="keyword",
            )
            for match in keyword_matches
            if match.bm25_score >= bm25_threshold
        ][:top_k]
    else:
        fused = reciprocal_rank_fusion(
            semantic_matches,
            keyword_matches,
            rrf_k=settings.rag_rrf_k,
            semantic_weight=settings.rag_semantic_weight,
            keyword_weight=settings.rag_keyword_weight,
        )
        # Keep chunks that pass dense semantic threshold OR strong lexical BM25 score.
        relevant = [
            chunk
            for chunk in fused
            if chunk.similarity >= threshold or chunk.bm25_score >= bm25_threshold
        ][:top_k]

    logger.info(
        "Retrieved %d chunks (mode=%s, best_sim=%s, best_bm25=%s, sem_thresh=%.2f, bm25_thresh=%.2f)",
        len(relevant),
        resolved_mode,
        f"{best_similarity:.4f}" if best_similarity is not None else "n/a",
        f"{best_bm25:.4f}" if best_bm25 is not None else "n/a",
        threshold,
        bm25_threshold,
    )

    return RetrievalResult(
        query=cleaned_query,
        has_context=bool(relevant),
        chunks=relevant,
        best_similarity=best_similarity,
        best_bm25_score=best_bm25,
        threshold=threshold,
        search_mode=resolved_mode,
    )
