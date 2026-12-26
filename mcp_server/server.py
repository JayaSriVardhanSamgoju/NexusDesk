"""Standalone MCP server exposing read-only HR employee tools over PostgreSQL.

Built with the official Python MCP SDK (FastMCP). Supports:
- ``streamable-http`` (default): designed for Docker Compose DNS and FastAPI clients.
- ``stdio``: available for local CLI or desktop MCP hosts.

Security guarantees:
- Exposes only three strictly read-only, parameterized employee lookup tools.
- No arbitrary SQL execution, dynamic table selection, or schema modification.
- Internal ``manager_comments`` are omitted from ``get_leave_requests`` responses.
- Credentials and raw SQL errors are never returned to callers.
"""

from __future__ import annotations

import argparse
import logging
import os
from typing import Any

from dotenv import load_dotenv
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from starlette.requests import Request
from starlette.responses import JSONResponse

from mcp_server.database import (
    DEFAULT_LEAVE_REQUEST_LIMIT,
    DatabaseError,
    DatabaseUnavailableError,
    check_database_health,
    create_ticket_record,
    fetch_employee_profile,
    fetch_leave_balances,
    fetch_leave_requests,
)

load_dotenv()

logger = logging.getLogger("nexusdesk.mcp.server")

SERVER_NAME = "nexusdesk-hr-mcp"


def _parse_allowed_hosts() -> list[str]:
    raw = os.getenv(
        "MCP_ALLOWED_HOSTS",
        "127.0.0.1:*,localhost:*,mcp-server:*,0.0.0.0:*",
    )
    return [host.strip() for host in raw.split(",") if host.strip()]


