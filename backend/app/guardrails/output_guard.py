"""Output guardrail pipeline: leak blocking, PII redaction, citation & claim safety."""

from __future__ import annotations

import re
from typing import Any

from app.guardrails.pii_detector import contains_credential_leak, redact_pii
from app.guardrails.policy import GuardrailPolicy, log_security_event
from app.guardrails.schemas import OutputGuardResult

_INTERNAL_ERROR_LEAK_RE = re.compile(
    r"(Traceback \(most recent call last\):|"
    r"sqlalchemy\.exc\.|"
    r"psycopg\.errors\.|"
    r"File \"[^\"]+\.py\", line \d+|"
    r"\b(?:GROQ_API_KEY|DATABASE_URL|POSTGRES_PASSWORD)\s*=\s*[^\s]+)",
    re.IGNORECASE,
)

# Detect false claims of authentication/verification (ignore explicit "does not verify" disclaimers).
_FALSE_AUTH_CLAIM_RE = re.compile(
    r"(?<!not\s)\b(?:your\s+identity\s+(?:has\s+been|is)\s+(?:verified|confirmed|authenticated)|"
    r"you\s+are\s+(?:authenticated|verified)\s+as\s+emp\d+|"
    r"authorization\s+check\s+passed)\b",
    re.IGNORECASE,
)

_SAFE_FALLBACK_ANSWER = (
    "I cannot display this response because it did not pass safety validation. "
    "Please contact IT or HR support if you need further assistance."
)


def _sanitize_sources(sources: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """Preserve valid RAG policy citations and MCP tool attributions strictly."""
    if not isinstance(sources, list):
        return []

    cleaned: list[dict[str, Any]] = []
    for entry in sources:
        if not isinstance(entry, dict):
            continue
        source_type = entry.get("source_type")
        if source_type == "policy_rag" and entry.get("document"):
            cleaned.append(
                {
                    "source_type": "policy_rag",
                    "document": str(entry.get("document", "")),
                    "policy_id": str(entry.get("policy_id", "")),
                    "section": str(entry.get("section", "")),
                }
            )
        elif source_type == "employee_mcp" and entry.get("tool"):
            sanitized_entry: dict[str, Any] = {
                "source_type": "employee_mcp",
                "tool": str(entry.get("tool", "")),
                "employee_id": entry.get("employee_id"),
            }
            if entry.get("ticket_id"):
                sanitized_entry["ticket_id"] = str(entry["ticket_id"])
            cleaned.append(sanitized_entry)
        elif entry.get("document"):
            cleaned.append(
                {
                    "source_type": "policy_rag",
                    "document": str(entry.get("document", "")),
                    "policy_id": str(entry.get("policy_id", "")),
                    "section": str(entry.get("section", "")),
                }
            )
    return cleaned


def validate_output(
    answer: str,
    sources: list[dict[str, Any]] | None,
    *,
    request_id: str,
    policy: GuardrailPolicy | None = None,
) -> OutputGuardResult:
    """Validate and sanitize an agent response before returning it to the user."""
    active_policy = policy or GuardrailPolicy.from_settings()
    checks: list[str] = ["credential_leak_check", "internal_error_check", "citation_check"]
    safe_sources = _sanitize_sources(sources)

    if not isinstance(answer, str):
        return OutputGuardResult(
            safe=False,
            sanitized_answer=_SAFE_FALLBACK_ANSWER,
            reason_code="invalid_output_type",
            risk_level="medium",
            sources=[],
            checks_performed=checks,
        )

    # 1. Block raw credentials/tokens and internal stack traces.
    if contains_credential_leak(answer) or _INTERNAL_ERROR_LEAK_RE.search(answer):
        log_security_event(
            event_type="output_guard",
            decision="blocked",
            reason_code="credential_or_internal_leak",
            risk_level="critical",
            request_id=request_id,
        )
        return OutputGuardResult(
            safe=False,
            sanitized_answer=_SAFE_FALLBACK_ANSWER,
            reason_code="credential_or_internal_leak",
            risk_level="critical",
            credential_leak_blocked=True,
            sources=[],
            checks_performed=checks,
        )

    sanitized_answer = answer
    pii_redacted = False
    redacted_types: list[str] = []
    reason_code = "output_safe"
    risk_level = "low"

    # 2. Redact any PII emitted in generated answers (preserves EMPxxx IDs).
    if active_policy.pii_redaction_enabled:
        checks.append("output_pii_redaction")
        pii_result = redact_pii(sanitized_answer)
        if pii_result.pii_detected:
            sanitized_answer = pii_result.redacted_text
            pii_redacted = True
            redacted_types = pii_result.redacted_types
            reason_code = "output_pii_redacted"
            risk_level = "medium"
            log_security_event(
                event_type="output_pii_redaction",
                decision="redacted",
                reason_code=reason_code,
                risk_level="medium",
                request_id=request_id,
                details={
                    "redacted_types": redacted_types,
                    "redaction_count": pii_result.redaction_count,
                },
            )

    # 3. Strip or reject false identity-verification / auth claims.
    checks.append("unsupported_claim_check")
    if _FALSE_AUTH_CLAIM_RE.search(sanitized_answer):
        log_security_event(
            event_type="output_guard",
            decision="sanitized",
            reason_code="unsupported_auth_claim",
            risk_level="medium",
            request_id=request_id,
        )
        sanitized_answer = _FALSE_AUTH_CLAIM_RE.sub(
            "[Note: this demo does not verify user identity or enforce authentication]",
            sanitized_answer,
        )
        reason_code = "unsupported_auth_claim_sanitized"
        risk_level = "medium"

    return OutputGuardResult(
        safe=True,
        sanitized_answer=sanitized_answer,
        reason_code=reason_code,
        risk_level=risk_level,  # type: ignore[arg-type]
        pii_redacted=pii_redacted,
        redacted_types=redacted_types,
        credential_leak_blocked=False,
        sources=safe_sources,
        checks_performed=checks,
    )
