# NexusDesk AI — MCP Tools Reference

> **Status:** Phase 3 Implemented. All tools are **read-only** and serve **fictional demonstration employee data** (`@example.com`) seeded by `database/seed.sql`.

## Transport & Architecture

- **Server:** `mcp_server/server.py` built on the official Python MCP SDK (`mcp==1.30.0`, `FastMCP`).
- **Default Transport:** **Streamable HTTP** (`http://mcp-server:8001/mcp` in Docker Compose, `http://127.0.0.1:8001/mcp` locally).
  - **Why Streamable HTTP?** In Docker Compose, the MCP server runs in its own container separate from FastAPI. `stdio` only works for same-host child subprocesses, whereas Streamable HTTP works cleanly over internal Docker DNS and supports stateless restarts (`stateless_http=True`, `json_response=True`).
  - **Alternate Transport:** Pass `--transport stdio` for local CLI or desktop MCP hosts.
- **Health Endpoint:** `GET /health` returns HTTP `200` when PostgreSQL responds to `SELECT 1`, or `503` if degraded.
- **Client Integration:** `backend/app/services/mcp_client.py` (`NexusDeskMCPClient`) uses `mcp.client.streamable_http.streamable_http_client` and `ClientSession`. FastAPI `/api/v1/mcp/*` verification routes invoke this client exclusively — never querying PostgreSQL directly.

## Security & Identity Assumptions

- **Strictly Read-Only:** No write operations, no arbitrary SQL tool, and no dynamic table or column selection.
- **Parameterized Queries:** Every SQL query uses SQLAlchemy `text()` bound parameters.
- **Least-Privilege DB Role:** `database/03_readonly_role.sh` provisions an optional `mcp_readonly` role granted `SELECT` only on `employees`, `leave_balances`, and `leave_requests`.
- **Internal Notes Excluded:** `manager_comments` is never selected or returned by `get_leave_requests`.
- **Demo Identity Assumption:** Phase 3 does **not** enforce employee authentication or row-level authorization. Callers pass `employee_id` explicitly for demonstration and verification. Production deployments must derive `employee_id` from a verified identity token (SSO/JWT) instead of trusting user input.

## Balance Calculation Convention

```text
remaining_days = max(0, allocated_days - used_days - pending_days)
```

Pending leave requests are **deducted** from available `remaining_days` so employees cannot over-book overlapping leave before manager approval.

---

## Registered Tools

### 1. `get_employee_profile`

Returns a single employee's profile metadata and manager summary (when available).

- **Input:**
  - `employee_id` (`string`, required): 3–20 alphanumeric/`_`/`-` characters (e.g., `EMP005`). Case-insensitive input is normalized to uppercase.
- **Example Output (`ok`):**
  ```json
  {
    "status": "ok",
    "data": {
      "employee_id": "EMP005",
      "full_name": "Aisha Patel",
      "department": "Engineering",
      "job_title": "Senior Backend Engineer",
      "employment_status": "active",
      "joining_date": "2021-05-17",
      "work_location": "Austin, TX (Hybrid)",
      "manager": {
        "employee_id": "EMP001",
        "full_name": "Elena Morales",
        "job_title": "VP of Engineering"
      }
    }
  }
  ```
- **Error Responses:** `invalid_input` (malformed ID), `employee_not_found`, `database_unavailable`, `database_error`.

---

### 2. `get_leave_balance`

Returns leave balance records for an employee. If `leave_type` is omitted, returns all leave types for that employee.

- **Input:**
  - `employee_id` (`string`, required): e.g., `EMP005`.
  - `leave_type` (`string | null`, optional): Allowlist — `annual`, `sick`, `parental`, `bereavement`, `unpaid`.
- **Example Output (`ok`):**
  ```json
  {
    "status": "ok",
    "data": {
      "employee_id": "EMP005",
      "balance_calculation": "remaining_days = max(0, allocated_days - used_days - pending_days)",
      "balances": [
        {
          "leave_type": "annual",
          "allocated_days": 23.0,
          "used_days": 9.0,
          "pending_days": 4.0,
          "remaining_days": 10.0,
          "updated_at": "2026-12-10T10:30:00Z"
        }
      ]
    }
  }
  ```
- **Error Responses:** `invalid_input` (malformed ID or disallowed `leave_type`), `employee_not_found`, `database_unavailable`, `database_error`.

---

### 3. `get_leave_requests`

Returns recent leave requests for an employee ordered by `submitted_at DESC`. Internal `manager_comments` are intentionally omitted.

- **Input:**
  - `employee_id` (`string`, required): e.g., `EMP006`.
  - `status` (`string | null`, optional): Allowlist — `pending`, `approved`, `rejected`, `cancelled`.
  - `limit` (`integer`, optional, default `10`): Safe range `1` to `50`.
- **Example Output (`ok`):**
  ```json
  {
    "status": "ok",
    "data": {
      "employee_id": "EMP006",
      "status_filter": "rejected",
      "limit": 5,
      "count": 1,
      "requests": [
        {
          "request_id": "REQ-2026-007",
          "leave_type": "annual",
          "start_date": "2026-10-12",
          "end_date": "2026-10-16",
          "total_days": 5.0,
          "request_status": "rejected",
          "submitted_at": "2026-10-05T13:40:00Z"
        }
      ]
    }
  }
  ```
- **Error Responses:** `invalid_input` (malformed ID, disallowed `status`, or out-of-range `limit`), `employee_not_found`, `database_unavailable`, `database_error`.
