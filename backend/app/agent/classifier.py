"""Intent classification for NexusDesk AI with Groq + deterministic fallback.

Extracts an employee ID only when explicitly present in the user question or
provided via a validated request field. Never invents employee identifiers and
never allows free-form selection of arbitrary MCP tools.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field

from app.agent.state import ALLOWED_MCP_TOOLS, IntentType
from app.config import get_settings

logger = logging.getLogger("nexusdesk.agent.classifier")

VALID_INTENTS: frozenset[str] = frozenset(
    {
        "policy_question",
        "employee_profile",
        "leave_balance",
        "leave_requests",
        "combined_question",
        "create_ticket",
        "out_of_scope",
        "unclear",
    }
)

_TICKET_ACTION_RE = re.compile(
    r"\b(create|open|file|raise|submit|log)\s+(?:a\s+|an\s+|new\s+)?(?:(?:hr|it)\s+)?(?:support\s+)?ticket\b",
    re.IGNORECASE,
)
_TICKET_SUBJECT_RE = re.compile(
    r"(?:subject|title)\s*[:=]\s*([^\n.;]+)",
    re.IGNORECASE,
)
_TICKET_DESCRIPTION_RE = re.compile(
    r"(?:description|details|issue)\s*[:=]\s*([^\n]+)",
    re.IGNORECASE,
)
_TICKET_CATEGORY_RE = re.compile(
    r"\b(hr|it)\s+(?:support\s+)?ticket\b|\bcategory\s*[:=]\s*(hr|it)\b",
    re.IGNORECASE,
)
_TICKET_PRIORITY_RE = re.compile(
    r"\bpriority\s*[:=]\s*(low|medium|high)\b|\b(low|medium|high)\s+priority\b",
    re.IGNORECASE,
)
_EXPLICIT_CONFIRM_RE = re.compile(
    r"\b(confirm(?:\s+creating|\s+create)?(?:\s+the)?\s+ticket|yes,?\s+create\s+(?:the\s+)?ticket)\b",
    re.IGNORECASE,
)


def extract_ticket_details(text: str) -> dict[str, Any]:
    """Extract explicit structured ticket fields from text without inventing missing values."""
    category: Optional[str] = None
    cat_match = _TICKET_CATEGORY_RE.search(text)
    if cat_match:
        category = (cat_match.group(1) or cat_match.group(2) or "").upper() or None

    priority = "medium"
    prio_match = _TICKET_PRIORITY_RE.search(text)
    if prio_match:
        priority = (prio_match.group(1) or prio_match.group(2) or "medium").lower()

    subject: Optional[str] = None
    subj_match = _TICKET_SUBJECT_RE.search(text)
    if subj_match:
        subject = subj_match.group(1).strip().strip("'\"")

    description: Optional[str] = None
    desc_match = _TICKET_DESCRIPTION_RE.search(text)
    if desc_match:
        description = desc_match.group(1).strip().strip("'\"")

    # Support natural phrasing like "Create an IT ticket for VPN not connecting on my laptop".
    if not subject:
        for_match = re.search(
            r"\bticket\s+(?:for|about|regarding)\s+([^\n]+?)(?:\s+with\s+(?:low|medium|high)\s+priority\.?)?$",
            text.strip(),
            re.IGNORECASE,
        )
        if for_match:
            candidate = for_match.group(1).strip().rstrip(".")
            if len(candidate) >= 3:
                subject = candidate[:160]
                if not description and len(candidate) >= 10:
                    description = candidate[:2000]

    return {
        "category": category,
        "priority": priority,
        "subject": subject,
        "description": description,
        "explicit_confirmation": bool(_EXPLICIT_CONFIRM_RE.search(text)),
    }

ALLOWED_LEAVE_TYPES: frozenset[str] = frozenset(
    {"annual", "sick", "parental", "bereavement", "unpaid"}
)
ALLOWED_REQUEST_STATUSES: frozenset[str] = frozenset(
    {"pending", "approved", "rejected", "cancelled"}
)

_EMPLOYEE_ID_RE = re.compile(r"\b(EMP\d{3,10})\b", re.IGNORECASE)
_LIMIT_RE = re.compile(r"\b(?:last|latest|recent|top)\s+(\d{1,2})\b", re.IGNORECASE)

_OUT_OF_SCOPE_TERMS = (
    "weather",
    "forecast",
    "temperature",
    "recipe",
    "cook",
    "bake",
    "movie",
    "football",
    "cricket",
    "basketball",
    "sports",
    "score",
    "stock price",
    "bitcoin price",
    "joke",
    "poem",
    "horoscope",
    "capital of",
    "translate",
    "restaurant",
    "flight ticket price",
)

_POLICY_TERMS = (
    "policy",
    "policies",
    "allowed",
    "entitled",
    "entitlement",
    "rule",
    "rules",
    "requirement",
    "requirements",
    "limit",
    "limits",
    "carryover",
    "carry over",
    "carry-over",
    "eligibility",
    "eligible",
    "guideline",
    "procedure",
    "probation",
    "work from home",
    "work-from-home",
    "wfh",
    "hybrid",
    "remote work",
    "anchor day",
    "stipend",
    "password",
    "mfa",
    "multi-factor",
    "vpn",
    "phishing",
    "encryption",
    "security incident",
    "lost laptop",
    "expense",
    "reimbursement",
    "receipt",
    "mileage",
    "hotel",
    "business meal",
    "per diem",
    "bereavement",
    "parental leave",
    "sick leave",
    "annual leave",
    "cryptocurrency",
    "crypto",
    "bonus",
)

_PROFILE_TERMS = (
    "department",
    "job title",
    "title",
    "role",
    "position",
    "manager",
    "reports to",
    "who is",
    "profile",
    "work location",
    "location",
    "joining date",
    "hire date",
    "joined",
    "employment status",
    "team",
)

_BALANCE_TERMS = (
    "balance",
    "remaining",
    "left",
    "unused",
    "used days",
    "pending days",
    "allocated",
    "how much leave",
    "how many days left",
    "days remaining",
)

_REQUEST_TERMS = (
    "leave request",
    "leave requests",
    "pending request",
    "pending requests",
    "pending leave",
    "approved leave",
    "rejected leave",
    "cancelled leave",
    "canceled leave",
    "my requests",
    "submitted",
    "request status",
    "request history",
)

_PERSONAL_REFERENCE_TERMS = (
    "my ",
    "mine",
    "do i ",
    "have i ",
    "am i ",
    "for me",
)

_CLASSIFIER_SYSTEM_PROMPT = """You are an intent classifier for NexusDesk AI, an HR & IT helpdesk assistant.

