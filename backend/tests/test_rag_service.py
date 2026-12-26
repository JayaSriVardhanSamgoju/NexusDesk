"""Unit and API tests for grounded RAG answer service and FastAPI endpoints."""

from __future__ import annotations

from unittest.mock import MagicMock

from fastapi.testclient import TestClient

from app.main import app
from app.rag.generator import GenerationResult, GroundedAnswerGenerator
from app.rag.retriever import RetrievalResult, RetrievedChunk
from app.rag.service import answer_policy_question


def _sample_chunk(
    source: str = "work_from_home_policy.md",
    policy_id: str = "HR-POL-002",
    section: str = "Hybrid Schedule and Core Hours",
) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id="hr_pol_002__02_hybrid_schedule__00",
        text="Eligible hybrid employees may work from home up to 2 days per week.",
        metadata={
            "source": source,
            "policy_id": policy_id,
            "section": section,
            "version": "1.0",
            "document_type": "hr_policy",
        },
        distance=0.28,
        similarity=0.72,
    )


def test_service_returns_answered_with_exact_citations(monkeypatch) -> None:
    """Citations must match retrieved chunk metadata when generation succeeds."""
    chunk = _sample_chunk()
    monkeypatch.setattr(
        "app.rag.service.retrieve_policy_context",
        lambda **kwargs: RetrievalResult(
            query=kwargs["query"],
            has_context=True,
            chunks=[chunk],
            best_similarity=0.72,
            threshold=0.35,
        ),
    )

    mock_generator = MagicMock(spec=GroundedAnswerGenerator)
    mock_generator.generate.return_value = GenerationResult(
        status="answered",
        answer=(
            "Eligible hybrid employees may work from home up to 2 days per week "
            "(work_from_home_policy.md, Hybrid Schedule and Core Hours)."
        ),
        model="llama-3.1-8b-instant",
    )

    response = answer_policy_question(
        "Can I work from home on Fridays?",
        generator=mock_generator,
    )

    assert response["status"] == "answered"
    assert response["retrieved_chunks"] == 1
    assert response["sources"] == [
        {
            "document": "work_from_home_policy.md",
            "policy_id": "HR-POL-002",
            "section": "Hybrid Schedule and Core Hours",
        }
    ]
    mock_generator.generate.assert_called_once()


def test_service_refuses_when_context_is_insufficient(monkeypatch) -> None:
    """Irrelevant queries must return insufficient_context and no fabricated citations."""
    monkeypatch.setattr(
        "app.rag.service.retrieve_policy_context",
        lambda **kwargs: RetrievalResult(
            query=kwargs["query"],
            has_context=False,
            chunks=[],
            best_similarity=0.12,
            threshold=0.35,
        ),
    )

    mock_generator = MagicMock(spec=GroundedAnswerGenerator)
    response = answer_policy_question(
        "What is the company stock option vesting cliff for executives?",
        generator=mock_generator,
    )

    assert response["status"] == "insufficient_context"
    assert response["sources"] == []
    assert response["retrieved_chunks"] == 0
    mock_generator.generate.assert_not_called()


def test_missing_groq_credentials_returns_generation_unavailable(monkeypatch) -> None:
    """Missing Groq API key must keep retrieval working with explicit status."""
    chunk = _sample_chunk(
        source="leave_policy.md",
        policy_id="HR-POL-001",
        section="Annual Leave",
    )
    monkeypatch.setattr(
        "app.rag.service.retrieve_policy_context",
        lambda **kwargs: RetrievalResult(
            query=kwargs["query"],
            has_context=True,
            chunks=[chunk],
            best_similarity=0.69,
            threshold=0.35,
        ),
    )

    unconfigured_generator = GroundedAnswerGenerator(api_key="")
    response = answer_policy_question(
        "How many annual leave days are provided?",
        generator=unconfigured_generator,
    )

    assert response["status"] == "generation_unavailable"
    assert response["retrieved_chunks"] == 1
    assert response["sources"] == [
        {
            "document": "leave_policy.md",
            "policy_id": "HR-POL-001",
            "section": "Annual Leave",
        }
    ]


def test_rag_query_api_validation_and_response(monkeypatch) -> None:
    """POST /api/v1/rag/query should validate input and return structured schema."""
    client = TestClient(app)

    bad_resp = client.post("/api/v1/rag/query", json={"question": "   "})
    assert bad_resp.status_code == 422

    monkeypatch.setattr(
        "app.api.rag.answer_policy_question",
        lambda query, top_k, search_mode=None: {
            "question": query,
            "answer": "Up to 2 days per week.",
            "status": "answered",
            "sources": [
                {
                    "document": "work_from_home_policy.md",
                    "policy_id": "HR-POL-002",
                    "section": "Hybrid Schedule and Core Hours",
                }
            ],
            "retrieved_chunks": 1,
            "search_mode": search_mode or "hybrid",
        },
    )

    ok_resp = client.post(
        "/api/v1/rag/query",
        json={"question": "Can I work from home on Fridays?"},
    )
    assert ok_resp.status_code == 200
    body = ok_resp.json()
    assert body["status"] == "answered"
    assert body["sources"][0]["policy_id"] == "HR-POL-002"
