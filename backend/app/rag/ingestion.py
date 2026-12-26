"""Policy document discovery, extraction, chunking, and idempotent ingestion."""

from __future__ import annotations

import argparse
import hashlib
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.config import get_settings
from app.rag.embeddings import EmbeddingService, get_embedding_service
from app.rag.vector_store import PolicyVectorStore

logger = logging.getLogger("nexusdesk.rag.ingestion")

SUPPORTED_EXTENSIONS = {".md", ".txt"}
WORDS_PER_TOKEN = 0.75

_HEADING_H1_RE = re.compile(r"^#\s+(.+?)\s*$", re.MULTILINE)
_SECTION_HEADING_RE = re.compile(r"^(#{2,3})\s+(.+?)\s*$")
_METADATA_LINE_RE = re.compile(
    r"^\s*[-*]?\s*\*{0,2}([A-Za-z][A-Za-z0-9 _/-]*?)\*{0,2}\s*:\s*\*{0,2}(.+?)\*{0,2}\s*$"
)
_SLUG_RE = re.compile(r"[^a-z0-9]+")


@dataclass(frozen=True)
class PolicyDocument:
    """Extracted policy document text paired with metadata parsed from the file."""

    source: str
    path: Path
    document_title: str
    policy_id: str
    version: str
    document_type: str
    effective_date: str
    content_hash: str
    sections: list[tuple[str, str]]


@dataclass(frozen=True)
class PolicyChunk:
    """Single chunk prepared for embedding and ChromaDB persistence."""

    chunk_id: str
    text: str
    metadata: dict[str, Any]


@dataclass
class IngestionReport:
    """Summary returned by ingest_policies and printed by the CLI."""

    documents_discovered: int = 0
    documents_indexed: int = 0
    skipped_documents: int = 0
    chunks_created: int = 0
    chunks_stored: int = 0
    errors: list[str] = field(default_factory=list)


def _slugify(value: str) -> str:
    slug = _SLUG_RE.sub("_", value.lower()).strip("_")
    return slug or "section"


def _clean_text(text: str) -> str:
    """Normalize line endings, trim trailing spaces, and collapse excess blank lines."""
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = [line.rstrip() for line in normalized.split("\n")]
    collapsed = re.sub(r"\n{3,}", "\n\n", "\n".join(lines))
    return collapsed.strip()


def _parse_header_metadata(lines: list[str]) -> dict[str, str]:
    """Extract key/value metadata from leading Markdown bullet/header lines."""
    metadata: dict[str, str] = {}
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("# "):
            continue
        match = _METADATA_LINE_RE.match(stripped)
        if match:
            key = match.group(1).strip().lower().replace(" ", "_")
            value = match.group(2).strip().strip("*").strip()
            if value:
                metadata[key] = value
    return metadata


def discover_policy_documents(policies_dir: str | Path) -> list[Path]:
    """Return sorted list of supported policy files (.md, .txt) in policies_dir."""
    directory = Path(policies_dir).resolve()
    if not directory.exists() or not directory.is_dir():
        raise FileNotFoundError(f"Policies directory does not exist: {directory}")

    files = [
        path
        for path in sorted(directory.iterdir())
        if path.is_file()
        and not path.name.startswith(".")
        and path.suffix.lower() in SUPPORTED_EXTENSIONS
    ]
    return files


