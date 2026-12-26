"""Grounded response composition for NexusDesk AI LangGraph orchestration.

Preserves strict separation between general HR/IT policy information (RAG)
and employee-specific records (MCP). Never fabricates missing values, never
claims failed tools succeeded, and never claims identity verification.
"""

from __future__ import annotations

import logging
from typing import Any

from app.agent.state import AgentState
from app.config import get_settings

logger = logging.getLogger("nexusdesk.agent.response")

_TOOL_NAME_MAP = {
    "employee_profile": "get_employee_profile",
    "leave_balance": "get_leave_balance",
    "leave_requests": "get_leave_requests",
    "support_ticket": "create_support_ticket",
}

_SYNTHESIS_SYSTEM_PROMPT = """You are NexusDesk AI, an HR & IT helpdesk assistant.

Rules:
1. Use ONLY the verified policy and employee records provided in the prompt.
2. Never invent company policies, dates, limits, balances, or request details.
3. For combined answers, keep "Policy Information" and "Employee-Specific Data" clearly separated.
4. Never claim that a failed or unavailable tool succeeded.
5. Never claim that the user's identity was verified or authenticated.
6. If policy context is missing, state clearly that the indexed policies do not contain the answer.
7. Be concise, accurate, and cite policy document names and sections when provided."""


def _collect_sources(state: AgentState) -> list[dict[str, Any]]:
    """Build structured, origin-tagged source records from RAG and MCP outputs."""
    sources: list[dict[str, Any]] = []

    rag_result = state.get("rag_result")
    if isinstance(rag_result, dict):
        for src in rag_result.get("sources") or []:
            if isinstance(src, dict) and src.get("document"):
                sources.append(
                    {
                        "source_type": "policy_rag",
                        "document": str(src.get("document", "")),
                        "policy_id": str(src.get("policy_id", "")),
                        "section": str(src.get("section", "")),
                    }
                )

    mcp_results = state.get("mcp_result")
    employee_id = state.get("employee_id")
    if isinstance(mcp_results, dict):
        for key, tool_name in _TOOL_NAME_MAP.items():
            payload = mcp_results.get(key)
            if isinstance(payload, dict) and payload.get("status") == "ok":
                entry: dict[str, Any] = {
                    "source_type": "employee_mcp",
                    "tool": tool_name,
                    "employee_id": employee_id,
                }
                data = payload.get("data")
                if key == "support_ticket" and isinstance(data, dict) and data.get("ticket_id"):
                    entry["ticket_id"] = str(data["ticket_id"])
                sources.append(entry)

    return sources


def _format_profile(payload: dict[str, Any]) -> tuple[str, bool]:
    status = payload.get("status")
    if status != "ok":
        return f"Employee profile could not be retrieved: {payload.get('error', 'Tool error.')}", False

    data = payload.get("data") or {}
    lines = [
        f"Employee Profile ({data.get('employee_id', 'unknown')}):",
        f"- Name: {data.get('full_name', 'N/A')}",
        f"- Department: {data.get('department', 'N/A')}",
        f"- Job Title: {data.get('job_title', 'N/A')}",
        f"- Employment Status: {data.get('employment_status', 'N/A')}",
        f"- Work Location: {data.get('work_location', 'N/A')}",
        f"- Joining Date: {data.get('joining_date', 'N/A')}",
    ]
    manager = data.get("manager")
    if isinstance(manager, dict):
        lines.append(
            f"- Manager: {manager.get('full_name', 'N/A')} ({manager.get('employee_id', 'N/A')})"
        )
    return "\n".join(lines), True


def _format_leave_balance(payload: dict[str, Any]) -> tuple[str, bool]:
    status = payload.get("status")
    if status != "ok":
        return f"Leave balance could not be retrieved: {payload.get('error', 'Tool error.')}", False

    data = payload.get("data") or {}
    emp_id = data.get("employee_id", "unknown")
    balances = data.get("balances") or []
    if not balances:
        return f"No leave balance records were found for {emp_id}.", True

    lines = [f"Leave Balance for {emp_id} (pending days deducted from remaining):"]
    for item in balances:
        lines.append(
            f"- {item.get('leave_type', 'unknown').capitalize()}: "
            f"{item.get('remaining_days', 0)} days remaining "
            f"(allocated: {item.get('allocated_days', 0)}, "
            f"used: {item.get('used_days', 0)}, "
            f"pending: {item.get('pending_days', 0)})"
        )
    return "\n".join(lines), True


