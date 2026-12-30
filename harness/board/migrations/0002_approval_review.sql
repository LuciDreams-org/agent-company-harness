-- probe: SELECT review FROM approvals LIMIT 0
-- An approval request filed by a task marked "needs review" waits for the checker (review = 'waiting')
-- and can be approved only after the checker passed the round that filed it (review = 'passed').
-- A request of a task with no review mark has review = 'none'. A checker reject withdraws the round's
-- requests: review = 'withdrawn' with state 'denied', an end state no command can leave. Commands show
-- such a request as "withdrawn". Columns are only added, never changed (the migration lint).

ALTER TABLE approvals ADD COLUMN review TEXT NOT NULL DEFAULT 'none'
    CHECK (review IN ('none', 'waiting', 'passed', 'withdrawn'));
ALTER TABLE approvals ADD COLUMN filed_round INTEGER;
CREATE INDEX approvals_task ON approvals (task_id);
