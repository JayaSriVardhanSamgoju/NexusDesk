"""Structured schemas for NexusDesk AI security guardrails."""

from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel, Field

RiskLevel = Literal["low", "medium", "high", "critical"]
DecisionStatus = Literal["allowed", "blocked"]


class GuardrailDecision(BaseModel):
    """Structured decision produced by an individual guardrail check."""

    allowed: bool
    blocked: bool
    reason_code: str
    matched_rule: Optional[str] = None
    risk_level: RiskLevel = "low"
    user_message: Optional[str] = None


class PIIRedactionResult(BaseModel):
    """Result of local PII detection and redaction (never stores raw PII)."""

    redacted_text: str
    pii_detected: bool = False
    redacted_types: list[str] = Field(default_factory=list)
    redaction_count: int = 0


class InputGuardResult(BaseModel):
    """Aggregated result returned by the input guardrail pipeline."""

    allowed: bool
    sanitized_text: str
    reason_code: str
    risk_level: RiskLevel = "low"
    matched_rule: Optional[str] = None
    user_message: Optional[str] = None
    pii_detected: bool = False
    redacted_types: list[str] = Field(default_factory=list)
    redaction_count: int = 0
    checks_performed: list[str] = Field(default_factory=list)


class OutputGuardResult(BaseModel):
    """Aggregated result returned by the output guardrail pipeline."""

    safe: bool
    sanitized_answer: str
    reason_code: str
    risk_level: RiskLevel = "low"
    pii_redacted: bool = False
    redacted_types: list[str] = Field(default_factory=list)
    credential_leak_blocked: bool = False
    sources: list[dict[str, Any]] = Field(default_factory=list)
    checks_performed: list[str] = Field(default_factory=list)


class SecurityEvent(BaseModel):
    """Safe, PII-free structured security audit event."""

    timestamp: str
    event_type: str
    decision: str
    reason_code: str
    risk_level: RiskLevel
    request_id: str
    details: dict[str, Any] = Field(default_factory=dict)
