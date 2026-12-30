-- probe: SELECT brief_score FROM tasks LIMIT 0
-- The brief score of a task one agent filed for another (1 to 5, worked out by rule, not judged; see
-- harness/scores/brief.py). Empty for tasks a person or a script filed, and for tasks filed before this
-- column. Information only: nothing decides on it. Columns are only added, never changed (the migration lint).

ALTER TABLE tasks ADD COLUMN brief_score REAL;