def _format_leave_requests(payload: dict[str, Any]) -> tuple[str, bool]:
    status = payload.get("status")
    if status != "ok":
        return f"Leave requests could not be retrieved: {payload.get('error', 'Tool error.')}", False

    data = payload.get("data") or {}
    emp_id = data.get("employee_id", "unknown")
    requests = data.get("requests") or []
    status_filter = data.get("status_filter")
    label = f"{status_filter} " if status_filter else ""

    if not requests:
        return f"No {label}leave requests found for {emp_id}.", True

    lines = [f"{label.capitalize()}Leave Requests for {emp_id} ({len(requests)} shown):"]
    for req in requests:
        lines.append(
            f"- {req.get('request_id', 'N/A')}: "
            f"{req.get('leave_type', 'unknown')} leave, "
            f"{req.get('start_date', 'N/A')} to {req.get('end_date', 'N/A')} "
            f"({req.get('total_days', 0)} days) — status: {req.get('request_status', 'unknown')}"
        )
    return "\n".join(lines), True


def _format_rag_section(rag_result: dict[str, Any] | None) -> tuple[str, str]:
    if not isinstance(rag_result, dict):
        return "Policy information was not retrieved.", "error"

    rag_status = str(rag_result.get("status", "error"))
    answer = str(rag_result.get("answer", "")).strip()
    sources = rag_result.get("sources") or []

    if rag_status == "insufficient_context":
        return (
            "The indexed HR and IT policy documents do not contain relevant information "
            "to answer this policy question.",
            "insufficient_context",
        )

    if rag_status == "generation_unavailable":
        if sources:
            cited = ", ".join(
                f"{s.get('document')} ({s.get('section')})"
                for s in sources
                if isinstance(s, dict) and s.get("document")
            )
            return (
                "Relevant policy context was retrieved, but LLM answer generation is "
                f"currently unavailable (Groq not configured). Matching policy sections: {cited}.",
                "generation_unavailable",
            )
        return answer or "LLM answer generation is currently unavailable.", "generation_unavailable"

    if rag_status == "answered":
        return answer, "answered"

    return answer or "Policy retrieval encountered an error.", "error"


def _synthesize_combined_with_groq(
    question: str,
    policy_text: str,
    employee_text: str,
    sources: list[dict[str, Any]],
) -> str | None:
    """Optionally polish a combined response using Groq without inventing facts."""
    settings = get_settings()
    if not settings.is_groq_configured:
        return None

    try:
        from groq import Groq

        api_key = settings.groq_api_key.get_secret_value().strip()  # type: ignore[union-attr]
        client = Groq(api_key=api_key, timeout=10.0)
        prompt = (
            f"User Question:\n{question}\n\n"
            f"Verified Policy Information (RAG):\n{policy_text}\n\n"
            f"Verified Employee-Specific Data (MCP):\n{employee_text}\n\n"
            f"Source Metadata:\n{sources}\n\n"
            "Write a clear, concise answer with two clearly labeled sections: "
            "'Policy Information' and 'Employee-Specific Data'."
        )
        completion = client.chat.completions.create(
            model=settings.groq_model,
            temperature=0.0,
            max_tokens=512,
            messages=[
                {"role": "system", "content": _SYNTHESIS_SYSTEM_PROMPT},
                {"role": "user", "content": prompt},
            ],
        )
        content = completion.choices[0].message.content if completion.choices else None
        return content.strip() if content and content.strip() else None
    except Exception as exc:
        logger.warning(
            "Groq combined response synthesis failed (%s); using deterministic formatting.",
            type(exc).__name__,
        )
        return None


