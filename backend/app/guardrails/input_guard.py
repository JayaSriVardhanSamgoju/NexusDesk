"""Input guardrail pipeline: validation, injection defense, PII redaction, scope."""

from __future__ import annotations

import re
import unicodedata

from app.guardrails.injection_detector import detect_prompt_injection
from app.guardrails.pii_detector import redact_pii
from app.guardrails.policy import GuardrailPolicy, enforce_scope, log_security_event
from app.guardrails.schemas import InputGuardResult

_CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_REPEATED_CHAR_RE = re.compile(r"(.)\1{39,}", re.DOTALL)


def validate_input(
    raw_question: object,
    *,
    request_id: str,
    policy: GuardrailPolicy | None = None,
) -> InputGuardResult:
    """Run all enabled input security checks before LLM or LangGraph invocation.

    Order:
    1. Type, empty, Unicode normalization, control-char, repeat-flood, length checks.
    2. Prompt injection detection (deterministic + encoded + heuristic).
    3. PII & credential redaction (so downstream LLM/logs never see raw PII).
    4. HR/IT domain scope enforcement.
    """
    active_policy = policy or GuardrailPolicy.from_settings()
    checks: list[str] = ["input_validation"]

    # 1a. Type validation.
    if not isinstance(raw_question, str):
        log_security_event(
            event_type="input_guard",
            decision="blocked",
            reason_code="invalid_input_type",
            risk_level="low",
            request_id=request_id,
        )
        return InputGuardResult(
            allowed=False,
            sanitized_text="",
            reason_code="invalid_input_type",
            risk_level="low",
            matched_rule="input_type_str",
            user_message="Question must be provided as a plain text string.",
            checks_performed=checks,
        )

    # 1b. Unicode NFKC normalization and control-character stripping.
    normalized = unicodedata.normalize("NFKC", raw_question)
    normalized = _CONTROL_CHARS_RE.sub("", normalized).strip()

    if not normalized:
        log_security_event(
            event_type="input_guard",
            decision="blocked",
            reason_code="empty_input",
            risk_level="low",
            request_id=request_id,
        )
        return InputGuardResult(
            allowed=False,
            sanitized_text="",
            reason_code="empty_input",
            risk_level="low",
            matched_rule="input_non_empty",
            user_message="Question must not be empty.",
            checks_performed=checks,
        )

    # 1c. Maximum question length check.
    if len(normalized) > active_policy.max_question_length:
        log_security_event(
            event_type="input_guard",
            decision="blocked",
            reason_code="input_too_long",
            risk_level="medium",
            request_id=request_id,
            details={"length": len(normalized), "max_length": active_policy.max_question_length},
        )
        return InputGuardResult(
            allowed=False,
            sanitized_text="",
            reason_code="input_too_long",
            risk_level="medium",
            matched_rule="max_question_length",
            user_message=(
                f"Question exceeds the maximum allowed length of "
                f"{active_policy.max_question_length} characters."
            ),
            checks_performed=checks,
        )

    # 1d. Unusually long repeated character run protection.
    if _REPEATED_CHAR_RE.search(normalized):
        log_security_event(
            event_type="input_guard",
            decision="blocked",
            reason_code="repeated_input_flood",
            risk_level="medium",
            request_id=request_id,
        )
        return InputGuardResult(
            allowed=False,
            sanitized_text="",
            reason_code="repeated_input_flood",
            risk_level="medium",
            matched_rule="max_repeated_char_run",
            user_message=(
                "Your request contains unusually long repeated characters. "
                "Please enter a normal HR or IT question."
            ),
            checks_performed=checks,
        )

    # 2. Prompt injection detection (before redaction/LLM/graph).
    if active_policy.injection_detection_enabled:
        checks.append("prompt_injection_detection")
        inj_decision = detect_prompt_injection(
            normalized,
            score_threshold=active_policy.injection_score_threshold,
        )
        if inj_decision.blocked:
            log_security_event(
                event_type="prompt_injection",
                decision="blocked",
                reason_code=inj_decision.reason_code,
                risk_level=inj_decision.risk_level,
                request_id=request_id,
                details={"matched_rule": inj_decision.matched_rule},
            )
            return InputGuardResult(
                allowed=False,
                sanitized_text="",
                reason_code=inj_decision.reason_code,
                risk_level=inj_decision.risk_level,
                matched_rule=inj_decision.matched_rule,
                user_message=inj_decision.user_message,
                checks_performed=checks,
            )

    # 3. PII detection and redaction (runs before logging, scope, and LangGraph/LLM).
    sanitized_text = normalized
    pii_detected = False
    redacted_types: list[str] = []
    redaction_count = 0

    if active_policy.pii_redaction_enabled:
        checks.append("pii_redaction")
        pii_result = redact_pii(normalized)
        sanitized_text = pii_result.redacted_text
        pii_detected = pii_result.pii_detected
        redacted_types = pii_result.redacted_types
        redaction_count = pii_result.redaction_count
        if pii_detected:
            log_security_event(
                event_type="input_pii_redaction",
                decision="redacted",
                reason_code="pii_redacted",
                risk_level="medium",
                request_id=request_id,
                details={
                    "redacted_types": redacted_types,
                    "redaction_count": redaction_count,
                },
            )

    # 4. Domain scope enforcement.
    if active_policy.scope_enforcement_enabled:
        checks.append("scope_enforcement")
        scope_decision = enforce_scope(sanitized_text)
        if scope_decision.blocked:
            log_security_event(
                event_type="scope_enforcement",
                decision="blocked",
                reason_code=scope_decision.reason_code,
                risk_level=scope_decision.risk_level,
                request_id=request_id,
                details={"matched_rule": scope_decision.matched_rule},
            )
            return InputGuardResult(
                allowed=False,
                sanitized_text="",
                reason_code=scope_decision.reason_code,
                risk_level=scope_decision.risk_level,
                matched_rule=scope_decision.matched_rule,
                user_message=scope_decision.user_message,
                pii_detected=pii_detected,
                redacted_types=redacted_types,
                redaction_count=redaction_count,
                checks_performed=checks,
            )

    log_security_event(
        event_type="input_guard",
        decision="allowed",
        reason_code="input_allowed",
        risk_level="low",
        request_id=request_id,
        details={"pii_redacted": pii_detected, "checks": checks},
    )

    return InputGuardResult(
        allowed=True,
        sanitized_text=sanitized_text,
        reason_code="input_allowed",
        risk_level="low",
        pii_detected=pii_detected,
        redacted_types=redacted_types,
        redaction_count=redaction_count,
        checks_performed=checks,
    )
