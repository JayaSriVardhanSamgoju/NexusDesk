"""Unit and integration tests for BM25 keyword and RRF hybrid policy search."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.rag.embeddings import get_embedding_service
from app.rag.ingestion import ingest_policies
from app.rag.keyword_search import IndexedChunk, bm25_search, tokenize
from app.rag.retriever import reciprocal_rank_fusion, retrieve_policy_context
from app.rag.vector_store import PolicyVectorStore, SearchResult

POLICIES_DIR = Path(__file__).resolve().parents[2] / "data" / "policies"


@pytest.fixture(scope="module")
def hybrid_test_store(tmp_path_factory: pytest.TempPathFactory) -> PolicyVectorStore:
    chroma_dir = tmp_path_factory.mktemp("chroma_hybrid_test")
    store = PolicyVectorStore(
        persist_directory=chroma_dir,
        collection_name="test_hybrid_policies",
    )
    report = ingest_policies(
        policies_dir=POLICIES_DIR,
        vector_store=store,
        embedding_service=get_embedding_service(),
    )
    assert report.documents_indexed == 4
    assert not report.errors
    return store


def test_tokenizer_preserves_codes_and_domain_acronyms() -> None:
    tokens = tokenize("What is HR-POL-001 IT policy for MFA and BYOD?")
    assert "hr-pol-001" in tokens
    assert "hr" in tokens
    assert "it" in tokens
    assert "mfa" in tokens
    assert "byod" in tokens
    assert "what" not in tokens
    assert "is" not in tokens


def test_bm25_ranks_exact_policy_code_and_acronym_first() -> None:
    chunks = [
        IndexedChunk(
            chunk_id="c1",
            text="Full-time employees receive 20 annual leave days per year.",
            metadata={"policy_id": "HR-POL-001", "source": "leave_policy.md", "section": "Annual Leave"},
        ),
        IndexedChunk(
            chunk_id="c2",
            text="Personal devices (BYOD) must enroll in MDM with passcode enabled.",
            metadata={"policy_id": "IT-POL-001", "source": "it_security_policy.md", "section": "Device Security"},
        ),
        IndexedChunk(
            chunk_id="c3",
            text="Reimbursements are paid by ACH direct deposit.",
            metadata={"policy_id": "HR-POL-003", "source": "expense_reimbursement_policy.md", "section": "Payout"},
        ),
    ]

    byod = bm25_search("BYOD", chunks, top_k=3)
    assert byod
    assert byod[0].chunk_id == "c2"

    code = bm25_search("HR-POL-001", chunks, top_k=3)
    assert code
    assert code[0].chunk_id == "c1"


def test_reciprocal_rank_fusion_boosts_hybrid_overlap() -> None:
    sem = [
        SearchResult("doc_a", "A", {"source": "a.md"}, 0.2, 0.8),
        SearchResult("doc_b", "B", {"source": "b.md"}, 0.3, 0.7),
    ]
    kw = [
        bm25_search(
            "exact",
            [IndexedChunk("doc_b", "exact exact match", {"source": "b.md"})],
            top_k=1,
        )[0],
    ]
    fused = reciprocal_rank_fusion(sem, kw, rrf_k=60, semantic_weight=0.6, keyword_weight=0.4)
    assert fused[0].chunk_id == "doc_b"
    assert fused[0].match_type == "hybrid"
    assert fused[1].chunk_id == "doc_a"
    assert fused[1].match_type == "semantic"


def test_hybrid_retrieval_handles_exact_ids_and_natural_language(
    hybrid_test_store: PolicyVectorStore,
) -> None:
    # Exact identifier via hybrid search
    exact = retrieve_policy_context(
        "IT-POL-001 BYOD MDM",
        top_k=3,
        vector_store=hybrid_test_store,
        search_mode="hybrid",
    )
    assert exact.has_context is True
    assert exact.search_mode == "hybrid"
    assert exact.chunks[0].metadata["source"] == "it_security_policy.md"
    assert exact.chunks[0].bm25_score > 0

    # Keyword-only mode
    kw_only = retrieve_policy_context(
        "HR-POL-003 ACH reimbursement",
        top_k=3,
        vector_store=hybrid_test_store,
        search_mode="keyword",
    )
    assert kw_only.has_context is True
    assert kw_only.search_mode == "keyword"
    assert kw_only.chunks[0].metadata["source"] == "expense_reimbursement_policy.md"
    assert kw_only.chunks[0].match_type == "keyword"

    # Paraphrased semantic query
    semantic_q = retrieve_policy_context(
        "How many vacation days do full-time staff get each year?",
        top_k=3,
        vector_store=hybrid_test_store,
        search_mode="hybrid",
    )
    assert semantic_q.has_context is True
    assert semantic_q.chunks[0].metadata["source"] == "leave_policy.md"


def test_hybrid_retrieval_preserves_metadata_filter_and_refusals(
    hybrid_test_store: PolicyVectorStore,
) -> None:
    filtered = retrieve_policy_context(
        "HR-POL-001 leave policy password MFA",
        top_k=3,
        where={"document_type": "it_policy"},
        vector_store=hybrid_test_store,
        search_mode="hybrid",
    )
    assert filtered.has_context is True
    assert all(c.metadata["document_type"] == "it_policy" for c in filtered.chunks)

    irrelevant = retrieve_policy_context(
        "Give me a recipe for baking sourdough bread with rosemary.",
        top_k=3,
        vector_store=hybrid_test_store,
        search_mode="hybrid",
    )
    assert irrelevant.has_context is False
    assert irrelevant.chunks == []

    unanswerable = retrieve_policy_context(
        "What is the cryptocurrency trading bonus policy?",
        top_k=3,
        vector_store=hybrid_test_store,
        search_mode="hybrid",
    )
    assert unanswerable.has_context is False
    assert unanswerable.chunks == []


def test_rag_api_exposes_search_mode_and_validates(monkeypatch) -> None:
    client = TestClient(app)

    bad_mode = client.post(
        "/api/v1/rag/query",
        json={"question": "annual leave", "search_mode": "invalid_mode"},
    )
    assert bad_mode.status_code == 422

    monkeypatch.setattr(
        "app.api.rag.answer_policy_question",
        lambda query, top_k, search_mode=None: {
            "question": query,
            "answer": "Up to 20 annual leave days.",
            "status": "answered",
            "sources": [
                {
                    "document": "leave_policy.md",
                    "policy_id": "HR-POL-001",
                    "section": "Annual Leave",
                }
            ],
            "retrieved_chunks": 1,
            "search_mode": search_mode or "hybrid",
        },
    )

    ok = client.post(
        "/api/v1/rag/query",
        json={"question": "HR-POL-001", "search_mode": "keyword"},
    )
    assert ok.status_code == 200
    assert ok.json()["search_mode"] == "keyword"