def create_mcp_server(
    host: str | None = None,
    port: int | None = None,
    stateless_http: bool = True,
) -> FastMCP:
    """Create and configure the FastMCP server with registered HR tools."""
    resolved_host = host or os.getenv("MCP_HOST", "0.0.0.0")
    resolved_port = port if port is not None else int(os.getenv("MCP_PORT", "8001"))

    mcp = FastMCP(
        name=SERVER_NAME,
        instructions=(
            "Read-only HR database tools for NexusDesk AI demonstration employees. "
            "All data is synthetic. Pending leave days are deducted from remaining balance. "
            "Internal manager comments are intentionally excluded."
        ),
        host=resolved_host,
        port=resolved_port,
        streamable_http_path="/mcp",
        stateless_http=stateless_http,
        json_response=True,
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=_parse_allowed_hosts(),
        ),
    )

    @mcp.custom_route("/health", methods=["GET"])
    async def health(_request: Request) -> JSONResponse:
        """HTTP health endpoint used by Docker Compose and readiness probes."""
        db_ok = check_database_health()
        status_code = 200 if db_ok else 503
        return JSONResponse(
            status_code=status_code,
            content={
                "status": "ok" if db_ok else "degraded",
                "server": SERVER_NAME,
                "database_connected": db_ok,
            },
        )

    @mcp.tool()
    def get_employee_profile(employee_id: str) -> dict[str, Any]:
        """Look up a demonstration employee's profile and manager metadata.

        Args:
            employee_id: Employee identifier such as EMP001.
        """
        try:
            profile = fetch_employee_profile(employee_id)
        except ValueError as exc:
            return {"status": "error", "code": "invalid_input", "error": str(exc)}
        except DatabaseUnavailableError as exc:
            return {"status": "unavailable", "code": "database_unavailable", "error": str(exc)}
        except DatabaseError as exc:
            return {"status": "error", "code": "database_error", "error": str(exc)}

        if profile is None:
            return {
                "status": "not_found",
                "code": "employee_not_found",
                "error": f"No employee found for ID '{employee_id.strip().upper()}'.",
            }
        return {"status": "ok", "data": profile}

    @mcp.tool()
    def get_leave_balance(
        employee_id: str,
        leave_type: str | None = None,
    ) -> dict[str, Any]:
        """Return leave balances for an employee.

        Remaining balance deducts pending days:
            remaining_days = max(0, allocated_days - used_days - pending_days)

        Args:
            employee_id: Employee identifier such as EMP005.
            leave_type: Optional filter (annual, sick, parental, bereavement, unpaid).
        """
        try:
            result = fetch_leave_balances(employee_id=employee_id, leave_type=leave_type)
        except ValueError as exc:
            return {"status": "error", "code": "invalid_input", "error": str(exc)}
        except DatabaseUnavailableError as exc:
            return {"status": "unavailable", "code": "database_unavailable", "error": str(exc)}
        except DatabaseError as exc:
            return {"status": "error", "code": "database_error", "error": str(exc)}

        if result is None:
            return {
                "status": "not_found",
                "code": "employee_not_found",
                "error": f"No employee found for ID '{employee_id.strip().upper()}'.",
            }
        return {"status": "ok", "data": result}

    @mcp.tool()
    def get_leave_requests(
        employee_id: str,
        status: str | None = None,
        limit: int = DEFAULT_LEAVE_REQUEST_LIMIT,
    ) -> dict[str, Any]:
        """Return recent leave requests for an employee (excludes manager comments).

        Args:
            employee_id: Employee identifier such as EMP005.
            status: Optional status filter (pending, approved, rejected, cancelled).
            limit: Maximum number of records to return (1 to 50, default 10).
        """
        try:
            result = fetch_leave_requests(
                employee_id=employee_id,
                status=status,
                limit=limit,
            )
        except ValueError as exc:
            return {"status": "error", "code": "invalid_input", "error": str(exc)}
        except DatabaseUnavailableError as exc:
            return {"status": "unavailable", "code": "database_unavailable", "error": str(exc)}
        except DatabaseError as exc:
            return {"status": "error", "code": "database_error", "error": str(exc)}

        if result is None:
            return {
                "status": "not_found",
                "code": "employee_not_found",
                "error": f"No employee found for ID '{employee_id.strip().upper()}'.",
            }
        return {"status": "ok", "data": result}

    @mcp.tool()
    def create_support_ticket(
        category: str,
        subject: str,
        description: str,
        priority: str = "medium",
        employee_id: str | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        """Create a mock HR or IT support ticket in PostgreSQL (idempotent).

        Args:
            category: Ticket category ('HR' or 'IT').
            subject: Short summary (3-160 characters).
            description: Detailed issue description (10-2000 characters).
            priority: Ticket priority ('low', 'medium', or 'high').
            employee_id: Optional existing employee identifier (e.g., EMP001).
            idempotency_key: Optional caller key to prevent duplicate tickets on retry.
        """
        try:
            result = create_ticket_record(
                category=category,
                subject=subject,
                description=description,
                priority=priority,
                employee_id=employee_id,
                idempotency_key=idempotency_key,
            )
        except ValueError as exc:
            return {"status": "error", "code": "invalid_input", "error": str(exc)}
        except DatabaseUnavailableError as exc:
            return {"status": "unavailable", "code": "database_unavailable", "error": str(exc)}
        except DatabaseError as exc:
            return {"status": "error", "code": "database_error", "error": str(exc)}

        if result.get("employee_not_found"):
            return {
                "status": "not_found",
                "code": "employee_not_found",
                "error": f"No employee found for ID '{result.get('employee_id')}'.",
            }
        return {"status": "ok", "data": result}

    return mcp


def main(argv: list[str] | None = None) -> None:
    """CLI entrypoint for running the standalone NexusDesk MCP server."""
    parser = argparse.ArgumentParser(
        description="Run the NexusDesk AI standalone HR MCP server."
    )
    parser.add_argument(
        "--transport",
        choices=["streamable-http", "stdio"],
        default=os.getenv("MCP_TRANSPORT", "streamable-http"),
        help="MCP transport protocol (default: streamable-http).",
    )
    parser.add_argument(
        "--host",
        default=os.getenv("MCP_HOST", "0.0.0.0"),
        help="Host bind address for streamable-http transport.",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.getenv("MCP_PORT", "8001")),
        help="Port for streamable-http transport.",
    )
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=os.getenv("LOG_LEVEL", "INFO"),
        format="%(levelname)s [%(name)s] %(message)s",
    )

    server = create_mcp_server(host=args.host, port=args.port)
    logger.info(
        "Starting %s using transport='%s' (host=%s, port=%d)",
        SERVER_NAME,
        args.transport,
        args.host,
        args.port,
    )
    server.run(transport=args.transport)


if __name__ == "__main__":
    main()
