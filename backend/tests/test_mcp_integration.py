"""Real end-to-end MCP protocol integration tests (client -> standalone server -> DB)."""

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
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

PROJECT_ROOT = Path(__file__).resolve().parents[2]

from app.api.mcp import get_mcp_client
from app.main import app
from app.services.mcp_client import MCPConnectionError, NexusDeskMCPClient


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _seed_temp_sqlite(db_path: Path) -> str:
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
                ('EMP005', 'Aisha Patel', 'aisha.patel@example.com', 'Engineering', 'Senior Backend Engineer', 'EMP001', 'active', '2021-05-17', 'Austin, TX (Hybrid)'),
                ('EMP006', 'Liam OConnor', 'liam.oconnor@example.com', 'Engineering', 'Frontend Engineer', 'EMP001', 'active', '2023-09-04', 'Remote - Denver, CO')
                """
            )
        )
        conn.execute(
            text(
                """
                INSERT INTO leave_balances (employee_id, leave_type, allocated_days, used_days, pending_days, updated_at) VALUES
                ('EMP005', 'annual', 23.0, 9.0, 4.0, '2026-12-10T10:30:00Z'),
                ('EMP005', 'sick', 12.0, 2.0, 0.0, '2026-12-10T10:30:00Z')
                """
            )
        )
        conn.execute(
            text(
                """
                INSERT INTO leave_requests VALUES
                ('REQ-2026-004', 'EMP005', 'annual', '2026-12-28', '2026-12-31', 4.0, 'pending', '2026-12-10T10:30:00Z', 'INTERNAL_SECRET_COMMENT'),
                ('REQ-2026-007', 'EMP006', 'annual', '2026-10-12', '2026-10-16', 5.0, 'rejected', '2026-10-05T13:40:00Z', 'REJECTED_INTERNAL_NOTE')
                """
            )
        )
    engine.dispose()
    return url


@pytest.fixture(scope="module")
def live_mcp_server(tmp_path_factory: pytest.TempPathFactory):
    """Spawn the real standalone MCP server subprocess backed by a test DB."""
    tmp_dir = tmp_path_factory.mktemp("mcp_integration")
    db_path = tmp_dir / "integration.db"
    log_path = tmp_dir / "mcp_server.log"
    db_url = _seed_temp_sqlite(db_path)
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

    health_url = f"http://127.0.0.1:{port}/health"
    deadline = time.time() + 15.0
    ready = False
    while time.time() < deadline:
        if proc.poll() is not None:
            log_file.flush()
            output = log_path.read_text(encoding="utf-8", errors="replace")
            log_file.close()
            raise RuntimeError(f"MCP server exited early.\nLOG: {output}")
        try:
            resp = httpx.get(health_url, timeout=1.0)
            if resp.status_code == 200:
                ready = True
                break
        except Exception:
            time.sleep(0.25)

    if not ready:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
        log_file.flush()
        output = log_path.read_text(encoding="utf-8", errors="replace")
        log_file.close()
        raise RuntimeError(f"MCP server did not become healthy.\nLOG: {output}")

    try:
        yield f"http://127.0.0.1:{port}/mcp"
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
        log_file.close()


def test_real_mcp_client_server_tool_registration_and_calls(live_mcp_server: str) -> None:
    """Exercise genuine Streamable HTTP MCP protocol against standalone server."""
    client = NexusDeskMCPClient(server_url=live_mcp_server, timeout_seconds=10.0)

    async def _run() -> None:
        tools = await client.list_tools()
        assert tools == [
            "create_support_ticket",
            "get_employee_profile",
            "get_leave_balance",
            "get_leave_requests",
        ]

        profile = await client.get_employee_profile("EMP005")
        assert profile["status"] == "ok"
        assert profile["data"]["full_name"] == "Aisha Patel"
        assert profile["data"]["manager"]["employee_id"] == "EMP001"

        missing = await client.get_employee_profile("EMP999")
        assert missing["status"] == "not_found"
        assert missing["code"] == "employee_not_found"

        balance = await client.get_leave_balance("EMP005", leave_type="annual")
        assert balance["status"] == "ok"
        assert balance["data"]["balances"][0]["remaining_days"] == 10.0

        requests = await client.get_leave_requests("EMP006", status="rejected", limit=5)
        assert requests["status"] == "ok"
        assert requests["data"]["count"] == 1
        assert requests["data"]["requests"][0]["request_id"] == "REQ-2026-007"
        assert "REJECTED_INTERNAL_NOTE" not in str(requests)
        assert "manager_comments" not in requests["data"]["requests"][0]

    asyncio.run(_run())


def test_mcp_client_connection_failure() -> None:
    """Unreachable MCP server must raise a sanitized MCPConnectionError."""
    dead_port = _find_free_port()
    client = NexusDeskMCPClient(
        server_url=f"http://127.0.0.1:{dead_port}/mcp",
        timeout_seconds=2.0,
    )
    with pytest.raises(MCPConnectionError):
        asyncio.run(client.list_tools())


def test_fastapi_mcp_endpoints_invoke_live_mcp_server(live_mcp_server: str) -> None:
    """FastAPI /api/v1/mcp/* endpoints must delegate to the real MCP server."""
    app.dependency_overrides[get_mcp_client] = lambda: NexusDeskMCPClient(
        server_url=live_mcp_server,
        timeout_seconds=10.0,
    )
    try:
        http = TestClient(app)

        status_resp = http.get("/api/v1/mcp/status")
        assert status_resp.status_code == 200
        status_body = status_resp.json()
        assert status_body["connected"] is True
        assert "get_employee_profile" in status_body["tools"]

        profile_resp = http.post(
            "/api/v1/mcp/employee-profile",
            json={"employee_id": "EMP005"},
        )
        assert profile_resp.status_code == 200
        assert profile_resp.json()["data"]["department"] == "Engineering"

        not_found_resp = http.post(
            "/api/v1/mcp/employee-profile",
            json={"employee_id": "EMP999"},
        )
        assert not_found_resp.status_code == 404

        balance_resp = http.post(
            "/api/v1/mcp/leave-balance",
            json={"employee_id": "EMP005", "leave_type": "annual"},
        )
        assert balance_resp.status_code == 200
        assert balance_resp.json()["data"]["balances"][0]["remaining_days"] == 10.0

        req_resp = http.post(
            "/api/v1/mcp/leave-requests",
            json={"employee_id": "EMP005", "status": "pending", "limit": 5},
        )
        assert req_resp.status_code == 200
        assert req_resp.json()["data"]["count"] == 1
        assert "INTERNAL_SECRET_COMMENT" not in req_resp.text

        bad_status_resp = http.post(
            "/api/v1/mcp/leave-requests",
            json={"employee_id": "EMP005", "status": "bogus", "limit": 5},
        )
        assert bad_status_resp.status_code == 422

        bad_limit_resp = http.post(
            "/api/v1/mcp/leave-requests",
            json={"employee_id": "EMP005", "limit": 999},
        )
        assert bad_limit_resp.status_code == 422
    finally:
        app.dependency_overrides.clear()


def test_fastapi_mcp_endpoint_returns_503_when_unreachable() -> None:
    """FastAPI should return HTTP 503 when the MCP server cannot be reached."""
    dead_port = _find_free_port()
    app.dependency_overrides[get_mcp_client] = lambda: NexusDeskMCPClient(
        server_url=f"http://127.0.0.1:{dead_port}/mcp",
        timeout_seconds=2.0,
    )
    try:
        http = TestClient(app)
        resp = http.post("/api/v1/mcp/employee-profile", json={"employee_id": "EMP001"})
        assert resp.status_code == 503

        status_resp = http.get("/api/v1/mcp/status")
        assert status_resp.status_code == 200
        assert status_resp.json()["connected"] is False
    finally:
        app.dependency_overrides.clear()
