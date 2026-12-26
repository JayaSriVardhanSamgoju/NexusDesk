# NexusDesk AI — LangGraph Agent Workflow (Phase 4)

> **Status:** Implemented. Guardrails middleware, voice interaction, ticket creation, and full chat UI remain planned for later phases.

## Workflow Diagram

```mermaid
flowchart TD
    START([START]) --> classify[classify_question\nGroq JSON or rule-based fallback]
    classify --> route[route_question\nDeterministic route selection]

    route -->|policy_question| rag[retrieve_policy\nPhase 2 RAG Service]
    route -->|employee_profile + ID| prof[get_employee_profile\nPhase 3 MCP Tool]
    route -->|leave_balance + ID| bal[get_leave_balance\nPhase 3 MCP Tool]
    route -->|leave_requests + ID| req[get_leave_requests\nPhase 3 MCP Tool]
    route -->|combined_question| rag
    route -->|out_of_scope| compose[compose_response\nStructured answer + sources]
    route -->|clarify_employee_id| compose
    route -->|clarify_intent| compose

    rag -->|combined: pending MCP tools| prof
    rag -->|combined: pending MCP tools| bal
    rag -->|combined: pending MCP tools| req
    rag -->|done| combine[combine_results\nKeep policy & employee separate]

    prof -->|more pending tools| bal
    prof -->|more pending tools| req
    prof -->|done| combine

    bal -->|more pending tools| req
    bal -->|done| combine

    req --> combine
    combine --> compose
    compose --> END([END])
```

## Agent State (`backend/app/agent/state.py`)

`AgentState` is a `TypedDict` passed across nodes. Secrets are never stored in state.

| Field | Type | Purpose |
| :--- | :--- | :--- |
| `conversation_id` | `str` | Request/conversation identifier |
| `user_question` | `str` | Raw employee question |
| `employee_id` | `Optional[str]` | Explicitly provided or extracted `EMPxxx` ID only |
| `classified_intent` | `Optional[IntentType]` | One of 7 supported intents |
| `intent_confidence` | `Optional[float]` | Classification confidence (`0.0`–`1.0`) |
| `classification_source` | `Optional[str]` | `groq` or `rule_based_fallback` |
| `classification_details` | `Optional[dict]` | Allowlisted MCP tools, `leave_type`, `request_status`, `limit` |
| `selected_route` | `Optional[RouteType]` | Exact execution path selected |
| `rag_result` | `Optional[dict]` | Output from `app.rag.service.answer_policy_question` |
| `mcp_result` | `Optional[dict]` | Keyed outputs from invoked MCP tools |
| `combined_context` | `Optional[dict]` | Separated `policy` and `employee_data` bundles |
| `final_answer` | `Optional[str]` | Composed user-facing answer |
| `sources` | `list[dict]` | Origin-tagged citations (`policy_rag`, `employee_mcp`) |
| `status` | `Optional[str]` | `answered`, `partial`, `insufficient_context`, `needs_clarification`, `out_of_scope`, `generation_unavailable`, `error` |
| `error` | `Optional[str]` | Sanitized error tag when a node fails |

## Supported Intents & Routing

| Intent | Condition | Route | Tools Called |
| :--- | :--- | :--- | :--- |
| `policy_question` | Always | `rag_only` | RAG only |
| `employee_profile` | With ID / without ID | `mcp_profile` / `clarify_employee_id` | `get_employee_profile` / none |
| `leave_balance` | With ID / without ID | `mcp_balance` / `clarify_employee_id` | `get_leave_balance` / none |
| `leave_requests` | With ID / without ID | `mcp_requests` / `clarify_employee_id` | `get_leave_requests` / none |
| `combined_question` | With ID / without ID | `combined` | RAG + only needed MCP tool(s) (or RAG + ID prompt) |
| `out_of_scope` | Always | `out_of_scope` | None |
| `unclear` | Always | `clarify_intent` | None |

## Key Behaviors & Safety Boundaries

- **Groq + Deterministic Fallback:** Intent classification uses Groq JSON mode when `GROQ_API_KEY` is configured and falls back transparently to deterministic rules when unavailable or failing. Response composition formats verified tool outputs deterministically whenever Groq is unavailable.
- **Combined Questions:** Policy data (`Policy Information:`) and employee records (`Employee-Specific Data:`) are explicitly separated. Only the needed MCP tool(s) run (e.g., asking for annual leave policy + remaining balance calls RAG + `get_leave_balance` only).
- **Partial & Failure Handling:** Tool errors never crash the graph and never fabricate success. When one leg of a combined query fails (or Groq is disabled for RAG), the graph returns `status: "partial"` detailing what succeeded and what could not be retrieved.
- **No Identity Assumption (Demo Limitation):** Employee IDs are extracted only when explicitly present in the question or supplied in the validated request field. If missing on a personal question, the agent asks for an explicit ID and never claims identity verification or assumes a default user.
