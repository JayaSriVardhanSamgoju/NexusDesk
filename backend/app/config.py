"""Application configuration loaded from environment variables."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Optional

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CHROMA_DIR = PROJECT_ROOT / "data" / "chroma"
DEFAULT_POLICIES_DIR = PROJECT_ROOT / "data" / "policies"


class Settings(BaseSettings):
    """Centralized runtime settings powered by Pydantic Settings.

    All sensitive values (API keys, database credentials) must be provided
    via environment variables or a local ``.env`` file (never committed).
    """

    model_config = SettingsConfigDict(
        env_file=(str(PROJECT_ROOT / ".env"), ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Core application metadata
    app_name: str = Field(default="NexusDesk AI", validation_alias="APP_NAME")
    app_version: str = Field(default="0.1.0", validation_alias="APP_VERSION")
    environment: str = Field(default="development", validation_alias="ENVIRONMENT")
    api_prefix: str = Field(default="/api/v1", validation_alias="API_PREFIX")

    # LLM Provider (Groq) — used for grounded answer generation in Phase 2+
    groq_api_key: Optional[SecretStr] = Field(default=None, validation_alias="GROQ_API_KEY")
    groq_model: str = Field(default="llama-3.1-8b-instant", validation_alias="GROQ_MODEL")

    # PostgreSQL database connection — no hardcoded credentials
    database_url: Optional[SecretStr] = Field(default=None, validation_alias="DATABASE_URL")

    # Standalone MCP server client settings (Phase 3)
    mcp_server_url: str = Field(
        default="http://127.0.0.1:8001/mcp",
        validation_alias="MCP_SERVER_URL",
    )
    mcp_timeout_seconds: float = Field(
        default=10.0,
        ge=1.0,
        le=60.0,
        validation_alias="MCP_TIMEOUT_SECONDS",
    )

    # RAG / Vector store settings
    chroma_persist_directory: Optional[str] = Field(
        default=None,
        validation_alias="CHROMA_PERSIST_DIRECTORY",
    )
    chroma_collection_name: str = Field(
        default="nexusdesk_hr_it_policies",
        validation_alias="CHROMA_COLLECTION_NAME",
    )
    policies_directory: Optional[str] = Field(
        default=None,
        validation_alias="POLICIES_DIRECTORY",
    )
    embedding_model: str = Field(
        default="sentence-transformers/all-MiniLM-L6-v2",
        validation_alias="EMBEDDING_MODEL",
    )
    rag_relevance_threshold: float = Field(
        default=0.35,
        ge=0.0,
        le=1.0,
        validation_alias="RAG_RELEVANCE_THRESHOLD",
    )
    rag_chunk_size_tokens: int = Field(
        default=500,
        ge=50,
        le=2000,
        validation_alias="RAG_CHUNK_SIZE_TOKENS",
    )
    rag_chunk_overlap_tokens: int = Field(
        default=75,
        ge=0,
        le=500,
        validation_alias="RAG_CHUNK_OVERLAP_TOKENS",
    )
    rag_search_mode: str = Field(
        default="hybrid",
        validation_alias="RAG_SEARCH_MODE",
    )
    rag_semantic_weight: float = Field(
        default=0.6,
        ge=0.0,
        le=1.0,
        validation_alias="RAG_SEMANTIC_WEIGHT",
    )
    rag_keyword_weight: float = Field(
        default=0.4,
        ge=0.0,
        le=1.0,
        validation_alias="RAG_KEYWORD_WEIGHT",
    )
    rag_rrf_k: int = Field(
        default=60,
        ge=1,
        le=200,
        validation_alias="RAG_RRF_K",
    )
    rag_min_bm25_score: float = Field(
        default=2.5,
        ge=0.0,
        validation_alias="RAG_MIN_BM25_SCORE",
    )

    # Security guardrails (Phase 5 — enabled by default)
    guardrail_max_question_length: int = Field(
        default=1000,
        ge=50,
        le=10000,
        validation_alias="GUARDRAIL_MAX_QUESTION_LENGTH",
    )
    guardrail_injection_detection_enabled: bool = Field(
        default=True,
        validation_alias="GUARDRAIL_INJECTION_DETECTION_ENABLED",
    )
    guardrail_pii_redaction_enabled: bool = Field(
        default=True,
        validation_alias="GUARDRAIL_PII_REDACTION_ENABLED",
    )
    guardrail_scope_enforcement_enabled: bool = Field(
        default=True,
        validation_alias="GUARDRAIL_SCOPE_ENFORCEMENT_ENABLED",
    )
    security_log_level: str = Field(
        default="INFO",
        validation_alias="SECURITY_LOG_LEVEL",
    )

    # CORS configuration (comma-separated string or JSON array in env)
    cors_origins: str = Field(
        default="http://localhost:5173,http://127.0.0.1:5173",
        validation_alias="CORS_ORIGINS",
    )

    @field_validator("api_prefix")
    @classmethod
    def normalize_api_prefix(cls, value: str) -> str:
        """Ensure API prefix starts with '/' and has no trailing slash."""
        cleaned = value.strip()
        if not cleaned:
            return "/api/v1"
        if not cleaned.startswith("/"):
            cleaned = f"/{cleaned}"
        return cleaned.rstrip("/") or "/"

    @field_validator("groq_model")
    @classmethod
    def normalize_groq_model(cls, value: str) -> str:
        """Fallback to default Groq model when an empty value is set in env."""
        cleaned = value.strip()
        return cleaned or "llama-3.1-8b-instant"

    @field_validator("chroma_collection_name")
    @classmethod
    def normalize_collection_name(cls, value: str) -> str:
        """Fallback to the default collection name when blank."""
        cleaned = value.strip()
        return cleaned or "nexusdesk_hr_it_policies"

    @field_validator("rag_search_mode")
    @classmethod
    def normalize_rag_search_mode(cls, value: str) -> str:
        """Validate search mode against supported strategies."""
        cleaned = value.strip().lower()
        if cleaned in {"hybrid", "semantic", "keyword"}:
            return cleaned
        return "hybrid"

    @property
    def cors_origins_list(self) -> list[str]:
        """Parse CORS origins from either a JSON array or comma-separated string."""
        raw = self.cors_origins.strip()
        if not raw:
            return []
        if raw.startswith("["):
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, list):
                    return [str(origin).strip() for origin in parsed if str(origin).strip()]
            except json.JSONDecodeError:
                pass
        return [origin.strip() for origin in raw.split(",") if origin.strip()]

    @property
    def resolved_chroma_persist_directory(self) -> Path:
        """Return configured ChromaDB directory or default local path."""
        if self.chroma_persist_directory and self.chroma_persist_directory.strip():
            return Path(self.chroma_persist_directory.strip()).expanduser().resolve()
        return DEFAULT_CHROMA_DIR.resolve()

    @property
    def resolved_policies_directory(self) -> Path:
        """Return configured policies directory or default data/policies path."""
        if self.policies_directory and self.policies_directory.strip():
            return Path(self.policies_directory.strip()).expanduser().resolve()
        return DEFAULT_POLICIES_DIR.resolve()

    @property
    def is_groq_configured(self) -> bool:
        """Return True if a non-empty Groq API key is present."""
        return bool(self.groq_api_key and self.groq_api_key.get_secret_value().strip())

    @property
    def is_database_configured(self) -> bool:
        """Return True if a non-empty database URL is present."""
        return bool(self.database_url and self.database_url.get_secret_value().strip())

    @property
    def is_chroma_configured(self) -> bool:
        """Return True if a ChromaDB persistence directory is configured."""
        return bool(self.chroma_persist_directory and self.chroma_persist_directory.strip())


@lru_cache
def get_settings() -> Settings:
    """Return a cached Settings instance."""
    return Settings()
