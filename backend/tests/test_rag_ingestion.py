"""Unit tests for policy document discovery, extraction, chunking, and ingestion."""

from __future__ import annotations

from pathlib import Path

from app.rag.ingestion import (
    chunk_policy_document,
    discover_policy_documents,
    extract_policy_document,
    ingest_policies,
    split_text_with_overlap,
)
from app.rag.vector_store import PolicyVectorStore

POLICIES_DIR = Path(__file__).resolve().parents[2] / "data" / "policies"


class _FakeEmbeddingService:
    """Deterministic lightweight embedder for fast isolated unit tests."""

    def __init__(self, dim: int = 8) -> None:
        self.dim = dim

    def embed_texts(self, texts: list[str], batch_size: int = 32) -> list[list[float]]:
        vectors: list[list[float]] = []
        for text in texts:
            vec = [0.0] * self.dim
            for idx, char in enumerate(text):
                vec[idx % self.dim] += (ord(char) % 31) + 1
            norm = sum(v * v for v in vec) ** 0.5 or 1.0
            vectors.append([v / norm for v in vec])
        return vectors

    def embed_query(self, query: str) -> list[float]:
        return self.embed_texts([query])[0]


def test_discover_sample_policy_documents() -> None:
    """All four sample HR/IT policy Markdown files should be discovered."""
    docs = discover_policy_documents(POLICIES_DIR)
    names = {p.name for p in docs}
    assert {
        "leave_policy.md",
        "work_from_home_policy.md",
        "it_security_policy.md",
        "expense_reimbursement_policy.md",
    }.issubset(names)


def test_extract_markdown_text_and_metadata() -> None:
    """Metadata and sections must be parsed directly from actual document content."""
    leave_path = POLICIES_DIR / "leave_policy.md"
    doc = extract_policy_document(leave_path)

    assert doc.source == "leave_policy.md"
    assert doc.document_title == "Leave Policy"
    assert doc.policy_id == "HR-POL-001"
    assert doc.version == "1.0"
    assert doc.document_type == "hr_policy"
    section_names = [name for name, _ in doc.sections]
    assert "Annual Leave" in section_names
    assert "Sick and Medical Leave" in section_names


def test_chunking_preserves_metadata_and_overlap() -> None:
    """Long text should split into overlapping chunks with required metadata keys."""
    words = [f"word{i}" for i in range(900)]
    long_text = " ".join(words)
    windows = split_text_with_overlap(
        long_text,
        chunk_size_tokens=500,
        chunk_overlap_tokens=75,
    )
    assert len(windows) >= 3

    first_end_words = windows[0].split()[-10:]
    assert all(w in windows[1].split() for w in first_end_words)

    doc = extract_policy_document(POLICIES_DIR / "it_security_policy.md")
    chunks = chunk_policy_document(doc)
    assert len(chunks) > 0

    required_keys = {
        "source",
        "document_title",
        "policy_id",
        "section",
        "version",
        "chunk_id",
        "document_type",
    }
    for chunk in chunks:
        assert required_keys.issubset(chunk.metadata.keys())
        assert chunk.metadata["source"] == "it_security_policy.md"
        assert chunk.metadata["policy_id"] == "IT-POL-001"
        assert chunk.metadata["document_type"] == "it_policy"


def test_ingestion_is_idempotent(tmp_path: Path) -> None:
    """Re-ingesting unchanged policy files must skip them without duplicating chunks."""
    store = PolicyVectorStore(
        persist_directory=tmp_path / "chroma",
        collection_name="test_idempotent_policies",
    )
    embedder = _FakeEmbeddingService()

    first = ingest_policies(
        policies_dir=POLICIES_DIR,
        vector_store=store,
        embedding_service=embedder,
    )
    assert first.documents_discovered == 4
    assert first.documents_indexed == 4
    assert first.skipped_documents == 0
    assert first.chunks_stored == first.chunks_created
    assert not first.errors

    stats_after_first = store.get_stats()
    assert stats_after_first["indexed_documents"] == 4
    assert stats_after_first["total_chunks"] == first.chunks_stored

    second = ingest_policies(
        policies_dir=POLICIES_DIR,
        vector_store=store,
        embedding_service=embedder,
    )
    assert second.documents_discovered == 4
    assert second.documents_indexed == 0
    assert second.skipped_documents == 4
    assert second.chunks_stored == 0
    assert not second.errors

    stats_after_second = store.get_stats()
    assert stats_after_second["total_chunks"] == stats_after_first["total_chunks"]
