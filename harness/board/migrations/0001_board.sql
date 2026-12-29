-- probe: SELECT id FROM approvals LIMIT 0
-- Task board: two tables, tasks and approvals.
-- Portable subset: applies to SQLite and to Postgres without change.
-- Times are ISO 8601 text in UTC. Ids are made by the code.

CREATE TABLE tasks (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    body TEXT NOT NULL DEFAULT '',
    agent TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL CHECK (source IN ('command', 'chat', 'plan', 'job-failure', 'checker', 'agent', 'run-now')),
    created_by TEXT NOT NULL,
    priority INTEGER NOT NULL DEFAULT 2 CHECK (priority BETWEEN 1 AND 3),
    due TEXT,
    state TEXT NOT NULL DEFAULT 'open' CHECK (state IN (
        'open', 'taken', 'review', 'reviewing', 'done', 'needs_person', 'set_aside', 'stopped')),
    state_reason TEXT NOT NULL DEFAULT '',
    check_name TEXT NOT NULL DEFAULT '',
    needs_review INTEGER NOT NULL DEFAULT 0 CHECK (needs_review IN (0, 1)),
    review_round INTEGER NOT NULL DEFAULT 0,
    fail_count INTEGER NOT NULL DEFAULT 0,
    same_output_count INTEGER NOT NULL DEFAULT 0,
    last_output_hash TEXT NOT NULL DEFAULT '',
    job_name TEXT,
    parent_id TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX tasks_state ON tasks (state);

-- At most one open task per failing job.
CREATE UNIQUE INDEX tasks_one_open_per_job ON tasks (job_name)
    WHERE job_name IS NOT NULL AND state NOT IN ('done', 'stopped');

CREATE TABLE approvals (
    id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL REFERENCES tasks (id),
    agent TEXT NOT NULL,
    kind TEXT NOT NULL,
    draft_path TEXT NOT NULL,
    draft_hash TEXT NOT NULL,
    summary TEXT NOT NULL,
    state TEXT NOT NULL DEFAULT 'pending' CHECK (state IN (
        'pending', 'approved', 'denied', 'performing', 'performed', 'refused')),
    decided_by TEXT,
    decided_at TEXT,
    performed_at TEXT,
    refusal TEXT NOT NULL DEFAULT '',
    requested_at TEXT NOT NULL
);

CREATE INDEX approvals_state ON approvals (state);
