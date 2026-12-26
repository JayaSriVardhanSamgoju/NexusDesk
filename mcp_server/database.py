"""Reusable, read-only SQLAlchemy database layer for the NexusDesk MCP server.

All queries are strictly parameterized and scoped to approved read-only HR
views (employees, leave_balances, leave_requests). No dynamic SQL, no
arbitrary table selection, and no write operations are exposed.
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
import threading
import uuid
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import IntegrityError, OperationalError, SQLAlchemyError

logger = logging.getLogger("nexusdesk.mcp.database")

EMPLOYEE_ID_RE = re.compile(r"^[A-Z0-9_-]{3,20}$")
ALLOWED_LEAVE_TYPES = frozenset({"annual", "sick", "parental", "bereavement", "unpaid"})
ALLOWED_REQUEST_STATUSES = frozenset({"pending", "approved", "rejected", "cancelled"})
ALLOWED_TICKET_CATEGORIES = frozenset({"HR", "IT"})
ALLOWED_TICKET_PRIORITIES = frozenset({"low", "medium", "high"})
MIN_TICKET_SUBJECT_LEN = 3
MAX_TICKET_SUBJECT_LEN = 160
MIN_TICKET_DESCRIPTION_LEN = 10
MAX_TICKET_DESCRIPTION_LEN = 2000
MAX_LEAVE_REQUEST_LIMIT = 50
DEFAULT_LEAVE_REQUEST_LIMIT = 10

_ENGINE_LOCK = threading.Lock()
_ENGINE: Engine | None = None
_ENGINE_URL: str | None = None


class DatabaseError(RuntimeError):
    """Sanitized database error safe to surface through MCP responses."""


class DatabaseUnavailableError(DatabaseError):
    """Raised when the database cannot be reached or is not configured."""


def get_database_url() -> str:
    """Read DATABASE_URL from the environment without hardcoded credentials."""
    url = os.getenv("DATABASE_URL", "").strip()
    if not url:
        raise DatabaseUnavailableError(
            "DATABASE_URL environment variable is not configured."
        )
    return url


def _build_engine(database_url: str) -> Engine:
    """Create a pooled SQLAlchemy engine tailored to the URL dialect."""
    if database_url.startswith("sqlite"):
        return create_engine(
            database_url,
            future=True,
            pool_pre_ping=True,
            connect_args={"check_same_thread": False},
        )

    connect_timeout = int(os.getenv("DB_CONNECT_TIMEOUT", "5"))
    return create_engine(
        database_url,
        future=True,
        pool_pre_ping=True,
        pool_size=int(os.getenv("DB_POOL_SIZE", "5")),
        max_overflow=int(os.getenv("DB_MAX_OVERFLOW", "5")),
        pool_timeout=int(os.getenv("DB_POOL_TIMEOUT", "10")),
        connect_args={"connect_timeout": connect_timeout},
    )


def get_engine(database_url: str | None = None) -> Engine:
    """Return a cached, thread-safe SQLAlchemy Engine instance."""
    global _ENGINE, _ENGINE_URL
    resolved_url = (database_url or get_database_url()).strip()

    with _ENGINE_LOCK:
        if _ENGINE is not None and _ENGINE_URL == resolved_url:
            return _ENGINE
        if _ENGINE is not None:
            _ENGINE.dispose()
        _ENGINE = _build_engine(resolved_url)
        _ENGINE_URL = resolved_url
        return _ENGINE


def close_engine() -> None:
    """Dispose the cached SQLAlchemy engine and release pooled connections."""
    global _ENGINE, _ENGINE_URL
    with _ENGINE_LOCK:
        if _ENGINE is not None:
            _ENGINE.dispose()
            _ENGINE = None
            _ENGINE_URL = None


def check_database_health(engine: Engine | None = None) -> bool:
    """Verify database reachability via a lightweight parameterized ping."""
    try:
        db = engine or get_engine()
        with db.connect() as conn:
            conn.execute(text("SELECT 1"))
        return True
    except Exception:
        logger.warning("Database health check failed")
        return False


def validate_employee_id(employee_id: str) -> str:
    """Validate and normalize an employee ID (e.g., EMP001)."""
    if not isinstance(employee_id, str):
        raise ValueError("employee_id must be a string.")
    normalized = employee_id.strip().upper()
    if not EMPLOYEE_ID_RE.match(normalized):
        raise ValueError(
            "Invalid employee_id format. Expected 3-20 alphanumeric, '_' or '-' characters (e.g., EMP001)."
        )
    return normalized


def validate_leave_type(leave_type: str | None) -> str | None:
    """Validate optional leave_type against the explicit allowlist."""
    if leave_type is None or not leave_type.strip():
        return None
    normalized = leave_type.strip().lower()
    if normalized not in ALLOWED_LEAVE_TYPES:
        allowed = ", ".join(sorted(ALLOWED_LEAVE_TYPES))
        raise ValueError(f"Invalid leave_type '{leave_type}'. Allowed values: {allowed}.")
    return normalized


def validate_request_status(status: str | None) -> str | None:
    """Validate optional request status against the explicit allowlist."""
    if status is None or not status.strip():
        return None
    normalized = status.strip().lower()
    if normalized not in ALLOWED_REQUEST_STATUSES:
        allowed = ", ".join(sorted(ALLOWED_REQUEST_STATUSES))
        raise ValueError(f"Invalid status '{status}'. Allowed values: {allowed}.")
    return normalized


def validate_limit(limit: int | None) -> int:
    """Validate result limit against safe bounds."""
    if limit is None:
        return DEFAULT_LEAVE_REQUEST_LIMIT
    if isinstance(limit, bool) or not isinstance(limit, int):
        raise ValueError("limit must be an integer.")
    if limit < 1 or limit > MAX_LEAVE_REQUEST_LIMIT:
        raise ValueError(f"limit must be between 1 and {MAX_LEAVE_REQUEST_LIMIT}.")
    return limit


def _serialize_date(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return str(value)


def _to_float(value: Any) -> float:
    if isinstance(value, Decimal):
        return round(float(value), 2)
    return round(float(value), 2)


def fetch_employee_profile(
    employee_id: str,
    engine: Engine | None = None,
) -> dict[str, Any] | None:
    """Fetch a single employee's profile and manager metadata (parameterized)."""
    emp_id = validate_employee_id(employee_id)
    query = text(
        """
        SELECT
            e.employee_id,
            e.full_name,
            e.department,
            e.job_title,
            e.employment_status,
            e.joining_date,
            e.work_location,
            e.manager_id,
            m.full_name AS manager_name,
            m.job_title AS manager_job_title
        FROM employees e
        LEFT JOIN employees m
            ON e.manager_id = m.employee_id
        WHERE e.employee_id = :employee_id
        """
    )

    try:
        db = engine or get_engine()
        with db.connect() as conn:
            row = conn.execute(query, {"employee_id": emp_id}).mappings().first()
    except DatabaseUnavailableError:
        raise
    except OperationalError as exc:
        logger.exception("Database unavailable during fetch_employee_profile")
        raise DatabaseUnavailableError("Database connection is currently unavailable.") from exc
    except SQLAlchemyError as exc:
        logger.exception("Database query error during fetch_employee_profile")
        raise DatabaseError("Unable to retrieve employee profile.") from exc

    if row is None:
        return None

    manager = None
    if row["manager_id"]:
        manager = {
            "employee_id": str(row["manager_id"]),
            "full_name": str(row["manager_name"]) if row["manager_name"] else None,
            "job_title": str(row["manager_job_title"]) if row["manager_job_title"] else None,
        }

    return {
        "employee_id": str(row["employee_id"]),
        "full_name": str(row["full_name"]),
        "department": str(row["department"]),
        "job_title": str(row["job_title"]),
        "employment_status": str(row["employment_status"]),
        "joining_date": _serialize_date(row["joining_date"]),
        "work_location": str(row["work_location"]),
        "manager": manager,
    }


