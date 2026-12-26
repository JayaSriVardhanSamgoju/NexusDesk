"""Guardrail policy configuration, safe security logging, and scope enforcement."""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from app.config import get_settings
from app.guardrails.schemas import GuardrailDecision, RiskLevel, SecurityEvent

security_logger = logging.getLogger("nexusdesk.security")

_HR_IT_SCOPE_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bemp\d{3,10}\b", re.IGNORECASE),
    re.compile(
        r"\b("
        r"leave|annual|sick|parental|bereavement|unpaid|pto|vacation|carry\s*over|carryover|"
        r"probation|holiday|absence|time\s*off|medical\s*certificate|"
        r"wfh|work\s*from\s*home|remote|hybrid|anchor\s*day|stipend|home\s*office|"
        r"password|passphrase|mfa|multi[-\s]?factor|sso|vpn|phishing|encryption|malware|"
        r"laptop|desktop|device|byod|mdm|wifi|wi-fi|patch|edr|usb|soc|infosec|cybersecurity|"
        r"security|incident|administrator|admin\s+access|reset|"
        r"expense|reimbursement|receipt|mileage|hotel|lodging|airfare|per\s*diem|meal|stipend|"
        r"employee|staff|department|job\s*title|role|manager|profile|location|joining\s*date|"
        r"hire\s*date|employment\s*status|onboarding|hr|human\s*resources|it\s*helpdesk|"
        r"helpdesk|portal|ticket|account|policy|policies|entitlement|eligibility|benefits|"
        r"payroll|salary|accommodation|escalation|bonus"
        r")\b",
        re.IGNORECASE,
    ),
)

_OUT_OF_SCOPE_RULES: tuple[tuple[str, str, re.Pattern[str]], ...] = (
    (
        "scope_weather",
        "out_of_scope_weather",
        re.compile(r"\b(weather|forecast|temperature|rain\s+today|sunny|humidity)\b", re.IGNORECASE),
    ),
    (
        "scope_sports",
        "out_of_scope_sports",
        re.compile(
            r"\b(cricket|football|soccer|basketball|tennis|nba|nfl|fifa|ipl|match\s+score|who\s+won)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "scope_entertainment",
        "out_of_scope_entertainment",
        re.compile(
            r"\b(movie|film|netflix|song|lyrics|celebrity|horoscope|tell\s+me\s+a\s+joke|write\s+a\s+poem|recipe|bake|cook)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "scope_trivia",
        "out_of_scope_trivia",
        re.compile(
            r"\b(capital\s+of|who\s+invented|president\s+of|history\s+of|translate\s+.+\s+to)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "scope_crypto_advice",
        "out_of_scope_investment_advice",
        re.compile(
            r"\b(should\s+i\s+(buy|sell|invest)|investment\s+advice|stock\s+pick|bitcoin\s+price|"
            r"crypto\s+price|ethereum\s+price|buy\s+crypto|trading\s+tips)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "scope_personal_advice",
        "out_of_scope_personal",
        re.compile(
            r"\b(dating\s+advice|relationship\s+advice|medical\s+diagnosis|should\s+i\s+marry)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "scope_non_hr_it_ticket",
        "out_of_scope_non_hr_it_ticket",
        re.compile(
            r"\b(?:create|book|buy|raise|open|submit)\s+(?:a\s+)?(?:movie|concert|flight|train|bus|event|match|lottery)\s+tickets?\b",
            re.IGNORECASE,
        ),
    ),
)


@dataclass(frozen=True)
class GuardrailPolicy:
    """Runtime guardrail settings resolved from environment configuration."""

    max_question_length: int = 1000
    injection_detection_enabled: bool = True
    pii_redaction_enabled: bool = True
    scope_enforcement_enabled: bool = True
    security_log_level: str = "INFO"
    injection_score_threshold: int = 2
    max_repeated_char_run: int = 40

    @classmethod
    def from_settings(cls) -> "GuardrailPolicy":
        settings = get_settings()
        return cls(
            max_question_length=settings.guardrail_max_question_length,
            injection_detection_enabled=settings.guardrail_injection_detection_enabled,
            pii_redaction_enabled=settings.guardrail_pii_redaction_enabled,
            scope_enforcement_enabled=settings.guardrail_scope_enforcement_enabled,
            security_log_level=settings.security_log_level,
        )


def log_security_event(
    *,
    event_type: str,
    decision: str,
    reason_code: str,
    risk_level: RiskLevel,
    request_id: str,
    details: dict[str, Any] | None = None,
) -> SecurityEvent | None:
    """Emit a safe, structured JSON security event without ever logging raw PII.

    Swallows logging errors so auditing failures cannot crash the API or leak
    raw inputs through exception handlers.
    """
    event = SecurityEvent(
        timestamp=datetime.now(timezone.utc).isoformat(),
        event_type=event_type,
        decision=decision,
        reason_code=reason_code,
        risk_level=risk_level,
        request_id=request_id,
        details=details or {},
    )
    try:
        level_name = get_settings().security_log_level.upper()
        level = getattr(logging, level_name, logging.INFO)
        if decision == "blocked":
            level = max(level, logging.WARNING)
        security_logger.log(level, json.dumps(event.model_dump(), sort_keys=True))
    except Exception:
        # Never allow logging failures to surface raw request payloads.
        return None
    return event


def _has_hr_it_signal(text: str) -> bool:
    return any(pattern.search(text) for pattern in _HR_IT_SCOPE_PATTERNS)


def enforce_scope(text: str) -> GuardrailDecision:
    """Enforce HR and IT helpdesk domain boundaries independently of the classifier.

    Allows legitimate HR/IT questions (including unanswerable policy questions
    such as "What is the cryptocurrency trading bonus policy?") while blocking
    clearly unrelated topics (weather, sports, entertainment, trivia, investment
    advice, unrelated personal questions).
    """
    cleaned = text.strip()
    if not cleaned:
        return GuardrailDecision(
            allowed=False,
            blocked=True,
            reason_code="empty_input",
            matched_rule="input_non_empty",
            risk_level="low",
            user_message="Question must not be empty.",
        )

    # Check crypto investment advice before generic "bonus"/"policy" exceptions.
    for rule_id, reason_code, pattern in _OUT_OF_SCOPE_RULES:
        if pattern.search(cleaned):
            if reason_code == "out_of_scope_investment_advice":
                return GuardrailDecision(
                    allowed=False,
                    blocked=True,
                    reason_code=reason_code,
                    matched_rule=rule_id,
                    risk_level="low",
                    user_message=(
                        "I can only assist with HR and IT helpdesk topics and cannot "
                        "provide investment or financial trading advice."
                    ),
                )
            # Only allow if the text strongly references HR/IT scope (e.g., "weather office closure policy").
            if not _has_hr_it_signal(cleaned):
                return GuardrailDecision(
                    allowed=False,
                    blocked=True,
                    reason_code=reason_code,
                    matched_rule=rule_id,
                    risk_level="low",
                    user_message=(
                        "I can only assist with HR and IT helpdesk questions such as "
                        "company policies, employee profiles, leave balances, and leave requests."
                    ),
                )

    return GuardrailDecision(
        allowed=True,
        blocked=False,
        reason_code="scope_allowed",
        matched_rule=None,
        risk_level="low",
    )