def compose_final_response(
    state: AgentState,
    use_llm: bool = True,
) -> tuple[str, str, list[dict[str, Any]]]:
    """Build the final user-facing answer, status, and structured sources."""
    route = state.get("selected_route")
    question = str(state.get("user_question", "")).strip()
    sources = _collect_sources(state)

    if route == "out_of_scope":
        return (
            "I can only help with HR and IT helpdesk questions such as company policies, "
            "employee profiles, leave balances, and leave requests.",
            "out_of_scope",
            [],
        )

    if route == "clarify_intent":
        return (
            "Could you clarify what you need help with? I can answer HR/IT policy questions "
            "or look up demonstration employee profiles, leave balances, and leave requests "
            "(when an employee ID such as EMP001 is provided).",
            "needs_clarification",
            [],
        )

    if route == "clarify_employee_id":
        return (
            "Please provide an explicit employee ID (for example, EMP001) so I can look up "
            "that employee-specific record. Note: this demo does not verify user identity "
            "automatically and never assumes a default employee.",
            "needs_clarification",
            [],
        )

    if route == "clarify_ticket_details":
        details = state.get("classification_details") or {}
        ticket = details.get("ticket_details") or state.get("ticket_draft") or {}
        category = str(ticket.get("category") or "").upper()
        subject = str(ticket.get("subject") or "").strip()
        description = str(ticket.get("description") or "").strip()
        priority = str(ticket.get("priority") or "medium").lower()

        missing: list[str] = []
        if category not in {"HR", "IT"}:
            missing.append("category (HR or IT)")
        if len(subject) < 3:
            missing.append("subject (at least 3 characters)")
        if len(description) < 10:
            missing.append("description (at least 10 characters)")

        if missing:
            return (
                "Before I can create a mock support ticket, please provide: "
                f"{', '.join(missing)}.",
                "needs_clarification",
                [],
            )

        emp_line = state.get("employee_id") or "Not provided (optional)"
        return (
            "Please confirm creating this mock support ticket:\n"
            f"- Category: {category}\n"
            f"- Priority: {priority}\n"
            f"- Employee ID: {emp_line}\n"
            f"- Subject: {subject}\n"
            f"- Description: {description}\n"
            "Click Confirm or resubmit with explicit confirmation to create the ticket.",
            "needs_confirmation",
            [],
        )

    if route == "mcp_create_ticket":
        payload = (state.get("mcp_result") or {}).get("support_ticket")
        if not isinstance(payload, dict):
            return (
                "The mock support ticket could not be created because the MCP tool did not respond.",
                "error",
                sources,
            )
        if payload.get("status") != "ok":
            err_msg = str(payload.get("error") or "Ticket creation failed.")
            err_status = (
                "insufficient_context" if payload.get("status") == "not_found" else "error"
            )
            return f"Mock support ticket could not be created: {err_msg}", err_status, sources

        data = payload.get("data") or {}
        duplicate_note = (
            " (existing matching ticket returned — no duplicate created)"
            if data.get("duplicate")
            else ""
        )
        answer = (
            f"Mock support ticket confirmed{duplicate_note}.\n"
            f"- Ticket ID: {data.get('ticket_id', 'N/A')}\n"
            f"- Category: {data.get('category', 'N/A')}\n"
            f"- Priority: {data.get('priority', 'N/A')}\n"
            f"- Status: {data.get('status', 'open')}\n"
            f"- Subject: {data.get('subject', 'N/A')}"
        )
        if data.get("employee_id"):
            answer += f"\n- Employee ID: {data['employee_id']}"
        return answer, "answered", sources

    if route == "rag_only":
        policy_text, policy_status = _format_rag_section(state.get("rag_result"))
        return policy_text, policy_status, sources

    mcp_results = state.get("mcp_result") or {}
    formatters = {
        "employee_profile": _format_profile,
        "leave_balance": _format_leave_balance,
        "leave_requests": _format_leave_requests,
    }

    if route in {"mcp_profile", "mcp_balance", "mcp_requests"}:
        key_map = {
            "mcp_profile": "employee_profile",
            "mcp_balance": "leave_balance",
            "mcp_requests": "leave_requests",
        }
        key = key_map[route]
        payload = mcp_results.get(key)
        if not isinstance(payload, dict):
            return (
                "The requested employee data could not be retrieved because the MCP tool "
                "did not return a result.",
                "error",
                sources,
            )
        text_out, ok = formatters[key](payload)
        if ok:
            return text_out, "answered", sources
        status = "insufficient_context" if payload.get("status") == "not_found" else "error"
        return text_out, status, sources

    if route == "combined":
        policy_text, policy_status = _format_rag_section(state.get("rag_result"))
        policy_ok = policy_status in {"answered"}

        employee_sections: list[str] = []
        mcp_ok_count = 0
        mcp_fail_count = 0

        if not state.get("employee_id"):
            employee_sections.append(
                "Please provide an explicit employee ID (for example, EMP001) to retrieve "
                "employee-specific records. Note: this demo does not assume a default employee "
                "or verify identity."
            )
            mcp_fail_count += 1
        else:
            for key, formatter in formatters.items():
                if key in mcp_results and isinstance(mcp_results[key], dict):
                    section_text, ok = formatter(mcp_results[key])
                    employee_sections.append(section_text)
                    if ok:
                        mcp_ok_count += 1
                    else:
                        mcp_fail_count += 1

        employee_text = (
            "\n\n".join(employee_sections)
            if employee_sections
            else "No employee-specific records were retrieved."
        )

        # Deterministic clearly-separated combined response as default & fallback.
        deterministic_answer = (
            f"Policy Information:\n{policy_text}\n\n"
            f"Employee-Specific Data:\n{employee_text}"
        )

        if use_llm and policy_ok and mcp_ok_count > 0 and mcp_fail_count == 0:
            synthesized = _synthesize_combined_with_groq(
                question=question,
                policy_text=policy_text,
                employee_text=employee_text,
                sources=sources,
            )
            if synthesized:
                return synthesized, "answered", sources

        if policy_ok and mcp_ok_count > 0 and mcp_fail_count == 0:
            return deterministic_answer, "answered", sources
        if policy_ok or mcp_ok_count > 0 or policy_status == "generation_unavailable":
            return deterministic_answer, "partial", sources
        return deterministic_answer, "error", sources

    return (
        "Unable to determine how to process this request.",
        "error",
        [],
    )