def extract_policy_document(path: Path) -> PolicyDocument:
    """Read a Markdown or text policy file and extract sections and real metadata."""
    raw_bytes = path.read_bytes()
    raw_text = raw_bytes.decode("utf-8")
    cleaned = _clean_text(raw_text)
    if not cleaned:
        raise ValueError(f"Document is empty: {path.name}")

    content_hash = hashlib.sha256(raw_bytes).hexdigest()[:16]

    h1_match = _HEADING_H1_RE.search(cleaned)
    fallback_title = path.stem.replace("_", " ").replace("-", " ").title()
    document_title = h1_match.group(1).strip() if h1_match else fallback_title

    lines = cleaned.split("\n")
    preamble_lines: list[str] = []
    sections: list[tuple[str, str]] = []
    current_section: str | None = None
    current_body: list[str] = []

    for line in lines:
        heading_match = _SECTION_HEADING_RE.match(line)
        if heading_match:
            if current_section is not None:
                section_text = _clean_text("\n".join(current_body))
                if section_text:
                    sections.append((current_section, section_text))
            current_section = heading_match.group(2).strip()
            current_body = []
        elif current_section is None:
            preamble_lines.append(line)
        else:
            current_body.append(line)

    if current_section is not None:
        section_text = _clean_text("\n".join(current_body))
        if section_text:
            sections.append((current_section, section_text))

    header_meta = _parse_header_metadata(preamble_lines)

    # For plain text files without ## headings, keep full body as a single section.
    if not sections:
        body_text = _clean_text(
            "\n".join(line for line in lines if not line.startswith("# "))
        )
        if body_text:
            sections.append(("General", body_text))

    policy_id = header_meta.get("policy_id", "")
    version = header_meta.get("version", "unknown")
    document_type = header_meta.get("document_type", "policy")
    effective_date = header_meta.get("effective_date", "")

    return PolicyDocument(
        source=path.name,
        path=path,
        document_title=document_title,
        policy_id=policy_id,
        version=version,
        document_type=document_type,
        effective_date=effective_date,
        content_hash=content_hash,
        sections=sections,
    )


def split_text_with_overlap(
    text: str,
    chunk_size_tokens: int = 500,
    chunk_overlap_tokens: int = 75,
) -> list[str]:
    """Split text into overlapping word windows approximating token targets."""
    cleaned = text.strip()
    if not cleaned:
        return []

    max_words = max(20, int(chunk_size_tokens * WORDS_PER_TOKEN))
    overlap_words = min(max_words - 1, max(0, int(chunk_overlap_tokens * WORDS_PER_TOKEN)))

    words = cleaned.split()
    if len(words) <= max_words:
        return [cleaned]

    chunks: list[str] = []
    step = max(1, max_words - overlap_words)
    start = 0

    while start < len(words):
        end = min(len(words), start + max_words)
        chunk_words = words[start:end]
        chunks.append(" ".join(chunk_words))
        if end >= len(words):
            break
        start += step

    return chunks


def chunk_policy_document(
    document: PolicyDocument,
    chunk_size_tokens: int = 500,
    chunk_overlap_tokens: int = 75,
) -> list[PolicyChunk]:
    """Create section-aware, metadata-enriched chunks for a PolicyDocument."""
    chunks: list[PolicyChunk] = []
    doc_key = _slugify(document.policy_id or Path(document.source).stem)

    for section_index, (section_title, section_body) in enumerate(document.sections):
        section_slug = _slugify(section_title)
        windows = split_text_with_overlap(
            section_body,
            chunk_size_tokens=chunk_size_tokens,
            chunk_overlap_tokens=chunk_overlap_tokens,
        )

        for window_index, window_text in enumerate(windows):
            chunk_id = f"{doc_key}__{section_index:02d}_{section_slug}__{window_index:02d}"
            # Include concise document/section framing so embeddings capture policy scope.
            contextual_prefix = f"{document.document_title}"
            if document.policy_id:
                contextual_prefix += f" ({document.policy_id})"
            contextual_prefix += f" — {section_title}"
            full_text = f"{contextual_prefix}\n\n{window_text}"

            metadata: dict[str, Any] = {
                "source": document.source,
                "document_title": document.document_title,
                "policy_id": document.policy_id,
                "section": section_title,
                "version": document.version,
                "chunk_id": chunk_id,
                "document_type": document.document_type,
                "content_hash": document.content_hash,
            }
            if document.effective_date:
                metadata["effective_date"] = document.effective_date

            chunks.append(
                PolicyChunk(
                    chunk_id=chunk_id,
                    text=full_text,
                    metadata=metadata,
                )
            )

    return chunks


