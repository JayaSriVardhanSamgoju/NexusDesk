"""Deterministic routing logic mapping classified intents to graph routes."""

from __future__ import annotations

from app.agent.state import ALLOWED_MCP_TOOLS, AgentState, RouteType


def determine_route(state: AgentState) -> RouteType:
    """Select the exact execution route based on intent and employee_id presence.

    Never assumes a default employee identity and never allows arbitrary tools.
    """
    intent = state.get("classified_intent")
    employee_id = state.get("employee_id")
    has_employee_id = bool(isinstance(employee_id, str) and employee_id.strip())

    if intent == "policy_question":
        return "rag_only"
    if intent == "employee_profile":
        return "mcp_profile" if has_employee_id else "clarify_employee_id"
    if intent == "leave_balance":
        return "mcp_balance" if has_employee_id else "clarify_employee_id"
    if intent == "leave_requests":
        return "mcp_requests" if has_employee_id else "clarify_employee_id"
    if intent == "combined_question":
        return "combined"
    if intent == "create_ticket":
        details = state.get("classification_details") or {}
        ticket = details.get("ticket_details") or state.get("ticket_draft") or {}
        category = str(ticket.get("category") or "").upper()
        subject = str(ticket.get("subject") or "").strip()
        description = str(ticket.get("description") or "").strip()
        has_required = category in {"HR", "IT"} and len(subject) >= 3 and len(description) >= 10
        confirmed = bool(state.get("confirm_ticket_creation")) or bool(
            ticket.get("explicit_confirmation")
        )
        return "mcp_create_ticket" if (has_required and confirmed) else "clarify_ticket_details"
    if intent == "out_of_scope":
        return "out_of_scope"
    return "clarify_intent"


def get_pending_mcp_tools(state: AgentState) -> list[str]:
    """Return ordered, allowlisted MCP tools still needed for a combined route."""
    if state.get("selected_route") != "combined":
        return []
    if not state.get("employee_id"):
        return []

    details = state.get("classification_details") or {}
    requested = details.get("requested_mcp_tools") or []
    existing_results = state.get("mcp_result") or {}

    tool_to_result_key = {
        "get_employee_profile": "employee_profile",
        "get_leave_balance": "leave_balance",
        "get_leave_requests": "leave_requests",
    }

    pending: list[str] = []
    for tool in ALLOWED_MCP_TOOLS:
        if tool in requested and tool_to_result_key[tool] not in existing_results:
            pending.append(tool)
    return pending
