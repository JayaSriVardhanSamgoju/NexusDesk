"""Unit tests for the standalone MCP server's parameterized database layer."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from sqlalchemy import Engine, create_engine, text

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from mcp_server.database import (
    MAX_LEAVE_REQUEST_LIMIT,
    DatabaseUnavailableError,
    check_database_health,
    fetch_employee_profile,
    fetch_leave_balances,
    fetch_leave_requests,
    validate_employee_id,
    validate_limit,
    validate_request_status,
)


def _create_seeded_sqlite_db(db_path: Path) -> Engine:
    """Create an isolated synthetic SQLite test DB matching PostgreSQL schema."""
    engine = create_engine(
        f"sqlite:///{db_path}",
        future=True,
        connect_args={"check_same_thread": False},
    )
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
                ('EMP005', 'sick', 12.0, 2.0, 0.0, '2026-12-10T10:30:00Z'),
                ('EMP006', 'annual', 20.0, 7.0, 3.0, '2026-12-12T11:00:00Z')
                """
            )
        )
        conn.execute(
            text(
                """
                INSERT INTO leave_requests VALUES
                ('REQ-2026-001', 'EMP005', 'annual', '2026-06-15', '2026-06-19', 5.0, 'approved', '2026-05-20T09:10:00Z', 'PRIVATE_NOTE_1'),
                ('REQ-2026-002', 'EMP005', 'annual', '2026-09-07', '2026-09-10', 4.0, 'approved', '2026-08-18T14:22:00Z', 'PRIVATE_NOTE_2'),
                ('REQ-2026-004', 'EMP005', 'annual', '2026-12-28', '2026-12-31', 4.0, 'pending', '2026-12-10T10:30:00Z', 'PRIVATE_NOTE_3'),
                ('REQ-2026-007', 'EMP006', 'annual', '2026-10-12', '2026-10-16', 5.0, 'rejected', '2026-10-05T13:40:00Z', 'DO_NOT_EXPOSE_COMMENT')
                """
            )
        )
    return engine


@pytest.fixture
def test_engine(tmp_path: Path):
    engine = _create_seeded_sqlite_db(tmp_path / "test_hr.db")
    try:
        yield engine
    finally:
        engine.dispose()


def test_database_health_check(test_engine: Engine) -> None:
    assert check_database_health(engine=test_engine) is True


def test_employee_profile_with_and_without_manager(test_engine: Engine) -> None:
    emp = fetch_employee_profile("emp005", engine=test_engine)
    assert emp is not None
    assert emp["employee_id"] == "EMP005"
    assert emp["full_name"] == "Aisha Patel"
    assert emp["manager"] == {
        "employee_id": "EMP001",
        "full_name": "Elena Morales",
        "job_title": "VP of Engineering",
    }

    vp = fetch_employee_profile("EMP001", engine=test_engine)
    assert vp is not None
    assert vp["manager"] is None


def test_missing_employee_returns_none(test_engine: Engine) -> None:
    assert fetch_employee_profile("EMP999", engine=test_engine) is None
    assert fetch_leave_balances("EMP999", engine=test_engine) is None
    assert fetch_leave_requests("EMP999", engine=test_engine) is None


def test_leave_balance_calculations_and_filtering(test_engine: Engine) -> None:
    all_balances = fetch_leave_balances("EMP005", engine=test_engine)
    assert all_balances is not None
    assert len(all_balances["balances"]) == 2
    by_type = {item["leave_type"]: item for item in all_balances["balances"]}
    # Pending days (4) are deducted from remaining balance: 23 - 9 - 4 = 10
    assert by_type["annual"]["remaining_days"] == 10.0
    assert by_type["sick"]["remaining_days"] == 10.0

    filtered = fetch_leave_balances("EMP005", leave_type="annual", engine=test_engine)
    assert filtered is not None
    assert len(filtered["balances"]) == 1
    assert filtered["balances"][0]["leave_type"] == "annual"


def test_leave_requests_filtering_and_no_manager_comments(test_engine: Engine) -> None:
    pending = fetch_leave_requests("EMP005", status="pending", limit=5, engine=test_engine)
    assert pending is not None
    assert pending["count"] == 1
    assert pending["requests"][0]["request_id"] == "REQ-2026-004"
    assert "manager_comments" not in pending["requests"][0]

    rejected = fetch_leave_requests("EMP006", status="rejected", limit=5, engine=test_engine)
    assert rejected is not None
    assert rejected["count"] == 1
    assert "DO_NOT_EXPOSE_COMMENT" not in str(rejected)

    limited = fetch_leave_requests("EMP005", limit=2, engine=test_engine)
    assert limited is not None
    assert limited["count"] == 2


def test_input_validation_and_injection_defense(test_engine: Engine) -> None:
    with pytest.raises(ValueError):
        validate_employee_id("EMP001' OR '1'='1")
    with pytest.raises(ValueError):
        fetch_employee_profile("EMP001; DROP TABLE employees;--", engine=test_engine)
    with pytest.raises(ValueError):
        validate_request_status("unknown_status")
    with pytest.raises(ValueError):
        validate_limit(0)
    with pytest.raises(ValueError):
        validate_limit(MAX_LEAVE_REQUEST_LIMIT + 1)
    with pytest.raises(ValueError):
        fetch_leave_balances("EMP005", leave_type="sabbatical", engine=test_engine)


def test_database_unavailable_raises_sanitized_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(DatabaseUnavailableError):
        fetch_employee_profile("EMP001")
