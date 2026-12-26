"""FastAPI verification router backed strictly by the standalone MCP server."""

from __future__ import annotations

import logging
from typing import Any, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from app.services.mcp_client import (
    MCPConnectionError,
    MCPToolError,
    NexusDeskMCPClient,
    get_mcp_client,
)

logger = logging.getLogger("nexusdesk.api.mcp")

router = APIRouter(prefix="/mcp", tags=["MCP"])


class MCPStatusResponse(BaseModel):
    """Connectivity and tool registration status reported by MCP server."""

    connected: bool
    transport: str
    server_url: str
    tools: list[str]
    error: Optional[str] = None


class EmployeeProfileRequest(BaseModel):
    """Request schema for POST /api/v1/mcp/employee-profile."""

    employee_id: str = Field(..., min_length=3, max_length=20)


class LeaveBalanceRequest(BaseModel):
    """Request schema for POST /api/v1/mcp/leave-balance."""

    employee_id: str = Field(..., min_length=3, max_length=20)
    leave_type: Optional[str] = Field(default=None, max_length=40)


class LeaveRequestsRequest(BaseModel):
    """Request schema for POST /api/v1/mcp/leave-requests."""

    employee_id: str = Field(..., min_length=3, max_length=20)
    status: Optional[str] = Field(default=None, max_length=20)
    limit: int = Field(default=10, ge=1, le=50)


class MCPToolResponse(BaseModel):
    """Normalized envelope returned by MCP verification endpoints."""

    status: Literal["ok"]
    data: dict[str, Any]


def _unwrap_mcp_payload(payload: dict[str, Any]) -> MCPToolResponse:
    """Translate structured MCP tool results into appropriate HTTP responses."""
    tool_status = payload.get("status")
    if tool_status == "ok" and isinstance(payload.get("data"), dict):
        return MCPToolResponse(status="ok", data=payload["data"])

    error_message = str(payload.get("error") or "MCP tool returned an error.")
    code = payload.get("code")

    if tool_status == "not_found" or code == "employee_not_found":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=error_message)
    if code == "invalid_input":
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=error_message,
        )
    if tool_status == "unavailable" or code == "database_unavailable":
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=error_message,
        )

    raise HTTPException(
        status_code=status.HTTP_502_BAD_GATEWAY,
        detail=error_message,
    )


@router.get("/status", response_model=MCPStatusResponse)
async def mcp_status(
    client: NexusDeskMCPClient = Depends(get_mcp_client),
) -> MCPStatusResponse:
    """Check connectivity to the standalone MCP server and list registered tools."""
    result = await client.check_status()
    return MCPStatusResponse(**result)


@router.post("/employee-profile", response_model=MCPToolResponse)
async def get_employee_profile(
    payload: EmployeeProfileRequest,
    client: NexusDeskMCPClient = Depends(get_mcp_client),
) -> MCPToolResponse:
    """Fetch an employee profile strictly via the MCP server."""
    try:
        result = await client.get_employee_profile(payload.employee_id)
    except MCPConnectionError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        )
    except MCPToolError as exc:
        logger.warning("MCP employee-profile error: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        )
    return _unwrap_mcp_payload(result)


@router.post("/leave-balance", response_model=MCPToolResponse)
async def get_leave_balance(
    payload: LeaveBalanceRequest,
    client: NexusDeskMCPClient = Depends(get_mcp_client),
) -> MCPToolResponse:
    """Fetch employee leave balances strictly via the MCP server."""
    try:
        result = await client.get_leave_balance(
            employee_id=payload.employee_id,
            leave_type=payload.leave_type,
        )
    except MCPConnectionError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        )
    except MCPToolError as exc:
        logger.warning("MCP leave-balance error: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        )
    return _unwrap_mcp_payload(result)


@router.post("/leave-requests", response_model=MCPToolResponse)
async def get_leave_requests(
    payload: LeaveRequestsRequest,
    client: NexusDeskMCPClient = Depends(get_mcp_client),
) -> MCPToolResponse:
    """Fetch employee leave requests strictly via the MCP server."""
    try:
        result = await client.get_leave_requests(
            employee_id=payload.employee_id,
            status=payload.status,
            limit=payload.limit,
        )
    except MCPConnectionError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        )
    except MCPToolError as exc:
        logger.warning("MCP leave-requests error: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        )
    return _unwrap_mcp_payload(result)
