"""Integration tests for embeddings and semantic policy retrieval."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.rag.embeddings import get_embedding_service
from app.rag.ingestion import ingest_policies
from app.rag.retriever import retrieve_policy_context
from app.rag.vector_store import PolicyVectorStore

POLICIES_DIR = Path(__file__).resolve().parents[2] / "data" / "policies"


@pytest.fixture(scope="module")
def indexed_test_store(tmp_path_factory: pytest.TempPathFactory) -> PolicyVectorStore:
    """Create an isolated temporary ChromaDB collection with all 4 sample policies."""
    chroma_dir = tmp_path_factory.mktemp("chroma_retrieval_test")
    store = PolicyVectorStore(
        persist_directory=chroma_dir,
        collection_name="test_retrieval_policies",
    )
    embedder = get_embedding_service()
    report = ingest_policies(
        policies_dir=POLICIES_DIR,
        vector_store=store,
        embedding_service=embedder,
    )
    assert report.documents_indexed == 4
    assert not report.errors
    return store


def test_embeddings_have_valid_dimensions_and_handle_empty_input() -> None:
    """all-MiniLM-L6-v2 embeddings must be 384-dim, normalized, and handle empty input."""
    embedder = get_embedding_service()
    assert embedder.embed_texts([]) == []

    vectors = embedder.embed_texts(["How many annual leave days are provided?"])
    assert len(vectors) == 1
    assert len(vectors[0]) == 384

    norm = sum(x * x for x in vectors[0]) ** 0.5
    assert abs(norm - 1.0) < 1e-3

    with pytest.raises(ValueError):
        embedder.embed_query("   ")


def test_relevant_query_retrieves_matching_policy_chunk(
    indexed_test_store: PolicyVectorStore,
) -> None:
    """Relevant HR/IT policy questions must retrieve chunks from the expected document."""
    result = retrieve_policy_context(
        "How many annual leave days do full-time employees receive per year?",
        top_k=3,
        relevance_threshold=0.35,
        vector_store=indexed_test_store,
    )
    assert result.has_context is True
    assert len(result.chunks) >= 1
    assert result.chunks[0].metadata["source"] == "leave_policy.md"
    assert result.chunks[0].metadata["policy_id"] == "HR-POL-001"


def test_metadata_filter_scopes_results(
    indexed_test_store: PolicyVectorStore,
) -> None:
    """Metadata filtering must restrict returned chunks to the requested document type."""
    result = retrieve_policy_context(
        "What is the password length requirement?",
        top_k=3,
        relevance_threshold=0.30,
        where={"document_type": "it_policy"},
        vector_store=indexed_test_store,
    )
    assert result.has_context is True
    assert all(chunk.metadata["document_type"] == "it_policy" for chunk in result.chunks)
    assert result.chunks[0].metadata["source"] == "it_security_policy.md"


def test_irrelevant_query_returns_no_context(
    indexed_test_store: PolicyVectorStore,
) -> None:
    """Out-of-domain irrelevant questions should be filtered out by the threshold."""
    result = retrieve_policy_context(
        "Give me a recipe for baking sourdough bread with rosemary and garlic.",
        top_k=3,
        relevance_threshold=0.35,
        vector_store=indexed_test_store,
    )
    assert result.has_context is False
    assert result.chunks == []