def _employee_exists(conn: Any, employee_id: str) -> bool:
    result = conn.execute(
        text("SELECT 1 FROM employees WHERE employee_id = :employee_id"),
        {"employee_id": employee_id},
    ).first()
    return result is not None


def fetch_leave_balances(
    employee_id: str,
    leave_type: str | None = None,
    engine: Engine | None = None,
) -> dict[str, Any] | None:
    """Fetch leave balances for an employee with consistent remaining calculation.

    Pending days are deducted from remaining_days:
        remaining_days = max(0, allocated_days - used_days - pending_days)
    """
    emp_id = validate_employee_id(employee_id)
    normalized_type = validate_leave_type(leave_type)

    if normalized_type is not None:
        query = text(
            """
            SELECT
                leave_type,
                allocated_days,
                used_days,
                pending_days,
                updated_at
            FROM leave_balances
            WHERE employee_id = :employee_id
              AND leave_type = :leave_type
            ORDER BY leave_type ASC
            """
        )
        params: dict[str, Any] = {
            "employee_id": emp_id,
            "leave_type": normalized_type,
        }
    else:
        query = text(
            """
            SELECT
                leave_type,
                allocated_days,
                used_days,
                pending_days,
                updated_at
            FROM leave_balances
            WHERE employee_id = :employee_id
            ORDER BY leave_type ASC
            """
        )
        params = {"employee_id": emp_id}

    try:
        db = engine or get_engine()
        with db.connect() as conn:
            if not _employee_exists(conn, emp_id):
                return None
            rows = conn.execute(query, params).mappings().all()
    except DatabaseUnavailableError:
        raise
    except OperationalError as exc:
        logger.exception("Database unavailable during fetch_leave_balances")
        raise DatabaseUnavailableError("Database connection is currently unavailable.") from exc
    except SQLAlchemyError as exc:
        logger.exception("Database query error during fetch_leave_balances")
        raise DatabaseError("Unable to retrieve leave balances.") from exc

    balances: list[dict[str, Any]] = []
    for row in rows:
        allocated = _to_float(row["allocated_days"])
        used = _to_float(row["used_days"])
        pending = _to_float(row["pending_days"])
        remaining = round(max(0.0, allocated - used - pending), 2)
        balances.append(
            {
                "leave_type": str(row["leave_type"]),
                "allocated_days": allocated,
                "used_days": used,
                "pending_days": pending,
                "remaining_days": remaining,
                "updated_at": _serialize_date(row["updated_at"]),
            }
        )

    return {
        "employee_id": emp_id,
        "balance_calculation": "remaining_days = max(0, allocated_days - used_days - pending_days)",
        "balances": balances,
    }


