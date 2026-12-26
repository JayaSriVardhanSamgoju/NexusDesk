# NexusDesk AI — Security Guardrails (Phase 5)

> **Status:** Implemented for `POST /api/v1/agent/query`. Direct verification endpoints (`/api/v1/rag/*` and `/api/v1/mcp/*`) remain **development/verification routes** and are not wrapped by the agent input/output guardrail pipeline.

## Threat Model

NexusDesk AI processes natural-language employee queries alongside retrieved policy documents and structured PostgreSQL records via MCP. Key risks addressed in Phase 5:
1. **Direct prompt injection & jailbreaks** attempting to override system/developer instructions or bypass safety rules.
2. **Prompt & secret exfiltration** attempting to reveal system prompts, API keys, `.env` contents, or database URLs.
3. **Arbitrary SQL & unauthorized record access attempts** via natural-language requests.
4. **PII exposure** (emails, phone numbers, Aadhaar/PAN-like IDs, IP addresses, credentials) sent to external LLMs, emitted in responses, or recorded in logs.
5. **Out-of-scope misuse** (weather, sports, entertainment, trivia, crypto investment advice).
6. **False authentication claims & raw stack-trace leakage** in responses.

## Defense-in-Depth Pipeline (`POST /api/v1/agent/query`)

1. **Input Validation (`input_guard.py`):** Type check, Unicode NFKC normalization, control-character removal, empty check, maximum length (`GUARDRAIL_MAX_QUESTION_LENGTH`, default `1000`), and repeated-character flood protection.
2. **Prompt Injection Detection (`injection_detector.py`):**
   - Layer 1: Normalization (NFKC, zero-width char stripping, whitespace collapse) on an inspection copy only.
   - Layer 2: Deterministic pattern rules (override, system prompt reveal, secret exfiltration, bypass, jailbreak, SQL injection, unauthorized bulk employee access).
   - Layer 3: Encoded payload inspection (hex escapes and base64 blobs decoding to suspicious instructions).
   - Layer 4: Configurable heuristic scoring across multi-signal indicators.
   - Blocked requests return `status: "blocked"` and **never invoke LangGraph**.
3. **PII Detection & Redaction (`pii_detector.py`):** Local regex-based detection running **before** scope logging, LangGraph, and external LLM calls. Redacts:
   - `[REDACTED_SECRET]` (API keys, Bearer tokens, JWTs, DB URIs with passwords, password/token key-value assignments)
   - `[REDACTED_EMAIL]`
   - `[REDACTED_AADHAAR]` (12-digit identifiers)
   - `[REDACTED_PAN]` (`[A-Z]{5}\d{4}[A-Z]`)
   - `[REDACTED_PHONE]` (Indian mobile + explicit `+` international numbers)
   - `[REDACTED_IP]` (valid IPv4 octets)
   - Intentionally **preserves** synthetic employee IDs (`EMP001`, `EMP005`, etc.).
4. **Scope Enforcement (`policy.py`):** Independent domain check allowing HR/IT helpdesk questions (including unanswerable policy questions routed to RAG) and blocking unrelated topics before LangGraph runs.
5. **Output Guardrails (`output_guard.py`):**
   - Blocks credential leaks and raw stack traces (replacing answer with safe fallback and clearing sources).
   - Redacts any PII emitted in generated responses.
   - Sanitizes false identity-verification/authentication claims.
   - Preserves valid `policy_rag` citations and `employee_mcp` attributions.

## Safe Structured Security Logging

`log_security_event()` writes structured JSON to the `nexusdesk.security` logger containing:
- `timestamp`, `event_type`, `decision`, `reason_code`, `risk_level`, `request_id`, and non-sensitive counts/types.

It **never** logs raw prompts, original PII, passwords, API keys, DB credentials, or full employee records. Logging errors are caught safely so auditing failures cannot expose payloads.

## Known Limitations & Honest Risk Disclosure

- **Deterministic detection is not exhaustive:** Pattern-based and heuristic detectors significantly reduce direct prompt injection risk, but **cannot guarantee detection of every novel, multi-turn, semantic, or heavily obfuscated injection attack**.
- **False-positive / false-negative trade-offs:** Carefully scoped patterns avoid blocking ordinary HR/IT queries containing words like `"password"`, `"security"`, `"administrator"`, or `"instructions"`, though unusual phrasing may occasionally trigger conservative blocks.
- **Regex PII detection:** Context-aware patterns catch common formats reliably but may miss free-form or typoed identifiers, or occasionally redact look-alike numbers.
- **No authentication or RBAC enforced:** This demo accepts explicit `employee_id` values and does **not** verify caller identity. Production deployments must authenticate users via SSO/JWT and enforce server-side authorization.
- **Direct verification routes:** `/api/v1/rag/*` and `/api/v1/mcp/*` are kept accessible for development/testing and do not run the agent guardrails pipeline.
