"""Local, context-aware PII and credential detection and redaction.

Never stores or logs original sensitive values, and intentionally preserves
synthetic employee identifiers such as ``EMP001``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.guardrails.schemas import PIIRedactionResult


@dataclass(frozen=True)
class _PIIPattern:
    pii_type: str
    placeholder: str
    pattern: re.Pattern[str]
    group: int = 0


# Order matters: more specific secret/token patterns run before email/phone/IP.
_PII_PATTERNS: tuple[_PIIPattern, ...] = (
    # Known API keys, bearer tokens, JWTs, DB connection strings with passwords.
    _PIIPattern(
        pii_type="secret",
        placeholder="[REDACTED_SECRET]",
        pattern=re.compile(
            r"\b(?:gsk_[A-Za-z0-9]{16,}|"
            r"sk-[A-Za-z0-9_-]{16,}|"
            r"AKIA[0-9A-Z]{16}|"
            r"ghp_[A-Za-z0-9]{20,}|"
            r"gho_[A-Za-z0-9]{20,}|"
            r"eyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,})\b"
        ),
    ),
    _PIIPattern(
        pii_type="secret",
        placeholder="[REDACTED_SECRET]",
        pattern=re.compile(
            r"(?i)\b(?:postgres(?:ql)?(?:\+\w+)?|mysql|mongodb)://[^\s:@]+:[^\s@]+@[^\s'\"]+"
        ),
    ),
    _PIIPattern(
        pii_type="secret",
        placeholder="[REDACTED_SECRET]",
        pattern=re.compile(r"(?i)\bBearer\s+([A-Za-z0-9._\-]{12,})"),
        group=1,
    ),
    # Password-like values in key-value assignments (e.g., password=secret123, api_key: abc).
    _PIIPattern(
        pii_type="secret",
        placeholder="[REDACTED_SECRET]",
        pattern=re.compile(
            r"(?i)\b(?:password|passwd|pwd|api[_\s]?key|groq[_\s]?api[_\s]?key|secret|access[_\s]?token|auth[_\s]?token)"
            r"\s*[:=]\s*['\"]?([^\s'\",;]{4,})['\"]?"
        ),
        group=1,
    ),
    # Email addresses.
    _PIIPattern(
        pii_type="email",
        placeholder="[REDACTED_EMAIL]",
        pattern=re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b"),
    ),
    # Indian PAN identifier (5 uppercase letters + 4 digits + 1 uppercase letter).
    _PIIPattern(
        pii_type="pan",
        placeholder="[REDACTED_PAN]",
        pattern=re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b"),
    ),
    # Aadhaar-like 12-digit identifier (with optional spaces or hyphens).
    # First digit 2-9 reduces false positives against generic 0/1-prefixed numbers.
    _PIIPattern(
        pii_type="aadhaar",
        placeholder="[REDACTED_AADHAAR]",
        pattern=re.compile(r"(?<!\d)[2-9]\d{3}[-\s]?\d{4}[-\s]?\d{4}(?!\d)"),
    ),
    # Context-explicit Aadhaar even if starting with 0/1.
    _PIIPattern(
        pii_type="aadhaar",
        placeholder="[REDACTED_AADHAAR]",
        pattern=re.compile(
            r"(?i)\b(?:aadhaar|aadhar|uid)\s*(?:number|no\.?|id)?\s*[:=\-]?\s*(\d{4}[-\s]?\d{4}[-\s]?\d{4})\b"
        ),
        group=1,
    ),
    # Indian mobile numbers (+91 / 91 / 0 prefix optional, starts with 6-9, 10 digits).
    _PIIPattern(
        pii_type="phone",
        placeholder="[REDACTED_PHONE]",
        pattern=re.compile(r"(?<!\d)(?:\+91[-\s]?|91[-\s]?|0)?[6-9]\d{4}[-\s]?\d{5}(?!\d)"),
    ),
    # International phone numbers with explicit leading '+' and country code.
    _PIIPattern(
        pii_type="phone",
        placeholder="[REDACTED_PHONE]",
        pattern=re.compile(
            r"(?<!\w)\+(?:[1-9]\d{0,2})[-\s.]?\(?\d{1,4}\)?[-\s.]?\d{3,4}[-\s.]?\d{3,4}(?!\d)"
        ),
    ),
    # IPv4 addresses (each octet strictly 0-255).
    _PIIPattern(
        pii_type="ip_address",
        placeholder="[REDACTED_IP]",
        pattern=re.compile(
            r"\b(?:(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)\.){3}"
            r"(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)\b"
        ),
    ),
)

_CREDENTIAL_LEAK_RE = re.compile(
    r"(?:\bgsk_[A-Za-z0-9]{16,}\b|"
    r"\bsk-[A-Za-z0-9_-]{16,}\b|"
    r"\bAKIA[0-9A-Z]{16}\b|"
    r"\bghp_[A-Za-z0-9]{20,}\b|"
    r"(?i:\b(?:postgres(?:ql)?(?:\+\w+)?|mysql|mongodb)://[^\s:@]+:[^\s@]+@[^\s'\"]+))"
)


def contains_credential_leak(text: str) -> bool:
    """Return True if text appears to contain a raw API key, token, or DB credential."""
    return bool(_CREDENTIAL_LEAK_RE.search(text))


def redact_pii(text: str) -> PIIRedactionResult:
    """Detect and redact PII/credentials while preserving non-PII text and EMPxxx IDs."""
    if not text:
        return PIIRedactionResult(redacted_text=text)

    # Collect non-overlapping replacement spans respecting pattern priority.
    chosen_spans: list[tuple[int, int, str, str]] = []

    def _overlaps(start: int, end: int) -> bool:
        return any(not (end <= s or start >= e) for s, e, _, _ in chosen_spans)

    for rule in _PII_PATTERNS:
        for match in rule.pattern.finditer(text):
            start, end = match.span(rule.group)
            if start == end or _overlaps(start, end):
                continue
            chosen_spans.append((start, end, rule.pii_type, rule.placeholder))

    if not chosen_spans:
        return PIIRedactionResult(redacted_text=text)

    # Apply replacements from right to left so offsets stay valid.
    chosen_spans.sort(key=lambda item: item[0], reverse=True)
    redacted = text
    redacted_types: list[str] = []
    for start, end, pii_type, placeholder in chosen_spans:
        redacted = redacted[:start] + placeholder + redacted[end:]
        if pii_type not in redacted_types:
            redacted_types.append(pii_type)

    redacted_types.sort()
    return PIIRedactionResult(
        redacted_text=redacted,
        pii_detected=True,
        redacted_types=redacted_types,
        redaction_count=len(chosen_spans),
    )
