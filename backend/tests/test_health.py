"""Phase 1 smoke tests for NexusDesk AI backend endpoints."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture
def client() -> TestClient:
    """Provide a FastAPI TestClient instance."""
    return TestClient(app)


def test_health_endpoint_returns_ok(client: TestClient) -> None:
    """GET /health should return HTTP 200 with service liveness metadata."""
    response = client.get("/health")
    assert response.status_code == 200

    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["service"] == "NexusDesk AI"
    assert "version" in payload
    assert "environment" in payload
    assert "timestamp" in payload


def test_status_endpoint_returns_phase_one_metadata(client: TestClient) -> None:
    """GET /api/v1/status should report Phase 1 status without exposing secrets."""
    response = client.get("/api/v1/status")
    assert response.status_code == 200

    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["phase"] == "phase_7_submission_ready"
    assert payload["api_prefix"] == "/api/v1"

    configuration = payload["configuration"]
    assert isinstance(configuration["groq_api_key_configured"], bool)
    assert isinstance(configuration["database_url_configured"], bool)
    assert isinstance(configuration["chroma_directory_configured"], bool)
    assert "embedding_model" in configuration

    modules = payload["modules"]
    assert modules["rag_pipeline"] == "implemented"
    assert modules["mcp_server"] == "implemented"
    assert modules["langgraph_agent"] == "implemented"
    assert modules["guardrails"] == "implemented"
    assert modules["voice_interaction"] == "implemented"
    assert modules["support_tickets"] == "implemented"
