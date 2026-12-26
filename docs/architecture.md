# NexusDesk AI — Architecture Overview

> **Status:** Phases 1–7 are complete. All core capabilities — FastAPI, React + browser-native voice interface, ChromaDB RAG, PostgreSQL 16 + standalone MCP server (3 read-only tools + 1 guarded `create_support_ticket` mock tool), LangGraph orchestration, and input/output security guardrails — are implemented and verified.

## High-Level System Architecture

```mermaid
flowchart TB
    subgraph Client["Frontend (React + TypeScript + Vite)"]
        UI["Web UI & Status Dashboard"]
        STT["Web Speech API (Phase 6 — Implemented)"]
        TTS["SpeechSynthesis API (Phase 6 — Implemented)"]
    end

    subgraph Backend["Backend (FastAPI — Python 3.11)"]
        API["REST API (/health, /api/v1/status, /api/v1/rag/*, /api/v1/mcp/*)"]
        RAGService["RAG Service (Phase 2 — Implemented)"]
        MCPClient["NexusDeskMCPClient (Phase 3 — Implemented)\nOfficial MCP SDK Streamable HTTP"]
        InputGuard["Input Guardrails (Phase 5 — Implemented)\nValidation, Injection, PII Redaction, Scope"]
        Agent["LangGraph Agent Orchestrator (Phase 4 — Implemented)\nClassify → Route → RAG / MCP → Combine → Compose"]
        OutputGuard["Output Guardrails (Phase 5 — Implemented)\nLeak Block, PII Redaction, Claim & Citation Safety"]
    end

    subgraph LLM["External Inference"]
        Groq["Groq API LLM"]
    end

    subgraph RAG["RAG Pipeline (Phase 2 — Implemented)"]
        Policies["Sample HR & IT Policies\n(data/policies/)"]
        Embedder["sentence-transformers\nall-MiniLM-L6-v2"]
        Chroma["ChromaDB PersistentClient\n(nexusdesk_hr_it_policies)"]
    end

    subgraph MCP["MCP Integration Layer (Phase 3 — Implemented)"]
        MCPServer["Standalone Python MCP Server\nFastMCP / Streamable HTTP :8001"]
        PG["PostgreSQL 16\n(nexusdesk DB: employees, leave_balances, leave_requests)"]
    end

    UI -->|"HTTP/JSON"| API
    STT -.->|"Transcript"| UI
    UI -.->|"Assistant Text"| TTS

    API --> RAGService
    RAGService --> Embedder
    RAGService --> Chroma
    Policies --> Embedder
    Embedder --> Chroma
    RAGService -.->|"Grounded Generation"| Groq

    API --> MCPClient
    MCPClient -->|"MCP Streamable HTTP (/mcp)"| MCPServer
    MCPServer -->|"Parameterized SQLAlchemy / psycopg (read-only)"| PG

    API -.-> InputGuard
    InputGuard -.-> Agent
    Agent -.->|"Policy Retrieval"| RAGService
    Agent -.->|"Tool Calls"| MCPClient
    Agent -.-> OutputGuard
    OutputGuard -.-> UI
```

## Component Descriptions

### 1. Frontend-to-Backend Communication (Implemented)
- The React + TypeScript + Vite application queries `GET /health` and `GET /api/v1/rag/stats` and can trigger `POST /api/v1/rag/ingest`.
- An interactive chat interface sending queries to a unified agent endpoint is planned for a future phase.

### 2. RAG Pipeline (Phase 2 — Implemented)
- Policy Markdown documents in `data/policies/` are parsed for real header metadata, split along section boundaries (~500 tokens, ~75 overlap), embedded locally with `sentence-transformers/all-MiniLM-L6-v2` (384-dim, normalized), and persisted idempotently in ChromaDB (`nexusdesk_hr_it_policies`, cosine space).
- Queries are filtered by `RAG_RELEVANCE_THRESHOLD` and passed to Groq with strict untrusted-context instructions, returning `generation_unavailable` when `GROQ_API_KEY` is unset and `insufficient_context` when no chunk is relevant.

### 3. MCP-to-PostgreSQL Integration (Phase 3 — Implemented)
- **Standalone MCP Server (`mcp_server/`):** Built with the official Python MCP SDK (`FastMCP`), defaulting to **Streamable HTTP** (`0.0.0.0:8001/mcp`) for Docker Compose DNS compatibility, with optional `stdio` transport for local CLI hosts.
- **Database Layer (`mcp_server/database.py`):** Reusable, pooled SQLAlchemy engine (`pool_pre_ping`, connection timeout, dialect-safe) executing strictly parameterized read-only queries against `employees`, `leave_balances`, and `leave_requests`. Supports an optional least-privilege PostgreSQL role (`database/03_readonly_role.sh`).
- **Registered Tools:** `get_employee_profile`, `get_leave_balance`, and `get_leave_requests` (see [mcp-tools.md](mcp-tools.md)). Internal `manager_comments` are intentionally omitted.
- **MCP Client (`backend/app/services/mcp_client.py`):** Official MCP SDK `streamable_http_client` + `ClientSession` wrapper invoked by `/api/v1/mcp/*` verification routes. In Phase 4, LangGraph tool nodes will call this same client layer.

### 4. LangGraph Orchestration (Phase 4 — Implemented)
- `backend/app/agent/` hosts the compiled `StateGraph` (`classify_question → route_question → conditional RAG/MCP nodes → combine_results → compose_response → END`).
- Exposed via `POST /api/v1/agent/query` with Groq + deterministic rule-based fallback, explicit `employee_id` handling, and separated policy vs. employee-specific context. See [agent-workflow.md](agent-workflow.md).

### 5. Security Guardrails (Phase 5 — Implemented)
- `backend/app/guardrails/` wraps `POST /api/v1/agent/query` with input validation, layered prompt injection detection, local PII/credential redaction (preserving `EMPxxx` IDs), independent scope enforcement, output leak blocking/sanitization, and PII-free structured security logging. See [security-guardrails.md](security-guardrails.md).

### 6. Browser Voice Interaction (Phase 6 — Implemented)
- Native browser **Web Speech API** (STT) and **SpeechSynthesis API** (TTS) live in `frontend/src/components/voice/` (`en-IN`, `en-US`, `te-IN`) with zero paid speech dependencies. Raw audio is never uploaded or stored; reviewed transcripts submit exclusively to the guarded `POST /api/v1/agent/query` endpoint. See [voice-interface.md](voice-interface.md).
