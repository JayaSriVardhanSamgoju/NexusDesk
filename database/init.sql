-- ============================================================
-- NexusDesk AI — PostgreSQL 16 Schema Initialization
-- ============================================================
-- Phase 3: Synthetic demonstration HR schema for MCP read-only tools.
-- All records seeded by database/seed.sql are fictional demonstration data.
--
-- Balance calculation convention:
--   remaining_days = GREATEST(0, allocated_days - used_days - pending_days)
--   Pending requests are deducted from available remaining leave to prevent
--   employees from double-booking leave before manager approval.

CREATE EXTENSION IF NOT EXISTS "pgcrypto";

COMMENT ON DATABASE nexusdesk IS 'NexusDesk AI - Agentic HR & IT Helpdesk Assistant database';

-- ------------------------------------------------------------
-- Table: employees
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS employees (
    employee_id       VARCHAR(20) PRIMARY KEY,
    full_name         VARCHAR(120) NOT NULL,
    email             VARCHAR(255) NOT NULL UNIQUE,
    department        VARCHAR(80) NOT NULL,
    job_title         VARCHAR(120) NOT NULL,
    manager_id        VARCHAR(20) NULL,
    employment_status VARCHAR(30) NOT NULL
        CHECK (employment_status IN ('active', 'on_leave', 'probation', 'inactive', 'terminated')),
    joining_date      DATE NOT NULL,
    work_location     VARCHAR(120) NOT NULL,
    CONSTRAINT fk_employees_manager
        FOREIGN KEY (manager_id) REFERENCES employees(employee_id)
        ON DELETE SET NULL,
    CONSTRAINT chk_employees_not_self_manager
        CHECK (manager_id IS NULL OR manager_id <> employee_id)
);

CREATE INDEX IF NOT EXISTS idx_employees_department
    ON employees (department);

CREATE INDEX IF NOT EXISTS idx_employees_manager_id
    ON employees (manager_id);

CREATE INDEX IF NOT EXISTS idx_employees_status
    ON employees (employment_status);

-- ------------------------------------------------------------
-- Table: leave_balances
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS leave_balances (
    id             BIGSERIAL PRIMARY KEY,
    employee_id    VARCHAR(20) NOT NULL,
    leave_type     VARCHAR(40) NOT NULL
        CHECK (leave_type IN ('annual', 'sick', 'parental', 'bereavement', 'unpaid')),
    allocated_days NUMERIC(5, 2) NOT NULL CHECK (allocated_days >= 0),
    used_days      NUMERIC(5, 2) NOT NULL DEFAULT 0 CHECK (used_days >= 0),
    pending_days   NUMERIC(5, 2) NOT NULL DEFAULT 0 CHECK (pending_days >= 0),
    updated_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT fk_leave_balances_employee
        FOREIGN KEY (employee_id) REFERENCES employees(employee_id)
        ON DELETE CASCADE,
    CONSTRAINT uq_leave_balances_employee_type
        UNIQUE (employee_id, leave_type)
);

CREATE INDEX IF NOT EXISTS idx_leave_balances_employee_id
    ON leave_balances (employee_id);

-- ------------------------------------------------------------
-- Table: leave_requests
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS leave_requests (
    request_id       VARCHAR(30) PRIMARY KEY,
    employee_id      VARCHAR(20) NOT NULL,
    leave_type       VARCHAR(40) NOT NULL
        CHECK (leave_type IN ('annual', 'sick', 'parental', 'bereavement', 'unpaid')),
    start_date       DATE NOT NULL,
    end_date         DATE NOT NULL,
    total_days       NUMERIC(5, 2) NOT NULL CHECK (total_days > 0),
    request_status   VARCHAR(20) NOT NULL
        CHECK (request_status IN ('pending', 'approved', 'rejected', 'cancelled')),
    submitted_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    manager_comments TEXT NULL,
    CONSTRAINT fk_leave_requests_employee
        FOREIGN KEY (employee_id) REFERENCES employees(employee_id)
        ON DELETE CASCADE,
    CONSTRAINT chk_leave_requests_dates
        CHECK (end_date >= start_date)
);

CREATE INDEX IF NOT EXISTS idx_leave_requests_employee_id
    ON leave_requests (employee_id);

CREATE INDEX IF NOT EXISTS idx_leave_requests_status
    ON leave_requests (request_status);

CREATE INDEX IF NOT EXISTS idx_leave_requests_submitted_at
    ON leave_requests (submitted_at DESC);

-- ------------------------------------------------------------
-- Table: support_tickets (Phase 7 — mock HR/IT support tickets)
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS support_tickets (
    ticket_id       VARCHAR(32) PRIMARY KEY,
    idempotency_key VARCHAR(64) NOT NULL UNIQUE,
    employee_id     VARCHAR(20) NULL,
    category        VARCHAR(10) NOT NULL
        CHECK (category IN ('HR', 'IT')),
    subject         VARCHAR(160) NOT NULL
        CHECK (char_length(subject) >= 3),
    description     VARCHAR(2000) NOT NULL
        CHECK (char_length(description) >= 10),
    priority        VARCHAR(10) NOT NULL DEFAULT 'medium'
        CHECK (priority IN ('low', 'medium', 'high')),
    status          VARCHAR(20) NOT NULL DEFAULT 'open'
        CHECK (status IN ('open', 'in_progress', 'resolved', 'closed')),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT fk_support_tickets_employee
        FOREIGN KEY (employee_id) REFERENCES employees(employee_id)
        ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS idx_support_tickets_employee_id
    ON support_tickets (employee_id);

CREATE INDEX IF NOT EXISTS idx_support_tickets_category
    ON support_tickets (category);

CREATE INDEX IF NOT EXISTS idx_support_tickets_status
    ON support_tickets (status);

CREATE INDEX IF NOT EXISTS idx_support_tickets_created_at
    ON support_tickets (created_at DESC);
