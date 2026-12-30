-- probe: SELECT agent_step, agent_reason, agent_started_at, agent_carry_out_after FROM approvals LIMIT 0
-- Agent approvers (design section 17). `agent_step` is empty until the approver pass looks at a request,
-- then `running` (an approver run answers it), `owners` (it goes to the owners; `agent_reason` says why),
-- `approved` or `denied` (the approver agent answered; `decided_by` is `agent:<name>`), and `tried` once
-- the pass tried to carry out an agent's approve (it never tries again; an owner does). `agent_reason`
-- is the approver's one short reason, or the harness's reason for sending it to the owners.
-- `agent_carry_out_after` is the time the chat line named; the pass never carries out before it.
-- Columns are only added, never changed (the migration lint).

ALTER TABLE approvals ADD COLUMN agent_step TEXT NOT NULL DEFAULT '';
ALTER TABLE approvals ADD COLUMN agent_reason TEXT NOT NULL DEFAULT '';
ALTER TABLE approvals ADD COLUMN agent_started_at TEXT;
ALTER TABLE approvals ADD COLUMN agent_carry_out_after TEXT;
