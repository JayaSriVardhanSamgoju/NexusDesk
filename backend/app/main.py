"""FastAPI entrypoint for NexusDesk AI (Phase 1 Foundation)."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Any, AsyncIterator

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.agent import router as agent_router
from app.api.mcp import router as mcp_router
from app.api.rag import router as rag_router
from app.config import get_settings

logger = logging.getLogger("nexusdesk")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Manage application startup and shutdown lifecycle."""
    settings = get_settings()
    logger.info(
        "Starting %s v%s (environment=%s)",
        settings.app_name,
        settings.app_version,
        settings.environment,
    )
    yield
    logger.info("Shutting down %s", settings.app_name)


def create_app() -> FastAPI:
    """Construct and configure the FastAPI application instance."""
    settings = get_settings()

    application = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description="Agentic HR & IT Helpdesk Assistant — Phase 5 Guardrailed Agent API.",
        docs_url="/docs",
        redoc_url="/redoc",
        lifespan=lifespan,
    )

    application.include_router(rag_router, prefix=settings.api_prefix)
    application.include_router(mcp_router, prefix=settings.api_prefix)
    application.include_router(agent_router, prefix=settings.api_prefix)

    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @application.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
        """Return a safe JSON error response without leaking internal details."""
        logger.exception("Unhandled error while processing %s %s", request.method, request.url.path)
        return JSONResponse(
            status_code=500,
            content={"detail": "An internal server error occurred."},
        )

    @application.get("/health", tags=["System"])
    async def health_check() -> dict[str, Any]:
        """Lightweight liveness endpoint used by Docker and the frontend."""
        return {
            "status": "ok",
            "service": settings.app_name,
            "version": settings.app_version,
            "environment": settings.environment,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

    @application.get(f"{settings.api_prefix}/status", tags=["System"])
    async def api_status() -> dict[str, Any]:
        """Report Phase 1 foundation status and configuration readiness.

        Does not expose secret values or pretend unimplemented modules are live.
        """
        return {
            "status": "ok",
            "service": settings.app_name,
            "version": settings.app_version,
            "phase": "phase_7_submission_ready",
            "environment": settings.environment,
            "api_prefix": settings.api_prefix,
            "configuration": {
                "groq_api_key_configured": settings.is_groq_configured,
                "database_url_configured": settings.is_database_configured,
                "chroma_directory_configured": settings.is_chroma_configured,
                "embedding_model": settings.embedding_model,
            },
            "modules": {
                "rag_pipeline": "implemented",
                "mcp_server": "implemented",
                "langgraph_agent": "implemented",
                "guardrails": "implemented",
                "voice_interaction": "implemented",
                "support_tickets": "implemented",
            },
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

    return application


app = create_app()
