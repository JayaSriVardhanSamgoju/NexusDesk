-- ============================================================
-- NexusDesk AI — Synthetic Demonstration Seed Data
-- ============================================================
-- NOTICE: All identities, emails (@example.com), leave balances,
-- and leave requests below are completely FICTIONAL demo records.
-- Do NOT use real employee data.
--
-- Safe to run repeatedly (idempotent via INSERT ... ON CONFLICT).

-- ------------------------------------------------------------
-- 1. Employees (10 fictional employees across 6 departments)
--    Insert managers first to satisfy self-referencing FK.
-- ------------------------------------------------------------
INSERT INTO employees (
    employee_id, full_name, email, department, job_title,
    manager_id, employment_status, joining_date, work_location
)
VALUES
    ('EMP001', 'Elena Morales',    'elena.morales@example.com',    'Executive',       'VP of Engineering',            NULL,     'active',    '2019-03-11', 'Austin, TX (Hybrid)'),
    ('EMP002', 'Marcus Chen',      'marcus.chen@example.com',      'Human Resources', 'Director of People Ops',       NULL,     'active',    '2020-01-20', 'Austin, TX (Hybrid)'),
    ('EMP003', 'Priya Nair',       'priya.nair@example.com',       'IT Security',     'Head of IT Security',          NULL,     'active',    '2020-07-06', 'Chicago, IL (Hybrid)'),
    ('EMP004', 'David Kowalski',   'david.kowalski@example.com',   'Finance',         'Finance Controller',           NULL,     'active',    '2019-11-04', 'New York, NY (Hybrid)'),
    ('EMP005', 'Aisha Patel',      'aisha.patel@example.com',      'Engineering',     'Senior Backend Engineer',      'EMP001', 'active',    '2021-05-17', 'Austin, TX (Hybrid)'),
    ('EMP006', 'Liam OConnor',     'liam.oconnor@example.com',     'Engineering',     'Frontend Engineer',            'EMP001', 'active',    '2023-09-04', 'Remote - Denver, CO'),
    ('EMP007', 'Sofia Lindqvist',  'sofia.lindqvist@example.com',  'Human Resources', 'HR Business Partner',          'EMP002', 'active',    '2022-02-14', 'Austin, TX (On-site)'),
    ('EMP008', 'Noah Takahashi',   'noah.takahashi@example.com',   'IT Security',     'Security Operations Analyst',  'EMP003', 'active',    '2024-01-08', 'Chicago, IL (Hybrid)'),
    ('EMP009', 'Hannah Brooks',    'hannah.brooks@example.com',    'Finance',         'Expense Operations Analyst',   'EMP004', 'probation', '2026-10-12', 'New York, NY (Hybrid)'),
    ('EMP010', 'Carlos Rivera',    'carlos.rivera@example.com',    'Product',         'Product Manager',              'EMP001', 'on_leave',  '2021-08-23', 'Austin, TX (Hybrid)')
ON CONFLICT (employee_id) DO UPDATE SET
    full_name         = EXCLUDED.full_name,
    email             = EXCLUDED.email,
    department        = EXCLUDED.department,
    job_title         = EXCLUDED.job_title,
    manager_id        = EXCLUDED.manager_id,
    employment_status = EXCLUDED.employment_status,
    joining_date      = EXCLUDED.joining_date,
    work_location     = EXCLUDED.work_location;

-- ------------------------------------------------------------
-- 2. Leave Balances (multiple leave types per employee)
-- ------------------------------------------------------------
INSERT INTO leave_balances (
    employee_id, leave_type, allocated_days, used_days, pending_days, updated_at
)
VALUES
    ('EMP001', 'annual',      23.00,  8.00, 0.00, '2026-12-01T09:00:00Z'),
    ('EMP001', 'sick',        12.00,  2.00, 0.00, '2026-12-01T09:00:00Z'),
    ('EMP002', 'annual',      23.00, 10.00, 2.00, '2026-12-01T09:00:00Z'),
    ('EMP002', 'sick',        12.00,  1.00, 0.00, '2026-12-01T09:00:00Z'),
    ('EMP003', 'annual',      23.00,  6.00, 0.00, '2026-12-01T09:00:00Z'),
    ('EMP003', 'sick',        12.00,  3.00, 0.00, '2026-12-01T09:00:00Z'),
    ('EMP004', 'annual',      23.00, 12.00, 0.00, '2026-12-01T09:00:00Z'),
    ('EMP004', 'sick',        12.00,  0.00, 0.00, '2026-12-01T09:00:00Z'),
    ('EMP005', 'annual',      23.00,  9.00, 4.00, '2026-12-10T10:30:00Z'),
    ('EMP005', 'sick',        12.00,  2.00, 0.00, '2026-12-10T10:30:00Z'),
    ('EMP005', 'bereavement',  5.00,  0.00, 0.00, '2026-12-10T10:30:00Z'),
    ('EMP006', 'annual',      20.00,  7.00, 3.00, '2026-12-12T11:00:00Z'),
    ('EMP006', 'sick',        12.00,  4.00, 0.00, '2026-12-12T11:00:00Z'),
    ('EMP007', 'annual',      20.00, 14.00, 0.00, '2026-12-05T08:45:00Z'),
    ('EMP007', 'sick',        12.00,  1.00, 0.00, '2026-12-05T08:45:00Z'),
    ('EMP007', 'parental',    80.00,  0.00, 0.00, '2026-12-05T08:45:00Z'),
    ('EMP008', 'annual',      20.00,  5.00, 2.00, '2026-12-15T14:00:00Z'),
    ('EMP008', 'sick',        12.00,  2.00, 0.00, '2026-12-15T14:00:00Z'),
    ('EMP009', 'annual',       5.00,  0.00, 1.00, '2026-12-08T09:15:00Z'),
    ('EMP009', 'sick',        12.00,  1.00, 0.00, '2026-12-08T09:15:00Z'),
    ('EMP010', 'annual',      23.00, 11.00, 0.00, '2026-12-01T12:00:00Z'),
    ('EMP010', 'sick',        12.00,  2.00, 0.00, '2026-12-01T12:00:00Z'),
    ('EMP010', 'parental',    80.00, 20.00, 0.00, '2026-12-01T12:00:00Z')