Classify the user's question into EXACTLY ONE intent:
- policy_question: general HR or IT company policy questions (including policy questions that may not exist in the docs, e.g., cryptocurrency policy).
- employee_profile: lookup of a specific employee's department, title, manager, location, joining date, or status.
- leave_balance: lookup of a specific employee's allocated, used, pending, or remaining leave balance.
- leave_requests: lookup of a specific employee's leave request history or status.
- combined_question: asks BOTH a general policy question AND specific employee data (profile, leave balance, or leave requests).
- create_ticket: ONLY when the user explicitly requests creating, opening, filing, raising, or submitting an HR or IT support ticket (NOT merely describing a problem).
- out_of_scope: unrelated to HR/IT helpdesk (weather, recipes, sports, jokes, general trivia).
- unclear: vague, greeting-only, or ambiguous request that needs clarification.

Rules:
- Respond ONLY with valid JSON.
- Only include tools from: ["get_employee_profile", "get_leave_balance", "get_leave_requests", "create_support_ticket"].
- Never invent an employee_id. Set employee_id to null unless explicitly present in the question or provided.
- JSON schema:
{
  "intent": "<one of the 7 intents>",
  "confidence": 0.0 to 1.0,
  "requested_mcp_tools": ["..."],
  "leave_type": "annual|sick|parental|bereavement|unpaid|null",
  "request_status": "pending|approved|rejected|cancelled|null"
}"""


class ClassificationResult(BaseModel):
    """Structured output returned by intent classification."""

    intent: IntentType
    employee_id: Optional[str] = None
    needs_policy: bool = False
    requested_mcp_tools: list[str] = Field(default_factory=list)
    leave_type: Optional[str] = None
    request_status: Optional[str] = None
    limit: int = Field(default=10, ge=1, le=50)
    confidence: float = Field(default=0.75, ge=0.0, le=1.0)
    source: Literal["groq", "rule_based_fallback"] = "rule_based_fallback"
    ticket_details: Optional[dict[str, Any]] = None


def extract_employee_id(text: str) -> Optional[str]:
    """Extract an explicit EMPxxx identifier from text without inventing one."""
    match = _EMPLOYEE_ID_RE.search(text)
    if match:
        return match.group(1).upper()
    return None


def extract_leave_type(text: str) -> Optional[str]:
    """Extract an allowlisted leave type mentioned in text."""
    lower = text.lower()
    for leave_type in ("annual", "sick", "parental", "bereavement", "unpaid"):
        if re.search(rf"\b{leave_type}\b", lower):
            return leave_type
    return None


def extract_request_status(text: str) -> Optional[str]:
    """Extract an allowlisted leave request status mentioned in text."""
    lower = text.lower()
    if "canceled" in lower:
        return "cancelled"
    for status in ("pending", "approved", "rejected", "cancelled"):
        if re.search(rf"\b{status}\b", lower):
            return status
    return None


def extract_limit(text: str) -> int:
    """Extract a bounded request limit if explicitly stated."""
    match = _LIMIT_RE.search(text)
    if not match:
        return 10
    value = int(match.group(1))
    return max(1, min(50, value))


def _contains_any(text: str, terms: tuple[str, ...]) -> bool:
    return any(term in text for term in terms)


def _detect_mcp_tools(lower: str) -> list[str]:
    tools: list[str] = []
    if _contains_any(lower, _PROFILE_TERMS):
        tools.append("get_employee_profile")
    if _contains_any(lower, _BALANCE_TERMS):
        tools.append("get_leave_balance")
    if _contains_any(lower, _REQUEST_TERMS):
        tools.append("get_leave_requests")
    return tools


def classify_with_rules(
    question: str,
    explicit_employee_id: Optional[str] = None,
) -> ClassificationResult:
    """Deterministic rule-based intent classifier used when Groq is unavailable."""
    cleaned = question.strip()
    lower = cleaned.lower()

    employee_id = (
        explicit_employee_id.strip().upper()
        if explicit_employee_id and explicit_employee_id.strip()
        else extract_employee_id(cleaned)
    )
    leave_type = extract_leave_type(cleaned)
    request_status = extract_request_status(cleaned)
    limit = extract_limit(cleaned)

    has_policy = _contains_any(lower, _POLICY_TERMS)
    has_profile = _contains_any(lower, _PROFILE_TERMS)
    has_balance = _contains_any(lower, _BALANCE_TERMS)
    has_requests = _contains_any(lower, _REQUEST_TERMS)
    has_personal_ref = _contains_any(lower, _PERSONAL_REFERENCE_TERMS)
    has_out_of_scope = _contains_any(lower, _OUT_OF_SCOPE_TERMS)

    employee_tools = _detect_mcp_tools(lower)
    has_employee_query = bool(employee_tools)

    # Strong general policy cues used to distinguish policy vs personal-only questions.
    asks_general_policy_rule = _contains_any(
        lower,
        (
            "policy",
            "policies",
            "allowed",
            "entitled",
            "entitlement",
            "rule",
            "rules",
            "requirement",
            "requirements",
            "carryover",
            "carry over",
            "carry-over",
            "guideline",
            "eligibility",
            "how many annual leave days are",
            "how many sick leave days are",
            "how many days are allowed",
        ),
    )

    # 1. Clearly out-of-scope questions with no HR/IT or employee signals.
    if has_out_of_scope and not (has_policy or has_employee_query or employee_id):
        return ClassificationResult(
            intent="out_of_scope",
            employee_id=None,
            needs_policy=False,
            requested_mcp_tools=[],
            confidence=0.92,
            source="rule_based_fallback",
        )

    # 2. Too short or greeting-only / vague input.
    words = re.findall(r"[a-zA-Z0-9]+", lower)
    if len(words) < 2 or lower in {"hi", "hello", "hey", "help", "can you help me"}:
        return ClassificationResult(
            intent="unclear",
            employee_id=employee_id,
            needs_policy=False,
            requested_mcp_tools=[],
            confidence=0.80,
            source="rule_based_fallback",
        )

    # 2.5 Explicit mock ticket-creation request (never trigger merely for problem descriptions).
    if _TICKET_ACTION_RE.search(cleaned):
        ticket_details = extract_ticket_details(cleaned)
        return ClassificationResult(
            intent="create_ticket",
            employee_id=employee_id,
            needs_policy=False,
            requested_mcp_tools=["create_support_ticket"],
            confidence=0.90,
            source="rule_based_fallback",
            ticket_details=ticket_details,
        )

    # 3. Combined policy + employee-specific data question.
    if has_employee_query and (
        asks_general_policy_rule
        or ("policy" in lower)
        or (
            "and" in lower
            and has_policy
            and (
                bool(extract_employee_id(cleaned))
                or has_personal_ref
            )
        )
    ):
        # Avoid falsely treating "What is EMP001's department?" as combined.
        if asks_general_policy_rule or (has_balance and "allowed" in lower) or ("policy" in lower):
            return ClassificationResult(
                intent="combined_question",
                employee_id=employee_id,
                needs_policy=True,
                requested_mcp_tools=employee_tools,
                leave_type=leave_type,
                request_status=request_status,
                limit=limit,
                confidence=0.86,
                source="rule_based_fallback",
            )

    # 4. Specific employee queries (explicit ID or personal reference or unambiguous record query).
    if has_requests and (employee_id or has_personal_ref or "requests" in lower or "pending leave" in lower):
        return ClassificationResult(
            intent="leave_requests",
            employee_id=employee_id,
            needs_policy=False,
            requested_mcp_tools=["get_leave_requests"],
            leave_type=leave_type,
            request_status=request_status,
            limit=limit,
            confidence=0.88,
            source="rule_based_fallback",
        )

    if has_balance and (employee_id or has_personal_ref or "balance" in lower or "remaining" in lower):
        return ClassificationResult(
            intent="leave_balance",
            employee_id=employee_id,
            needs_policy=False,
            requested_mcp_tools=["get_leave_balance"],
            leave_type=leave_type,
            request_status=request_status,
            limit=limit,
            confidence=0.88,
            source="rule_based_fallback",
        )

    if has_profile and (employee_id or has_personal_ref or "department" in lower or "job title" in lower or "manager" in lower):
        return ClassificationResult(
            intent="employee_profile",
            employee_id=employee_id,
            needs_policy=False,
            requested_mcp_tools=["get_employee_profile"],
            confidence=0.85,
            source="rule_based_fallback",
        )

    # 5. General HR/IT policy question (including unanswerable policy questions).
    if has_policy:
        return ClassificationResult(
            intent="policy_question",
            employee_id=None,
            needs_policy=True,
            requested_mcp_tools=[],
            leave_type=leave_type,
            confidence=0.85,
            source="rule_based_fallback",
        )

    # 6. Ambiguous fallback.
    return ClassificationResult(
        intent="unclear",
        employee_id=employee_id,
        needs_policy=False,
        requested_mcp_tools=[],
        confidence=0.50,
        source="rule_based_fallback",
    )


def _sanitize_mcp_tools(raw_tools: Any, intent: IntentType) -> list[str]:
    """Keep only allowlisted MCP tool names consistent with the classified intent."""
    allowed = set(ALLOWED_MCP_TOOLS)
    tools: list[str] = []
    if isinstance(raw_tools, list):
        for item in raw_tools:
            if isinstance(item, str) and item in allowed and item not in tools:
                tools.append(item)

    if intent == "employee_profile":
        return ["get_employee_profile"]
    if intent == "leave_balance":
        return ["get_leave_balance"]
    if intent == "leave_requests":
        return ["get_leave_requests"]
    if intent == "create_ticket":
        return ["create_support_ticket"]
    if intent == "combined_question":
        return [t for t in tools if t != "create_support_ticket"]
    return []


def classify_intent(
    question: str,
    explicit_employee_id: Optional[str] = None,
    use_llm: bool = True,
) -> ClassificationResult:
    """Classify a user question using Groq when configured, else deterministic rules."""
    cleaned = question.strip()
    validated_emp_id = (
        explicit_employee_id.strip().upper()
        if explicit_employee_id and explicit_employee_id.strip()
        else extract_employee_id(cleaned)
    )

    settings = get_settings()
    if not use_llm or not settings.is_groq_configured:
        return classify_with_rules(cleaned, explicit_employee_id=validated_emp_id)

    try:
        from groq import Groq

        api_key = settings.groq_api_key.get_secret_value().strip()  # type: ignore[union-attr]
        client = Groq(api_key=api_key, timeout=8.0)
        completion = client.chat.completions.create(
            model=settings.groq_model,
            temperature=0.0,
            max_tokens=200,
            response_format={"type": "json_object"},
            messages=[
                {"role": "system", "content": _CLASSIFIER_SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": (
                        f"Question: {cleaned}\n"
                        f"Explicitly provided employee_id: {validated_emp_id or 'none'}"
                    ),
                },
            ],
        )
        raw_content = completion.choices[0].message.content if completion.choices else None
        if not raw_content:
            raise ValueError("Empty classification response from Groq.")

        parsed = json.loads(raw_content)
        intent_raw = str(parsed.get("intent", "")).strip()
        if intent_raw not in VALID_INTENTS:
            raise ValueError(f"Unsupported intent returned by model: {intent_raw}")

        intent: IntentType = intent_raw  # type: ignore[assignment]
        tools = _sanitize_mcp_tools(parsed.get("requested_mcp_tools"), intent)

        # For combined questions, ensure at least the rule-detected tool(s) are set if LLM omitted them.
        if intent == "combined_question" and not tools:
            tools = _detect_mcp_tools(cleaned.lower())
            if not tools:
                return classify_with_rules(cleaned, explicit_employee_id=validated_emp_id)

        raw_leave_type = parsed.get("leave_type")
        leave_type = (
            str(raw_leave_type).strip().lower()
            if isinstance(raw_leave_type, str)
            and str(raw_leave_type).strip().lower() in ALLOWED_LEAVE_TYPES
            else extract_leave_type(cleaned)
        )

        raw_status = parsed.get("request_status")
        request_status = (
            str(raw_status).strip().lower()
            if isinstance(raw_status, str)
            and str(raw_status).strip().lower() in ALLOWED_REQUEST_STATUSES
            else extract_request_status(cleaned)
        )

        confidence_raw = parsed.get("confidence", 0.85)
        try:
            confidence = max(0.0, min(1.0, float(confidence_raw)))
        except (TypeError, ValueError):
            confidence = 0.85

        return ClassificationResult(
            intent=intent,
            # Never trust an employee_id invented by the LLM; use only explicit/extracted value.
            employee_id=validated_emp_id if intent != "out_of_scope" else None,
            needs_policy=intent in {"policy_question", "combined_question"},
            requested_mcp_tools=tools,
            leave_type=leave_type,
            request_status=request_status,
            limit=extract_limit(cleaned),
            confidence=confidence,
            source="groq",
            ticket_details=extract_ticket_details(cleaned) if intent == "create_ticket" else None,
        )
    except Exception as exc:
        logger.warning(
            "Groq intent classification failed (%s); falling back to rule-based classifier.",
            type(exc).__name__,
        )
        return classify_with_rules(cleaned, explicit_employee_id=validated_emp_id)
