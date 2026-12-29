# Sources

This harness follows patterns of the SDD harness (https://github.com/Specbound/sdd-harness) where it has
one. With its maintainer's permission, some of its files are also copied or adapted. Those files live only
under `vendor/sdd-harness/`, start with a comment line naming their source, and are listed in the second
table below (see also `NOTICE`). Code outside `vendor/` is written for this project. Each row of the first
table says what the pattern is, where it was seen, and how this version differs. Parts with no outside
pattern are marked "own design".

| # | Part | Pattern followed | Seen in | How this version differs |
|---|---|---|---|---|
| 1 | `harness/selfcheck` | One command runs every deterministic check and fails loudly; scripts carry their own tests | The SDD harness verify pipeline and the `*.test.sh` files next to its hooks | Python standard library `unittest` instead of shell tests. Groups: lints, tests, example company, bug catalog, sources. |
| 2 | `harness/board` | Own design. The SDD harness passes work between steps through a hand-off file; the design replaces that file with a task board. | - | Two SQL tables, portable to Postgres, a probe line per migration instead of a ledger table. |
| 3 | `harness/records` | Append-only decision log, one JSON object per line, never rewritten | The SDD harness model router ledger | One record format for every step and handoff, written with one append call; no rollup file. |
| 4 | `harness/company` | Own design. The SDD harness has no company table. | - | One TOML file is the single source for headers, skill tables, rules and block rules. |
| 5 | `harness/runner` | A coordinator starts each agent as a fresh run, one per task and step; results go to files; agents never call each other | The SDD harness commands, which start one fresh subagent per task step | Each run is a separate `claude -p` process in its own empty folder, started by a scheduled tick, not a subagent of a main session. |
| 6 | `harness/proofs` | Own design. The design asks for one script check per task type. | - | Checks return pass, fail or empty; company scripts use exit codes 0, 1 and 3. |
| 7 | `harness/testing` | Own design. | - | A stub agent program that plays a scripted plan, so no check needs a model. |
| 8 | `harness/generator` | Agent files with a header (name, description, tools, model) and a body; a short listed tier of skills and a library reached by path | The SDD harness agent files and its two-tier skill sync with a manifest | Everything is made from one company table; block rules are generated `Read(...)` and `Edit(...)` deny entries; a drift check compares the files on disk with a fresh run. |
| 9 | `harness/roles` | Six-part agent prompt (role, mission, protocol, constraints, fallback, output); a judge, diagnose and propose loop | The SDD harness agent files and its prompt-diagnosis agent | A format check and a review log with rounds; the final level also needs a dry run of the current file. The weekly feedback counts rejects, asks a model with no tools for exact line changes, and an owner accepts each one, which gives the file a new version and date. |
| 10 | `harness/install` | Project-only install that leaves machine-wide state alone | The SDD harness setup notes on scoped installs | Copy only, inside one folder, with a manifest; never touches the machine. The update checks the manifest, writes the new copy beside the old one, swaps them with two renames, and puts the old copy back if a run stopped between them. |
| 11 | `harness/jobs` | Own design. The design asks that a failed scheduled job becomes one task for its owner. | - | Reads the scheduler's crash log from a saved offset; one open task per job. |
| 12 | `harness/chat` | Own design. A small router in front of an existing chat bridge. | - | One regular expression per command; the chat user maps to an owner or lead through the company table. |
| 13 | `harness/sitecheck` | Desktop and phone screenshots of a changed page before it ships | The SDD harness dev workflow rule that web work gets screenshots at two widths | One command, run through a browser launcher named in an environment variable; fails with UNPROVEN without one. |
| 14 | `harness/approvals` | Own design. The design's approval rules and tier table. | - | Drafts are copied and hashed at request time; the chat post is built by code from the draft; one compare-and-set per answer and per perform; the push gate compares the checker's tree hash. |
| 15 | `harness/model` | A step that reads text with no tools, then a script acts on its answer | The SDD harness routines that run `claude -p` on a prompt file and parse the reply | One adapter call, `ask(company, prompt) -> text`. The default runs `claude -p --tools ""` with no MCP servers from an empty folder under `state/`, and refuses an answer whose run listed any tool. Tests use a fake with a queue of answers. |
| 16 | `harness/memory` | Memory tiers (hot, warm, meta, cold) with size limits written in the files; a failed-call ledger with a warning before a repeat | The SDD harness memory folder, its housekeeping run and its tool-failure hooks | Per-agent notes log and short notes, shared notes, skill notes, conduct notes and an archive; one line per note with an id, so an owner can delete one; the weekly promote is one model call that only names ids, and the script copies the lines. The failed-call code is vendored (table below). |
| 17 | `harness/skills` | One writer for skill files with a backup before every write; a nightly augment run; a weekly curator | The SDD harness `skill-write.sh`, its skill-augment agent and its skill-curator routine | Python instead of shell. Additions only, at most 150 characters with source and date, at most 3 skills a night; a second model call checks each addition the same night; drafts go to `_drafts/` and are on no agent's list. |
| 18 | `harness/plan` | Own design. The design's daily plan script. | - | Reuses the failed-jobs code, then sets priorities from due dates; no model; one `plan` record. |
| 19 | `harness/report` | A daily briefing built by a script from logs, with a list of what needs a person | The SDD harness daily briefing routine | Seven fixed parts from the board and the records, a file change snapshot, a window that starts after the last record the last delivered report read; posted through the chat adapter. |
| 20 | `harness/facts` | Own design. The design's step with no tools that reads outside text first. | - | One model call; the text sits between marker lines with a random tag; the script checks and writes every fact. |
| 21 | `harness/integrations` | Optional tools switched on per project: the model router behind `ANTHROPIC_BASE_URL` with its append-only ledger, session memory, context tools, tracing | The SDD harness router (`scripts/router/`, its `ledger.jsonl` with `selected_model` and `baseline_model`) and its setup notes for headroom and the other context tools | One file, every block off by default, applied by the runner to one run at a time (environment, run folder `mcp.json`, the run's copy of the agent file, the prompt); nothing machine-wide. The router ledger is read, never written, and copied into `routing` records. |

## Vendored files

Files copied or adapted from the SDD harness, with permission.

| # | Our path | Its path in the SDD harness | What changed |
|---|---|---|---|
| 1 | `vendor/sdd-harness/tool_failures.py` | `hooks/claude/tool-failure-capture.sh` and `hooks/claude/tool-failure-recall.sh` | One Python file instead of two shell hooks; the runner fills the ledger from the transcript instead of a PostToolUseFailure hook; the ledger path is an argument; the warning goes out as hook JSON; a lock file keeps parallel runs from losing updates; it warns after one failure. |
