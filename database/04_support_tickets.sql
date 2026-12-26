-- ============================================================
-- NexusDesk AI — Idempotent Migration: support_tickets (Phase 7)
-- ============================================================
-- Safe to run on both fresh and existing PostgreSQL 16 databases.
-- Creates mock HR/IT support ticket storage only (no external system).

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
