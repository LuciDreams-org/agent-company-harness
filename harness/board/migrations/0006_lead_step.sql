-- probe: SELECT lead_step, lead_round FROM tasks LIMIT 0
-- Lead agents (design section 18). On a lead agent's own task, `lead_step` is `waiting` while its parts are
-- worked on (the tick does not take it). On a part (a task under a lead agent's task, for an agent it
-- leads), `lead_step` is `question` while its question waits for the lead, `accepted` once the lead
-- accepted it, and empty otherwise. `lead_round` counts the times the lead sent the part back; at the
-- third a person decides. Columns are only added, never changed (the migration lint).

ALTER TABLE tasks ADD COLUMN lead_step TEXT NOT NULL DEFAULT '';
ALTER TABLE tasks ADD COLUMN lead_round INTEGER NOT NULL DEFAULT 0;
