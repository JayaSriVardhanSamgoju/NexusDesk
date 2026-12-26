"""Pure-Python BM25 Okapi keyword search over indexed policy chunks.

Runs locally with zero external dependencies or separate index files so it
stays automatically synchronized with ChromaDB ingestion and metadata filters.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

_TOKEN_RE = re.compile(r"[a-z0-9]+(?:[-_][a-z0-9]+)*")
_SPLIT_PARTS_RE = re.compile(r"[-_]+")

# Domain-safe stop words (intentionally excludes 'it', 'hr', 'id', 'no', 'mfa', 'vpn').
_STOP_WORDS: frozenset[str] = frozenset(
    {
        "a",
        "about",
        "all",
        "an",
        "and",
        "any",
        "are",
        "as",
        "at",
        "be",
        "by",
        "can",
        "could",
        "do",
        "does",
        "for",
        "from",
        "get",
        "had",
        "has",
        "have",
        "how",
        "i",
        "if",
        "in",
        "into",
        "is",
        "many",
        "may",
        "me",
        "much",
        "my",
        "need",
        "of",
        "on",
        "or",
        "our",
        "should",
        "tell",
        "that",
        "the",
        "their",
        "this",
        "to",
        "us",
        "was",
        "we",
        "were",
        "what",
        "when",
        "where",
        "which",
        "who",
        "will",
        "with",
        "would",
        "you",
        "your",
    }
)


@dataclass(frozen=True)
class IndexedChunk:
    """Chunk snapshot fetched from ChromaDB for lexical BM25 scoring."""

    chunk_id: str
    text: str
    metadata: dict[str, Any]


@dataclass(frozen=True)
class KeywordSearchResult:
    """Single BM25 lexical match."""

    chunk_id: str
    text: str
    metadata: dict[str, Any]
    bm25_score: float


def tokenize(text: str) -> list[str]:
    """Tokenize text while preserving exact codes (e.g., HR-POL-001) and sub-tokens."""
    if not text:
        return []

    lowered = text.lower()
    tokens: list[str] = []
    for raw_token in _TOKEN_RE.findall(lowered):
        if raw_token in _STOP_WORDS:
            continue
        if len(raw_token) == 1 and not raw_token.isdigit():
            continue
        tokens.append(raw_token)
        # Also emit sub-parts for hyphenated/underscored IDs so both exact and partial match.
        if "-" in raw_token or "_" in raw_token:
            for part in _SPLIT_PARTS_RE.split(raw_token):
                if part and part not in _STOP_WORDS and (len(part) > 1 or part.isdigit()):
                    tokens.append(part)
    return tokens


def _chunk_searchable_text(chunk: IndexedChunk) -> str:
    """Combine metadata fields with chunk body for exact policy-ID and filename lookup."""
    meta = chunk.metadata
    parts = [
        str(meta.get("policy_id", "")),
        str(meta.get("source", "")),
        str(meta.get("document_title", "")),
        str(meta.get("section", "")),
        chunk.text,
    ]
    return " ".join(part for part in parts if part)


def bm25_search(
    query: str,
    chunks: Sequence[IndexedChunk],
    top_k: int = 5,
    k1: float = 1.5,
    b: float = 0.75,
) -> list[KeywordSearchResult]:
    """Score chunks against query using BM25 Okapi and return top matches (> 0 score)."""
    if top_k <= 0:
        raise ValueError("top_k must be a positive integer.")
    if not chunks:
        return []

    query_tokens = tokenize(query)
    if not query_tokens:
        return []

    doc_tokens_list = [tokenize(_chunk_searchable_text(chunk)) for chunk in chunks]
    num_docs = len(doc_tokens_list)
    doc_lengths = [len(tokens) for tokens in doc_tokens_list]
    avg_doc_len = sum(doc_lengths) / num_docs if num_docs else 0.0
    if avg_doc_len <= 0:
        return []

    # Precompute document frequencies for query terms only.
    unique_query_terms = set(query_tokens)
    doc_freqs: dict[str, int] = {term: 0 for term in unique_query_terms}
    term_counts_per_doc: list[Counter[str]] = []

    for tokens in doc_tokens_list:
        counts = Counter(tokens)
        term_counts_per_doc.append(counts)
        for term in unique_query_terms:
            if counts.get(term, 0) > 0:
                doc_freqs[term] += 1

    # Standard Okapi IDF with +1 smoothing so common terms never turn negative.
    idfs: dict[str, float] = {
        term: math.log(((num_docs - df + 0.5) / (df + 0.5)) + 1.0)
        for term, df in doc_freqs.items()
    }

    scored: list[KeywordSearchResult] = []
    for chunk, counts, doc_len in zip(chunks, term_counts_per_doc, doc_lengths):
        score = 0.0
        for term in query_tokens:
            tf = counts.get(term, 0)
            if tf <= 0:
                continue
            idf = idfs[term]
            numerator = tf * (k1 + 1.0)
            denominator = tf + k1 * (1.0 - b + b * (doc_len / avg_doc_len))
            score += idf * (numerator / denominator)

        if score > 0.0:
            scored.append(
                KeywordSearchResult(
                    chunk_id=chunk.chunk_id,
                    text=chunk.text,
                    metadata=chunk.metadata,
                    bm25_score=round(score, 6),
                )
            )

    scored.sort(key=lambda item: (-item.bm25_score, item.chunk_id))
    return scored[:top_k]


def matches_metadata_filter(metadata: Mapping[str, Any], where: Mapping[str, Any] | None) -> bool:
    """Apply simple equality/AND metadata filter consistently with ChromaDB."""
    if not where:
        return True
    for key, expected in where.items():
        if key == "$and" and isinstance(expected, list):
            if not all(matches_metadata_filter(metadata, sub) for sub in expected):
                return False
        elif metadata.get(key) != expected:
            return False
    return True
