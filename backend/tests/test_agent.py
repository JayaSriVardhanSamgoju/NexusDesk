"""Deterministic unit and API tests for Phase 4 LangGraph orchestration."""

from __future__ import annotations

import asyncio
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.testclient import TestClient

from app.agent.classifier import classify_with_rules, extract_employee_id
from app.agent.graph import AgentDependencies, run_agent_query
from app.api.agent import get_agent_dependencies
from app.main import app
from app.services.mcp_client import MCPConnectionError


def _make_mock_mcp_client() -> MagicMock:
    client = MagicMock()
    client.get_employee_profile = AsyncMock(
        return_value={
            "status": "ok",
            "data": {
                "employee_id": "EMP001",
                "full_name": "Elena Morales",
                "department": "Executive",
                "job_title": "VP of Engineering",
                "employment_status": "active",
                "joining_date": "2019-03-11",
                "work_location": "Austin, TX (Hybrid)",
                "manager": None,
            },
        }
    )
    client.get_leave_balance = AsyncMock(
        return_value={
            "status": "ok",
            "data": {
                "employee_id": "EMP001",
                "balances": [
                    {
                        "leave_type": "annual",
                        "allocated_days": 23.0,
                        "used_days": 8.0,
                        "pending_days": 0.0,
                        "remaining_days": 15.0,
                    }
                ],
            },
        }
    )
    client.get_leave_requests = AsyncMock(
        return_value={
            "status": "ok",
            "data": {
                "employee_id": "EMP003",
                "status_filter": "pending",
                "count": 0,
                "requests": [],
            },
        }
    )
    return client


def _make_rag_mock(status: str = "answered") -> MagicMock:
    if status == "insufficient_context":
        return MagicMock(
            return_value={
                "question": "test",
                "answer": "I could not find relevant information.",
                "status": "insufficient_context",
                "sources": [],
                "retrieved_chunks": 0,
            }
        )
    if status == "generation_unavailable":
        return MagicMock(
            return_value={
                "question": "test",
                "answer": "Groq credentials not configured.",
                "status": "generation_unavailable",
                "sources": [
                    {
                        "document": "leave_policy.md",
                        "policy_id": "HR-POL-001",
                        "section": "Annual Leave",
                    }
                ],
                "retrieved_chunks": 1,
            }
        )
    return MagicMock(
        return_value={
            "question": "test",
            "answer": "Full-time employees receive 20 paid annual leave days (leave_policy.md, Annual Leave).",
            "status": "answered",
            "sources": [
                {
                    "document": "leave_policy.md",
                    "policy_id": "HR-POL-001",
                    "section": "Annual Leave",
                }
            ],
            "retrieved_chunks": 2,
        }
    )


def test_explicit_employee_id_extraction_never_invents() -> None:
    assert extract_employee_id("What is emp005's department?") == "EMP005"
    assert extract_employee_id("How much leave do I have left?") is None


@pytest.mark.parametrize(
    ("question", "expected_intent"),
    [
        ("What is the annual leave policy?", "policy_question"),
        ("What is EMP001's department?", "employee_profile"),
        ("Show EMP002's annual leave balance.", "leave_balance"),
        ("What are EMP003's pending leave requests?", "leave_requests"),
        (
            "How many annual leave days are allowed, and what is EMP001's remaining balance?",
            "combined_question",
        ),
        ("What is the weather today?", "out_of_scope"),
        ("hi", "unclear"),
    ],
)
def test_rule_based_classifier_all_intents(question: str, expected_intent: str) -> None:
    result = classify_with_rules(question)
    assert result.intent == expected_intent
    assert result.source == "rule_based_fallback"


