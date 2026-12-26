"""End-to-end LangGraph integration test using real RAG and real MCP server/client."""

from __future__ import annotations

import asyncio
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest
from sqlalchemy import create_engine, text

PROJECT_ROOT = Path(__file__).resolve().parents[2]

from app.agent.graph import AgentDependencies, run_agent_query
from app.rag.generator import GroundedAnswerGenerator
from app.rag.service import answer_policy_question
from app.services.mcp_client import NexusDeskMCPClient


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _seed_sqlite_for_agent(db_path: Path) -> str:
    url = f"sqlite:///{db_path.as_posix()}"
    engine = create_engine(url, future=True)
    with engine.begin() as conn:
        conn.execute(
            text(
                """
                CREATE TABLE employees (
                    employee_id TEXT PRIMARY KEY,
                    full_name TEXT NOT NULL,
                    email TEXT NOT NULL UNIQUE,
                    department TEXT NOT NULL,
                    job_title TEXT NOT NULL,
                    manager_id TEXT NULL,
                    employment_status TEXT NOT NULL,
                    joining_date TEXT NOT NULL,
                    work_location TEXT NOT NULL
                )
                """
            )
        )
        conn.execute(
            text(
                """
                CREATE TABLE leave_balances (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    employee_id TEXT NOT NULL,
                    leave_type TEXT NOT NULL,
                    allocated_days REAL NOT NULL,
                    used_days REAL NOT NULL DEFAULT 0,
                    pending_days REAL NOT NULL DEFAULT 0,
                    updated_at TEXT NOT NULL,
                    UNIQUE (employee_id, leave_type)
                )
                """
            )
        )
        conn.execute(
            text(
                """
                CREATE TABLE leave_requests (
                    request_id TEXT PRIMARY KEY,
                    employee_id TEXT NOT NULL,
                    leave_type TEXT NOT NULL,
                    start_date TEXT NOT NULL,
                    end_date TEXT NOT NULL,
                    total_days REAL NOT NULL,
                    request_status TEXT NOT NULL,
                    submitted_at TEXT NOT NULL,
                    manager_comments TEXT NULL
                )
                """
            )
        )
        conn.execute(
            text(
                """
                INSERT INTO employees VALUES
                ('EMP001', 'Elena Morales', 'elena.morales@example.com', 'Executive', 'VP of Engineering', NULL, 'active', '2019-03-11', 'Austin, TX (Hybrid)'),
                ('EMP002', 'Marcus Chen', 'marcus.chen@example.com', 'Human Resources', 'Director of People Ops', NULL, 'active', '2020-01-20', 'Austin, TX (Hybrid)'),
                ('EMP003', 'Priya Nair', 'priya.nair@example.com', 'IT Security', 'Head of IT Security', NULL, 'active', '2020-07-06', 'Chicago, IL (Hybrid)')
                """
            )
        )
        conn.execute(
            text(
                """
                INSERT INTO leave_balances (employee_id, leave_type, allocated_days, used_days, pending_days, updated_at) VALUES
                ('EMP001', 'annual', 23.0, 8.0, 0.0, '2026-12-01T09:00:00Z'),
                ('EMP002', 'annual', 23.0, 10.0, 2.0, '2026-12-01T09:00:00Z')
                """
            )
        )
    engine.dispose()
    return url


@pytest.fixture(scope="module")
def agent_mcp_server_url(tmp_path_factory: pytest.TempPathFactory):
    tmp_dir = tmp_path_factory.mktemp("agent_mcp_integration")
    db_url = _seed_sqlite_for_agent(tmp_dir / "agent_hr.db")
    log_path = tmp_dir / "mcp_agent.log"
    port = _find_free_port()

    env = os.environ.copy()
    env["DATABASE_URL"] = db_url
    env["MCP_HOST"] = "127.0.0.1"
    env["MCP_PORT"] = str(port)
    env["MCP_ALLOWED_HOSTS"] = f"127.0.0.1:*,localhost:*,127.0.0.1:{port}"
    env["PYTHONPATH"] = str(PROJECT_ROOT)

    log_file = log_path.open("w", encoding="utf-8")
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "mcp_server.server",
            "--transport",
            "streamable-http",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
        ],
        cwd=str(PROJECT_ROOT),
        env=env,
        stdout=log_file,
        stderr=subprocess.STDOUT,
        text=True,
    )

    deadline = time.time() + 15.0
    ready = False
    while time.time() < deadline:
        if proc.poll() is not None:
            log_file.flush()
            output = log_path.read_text(encoding="utf-8", errors="replace")
            log_file.close()
            raise RuntimeError(f"MCP server exited early.\nLOG: {output}")
        try:
            if httpx.get(f"http://127.0.0.1:{port}/health", timeout=1.0).status_code == 200:
                ready = True
                break
        except Exception:
            time.sleep(0.25)

    if not ready:
        proc.terminate()
        log_file.close()
        raise RuntimeError("MCP server did not become ready in time.")

    try:
        yield f"http://127.0.0.1:{port}/mcp"
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
        log_file.close()


def test_compiled_graph_with_real_rag_and_real_mcp_without_groq(
    agent_mcp_server_url: str,
) -> None:
    """Run the compiled LangGraph workflow end-to-end with zero paid LLM calls."""
    deps = AgentDependencies(
        rag_service=lambda q: answer_policy_question(
            query=q,
            generator=GroundedAnswerGenerator(api_key=""),
        ),
        mcp_client_factory=lambda: NexusDeskMCPClient(
            server_url=agent_mcp_server_url,
            timeout_seconds=10.0,
        ),
        use_llm=False,
    )

    # Combined question hits BOTH real ChromaDB RAG and real MCP Streamable HTTP server.
    combined = asyncio.run(
        run_agent_query(
            "How many annual leave days are allowed, and what is EMP001's remaining balance?",
            deps=deps,
        )
    )
    assert combined["intent"] == "combined_question"
    assert combined["route"] == "combined"
    assert combined["status"] == "partial"  # Groq disabled explicitly -> honest partial status
    assert "Policy Information:" in combined["answer"]
    assert "Employee-Specific Data:" in combined["answer"]
    assert "15.0 days remaining" in combined["answer"]
    source_types = {s["source_type"] for s in combined["sources"]}
    assert source_types == {"policy_rag", "employee_mcp"}

    # Unanswerable policy question returns insufficient_context cleanly.
    unanswerable = asyncio.run(
        run_agent_query("What is the cryptocurrency trading bonus policy?", deps=deps)
    )
    assert unanswerable["intent"] == "policy_question"
    assert unanswerable["status"] == "insufficient_context"
    assert unanswerable["sources"] == []

    # Out-of-scope question invokes neither RAG nor MCP.
    oos = asyncio.run(run_agent_query("What is the weather today?", deps=deps))
    assert oos["intent"] == "out_of_scope"
    assert oos["status"] == "out_of_scope"
    assert oos["sources"] == []
