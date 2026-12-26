"""Async MCP client wrapper using the official Python MCP SDK.

Connects to the standalone ``mcp_server`` over Streamable HTTP and invokes
its registered HR tools via the genuine MCP protocol (never bypassing MCP
to query PostgreSQL directly).

Future integration note:
    In Phase 4 (LangGraph orchestration), agent tool nodes will inject and
    call ``NexusDeskMCPClient`` methods directly when answering employee-specific
    HR questions.
"""

from __future__ import annotations

import json
import logging
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator

import httpx
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client

from app.config import get_settings

logger = logging.getLogger("nexusdesk.services.mcp_client")


class MCPClientError(RuntimeError):
    """Base exception raised by NexusDeskMCPClient."""


class MCPConnectionError(MCPClientError):
    """Raised when the MCP server cannot be reached or initialized."""


class MCPToolError(MCPClientError):
    """Raised when an MCP tool call fails or returns malformed output."""


def _parse_tool_result(result: Any) -> dict[str, Any]:
    """Decode a CallToolResult into a dictionary payload."""
    structured = getattr(result, "structuredContent", None)
    if isinstance(structured, dict) and structured:
        # FastMCP wraps plain dict returns either directly or under "result".
        if set(structured.keys()) == {"result"} and isinstance(structured["result"], dict):
            return structured["result"]
        return structured

    content = getattr(result, "content", None) or []
    for block in content:
        text = getattr(block, "text", None)
        if isinstance(text, str) and text.strip():
            try:
                parsed = json.loads(text)
                if isinstance(parsed, dict):
                    return parsed
            except json.JSONDecodeError:
                return {"status": "error", "code": "unparsed_output", "error": text.strip()}

    raise MCPToolError("MCP tool returned an empty or unsupported payload.")


class NexusDeskMCPClient:
    """Typed client for invoking NexusDesk standalone HR MCP server tools."""

    def __init__(
        self,
        server_url: str | None = None,
        timeout_seconds: float | None = None,
    ) -> None:
        settings = get_settings()
        self.server_url = (server_url or settings.mcp_server_url).strip()
        self.timeout_seconds = (
            timeout_seconds
            if timeout_seconds is not None
            else float(settings.mcp_timeout_seconds)
        )

    @asynccontextmanager
    async def _session(self) -> AsyncIterator[ClientSession]:
        """Open and cleanly close an MCP Streamable HTTP ClientSession."""
        timeout = httpx.Timeout(
            timeout=self.timeout_seconds,
            connect=min(self.timeout_seconds, 5.0),
        )
        try:
            async with httpx.AsyncClient(timeout=timeout) as http_client:
                async with streamable_http_client(
                    self.server_url,
                    http_client=http_client,
                ) as (read_stream, write_stream, _get_session_id):
                    async with ClientSession(read_stream, write_stream) as session:
                        await session.initialize()
                        yield session
        except MCPClientError:
            raise
        except Exception as exc:
            logger.warning("Failed to connect to MCP server at %s: %s", self.server_url, type(exc).__name__)
            raise MCPConnectionError(
                f"Unable to connect to MCP server ({type(exc).__name__})."
            ) from exc

    async def list_tools(self) -> list[str]:
        """Return tool names registered on the remote MCP server."""
        async with self._session() as session:
            response = await session.list_tools()
            return sorted(tool.name for tool in response.tools)

    async def check_status(self) -> dict[str, Any]:
        """Probe the MCP server over the real MCP protocol and list tools."""
        try:
            tools = await self.list_tools()
            return {
                "connected": True,
                "transport": "streamable-http",
                "server_url": self.server_url,
                "tools": tools,
            }
        except MCPConnectionError as exc:
            return {
                "connected": False,
                "transport": "streamable-http",
                "server_url": self.server_url,
                "tools": [],
                "error": str(exc),
            }

    async def _call_tool(
        self,
        tool_name: str,
        arguments: dict[str, Any],
    ) -> dict[str, Any]:
        async with self._session() as session:
            try:
                result = await session.call_tool(tool_name, arguments=arguments)
            except Exception as exc:
                logger.warning("MCP tool '%s' call failed: %s", tool_name, type(exc).__name__)
                raise MCPToolError(
                    f"MCP tool '{tool_name}' execution failed ({type(exc).__name__})."
                ) from exc

        payload = _parse_tool_result(result)
        if getattr(result, "isError", False) and payload.get("status") == "ok":
            raise MCPToolError(f"MCP tool '{tool_name}' reported an error.")
        return payload

    async def get_employee_profile(self, employee_id: str) -> dict[str, Any]:
        """Invoke the MCP ``get_employee_profile`` tool."""
        return await self._call_tool(
            "get_employee_profile",
            {"employee_id": employee_id},
        )

    async def get_leave_balance(
        self,
        employee_id: str,
        leave_type: str | None = None,
    ) -> dict[str, Any]:
        """Invoke the MCP ``get_leave_balance`` tool."""
        args: dict[str, Any] = {"employee_id": employee_id}
        if leave_type is not None:
            args["leave_type"] = leave_type
        return await self._call_tool("get_leave_balance", args)

    async def get_leave_requests(
        self,
        employee_id: str,
        status: str | None = None,
        limit: int = 10,
    ) -> dict[str, Any]:
        """Invoke the MCP ``get_leave_requests`` tool."""
        args: dict[str, Any] = {
            "employee_id": employee_id,
            "limit": limit,
        }
        if status is not None:
            args["status"] = status
        return await self._call_tool("get_leave_requests", args)

    async def create_support_ticket(
        self,
        category: str,
        subject: str,
        description: str,
        priority: str = "medium",
        employee_id: str | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        """Invoke the MCP ``create_support_ticket`` tool (mock ticket only)."""
        args: dict[str, Any] = {
            "category": category,
            "subject": subject,
            "description": description,
            "priority": priority,
        }
        if employee_id is not None:
            args["employee_id"] = employee_id
        if idempotency_key is not None:
            args["idempotency_key"] = idempotency_key
        return await self._call_tool("create_support_ticket", args)


def get_mcp_client() -> NexusDeskMCPClient:
    """Factory dependency returning a configured NexusDeskMCPClient."""
    return NexusDeskMCPClient()
