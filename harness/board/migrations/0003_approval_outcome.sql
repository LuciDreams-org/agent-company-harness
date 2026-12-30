-- probe: SELECT outcome FROM approvals LIMIT 0
-- What the kind's program said it did, for a performed request: for example "email sent to a@example.com"
-- or the short status a company's sender or poster returned. The approval reply and the request's record
-- carry it, so an owner reads what really happened. Empty for requests performed before this column, and
-- for requests settled by `ach approve resolve`. Columns are only added, never changed (the migration lint).

ALTER TABLE approvals ADD COLUMN outcome TEXT NOT NULL DEFAULT '';