ON CONFLICT (employee_id, leave_type) DO UPDATE SET
    allocated_days = EXCLUDED.allocated_days,
    used_days      = EXCLUDED.used_days,
    pending_days   = EXCLUDED.pending_days,
    updated_at     = EXCLUDED.updated_at;

-- ------------------------------------------------------------
-- 3. Leave Requests (approved, pending, rejected, cancelled)
--    manager_comments are synthetic internal notes omitted by MCP tools.
-- ------------------------------------------------------------
INSERT INTO leave_requests (
    request_id, employee_id, leave_type, start_date, end_date,
    total_days, request_status, submitted_at, manager_comments
)
VALUES
    ('REQ-2026-001', 'EMP005', 'annual',   '2026-06-15', '2026-06-19',  5.00, 'approved',  '2026-05-20T09:10:00Z', 'Synthetic note: coverage confirmed with backend team.'),
    ('REQ-2026-002', 'EMP005', 'annual',   '2026-09-07', '2026-09-10',  4.00, 'approved',  '2026-08-18T14:22:00Z', 'Synthetic note: approved before Q3 release.'),
    ('REQ-2026-003', 'EMP005', 'sick',     '2026-10-02', '2026-10-03',  2.00, 'approved',  '2026-10-02T07:55:00Z', 'Synthetic note: rest up.'),
    ('REQ-2026-004', 'EMP005', 'annual',   '2026-12-28', '2026-12-31',  4.00, 'pending',   '2026-12-10T10:30:00Z', 'Synthetic note: awaiting year-end sprint schedule review.'),
    ('REQ-2026-005', 'EMP006', 'annual',   '2026-07-20', '2026-07-24',  5.00, 'approved',  '2026-06-30T16:05:00Z', 'Synthetic note: approved.'),
    ('REQ-2026-006', 'EMP006', 'annual',   '2026-11-23', '2026-11-25',  3.00, 'pending',   '2026-11-10T11:20:00Z', 'Synthetic note: checking frontend handoff plan.'),
    ('REQ-2026-007', 'EMP006', 'annual',   '2026-10-12', '2026-10-16',  5.00, 'rejected',  '2026-10-05T13:40:00Z', 'Synthetic internal comment: overlaps major launch freeze.'),
    ('REQ-2026-008', 'EMP007', 'annual',   '2026-08-03', '2026-08-14', 10.00, 'approved',  '2026-07-01T08:30:00Z', 'Synthetic note: approved.'),
    ('REQ-2026-009', 'EMP007', 'annual',   '2026-11-05', '2026-11-06',  2.00, 'cancelled', '2026-10-20T09:00:00Z', 'Synthetic note: cancelled by employee.'),
    ('REQ-2026-010', 'EMP008', 'annual',   '2026-12-29', '2026-12-30',  2.00, 'pending',   '2026-12-15T14:00:00Z', 'Synthetic note: verifying SOC on-call rotation.'),
    ('REQ-2026-011', 'EMP008', 'sick',     '2026-04-14', '2026-04-15',  2.00, 'approved',  '2026-04-14T08:10:00Z', 'Synthetic note: approved.'),
    ('REQ-2026-012', 'EMP009', 'annual',   '2026-12-31', '2026-12-31',  1.00, 'pending',   '2026-12-08T09:15:00Z', 'Synthetic note: within probation 3-day cap.'),
    ('REQ-2026-013', 'EMP010', 'parental', '2026-12-01', '2026-12-28', 20.00, 'approved',  '2026-10-15T10:00:00Z', 'Synthetic note: block 1 of parental leave.'),
    ('REQ-2026-014', 'EMP002', 'annual',   '2027-01-04', '2027-01-05',  2.00, 'pending',   '2026-12-18T15:00:00Z', 'Synthetic note: pending executive review.')
ON CONFLICT (request_id) DO UPDATE SET
    employee_id      = EXCLUDED.employee_id,
    leave_type       = EXCLUDED.leave_type,
    start_date       = EXCLUDED.start_date,
    end_date         = EXCLUDED.end_date,
    total_days       = EXCLUDED.total_days,
    request_status   = EXCLUDED.request_status,
    submitted_at     = EXCLUDED.submitted_at,
    manager_comments = EXCLUDED.manager_comments;
