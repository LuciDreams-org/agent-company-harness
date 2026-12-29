# Records

Every step and handoff leaves one record: runs, messages, checks, verdicts, approvals, skill uses and
updates, notes, chat routing and tool failures. Records are the run history (there is no history table),
and they are what a tracing tool or a history replay script reads later.

Files: `<company>/state/records/<YYYY-MM-DD>.jsonl`. One JSON object per line, keys sorted. Each line is
written with one append call, so runs in parallel never mix lines. Lines are never changed.

| # | Field | Meaning |
|---|---|---|
| 1 | `ts` | Time in UTC, ISO 8601. |
| 2 | `kind` | `task`, `message`, `run_end`, `check`, `verdict`, `approval`, `skill_use`, `skill_update`, `note`, `chat_route`, `routing`, `tool_failure`, `job_failure`. |
| 3 | `task_id`, `run_id` | Links to the task and the run. Empty when not about one. |
| 4 | `who` | Who acted: an agent, `runner`, `owner:<name>`, `lead:<name>`, `job:<name>`. |
| 5 | `what` | One line on what happened. For a message, the message. |
| 6 | `input_ref`, `output_ref` | Paths relative to the company folder (the prompt file, the run folder). |
| 7 | `tools_used` | Tool names from the run transcript. |
| 8 | `ended` | Exit code, check result, verdict or new state. |
| 9 | `duration_s` | Seconds, for runs and checks. |
| 10 | `detail` | Extra fields, for example the tree hash in a checker verdict. |

Example line (one line in the file):

```json
{"detail": {}, "duration_s": 41.2, "ended": 0, "input_ref": "state/runs/r-3f9a01c2d4/prompt.md", "kind": "run_end", "output_ref": "state/runs/r-3f9a01c2d4", "run_id": "r-3f9a01c2d4", "task_id": "t-81c0aa52e7", "tools_used": ["Read", "Write"], "ts": "2026-05-04T06:00:12Z", "what": "run of t-81c0aa52e7", "who": "content-writer"}
```
