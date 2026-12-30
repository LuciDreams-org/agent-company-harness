# Records

Every step and handoff leaves one record: runs, messages, checks, verdicts, approvals, skill uses and
updates, notes, chat routing and tool failures. Records are the run history (there is no history table),
and they are what a tracing tool or a history replay script reads later.

Files: `<company>/state/records/<YYYY-MM-DD>.jsonl`. One JSON object per line, keys sorted. Each line is
written with one append call, so runs in parallel never mix lines. Lines are never changed.

| # | Field | Meaning |
|---|---|---|
| 1 | `ts` | Time in UTC, ISO 8601. |
| 2 | `kind` | `task`, `message`, `run_end`, `check`, `verdict`, `approval`, `skill_use`, `skill_update`, `note`, `chat_route`, `routing`, `tool_failure`, `job_failure`, `plan`, `report`, `role_change`, `facts`, `model_call`, `score`, `lead`. |
| 3 | `task_id`, `run_id` | Links to the task and the run. Empty when not about one. |
| 4 | `who` | Who acted: an agent, `runner`, `owner:<name>`, `lead:<name>`, `job:<name>`. |
| 5 | `what` | One line on what happened. For a message, the message. |
| 6 | `input_ref`, `output_ref` | Paths relative to the company folder (the prompt file, the run folder). |
| 7 | `tools_used` | Tool names from the run transcript. |
| 8 | `ended` | Exit code, check result, verdict or new state. |
| 9 | `duration_s` | Seconds, for runs and checks. |
| 10 | `detail` | Extra fields, for example the tree hash in a checker verdict. |

Details of the memory and skill loop records:

| # | Kind | `detail` |
|---|---|---|
| 1 | `note` | `layer`: `log`, `short`, `shared`, `skill`, `conduct` (a new note in that file, with `target`, `id`, `source`, and `agent` for agent files), `rejection` (a checker reason, the signal of the nightly skill run), `correction` (an owner correction, with `skill`), `deleted`, `promote` (the weekly run, with its `lines`), `runner` (a runner problem; a run that starts inside a work copy has one with `project`, `path` and `project_helpers`, `docs/DESIGN.md` section 20). |
| 2 | `skill_use` | `skill`: a skill the run read (a file in its folder) or called by name. |
| 3 | `skill_update` | From the skill writer: `skill`, `file`, `backup` (the backup id that undoes it). From the same-night check: `update`, `skill`, `check` (`pass` or `fail`), `day`; `ended` is the check result. |
| 4 | `tool_failure` | `tool`, `input`, `error` of one failed call. The runner also adds it to `memory/tool-failures.jsonl`. |
| 5 | `plan` | One per `ach plan daily`: `lines` (what it did) and `priority_changes`. Each priority change is also a `task` record. |
| 6 | `report` | One per `ach report daily`: `parts` (lines per part), `broken` (parts that failed, and `chat post` when the post failed), `delivered`, and `through` (the file and line of the last record the report read); `output_ref` is the saved report; `ended` is `ok` or `not delivered`. The next report's window starts after the `through` place of the last delivered report. |
| 7 | `routing` | One routing decision of the model router, copied by the runner from the router's ledger after a run (`who` is `router`): `model` (the model it chose), `baseline` (the model it would have used), `ledger_ts`, and `saved_usd` only when the router writes one. `run_id` is set when the decision fell inside that run's time window. Read by part 6 of the daily report. |
| 8 | `role_change` | A proposed, accepted or dropped role file change: `id`, `agent`, and for accepted ones `version`. |
| 9 | `facts` | One per `ach facts extract`: `facts` (count kept) and `dropped`; `output_ref` is the facts file. Inside a run, also `usage` of its model call (copied by the runner from the run folder, which the agent can write: information only). |
| 10 | `run_end` | `usage`: what the model program reported at the end of the run: `model`, `tokens_in`, `tokens_out`, `cached_tokens`, `cache_write_tokens`, `turns`, and `cost_usd` when it reported one. Absent when the transcript holds no result event. |
| 11 | `model_call` | One per model call the harness makes itself outside a run (skill loop, notes promote, role feedback, facts step in an owner session), with `usage` as above; `who` is the job. Written when the model adapter reports usage (the default one does). |
| 12 | `score` | `type` `brief`: one brief scored by rule (`brief_of` `task` or `helper`, `by`, `to`, `score`, `dims`); `ended` is the score. `type` `trust`: one agent's trust score for a day (`day`, `agent`, `score`, `change`, `raw`, `reasons`), `who` `job:trust-score`. `type` `trust_day`: a day the trust job scored (`day`, `changed`). Information only. |

| 13 | `approval` | Always `approval_id`. An approver agent's answer (`who` is the approver agent, `docs/DESIGN.md` section 17): `agent_decision` (`approve`, `deny` or `owner`), `reason` (one line, the agent's words, or the harness's when `harness_reason` is true), `requester`, `draft_hash` (what was approved), `run_id`, and for an approve `carry_out_after`; an answer that came after the request moved on has `late` and `ended` `ignored`. An owner's answer to a request an approver agent answered has `overrules` or `agrees_with` (the approver's name). A request sent to the owners by a rule has `to_owners` (the reason); one taken back has `taken_back`. A performed request has `outcome` and `approved_by` (`owner:<name>` or `agent:<name>`); one carried out by a service tool (`docs/DESIGN.md` section 19) also has `service_tool` and `draft_hash` (the hash of the input that ran). The approver's run leaves a `run_end` with `approver_run` and `approval_id`. |

| 14 | `lead` | One step of a lead agent (`docs/DESIGN.md` section 18): `step` (`delegated`, `accepted`, `sent_back`, `answered`, `sent_on`, `reported`; `asked` when a part's agent asks its lead), `part` (the part's task id), for a send back `round`, and for `asked` `to` (the lead). `who` is the lead (the part's agent for `asked`); `task_id` is the lead's task (the part's for `asked`). |

A `note` of layer `correction` also has `agent` (the agent it is for, or empty) and `again` (the note id or
`role` the agent already held on the matter, `same text` for a repeat of an earlier correction, or empty).

Example line (one line in the file):

```json
{"detail": {}, "duration_s": 41.2, "ended": 0, "input_ref": "state/runs/r-3f9a01c2d4/prompt.md", "kind": "run_end", "output_ref": "state/runs/r-3f9a01c2d4", "run_id": "r-3f9a01c2d4", "task_id": "t-81c0aa52e7", "tools_used": ["Read", "Write"], "ts": "2026-05-04T06:00:12Z", "what": "run of t-81c0aa52e7", "who": "content-writer"}
```
