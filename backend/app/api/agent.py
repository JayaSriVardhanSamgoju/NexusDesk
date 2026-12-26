"""FastAPI router exposing the guarded Phase 4/5 LangGraph agent endpoint."""

from __future__ import annotations

import logging
import re
import uuid
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, field_validator

from app.agent.graph import AgentDependencies, run_agent_query
from app.guardrails.input_guard import validate_input
from app.guardrails.output_guard import validate_output

logger = logging.getLogger("nexusdesk.api.agent")

router = APIRouter(prefix="/agent", tags=["Agent"])

_EMPLOYEE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{3,20}$")


class AgentQueryRequest(BaseModel):
    """Request payload for POST /api/v1/agent/query."""

    # Allow slightly larger payload envelope so input_guard enforces configurable limits cleanly.
    question: str = Field(..., max_length=10000)
    employee_id: Optional[str] = Field(default=None, max_length=20)
    conversation_id: Optional[str] = Field(default=None, max_length=100)
    confirm_ticket_creation: bool = False

    @field_validator("employee_id")
    @classmethod
    def validate_employee_id(cls, value: Optional[str]) -> Optional[str]:
        if value is None or not value.strip():
            return None
        cleaned = value.strip().upper()
        if not _EMPLOYEE_ID_RE.match(cleaned):
            raise ValueError(
                "employee_id must be 3-20 alphanumeric, '_' or '-' characters (e.g., EMP001)."
            )
        return cleaned


class GuardrailMetadata(BaseModel):
    """Safe, non-sensitive guardrail metadata attached to agent responses."""

    request_id: str
    input_allowed: bool
    input_reason_code: str
    input_risk_level: str
    pii_redacted_in_input: bool = False
    input_redacted_types: list[str] = Field(default_factory=list)
    output_safe: bool = True
    output_reason_code: Optional[str] = None
    pii_redacted_in_output: bool = False
    output_redacted_types: list[str] = Field(default_factory=list)
    credential_leak_blocked: bool = False


class AgentQueryResponse(BaseModel):
    """Structured response returned by POST /api/v1/agent/query."""

    conversation_id: str
    intent: str
    route: str
    answer: str
    status: str
    sources: list[dict[str, Any]]
    guardrails: GuardrailMetadata
    ticket_draft: Optional[dict[str, Any]] = None


def get_agent_dependencies() -> AgentDependencies:
    """Dependency factory returning default production AgentDependencies."""
    return AgentDependencies()


@router.post("/query", response_model=AgentQueryResponse)
async def agent_query(
    payload: AgentQueryRequest,
    deps: AgentDependencies = Depends(get_agent_dependencies),
) -> AgentQueryResponse:
    """Validate input, run LangGraph when allowed, and sanitize output."""
    request_id = str(uuid.uuid4())
    conversation_id = (
        payload.conversation_id.strip()
        if payload.conversation_id and payload.conversation_id.strip()
        else str(uuid.uuid4())
    )

    # 1-4. Input validation, prompt injection detection, PII redaction, scope enforcement.
    input_result = validate_input(payload.question, request_id=request_id)
    if not input_result.allowed:
        is_scope = input_result.reason_code.startswith("out_of_scope")
        return AgentQueryResponse(
            conversation_id=conversation_id,
            intent="out_of_scope" if is_scope else "blocked",
            route="out_of_scope" if is_scope else "guardrail_blocked",
            answer=input_result.user_message or "Your request could not be processed.",
            status="out_of_scope" if is_scope else "blocked",
            sources=[],
            guardrails=GuardrailMetadata(
                request_id=request_id,
                input_allowed=False,
                input_reason_code=input_result.reason_code,
                input_risk_level=input_result.risk_level,
                pii_redacted_in_input=input_result.pii_detected,
                input_redacted_types=input_result.redacted_types,
                output_safe=True,
            ),
        )

    # 5. Invoke compiled LangGraph workflow ONLY with PII-redacted text.
    try:
        agent_result = await run_agent_query(
            question=input_result.sanitized_text,
            employee_id=payload.employee_id,
            conversation_id=conversation_id,
            confirm_ticket_creation=payload.confirm_ticket_creation,
            deps=deps,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        )
    except Exception:
        logger.exception("Unhandled error in /api/v1/agent/query (request_id=%s)", request_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Unable to process the agent request due to an internal error.",
        )

    # 6. Validate and sanitize generated output and source citations.
    output_result = validate_output(
        answer=agent_result["answer"],
        sources=agent_result["sources"],
        request_id=request_id,
    )

    final_status = agent_result["status"] if output_result.safe else "blocked"
    return AgentQueryResponse(
        conversation_id=agent_result["conversation_id"],
        intent=agent_result["intent"],
        route=agent_result["route"],
        answer=output_result.sanitized_answer,
        status=final_status,
        sources=output_result.sources,
        ticket_draft=agent_result.get("ticket_draft"),
        guardrails=GuardrailMetadata(
            request_id=request_id,
            input_allowed=True,
            input_reason_code=input_result.reason_code,
            input_risk_level=input_result.risk_level,
            pii_redacted_in_input=input_result.pii_detected,
            input_redacted_types=input_result.redacted_types,
            output_safe=output_result.safe,
            output_reason_code=output_result.reason_code,
            pii_redacted_in_output=output_result.pii_redacted,
            output_redacted_types=output_result.redacted_types,
            credential_leak_blocked=output_result.credential_leak_blocked,
        ),
    )
