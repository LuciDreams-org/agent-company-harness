# Records

Every step and handoff leaves one record: runs, messages, checks, verdicts, approvals, skill uses and
updates, notes, chat routing and tool failures. Records are the run history (there is no history table),
and they are what a tracing tool or a history replay script reads later.

Files: `<company>/state/records/<YYYY-MM-DD>.jsonl`. One JSON object per line, keys sorted. Each line is
written with one append call, so runs in parallel never mix lines. Lines are never changed.

| # | Field | Meaning |
|---|---|---|
| 1 | `ts` | Time in UTC, ISO 8601. |
| 2 | `kind` | `task`, `message`, `run_end`, `check`, `verdict`, `approval`, `skill_use`, `skill_update`, `note`, `chat_route`, `routing`, `tool_failure`, `job_failure`, `plan`, `report`, `role_change`, `facts`. |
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
| 1 | `note` | `layer`: `log`, `short`, `shared`, `skill`, `conduct` (a new note in that file, with `target`, `id`, `source`, and `agent` for agent files), `rejection` (a checker reason, the signal of the nightly skill run), `correction` (an owner correction, with `skill`), `deleted`, `promote` (the weekly run, with its `lines`), `runner` (a runner problem). |
| 2 | `skill_use` | `skill`: a skill the run read (a file in its folder) or called by name. |
| 3 | `skill_update` | From the skill writer: `skill`, `file`, `backup` (the backup id that undoes it). From the same-night check: `update`, `skill`, `check` (`pass` or `fail`), `day`; `ended` is the check result. |
| 4 | `tool_failure` | `tool`, `input`, `error` of one failed call. The runner also adds it to `memory/tool-failures.jsonl`. |
| 5 | `plan` | One per `ach plan daily`: `lines` (what it did) and `priority_changes`. Each priority change is also a `task` record. |
| 6 | `report` | One per `ach report daily`: `parts` (lines per part), `broken` (parts that failed, and `chat post` when the post failed), `delivered`, and `through` (the file and line of the last record the report read); `output_ref` is the saved report; `ended` is `ok` or `not delivered`. The next report's window starts after the `through` place of the last delivered report. |
| 7 | `routing` | One routing decision of the model router, copied by the runner from the router's ledger after a run (`who` is `router`): `model` (the model it chose), `baseline` (the model it would have used), `ledger_ts`, and `saved_usd` only when the router writes one. `run_id` is set when the decision fell inside that run's time window. Read by part 6 of the daily report. |
| 8 | `role_change` | A proposed, accepted or dropped role file change: `id`, `agent`, and for accepted ones `version`. |
| 9 | `facts` | One per `ach facts extract`: `facts` (count kept) and `dropped`; `output_ref` is the facts file. |

Example line (one line in the file):

```json
{"detail": {}, "duration_s": 41.2, "ended": 0, "input_ref": "state/runs/r-3f9a01c2d4/prompt.md", "kind": "run_end", "output_ref": "state/runs/r-3f9a01c2d4", "run_id": "r-3f9a01c2d4", "task_id": "t-81c0aa52e7", "tools_used": ["Read", "Write"], "ts": "2026-05-04T06:00:12Z", "what": "run of t-81c0aa52e7", "who": "content-writer"}
```
