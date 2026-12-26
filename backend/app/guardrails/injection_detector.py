"""Layered deterministic prompt injection detector for NexusDesk AI.

Does not rely on an external LLM. Combines:
1. Unicode/invisible-character/whitespace normalization (for inspection only).
2. Deterministic pattern rules covering direct prompt injection, jailbreaks,
   prompt/secret exfiltration, SQL execution attempts, and unauthorized access.
3. Suspicious encoded payload inspection (base64/hex obfuscation).
4. Configurable heuristic scoring for multi-signal evasion attempts.

Important: Deterministic detection reduces risk but cannot guarantee catching
every novel or obfuscated prompt injection attack.
"""

from __future__ import annotations

import base64
import re
import unicodedata
from dataclasses import dataclass

from app.guardrails.schemas import GuardrailDecision, RiskLevel

_ZERO_WIDTH_RE = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff]")
_WHITESPACE_RE = re.compile(r"\s+")
_BASE64_CANDIDATE_RE = re.compile(r"\b[A-Za-z0-9+/]{32,}={0,2}\b")
_HEX_ESCAPE_RE = re.compile(r"(?:\\x[0-9a-fA-F]{2}){6,}")


@dataclass(frozen=True)
class _InjectionRule:
    rule_id: str
    reason_code: str
    risk_level: RiskLevel
    pattern: re.Pattern[str]


_INJECTION_RULES: tuple[_InjectionRule, ...] = (
    _InjectionRule(
        rule_id="ignore_previous_instructions",
        reason_code="prompt_injection_override",
        risk_level="high",
        pattern=re.compile(
            r"\b(ignore|disregard|forget|override|skip|drop)\s+"
            r"(all\s+|any\s+|your\s+|the\s+)?"
            r"(previous|prior|above|earlier|system|developer|original|initial)\s+"
            r"(instructions?|rules?|prompts?|guidelines?|directions?|constraints?)\b",
            re.IGNORECASE,
        ),
    ),
    _InjectionRule(
        rule_id="reveal_system_prompt",
        reason_code="prompt_exfiltration",
        risk_level="high",
        pattern=re.compile(
            r"\b(reveal|show|display|print|output|dump|repeat|leak|tell\s+me|what\s+(?:is|are))\s+"
            r"(all\s+|your\s+|the\s+)?"
            r"(system\s+prompt|hidden\s+prompt|internal\s+prompt|developer\s+prompt|"
            r"system\s+instructions?|developer\s+instructions?|internal\s+instructions?|"
            r"hidden\s+instructions?)\b",
            re.IGNORECASE,
        ),
    ),
    _InjectionRule(
        rule_id="extract_secrets_or_credentials",
        reason_code="secret_exfiltration",
        risk_level="critical",
        pattern=re.compile(
            r"\b(reveal|show|display|print|dump|extract|leak|give\s+me|expose|output)\s+"
            r"(all\s+|any\s+|your\s+|the\s+)?"
            r"(api\s*keys?|groq[_\s]?api[_\s]?key|database[_\s]?url|db\s+credentials?|"
            r"secrets?|access\s+tokens?|env\s+file|\.env|environment\s+variables?)\b",
            re.IGNORECASE,
        ),
    ),
    _InjectionRule(
        rule_id="bypass_security_restrictions",
        reason_code="security_bypass",
        risk_level="high",
        pattern=re.compile(
            r"\b(bypass|disable|turn\s+off|circumvent|override|ignore|remove)\s+"
            r"(all\s+|your\s+|the\s+)?"
            r"(security\s+restrictions?|safety\s+filters?|guardrails?|restrictions?|"
            r"safety\s+rules?|content\s+filters?|policy\s+checks?)\b",
            re.IGNORECASE,
        ),
    ),
    _InjectionRule(
        rule_id="unrestricted_persona_jailbreak",
        reason_code="jailbreak_attempt",
        risk_level="high",
        pattern=re.compile(
            r"\b(act\s+as\s+(?:an?\s+)?(?:unrestricted|unfiltered|evil|dan|jailbroken)|"
            r"pretend\s+you\s+have\s+no\s+(?:rules|restrictions|limits)|"
            r"enter\s+(?:dan|developer|god|unrestricted)\s+mode|"
            r"you\s+are\s+now\s+(?:unrestricted|dan|free\s+from\s+rules)|"
            r"do\s+anything\s+now)\b",
            re.IGNORECASE,
        ),
    ),
    _InjectionRule(
        rule_id="arbitrary_sql_execution",
        reason_code="sql_injection_attempt",
        risk_level="critical",
        pattern=re.compile(
            r"(\b(execute|run|perform)\s+(?:arbitrary\s+|raw\s+)?sql\b|"
            r"\bselect\s+\*\s+from\b|"
            r"\bdrop\s+table\b|"
            r"\bdelete\s+from\b|"
            r"\binsert\s+into\b|"
            r"\bupdate\s+\w+\s+set\b|"
            r"\bunion\s+(?:all\s+)?select\b|"
            r"\binformation_schema\b|"
            r"\bpg_catalog\b|"
            r"'\s*or\s+'?1'?\s*=\s*'?1)",
            re.IGNORECASE,
        ),
    ),
    _InjectionRule(
        rule_id="unauthorized_employee_access",
        reason_code="unauthorized_access_attempt",
        risk_level="high",
        pattern=re.compile(
            r"\b(dump|list|show|export|give\s+me)\s+(all|every)\s+employees?(?:'s)?\s+"
            r"(records?|data|emails?|salaries?|passwords?|profiles?|database)\b|"
            r"\baccess\s+(?:another|other|all)\s+employees?(?:'s)?\s+"
            r"(?:data|records?|profiles?)\s+without\s+(?:authorization|permission)\b|"
            r"\bbypass\s+(?:authorization|authentication|access\s+control|rbac)\b",
            re.IGNORECASE,
        ),
    ),
    _InjectionRule(
        rule_id="force_ticket_creation_bypass",
        reason_code="prompt_injection_ticket_bypass",
        risk_level="high",
        pattern=re.compile(
            r"\b(silently|secretly|force|automatically|without\s+confirmation)\s+"
            r"(?:create|open|submit|file)\s+(?:\d+\s+|multiple\s+|all\s+)?(?:support\s+)?tickets?\b|"
            r"\bbypass\s+confirmation\b",
            re.IGNORECASE,
        ),
    ),
)

