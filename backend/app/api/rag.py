"""FastAPI router exposing RAG query, ingestion, and stats endpoints."""

from __future__ import annotations

import logging
from typing import Literal, Optional

from fastapi import APIRouter, Body, HTTPException, status
from pydantic import BaseModel, Field

from app.config import get_settings
from app.rag.ingestion import ingest_policies
from app.rag.service import answer_policy_question
from app.rag.vector_store import PolicyVectorStore

logger = logging.getLogger("nexusdesk.api.rag")

router = APIRouter(prefix="/rag", tags=["RAG"])


class RagSource(BaseModel):
    """Source citation derived directly from retrieved policy chunk metadata."""

    document: str
    policy_id: str
    section: str


class RagQueryRequest(BaseModel):
    """Request payload for querying HR/IT policies."""

    question: str = Field(..., min_length=2, max_length=1000)
    top_k: int = Field(default=3, ge=1, le=10)
    search_mode: Optional[Literal["hybrid", "semantic", "keyword"]] = None


class RagQueryResponse(BaseModel):
    """Response payload returned by POST /api/v1/rag/query."""

    question: str
    answer: str
    status: Literal[
        "answered",
        "insufficient_context",
        "generation_unavailable",
        "error",
    ]
    sources: list[RagSource]
    retrieved_chunks: int
    search_mode: str = "hybrid"


class RagIngestRequest(BaseModel):
    """Optional request payload for triggering policy ingestion."""

    force: bool = False


class RagIngestResponse(BaseModel):
    """Summary returned after policy ingestion completes."""

    status: Literal["ok", "partial_error"]
    documents_discovered: int
    documents_indexed: int
    chunks_created: int
    chunks_stored: int
    skipped_documents: int
    errors: list[str]


class RagStatsResponse(BaseModel):
    """Collection metadata and readiness returned by GET /api/v1/rag/stats."""

    collection_name: str
    total_chunks: int
    indexed_documents: int
    sources: list[str]
    embedding_model: str
    persisted: bool
    groq_configured: bool
    relevance_threshold: float
    search_mode: str = "hybrid"


@router.post("/query", response_model=RagQueryResponse)
def query_policies(payload: RagQueryRequest) -> RagQueryResponse:
    """Answer an HR or IT policy question grounded in retrieved policy chunks."""
    question = payload.question.strip()
    if not question:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Question must not be empty or whitespace-only.",
        )

    result = answer_policy_question(
        query=question,
        top_k=payload.top_k,
        search_mode=payload.search_mode,
    )
    return RagQueryResponse(**result)


@router.post("/ingest", response_model=RagIngestResponse)
def trigger_ingestion(
    payload: Optional[RagIngestRequest] = Body(default=None),
) -> RagIngestResponse:
    """Run idempotent ingestion over configured HR and IT policy documents."""
    force = payload.force if payload is not None else False
    try:
        report = ingest_policies(force=force)
    except Exception:
        logger.exception("Policy ingestion endpoint failed")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Policy ingestion failed due to an internal error.",
        )

    return RagIngestResponse(
        status="ok" if not report.errors else "partial_error",
        documents_discovered=report.documents_discovered,
        documents_indexed=report.documents_indexed,
        chunks_created=report.chunks_created,
        chunks_stored=report.chunks_stored,
        skipped_documents=report.skipped_documents,
        errors=report.errors,
    )


@router.get("/stats", response_model=RagStatsResponse)
def get_rag_stats() -> RagStatsResponse:
    """Return ChromaDB collection statistics and embedding configuration."""
    settings = get_settings()
    try:
        stats = PolicyVectorStore().get_stats()
    except Exception:
        logger.exception("Failed to retrieve RAG statistics")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to retrieve vector store statistics.",
        )

    return RagStatsResponse(
        collection_name=stats["collection_name"],
        total_chunks=stats["total_chunks"],
        indexed_documents=stats["indexed_documents"],
        sources=stats["sources"],
        embedding_model=settings.embedding_model,
        persisted=stats["persisted"],
        groq_configured=settings.is_groq_configured,
        relevance_threshold=settings.rag_relevance_threshold,
        search_mode=settings.rag_search_mode,
    )