def ingest_policies(
    policies_dir: str | Path | None = None,
    vector_store: PolicyVectorStore | None = None,
    embedding_service: EmbeddingService | None = None,
    chunk_size_tokens: int | None = None,
    chunk_overlap_tokens: int | None = None,
    force: bool = False,
) -> IngestionReport:
    """Discover, chunk, embed, and idempotently persist policy documents."""
    settings = get_settings()
    resolved_policies_dir = (
        Path(policies_dir).resolve()
        if policies_dir is not None
        else settings.resolved_policies_directory
    )
    target_store = vector_store or PolicyVectorStore()
    embedder = embedding_service or get_embedding_service()
    target_chunk_size = (
        chunk_size_tokens if chunk_size_tokens is not None else settings.rag_chunk_size_tokens
    )
    target_overlap = (
        chunk_overlap_tokens
        if chunk_overlap_tokens is not None
        else settings.rag_chunk_overlap_tokens
    )

    report = IngestionReport()

    try:
        paths = discover_policy_documents(resolved_policies_dir)
    except Exception as exc:
        report.errors.append(str(exc))
        logger.exception("Failed to discover policy documents in %s", resolved_policies_dir)
        return report

    report.documents_discovered = len(paths)
    if not paths:
        return report

    # Ensure collection is initialized before iterating documents.
    target_store.initialize()

    for path in paths:
        try:
            document = extract_policy_document(path)
            existing_hashes = target_store.get_source_hashes(document.source)

            if not force and existing_hashes == {document.content_hash}:
                report.skipped_documents += 1
                logger.info("Skipping unchanged document: %s", document.source)
                continue

            chunks = chunk_policy_document(
                document,
                chunk_size_tokens=target_chunk_size,
                chunk_overlap_tokens=target_overlap,
            )
            report.chunks_created += len(chunks)

            if not chunks:
                report.skipped_documents += 1
                continue

            embeddings = embedder.embed_texts([chunk.text for chunk in chunks])

            # Delete prior chunks for this source so edits never leave stale duplicates.
            if existing_hashes:
                target_store.delete_by_source(document.source)

            target_store.upsert_chunks(
                ids=[chunk.chunk_id for chunk in chunks],
                documents=[chunk.text for chunk in chunks],
                embeddings=embeddings,
                metadatas=[chunk.metadata for chunk in chunks],
            )
            report.documents_indexed += 1
            report.chunks_stored += len(chunks)
            logger.info(
                "Ingested %s (%d chunks)",
                document.source,
                len(chunks),
            )
        except Exception as exc:
            error_msg = f"{path.name}: {exc}"
            report.errors.append(error_msg)
            logger.exception("Failed to ingest policy document %s", path.name)

    return report


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for `python -m app.rag.ingestion`."""
    parser = argparse.ArgumentParser(
        description="Ingest HR and IT policy documents into ChromaDB."
    )
    parser.add_argument(
        "--policies-dir",
        type=str,
        default=None,
        help="Optional override path to policy documents directory.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Re-embed and overwrite documents even if content hashes are unchanged.",
    )
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")

    report = ingest_policies(policies_dir=args.policies_dir, force=args.force)
    print("NexusDesk AI — Policy Ingestion Report")
    print(f"Documents discovered : {report.documents_discovered}")
    print(f"Documents indexed    : {report.documents_indexed}")
    print(f"Chunks created       : {report.chunks_created}")
    print(f"Chunks stored        : {report.chunks_stored}")
    print(f"Skipped documents    : {report.skipped_documents}")
    if report.errors:
        print(f"Errors ({len(report.errors)}):")
        for error in report.errors:
            print(f"  - {error}")
        return 1
    print("Errors               : 0")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