def fetch_leave_requests(
    employee_id: str,
    status: str | None = None,
    limit: int = DEFAULT_LEAVE_REQUEST_LIMIT,
    engine: Engine | None = None,
) -> dict[str, Any] | None:
    """Fetch leave requests for an employee, omitting internal manager_comments."""
    emp_id = validate_employee_id(employee_id)
    normalized_status = validate_request_status(status)
    safe_limit = validate_limit(limit)

    if normalized_status is not None:
        query = text(
            """
            SELECT
                request_id,
                leave_type,
                start_date,
                end_date,
                total_days,
                request_status,
                submitted_at
            FROM leave_requests
            WHERE employee_id = :employee_id
              AND request_status = :status
            ORDER BY submitted_at DESC
            LIMIT :limit
            """
        )
        params: dict[str, Any] = {
            "employee_id": emp_id,
            "status": normalized_status,
            "limit": safe_limit,
        }
    else:
        query = text(
            """
            SELECT
                request_id,
                leave_type,
                start_date,
                end_date,
                total_days,
                request_status,
                submitted_at
            FROM leave_requests
            WHERE employee_id = :employee_id
            ORDER BY submitted_at DESC
            LIMIT :limit
            """
        )
        params = {
            "employee_id": emp_id,
            "limit": safe_limit,
        }

    try:
        db = engine or get_engine()
        with db.connect() as conn:
            if not _employee_exists(conn, emp_id):
                return None
            rows = conn.execute(query, params).mappings().all()
    except DatabaseUnavailableError:
        raise
    except OperationalError as exc:
        logger.exception("Database unavailable during fetch_leave_requests")
        raise DatabaseUnavailableError("Database connection is currently unavailable.") from exc
    except SQLAlchemyError as exc:
        logger.exception("Database query error during fetch_leave_requests")
        raise DatabaseError("Unable to retrieve leave requests.") from exc

    requests = [
        {
            "request_id": str(row["request_id"]),
            "leave_type": str(row["leave_type"]),
            "start_date": _serialize_date(row["start_date"]),
            "end_date": _serialize_date(row["end_date"]),
            "total_days": _to_float(row["total_days"]),
            "request_status": str(row["request_status"]),
            "submitted_at": _serialize_date(row["submitted_at"]),
        }
        for row in rows
    ]

    return {
        "employee_id": emp_id,
        "status_filter": normalized_status,
        "limit": safe_limit,
        "count": len(requests),
        "requests": requests,
    }