def test_policy_question_routes_only_to_rag_with_citations() -> None:
    rag_mock = _make_rag_mock("answered")
    mcp_mock = _make_mock_mcp_client()
    deps = AgentDependencies(
        rag_service=rag_mock,
        mcp_client_factory=lambda: mcp_mock,
        use_llm=False,
    )

    out = asyncio.run(run_agent_query("What is the annual leave policy?", deps=deps))
    assert out["intent"] == "policy_question"
    assert out["route"] == "rag_only"
    assert out["status"] == "answered"
    assert out["sources"][0]["source_type"] == "policy_rag"
    assert out["sources"][0]["policy_id"] == "HR-POL-001"
    rag_mock.assert_called_once()
    mcp_mock.get_employee_profile.assert_not_awaited()
    mcp_mock.get_leave_balance.assert_not_awaited()
    mcp_mock.get_leave_requests.assert_not_awaited()


def test_employee_routes_invoke_only_matching_mcp_tool() -> None:
    rag_mock = _make_rag_mock("answered")
    mcp_mock = _make_mock_mcp_client()
    deps = AgentDependencies(
        rag_service=rag_mock,
        mcp_client_factory=lambda: mcp_mock,
        use_llm=False,
    )

    prof = asyncio.run(run_agent_query("What is EMP001's department?", deps=deps))
    assert prof["route"] == "mcp_profile"
    assert prof["status"] == "answered"
    assert "Executive" in prof["answer"]
    assert prof["sources"] == [
        {"source_type": "employee_mcp", "tool": "get_employee_profile", "employee_id": "EMP001"}
    ]
    rag_mock.assert_not_called()

    bal = asyncio.run(run_agent_query("Show EMP001's annual leave balance.", deps=deps))
    assert bal["route"] == "mcp_balance"
    assert "15.0 days remaining" in bal["answer"]

    reqs = asyncio.run(run_agent_query("What are EMP003's pending leave requests?", deps=deps))
    assert reqs["route"] == "mcp_requests"
    assert reqs["status"] == "answered"
    mcp_mock.get_leave_requests.assert_awaited_once_with(
        employee_id="EMP003",
        status="pending",
        limit=10,
    )


def test_missing_employee_id_asks_for_clarification_without_tool_call() -> None:
    rag_mock = _make_rag_mock()
    mcp_mock = _make_mock_mcp_client()
    deps = AgentDependencies(
        rag_service=rag_mock,
        mcp_client_factory=lambda: mcp_mock,
        use_llm=False,
    )

    out = asyncio.run(run_agent_query("Show my leave balance.", deps=deps))
    assert out["intent"] == "leave_balance"
    assert out["route"] == "clarify_employee_id"
    assert out["status"] == "needs_clarification"
    assert out["sources"] == []
    assert "EMP001" in out["answer"]
    mcp_mock.get_leave_balance.assert_not_awaited()
    rag_mock.assert_not_called()


def test_combined_question_calls_rag_and_only_needed_mcp_tool() -> None:
    rag_mock = _make_rag_mock("answered")
    mcp_mock = _make_mock_mcp_client()
    deps = AgentDependencies(
        rag_service=rag_mock,
        mcp_client_factory=lambda: mcp_mock,
        use_llm=False,
    )

    out = asyncio.run(
        run_agent_query(
            "How many annual leave days are allowed, and what is EMP001's remaining balance?",
            deps=deps,
        )
    )
    assert out["intent"] == "combined_question"
    assert out["route"] == "combined"
    assert out["status"] == "answered"
    assert "Policy Information:" in out["answer"]
    assert "Employee-Specific Data:" in out["answer"]
    rag_mock.assert_called_once()
    mcp_mock.get_leave_balance.assert_awaited_once()
    mcp_mock.get_employee_profile.assert_not_awaited()
    mcp_mock.get_leave_requests.assert_not_awaited()
    source_types = {s["source_type"] for s in out["sources"]}
    assert source_types == {"policy_rag", "employee_mcp"}


