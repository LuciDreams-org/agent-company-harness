-- probe: SELECT project FROM tasks LIMIT 0
-- Work copies (design section 20). `project` names one work copy, a folder right inside the task agent's
-- `work_copies` folder; the run then starts inside it. Empty: the run starts in its own run folder, as
-- before. Columns are only added, never changed (the migration lint).

ALTER TABLE tasks ADD COLUMN project TEXT NOT NULL DEFAULT '';