def validate_ticket_category(category: str) -> str:
    """Validate ticket category against the explicit allowlist (HR or IT)."""
    if not isinstance(category, str) or not category.strip():
        raise ValueError("category is required and must be 'HR' or 'IT'.")
    normalized = category.strip().upper()
    if normalized not in ALLOWED_TICKET_CATEGORIES:
        raise ValueError(f"Invalid category '{category}'. Allowed values: HR, IT.")
    return normalized


def validate_ticket_priority(priority: str | None) -> str:
    """Validate ticket priority against the explicit allowlist."""
    if priority is None or not str(priority).strip():
        return "medium"
    normalized = str(priority).strip().lower()
    if normalized not in ALLOWED_TICKET_PRIORITIES:
        raise ValueError(f"Invalid priority '{priority}'. Allowed values: low, medium, high.")
    return normalized


def validate_ticket_text(value: str, field_name: str, min_len: int, max_len: int) -> str:
    """Validate required ticket text field lengths."""
    if not isinstance(value, str):
        raise ValueError(f"{field_name} must be a string.")
    cleaned = value.strip()
    if len(cleaned) < min_len:
        raise ValueError(f"{field_name} must be at least {min_len} characters long.")
    if len(cleaned) > max_len:
        raise ValueError(f"{field_name} must not exceed {max_len} characters.")
    return cleaned