def test_out_of_scope_and_unclear_skip_all_tools() -> None:
    rag_mock = _make_rag_mock()
    mcp_mock = _make_mock_mcp_client()
    deps = AgentDependencies(
        rag_service=rag_mock,
        mcp_client_factory=lambda: mcp_mock,
        use_llm=False,
    )

    oos = asyncio.run(run_agent_query("What is the weather today?", deps=deps))
    assert oos["intent"] == "out_of_scope"
    assert oos["route"] == "out_of_scope"
    assert oos["status"] == "out_of_scope"
    assert oos["sources"] == []

    unclear = asyncio.run(run_agent_query("hello", deps=deps))
    assert unclear["intent"] == "unclear"
    assert unclear["route"] == "clarify_intent"
    assert unclear["status"] == "needs_clarification"

    rag_mock.assert_not_called()
    mcp_mock.get_employee_profile.assert_not_awaited()
    mcp_mock.get_leave_balance.assert_not_awaited()
    mcp_mock.get_leave_requests.assert_not_awaited()


def test_rag_insufficient_context_and_groq_unavailable_handling() -> None:
    mcp_mock = _make_mock_mcp_client()

    insufficient_deps = AgentDependencies(
        rag_service=_make_rag_mock("insufficient_context"),
        mcp_client_factory=lambda: mcp_mock,
        use_llm=False,
    )
    ins = asyncio.run(
        run_agent_query("What is the cryptocurrency trading bonus policy?", deps=insufficient_deps)
    )
    assert ins["status"] == "insufficient_context"
    assert ins["sources"] == []

    no_groq_deps = AgentDependencies(
        rag_service=_make_rag_mock("generation_unavailable"),
        mcp_client_factory=lambda: mcp_mock,
        use_llm=False,
    )
    gen = asyncio.run(run_agent_query("What is the annual leave policy?", deps=no_groq_deps))
    assert gen["status"] == "generation_unavailable"
    assert len(gen["sources"]) == 1
    assert gen["sources"][0]["document"] == "leave_policy.md"


def test_mcp_unavailable_does_not_crash_or_fabricate_success() -> None:
    rag_mock = _make_rag_mock("answered")
    failing_mcp = _make_mock_mcp_client()
    failing_mcp.get_leave_balance = AsyncMock(
        side_effect=MCPConnectionError("Unable to connect to MCP server.")
    )
    deps = AgentDependencies(
        rag_service=rag_mock,
        mcp_client_factory=lambda: failing_mcp,
        use_llm=False,
    )

    solo = asyncio.run(run_agent_query("Show EMP001's leave balance.", deps=deps))
    assert solo["status"] == "error"
    assert "could not be retrieved" in solo["answer"].lower()
    assert solo["sources"] == []

    combined = asyncio.run(
        run_agent_query(
            "How many annual leave days are allowed, and what is EMP001's remaining balance?",
            deps=deps,
        )
    )
    assert combined["status"] == "partial"
    assert "Policy Information:" in combined["answer"]
    assert "could not be retrieved" in combined["answer"].lower()


def test_fastapi_agent_endpoint_validation_and_response() -> None:
    rag_mock = _make_rag_mock("answered")
    mcp_mock = _make_mock_mcp_client()
    app.dependency_overrides[get_agent_dependencies] = lambda: AgentDependencies(
        rag_service=rag_mock,
        mcp_client_factory=lambda: mcp_mock,
        use_llm=False,
    )
    try:
        client = TestClient(app)

        bad_q = client.post("/api/v1/agent/query", json={"question": " "})
        assert bad_q.status_code == 200
        assert bad_q.json()["status"] == "blocked"
        assert bad_q.json()["guardrails"]["input_reason_code"] == "empty_input"

        bad_emp = client.post(
            "/api/v1/agent/query",
            json={"question": "Show balance", "employee_id": "DROP TABLE;"},
        )
        assert bad_emp.status_code == 422

        ok = client.post(
            "/api/v1/agent/query",
            json={
                "question": "How many annual leave days are allowed, and what is EMP001's remaining balance?",
                "conversation_id": "conv-test-001",
            },
        )
        assert ok.status_code == 200
        body = ok.json()
        assert body["conversation_id"] == "conv-test-001"
        assert body["intent"] == "combined_question"
        assert body["route"] == "combined"
        assert body["status"] == "answered"
        assert len(body["sources"]) == 2
    finally:
        app.dependency_overrides.clear()
