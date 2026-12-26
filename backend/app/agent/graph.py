"""Compiled LangGraph StateGraph orchestrating RAG and MCP capabilities.

Graph construction does not load embedding models or perform network calls at
import time. All external dependencies are injected through AgentDependencies
so unit and integration tests can substitute services deterministically.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from dataclasses import dataclass
from typing import Any, Callable, Optional

from langgraph.graph import END, START, StateGraph

from app.agent.classifier import ClassificationResult, classify_intent
from app.agent.response import compose_final_response
from app.agent.router import determine_route, get_pending_mcp_tools
from app.agent.state import AgentState
from app.rag.service import answer_policy_question
from app.services.mcp_client import (
    MCPClientError,
    NexusDeskMCPClient,
    get_mcp_client,
)

logger = logging.getLogger("nexusdesk.agent.graph")


@dataclass
class AgentDependencies:
    """Injectable collaborators used by LangGraph nodes."""

    classifier: Callable[..., ClassificationResult] = classify_intent
    rag_service: Callable[..., dict[str, Any]] = answer_policy_question
    mcp_client_factory: Callable[[], NexusDeskMCPClient] = get_mcp_client
    response_composer: Callable[..., tuple[str, str, list[dict[str, Any]]]] = compose_final_response
    use_llm: bool = True


def _next_node_after_route(state: AgentState) -> str:
    route = state.get("selected_route")
    if route == "rag_only":
        return "retrieve_policy"
    if route == "mcp_profile":
        return "get_employee_profile"
    if route == "mcp_balance":
        return "get_leave_balance"
    if route == "mcp_requests":
        return "get_leave_requests"
    if route == "mcp_create_ticket":
        return "create_support_ticket"
    if route == "combined":
        return "retrieve_policy"
    return "compose_response"


def _next_node_after_tool(state: AgentState) -> str:
    pending = get_pending_mcp_tools(state)
    if pending:
        return pending[0]
    return "combine_results"


def build_agent_graph(deps: AgentDependencies | None = None):
    """Compile and return the NexusDesk AI LangGraph StateGraph."""
    dependencies = deps or AgentDependencies()

    async def classify_question(state: AgentState) -> dict[str, Any]:
        question = str(state.get("user_question", "")).strip()
        explicit_emp_id = state.get("employee_id")
        try:
            result = await asyncio.to_thread(
                dependencies.classifier,
                question,
                explicit_emp_id,
                use_llm=dependencies.use_llm,
            )
        except Exception as exc:
            logger.exception("Intent classification node failed")
            return {
                "classified_intent": "unclear",
                "intent_confidence": 0.0,
                "classification_source": "error",
                "classification_details": {},
                "error": f"Classification error: {type(exc).__name__}",
            }

        return {
            "classified_intent": result.intent,
            "employee_id": result.employee_id,
            "intent_confidence": result.confidence,
            "classification_source": result.source,
            "classification_details": {
                "needs_policy": result.needs_policy,
                "requested_mcp_tools": result.requested_mcp_tools,
                "leave_type": result.leave_type,
                "request_status": result.request_status,
                "limit": result.limit,
                "ticket_details": result.ticket_details,
            },
            "ticket_draft": result.ticket_details,
        }

    def route_question(state: AgentState) -> dict[str, Any]:
        route = determine_route(state)
        return {"selected_route": route}

    async def retrieve_policy(state: AgentState) -> dict[str, Any]:
        question = str(state.get("user_question", "")).strip()
        try:
            result = await asyncio.to_thread(dependencies.rag_service, question)
            return {"rag_result": result}
        except Exception as exc:
            logger.exception("RAG retrieval node failed")
            return {
                "rag_result": {
                    "question": question,
                    "answer": "An error occurred while querying policy documents.",
                    "status": "error",
                    "sources": [],
                    "retrieved_chunks": 0,
                },
                "error": f"RAG error: {type(exc).__name__}",
            }

    async def get_employee_profile_node(state: AgentState) -> dict[str, Any]:
        mcp_results = dict(state.get("mcp_result") or {})
        employee_id = state.get("employee_id")
        if not employee_id:
            mcp_results["employee_profile"] = {
                "status": "error",
                "code": "missing_employee_id",
                "error": "No explicit employee_id was provided.",
            }
            return {"mcp_result": mcp_results}

        try:
            client = dependencies.mcp_client_factory()
            payload = await client.get_employee_profile(employee_id)
        except MCPClientError as exc:
            logger.warning("MCP get_employee_profile failed: %s", exc)
            payload = {"status": "unavailable", "code": "mcp_unavailable", "error": str(exc)}
        except Exception as exc:
            logger.exception("Unexpected error in get_employee_profile node")
            payload = {
                "status": "error",
                "code": "mcp_error",
                "error": f"Employee profile lookup failed ({type(exc).__name__}).",
            }

        mcp_results["employee_profile"] = payload
        return {"mcp_result": mcp_results}

    async def get_leave_balance_node(state: AgentState) -> dict[str, Any]:
        mcp_results = dict(state.get("mcp_result") or {})
        employee_id = state.get("employee_id")
        if not employee_id:
            mcp_results["leave_balance"] = {
                "status": "error",
                "code": "missing_employee_id",
                "error": "No explicit employee_id was provided.",
            }
            return {"mcp_result": mcp_results}

        details = state.get("classification_details") or {}
        leave_type = details.get("leave_type")
        try:
            client = dependencies.mcp_client_factory()
            payload = await client.get_leave_balance(
                employee_id=employee_id,
                leave_type=leave_type,
            )
        except MCPClientError as exc:
            logger.warning("MCP get_leave_balance failed: %s", exc)
            payload = {"status": "unavailable", "code": "mcp_unavailable", "error": str(exc)}
        except Exception as exc:
            logger.exception("Unexpected error in get_leave_balance node")
            payload = {
                "status": "error",
                "code": "mcp_error",
                "error": f"Leave balance lookup failed ({type(exc).__name__}).",
            }

        mcp_results["leave_balance"] = payload
        return {"mcp_result": mcp_results}

    async def get_leave_requests_node(state: AgentState) -> dict[str, Any]:
        mcp_results = dict(state.get("mcp_result") or {})
        employee_id = state.get("employee_id")
        if not employee_id:
            mcp_results["leave_requests"] = {
                "status": "error",
                "code": "missing_employee_id",
                "error": "No explicit employee_id was provided.",
            }
            return {"mcp_result": mcp_results}

        details = state.get("classification_details") or {}
        request_status = details.get("request_status")
        limit = int(details.get("limit") or 10)
        try:
            client = dependencies.mcp_client_factory()
            payload = await client.get_leave_requests(
                employee_id=employee_id,
                status=request_status,
                limit=limit,
            )
        except MCPClientError as exc:
            logger.warning("MCP get_leave_requests failed: %s", exc)
            payload = {"status": "unavailable", "code": "mcp_unavailable", "error": str(exc)}
        except Exception as exc:
            logger.exception("Unexpected error in get_leave_requests node")
            payload = {
                "status": "error",
                "code": "mcp_error",
                "error": f"Leave requests lookup failed ({type(exc).__name__}).",
            }

        mcp_results["leave_requests"] = payload
        return {"mcp_result": mcp_results}

    async def create_support_ticket_node(state: AgentState) -> dict[str, Any]:
        mcp_results = dict(state.get("mcp_result") or {})
        details = state.get("classification_details") or {}
        ticket = details.get("ticket_details") or state.get("ticket_draft") or {}

        category = str(ticket.get("category") or "").strip().upper()
        subject = str(ticket.get("subject") or "").strip()
        description = str(ticket.get("description") or "").strip()
        priority = str(ticket.get("priority") or "medium").strip().lower()
        employee_id = state.get("employee_id")

        try:
            client = dependencies.mcp_client_factory()
            payload = await client.create_support_ticket(
                category=category,
                subject=subject,
                description=description,
                priority=priority,
                employee_id=employee_id,
            )
        except MCPClientError as exc:
            logger.warning("MCP create_support_ticket failed: %s", exc)
            payload = {"status": "unavailable", "code": "mcp_unavailable", "error": str(exc)}
        except Exception as exc:
            logger.exception("Unexpected error in create_support_ticket node")
            payload = {
                "status": "error",
                "code": "mcp_error",
                "error": f"Support ticket creation failed ({type(exc).__name__}).",
            }

        mcp_results["support_ticket"] = payload
        return {"mcp_result": mcp_results}

    def combine_results(state: AgentState) -> dict[str, Any]:
        """Bundle retrieved policy and employee results separately for composition."""
        return {
            "combined_context": {
                "policy": state.get("rag_result"),
                "employee_data": state.get("mcp_result"),
            }
        }

    async def compose_response_node(state: AgentState) -> dict[str, Any]:
        answer, status, sources = await asyncio.to_thread(
            dependencies.response_composer,
            state,
            use_llm=dependencies.use_llm,
        )
        return {
            "final_answer": answer,
            "status": status,
            "sources": sources,
        }

    workflow = StateGraph(AgentState)
    workflow.add_node("classify_question", classify_question)
    workflow.add_node("route_question", route_question)
    workflow.add_node("retrieve_policy", retrieve_policy)
    workflow.add_node("get_employee_profile", get_employee_profile_node)
    workflow.add_node("get_leave_balance", get_leave_balance_node)
    workflow.add_node("get_leave_requests", get_leave_requests_node)
    workflow.add_node("create_support_ticket", create_support_ticket_node)
    workflow.add_node("combine_results", combine_results)
    workflow.add_node("compose_response", compose_response_node)

    workflow.add_edge(START, "classify_question")
    workflow.add_edge("classify_question", "route_question")

    workflow.add_conditional_edges(
        "route_question",
        _next_node_after_route,
        {
            "retrieve_policy": "retrieve_policy",
            "get_employee_profile": "get_employee_profile",
            "get_leave_balance": "get_leave_balance",
            "get_leave_requests": "get_leave_requests",
            "create_support_ticket": "create_support_ticket",
            "compose_response": "compose_response",
        },
    )

    workflow.add_edge("create_support_ticket", "combine_results")

    for node_name in (
        "retrieve_policy",
        "get_employee_profile",
        "get_leave_balance",
        "get_leave_requests",
    ):
        workflow.add_conditional_edges(
            node_name,
            _next_node_after_tool,
            {
                "get_employee_profile": "get_employee_profile",
                "get_leave_balance": "get_leave_balance",
                "get_leave_requests": "get_leave_requests",
                "combine_results": "combine_results",
            },
        )

    workflow.add_edge("combine_results", "compose_response")
    workflow.add_edge("compose_response", END)

    return workflow.compile()


async def run_agent_query(
    question: str,
    employee_id: Optional[str] = None,
    conversation_id: Optional[str] = None,
    confirm_ticket_creation: bool = False,
    deps: AgentDependencies | None = None,
) -> dict[str, Any]:
    """Execute one turn of the compiled NexusDesk AI LangGraph workflow."""
    cleaned_question = question.strip()
    if not cleaned_question:
        raise ValueError("Question must be a non-empty string.")

    resolved_conversation_id = (
        conversation_id.strip()
        if conversation_id and conversation_id.strip()
        else str(uuid.uuid4())
    )
    resolved_employee_id = (
        employee_id.strip().upper()
        if employee_id and employee_id.strip()
        else None
    )

    initial_state: AgentState = {
        "conversation_id": resolved_conversation_id,
        "user_question": cleaned_question,
        "employee_id": resolved_employee_id,
        "confirm_ticket_creation": bool(confirm_ticket_creation),
        "sources": [],
    }

    graph = build_agent_graph(deps=deps)
    final_state = await graph.ainvoke(initial_state)

    return {
        "conversation_id": final_state.get("conversation_id", resolved_conversation_id),
        "intent": final_state.get("classified_intent") or "unclear",
        "route": final_state.get("selected_route") or "clarify_intent",
        "answer": final_state.get("final_answer") or "",
        "status": final_state.get("status") or "error",
        "sources": final_state.get("sources") or [],
        "ticket_draft": final_state.get("ticket_draft"),
    }