def compute_ticket_idempotency_key(
    *,
    category: str,
    subject: str,
    description: str,
    priority: str,
    employee_id: str | None,
) -> str:
    """Compute a deterministic idempotency key to prevent duplicate mock tickets."""
    raw = "|".join(
        [
            (employee_id or "anonymous").upper(),
            category.upper(),
            subject.strip().lower(),
            description.strip().lower(),
            priority.lower(),
        ]
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def create_ticket_record(
    *,
    category: str,
    subject: str,
    description: str,
    priority: str = "medium",
    employee_id: str | None = None,
    idempotency_key: str | None = None,
    engine: Engine | None = None,
) -> dict[str, Any]:
    """Create a mock HR/IT support ticket idempotently using parameterized SQL.

    Returns ``{"employee_not_found": True, "employee_id": emp_id}`` if a supplied
    ``employee_id`` does not exist in the ``employees`` table.
    """
    valid_category = validate_ticket_category(category)
    valid_priority = validate_ticket_priority(priority)
    valid_subject = validate_ticket_text(
        subject, "subject", MIN_TICKET_SUBJECT_LEN, MAX_TICKET_SUBJECT_LEN
    )
    valid_description = validate_ticket_text(
        description, "description", MIN_TICKET_DESCRIPTION_LEN, MAX_TICKET_DESCRIPTION_LEN
    )

    valid_employee_id: str | None = None
    if employee_id is not None and str(employee_id).strip():
        valid_employee_id = validate_employee_id(str(employee_id))

    resolved_key = (
        hashlib.sha256(idempotency_key.strip().encode("utf-8")).hexdigest()[:32]
        if idempotency_key and idempotency_key.strip()
        else compute_ticket_idempotency_key(
            category=valid_category,
            subject=valid_subject,
            description=valid_description,
            priority=valid_priority,
            employee_id=valid_employee_id,
        )
    )

    select_existing = text(
        """
        SELECT
            ticket_id,
            employee_id,
            category,
            subject,
            priority,
            status,
            created_at
        FROM support_tickets
        WHERE idempotency_key = :idempotency_key
        """
    )

    now_iso = datetime.now(timezone.utc)
    new_ticket_id = f"TKT-{now_iso.year}-{uuid.uuid4().hex[:6].upper()}"
    insert_stmt = text(
        """
        INSERT INTO support_tickets (
            ticket_id,
            idempotency_key,
            employee_id,
            category,
            subject,
            description,
            priority,
            status,
            created_at,
            updated_at
        ) VALUES (
            :ticket_id,
            :idempotency_key,
            :employee_id,
            :category,
            :subject,
            :description,
            :priority,
            'open',
            :created_at,
            :updated_at
        )
        """
    )

    try:
        db = engine or get_engine()
        with db.begin() as conn:
            if valid_employee_id is not None and not _employee_exists(conn, valid_employee_id):
                return {"employee_not_found": True, "employee_id": valid_employee_id}

            existing = conn.execute(
                select_existing,
                {"idempotency_key": resolved_key},
            ).mappings().first()
            if existing is not None:
                return {
                    "ticket_id": str(existing["ticket_id"]),
                    "employee_id": str(existing["employee_id"]) if existing["employee_id"] else None,
                    "category": str(existing["category"]),
                    "subject": str(existing["subject"]),
                    "priority": str(existing["priority"]),
                    "status": str(existing["status"]),
                    "created_at": _serialize_date(existing["created_at"]),
                    "duplicate": True,
                }

            conn.execute(
                insert_stmt,
                {
                    "ticket_id": new_ticket_id,
                    "idempotency_key": resolved_key,
                    "employee_id": valid_employee_id,
                    "category": valid_category,
                    "subject": valid_subject,
                    "description": valid_description,
                    "priority": valid_priority,
                    "created_at": now_iso,
                    "updated_at": now_iso,
                },
            )
            return {
                "ticket_id": new_ticket_id,
                "employee_id": valid_employee_id,
                "category": valid_category,
                "subject": valid_subject,
                "priority": valid_priority,
                "status": "open",
                "created_at": now_iso.isoformat(),
                "duplicate": False,
            }
    except IntegrityError:
        # Handle concurrent duplicate submission gracefully by returning existing row.
        try:
            db = engine or get_engine()
            with db.connect() as conn:
                existing = conn.execute(
                    select_existing,
                    {"idempotency_key": resolved_key},
                ).mappings().first()
                if existing is not None:
                    return {
                        "ticket_id": str(existing["ticket_id"]),
                        "employee_id": str(existing["employee_id"]) if existing["employee_id"] else None,
                        "category": str(existing["category"]),
                        "subject": str(existing["subject"]),
                        "priority": str(existing["priority"]),
                        "status": str(existing["status"]),
                        "created_at": _serialize_date(existing["created_at"]),
                        "duplicate": True,
                    }
        except SQLAlchemyError:
            pass
        raise DatabaseError("Unable to create support ticket.")
    except DatabaseUnavailableError:
        raise
    except OperationalError as exc:
        logger.exception("Database unavailable during create_ticket_record")
        raise DatabaseUnavailableError("Database connection is currently unavailable.") from exc
    except SQLAlchemyError as exc:
        logger.exception("Database query error during create_ticket_record")
        raise DatabaseError("Unable to create support ticket.") from exc
