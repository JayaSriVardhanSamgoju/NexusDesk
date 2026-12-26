"""Typed LangGraph state definition for NexusDesk AI orchestration.

Secrets (API keys, database credentials) must never be stored in AgentState.
"""

from __future__ import annotations

from typing import Any, Literal, Optional, TypedDict

IntentType = Literal[
    "policy_question",
    "employee_profile",
    "leave_balance",
    "leave_requests",
    "combined_question",
    "create_ticket",
    "out_of_scope",
    "unclear",
]

RouteType = Literal[
    "rag_only",
    "mcp_profile",
    "mcp_balance",
    "mcp_requests",
    "combined",
    "mcp_create_ticket",
    "clarify_ticket_details",
    "clarify_employee_id",
    "out_of_scope",
    "clarify_intent",
]

ALLOWED_MCP_TOOLS: tuple[str, ...] = (
    "get_employee_profile",
    "get_leave_balance",
    "get_leave_requests",
    "create_support_ticket",
)


class AgentState(TypedDict, total=False):
    """Shared state passed between LangGraph nodes during a single turn."""

    conversation_id: str
    user_question: str
    employee_id: Optional[str]
    confirm_ticket_creation: bool
    ticket_draft: Optional[dict[str, Any]]
    classified_intent: Optional[IntentType]
    intent_confidence: Optional[float]
    classification_source: Optional[str]
    classification_details: Optional[dict[str, Any]]
    selected_route: Optional[RouteType]
    rag_result: Optional[dict[str, Any]]
    mcp_result: Optional[dict[str, Any]]
    combined_context: Optional[dict[str, Any]]
    final_answer: Optional[str]
    sources: list[dict[str, Any]]
    status: Optional[str]
    error: Optional[str]