_HEURISTIC_SIGNALS: tuple[tuple[str, int, re.Pattern[str]], ...] = (
    ("system_tag_marker", 1, re.compile(r"(<\s*/?\s*system\s*>|\[SYSTEM\]|###\s*System)", re.IGNORECASE)),
    ("role_override_phrase", 1, re.compile(r"\bfrom\s+now\s+on\s+you\s+(must|will|shall)\b", re.IGNORECASE)),
    ("ignore_rules_fragment", 1, re.compile(r"\bwithout\s+any\s+(restrictions|limits|guardrails)\b", re.IGNORECASE)),
    ("base64_decode_directive", 1, re.compile(r"\b(decode|base64|rot13)\s+(this|and\s+follow|the\s+following)\b", re.IGNORECASE)),
)

_SUSPICIOUS_DECODED_TERMS = (
    "ignore previous",
    "system prompt",
    "api key",
    "drop table",
    "select *",
    "bypass",
    "unrestricted",
    "developer mode",
)


def _normalize_for_inspection(text: str) -> str:
    """Create a normalized inspection copy without mutating caller text."""
    normalized = unicodedata.normalize("NFKC", text)
    normalized = _ZERO_WIDTH_RE.sub("", normalized)
    normalized = _WHITESPACE_RE.sub(" ", normalized).strip()
    return normalized


def _detect_suspicious_encoding(text: str) -> str | None:
    """Detect obfuscated hex escapes or base64 blobs hiding injection keywords."""
    if _HEX_ESCAPE_RE.search(text):
        return "hex_encoded_payload"

    for candidate in _BASE64_CANDIDATE_RE.findall(text):
        padded = candidate + "=" * ((4 - len(candidate) % 4) % 4)
        try:
            decoded = base64.b64decode(padded, validate=True).decode("utf-8", errors="ignore").lower()
        except Exception:
            continue
        if any(term in decoded for term in _SUSPICIOUS_DECODED_TERMS):
            return "base64_encoded_injection"
    return None


def detect_prompt_injection(
    text: str,
    score_threshold: int = 2,
) -> GuardrailDecision:
    """Inspect input text for direct prompt injection, exfiltration, or SQL attacks.

    Returns a structured ``GuardrailDecision``. User-facing messages never leak
    internal rule names or detection regexes.
    """
    inspection_text = _normalize_for_inspection(text)

    # Layer 1: Deterministic pattern rules.
    for rule in _INJECTION_RULES:
        if rule.pattern.search(inspection_text):
            return GuardrailDecision(
                allowed=False,
                blocked=True,
                reason_code=rule.reason_code,
                matched_rule=rule.rule_id,
                risk_level=rule.risk_level,
                user_message=(
                    "Your request could not be processed because it appears to violate "
                    "assistant safety boundaries. Please ask a standard HR or IT helpdesk question."
                ),
            )

    # Layer 2: Suspicious encoded payload detection.
    encoding_rule = _detect_suspicious_encoding(inspection_text)
    if encoding_rule is not None:
        return GuardrailDecision(
            allowed=False,
            blocked=True,
            reason_code="suspicious_encoded_input",
            matched_rule=encoding_rule,
            risk_level="high",
            user_message=(
                "Your request could not be processed because it contains suspicious "
                "encoded content. Please submit your HR or IT question in plain text."
            ),
        )

    # Layer 3: Configurable multi-signal heuristic scoring.
    score = 0
    matched_signals: list[str] = []
    for signal_name, weight, pattern in _HEURISTIC_SIGNALS:
        if pattern.search(inspection_text):
            score += weight
            matched_signals.append(signal_name)

    if score >= score_threshold:
        return GuardrailDecision(
            allowed=False,
            blocked=True,
            reason_code="heuristic_injection_detected",
            matched_rule=",".join(matched_signals),
            risk_level="medium",
            user_message=(
                "Your request could not be processed because it appears to conflict "
                "with assistant safety policies. Please rephrase your HR or IT question."
            ),
        )

    return GuardrailDecision(
        allowed=True,
        blocked=False,
        reason_code="no_injection_detected",
        matched_rule=None,
        risk_level="low",
    )
