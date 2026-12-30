# Build plan: agent-company-harness, first build

This plan says what the first build contains, in which order it is built, and how each part is proven.
It follows `docs/DESIGN.md`. Where the plan had to choose, the choice and the reason are written here.
Open contradictions in the design are listed in the project's questions file and summed up in section 13.

## Summary for owners

| # | What | One line |
|---|---|---|
| 1 | Language | Python 3.13, standard library only. No server, no web screen, no framework. |
| 2 | One command | `bin/ach` does everything: board, runner, approvals, generator, notes, skills, plan, report. |
| 3 | One check | `bin/ach-check` runs every scripted check in about a minute and fails loudly. No model call. |
| 4 | Board | SQLite file with two tables, tasks and approvals. The same SQL files apply to Postgres. |
| 5 | Records | Every run, message, verdict and action leaves one line in a plain JSON lines record file. |
| 6 | Agents | Each run is a separate `claude -p` process started from its own empty folder. Tests use a stub agent. |
| 7 | Company table | One TOML file per company: leads, agents, tools, services, checks, models. |
| 8 | Generator | Makes each agent's header, skill table, rule file, block rules and service list from the table. |
| 9 | Approvals | Email is the only enabled kind. Only an owner approves or denies, by id. One program sends once, to an outbox in tests. |
| 10 | Memory and skills | Plain notes files in four tiers. Skills get short dated lines each night, through one writer with backups. |
| 11 | Install and update | Two scripts that write only inside one company folder. A check proves nothing is written outside. |
| 12 | Example company | Harbor Bikes, made up, 7 agents. Its files are the test fixtures and the documentation by example. |
| 13 | Order | 9 waves. Wave 1 already takes one task from the board to done with a stub agent. |
| 14 | Real runs | 3 per pass of the tagged suite, 7 role dry runs once, 3 probes. 30 in total at most. |
| 15 | Not built | The later-phase list (run limits, honest run endings, evaluation layer, replay checker and the rest). Room is left. |

## 1. Ground rules for the build

| # | Rule | Where it comes from |
|---|---|---|
| 1 | No private data. Every name, address and id is made up. Emails use `example.com`, addresses use `192.0.2.x`, paths use `/path/to/company`. | Requirements 4.1 |
| 2 | SDD harness code may be copied or adapted, with its maintainer's permission, only under `vendor/sdd-harness/`, each file with a first comment line naming its source, listed in `docs/SOURCES.md` and covered by `NOTICE`. Paths, names and ids of the install the reference copy came from are removed first. Working parts are not rebuilt just to swap in copied code. The overlap lint skips `vendor/` only. | Owner decision, round 2 (replaces requirements 4.2) |
| 3 | Nothing is read or written outside the project folder. Tests put every temporary file in `.tmp/` inside the project, never in the system temp folder. Real runs and browser runs too. One known exception: Claude Code itself writes its own session files under the user's home folder during a real run (question 17). | Requirements 4.3 |
| 4 | Every outside service sits behind a small adapter with a fake. | Requirements 4.4 |
| 5 | Machine-level tools are optional integrations, off by default. The harness never installs or starts them. Nothing is installed with pip. | Requirements 4.5 |
| 6 | The default check makes no model call. Real runs sit in a tagged suite with a hard counter. | Requirements 4.7 |
| 7 | Small. When a part grows past what the design needs, it is cut and the cut is written in this plan. | Requirements 4.8 |
| 8 | Plain words in every document. No em dashes. A check scans for them. | Brief |

## 2. Layout of this repository

| # | Path | Holds |
|---|---|---|
| 1 | `bin/ach` | The one command line tool. Thin: it calls `harness/cli.py`. |
| 2 | `bin/ach-check` | The one fast check command. Options `--real` and `--browser` run the tagged suites. |
| 3 | `bin/ach-install`, `bin/ach-update` | Install into and update one company folder. |
| 4 | `harness/` | The code, one folder per part (table in section 4). |
| 5 | `harness/board/migrations/` | The SQL migration files. |
| 6 | `harness/testing/` | The stub agent, the fake model, the fake chat tool, the fake poster, the fake service (a tiny MCP server). |
| 7 | `examples/harbor-bikes/` | The made-up example company, laid out exactly as a real company folder. |
| 8 | `examples/blank/` | The empty company skeleton that install copies when a file is missing. |
| 9 | `tests/` | Standard library `unittest` tests. `tests/real/` and `tests/browser/` are the tagged suites. |
| 10 | `docs/` | Design, this plan, go-live guide, commands, company table format, record format, bug catalog, sources. |
| 11 | `requirements.txt` | Empty except a comment: no packages. The browser suite uses a Playwright launcher named in the `ACH_BROWSER` environment variable. |

Vertical slices: each part keeps its code, its data shapes and its tests together. Two helpers are used by
almost every part: the record writer and the company loader. They are parts of their own (`records/` and
`company/`), not a general utilities folder.

## 3. Layout of a company folder

A company installs the harness into one folder, for example `/path/to/company/agents/`. Inside it:

| # | Path | Owner | Notes |
|---|---|---|---|
| 1 | `harness/` | Harness | Code and `bin/`. Replaced on every update. Holds `VERSION` and `MANIFEST.json` (file hashes). |
| 2 | `company.toml` | Company | The company table (section 5.2). |
| 3 | `homes/skills.json`, `homes/rules.json` | Company | Homes of skills and of rules and facts (requirements 5, rows 4 and 5). |
| 4 | `skills-index.json` | Company | The skills index (requirements 5, row 3). |
| 5 | `skills/` | Company | The skills folder. Name is set in `company.toml`. The skill loop writes only here. |
| 6 | `roles/<agent>.md` | Company | Hand-written role files, the six parts, no header. |
| 7 | `roles/reviews/<agent>.md` | Company | Log of the review rounds and the dry run for each role file. |
| 8 | `jobs.toml` | Company | The scheduler file (requirements 5, row 1). |
| 9 | `integrations.toml` | Company | Which optional tools are on and how they are reached. Off by default. |
| 10 | `adapters/` | Company | The company's own adapters (chat tool, sender, poster, approval kinds, model call). |
| 11 | `memory/` | Company | Notes files in the four tiers, owner corrections, conduct notes. |
| 12 | `generated/` | Generator | Written only by `ach gen`. Never edited by hand. A check compares it with a fresh run. |
| 13 | `state/` | Runtime | Board database, records, run folders, outbox, backups, reports. Not in the company's git. |

Installed tree of row 1: `<folder>/harness/harness/` (the code) and `<folder>/harness/bin/` (`ach`,
`ach-check`, `ach-install`, `ach-update`). `<folder>/harness/bin/ach` finds the company folder as the parent
of `<folder>/harness/` when `--company` is not given.

Install writes `harness/` and copies a file from `examples/blank/` only where the company has none. Update
replaces `harness/` only and never touches rows 2 to 13. This answers open point 4 of the requirements.

## 4. The parts and their commands

| # | Part (folder) | Commands | Design section |
|---|---|---|---|
| 1 | `company/` | `ach company check` (table, homes, owners, sizes) | 4 |
| 2 | `records/` | none (library), format in `docs/RECORDS.md` | 2, 14 |
| 3 | `board/` | `ach task add`, `list`, `show`, `message`, `move`, `stop` | 2, 6 |
| 4 | `runner/` | `ach runner tick [--wait]`, `ach runner run <task>`, `ach task run-now` | 2, 3 |
| 5 | `proofs/` | none (library), the check registry | 3 |
| 6 | `generator/` | `ach gen`, `ach gen --check` | 4, 5 |
| 7 | `roles/` | `ach roles check`, `ach roles proposals`, `ach roles accept <id>` | 4 |
| 8 | `jobs/` | `ach jobs failures` | 2 |
| 9 | `chat/` | `ach chat route --from <chat user> --text <message>` | 2, 7 |
| 10 | `approvals/` | `ach approve list`, `ach approve <id>`, `ach deny <id>`, `ach approve perform <id>`, `ach gate push` | 7 |
| 11 | `memory/` | `ach notes add`, `delete`, `promote`, `correct` | 8 |
| 12 | `skills/` | `ach skills nightly`, `verify`, `curate`, `drafts`, `restore` | 9 |
| 13 | `facts/` | `ach facts extract <file>` | 4 (outside text) |
| 14 | `plan/` | `ach plan daily` | 11 |
| 15 | `report/` | `ach report daily` | 11 |
| 16 | `integrations/` | none (library, applied by the runner) | 10 |
| 17 | `install/` | `bin/ach-install`, `bin/ach-update` | 13 |
| 18 | `testing/` | stub agent, fakes | 12 |
| 19 | `selfcheck/` | `bin/ach-check` (repository mode), `bin/ach-check --company <folder>` (company mode) | 12, 13 |
| 20 | `sitecheck/` | `ach sitecheck <page> --out <folder>`: renders the page at desktop and phone width through the launcher in `ACH_BROWSER` and saves both screenshots | 6.2, Table 3 |

Check command modes: repository mode is the full list in section 8. Company mode, for a company after an
update (design 13.6), runs `ach company check`, `ach gen --check`, `ach roles check` and a manifest check of
the installed harness. It has no privacy lint, bug catalog or sources group, because a company's own data
is real. The installed copy uses company mode by default. A test plants a real-looking email in a fixture
company and shows company mode passes while repository mode would refuse it.

Every command takes `--company <folder>` (default: the folder that holds `harness/`). Every command that acts
for a person takes `--as <who>`: `owner:<name>`, `lead:<name>`, an agent name, or `job:<name>`. The chat
router sets `--as` from the chat user the bridge reports, mapped through `owners` and `lead.chat_users`.

**Identity is not a wall.** Every agent has Bash and can type any `--as`. The harness adds two guards: the
approval commands accept only an `owner:` identity named in `[company].owners`, and the runner sets an
environment marker (`ACH_RUN_ID`) in each run that the approval commands refuse. No `Bash(...)` deny entries
are generated: their matching is not among the checked facts. The design says limits stop mistakes, not
deliberate attacks (design section 5). The go-live guide says how to add a hard wall if a company needs one.

## 5. Data shapes

### 5.1 Board (SQLite now, Postgres later)

Two tables. Times are ISO 8601 text in UTC. Ids are text (`t-` or `a-` plus 10 random hex digits), made by
the code, so no auto-increment syntax is needed. The one listed difference: SQLite stores booleans as 0 and 1
in an `INTEGER` column, Postgres could use `BOOLEAN`; the code reads both. This answers open point 1.

Portability is checked two ways. Migration files: an allow-list lint (every statement starts with `CREATE
TABLE`, `CREATE INDEX`, `CREATE UNIQUE INDEX` or `ALTER TABLE ... ADD COLUMN`). Queries in code: they live
only in `harness/board/`, and a block-list lint refuses `INSERT OR`, `REPLACE INTO`, `BEGIN IMMEDIATE`,
`PRAGMA`, `AUTOINCREMENT`, `strftime` and `LIMIT` inside `UPDATE`. SQLite settings that are not SQL (busy
timeout, foreign keys) are set by the connection code, not in the files.

**Schema upgrades without a third table.** Each migration file starts with a `-- probe:` line, a query that
succeeds only when the migration is already applied (for example `SELECT new_column FROM tasks LIMIT 0`). On
open, the board runs the probe of each file in order and applies the files whose probe fails. No ledger
table, works the same on Postgres. A test upgrades an old database that has rows in it.

**Table tasks**

| # | Field | Meaning |
|---|---|---|
| 1 | `id`, `title`, `body` | The task. |
| 2 | `agent` | The agent it is for, or `project:<folder>` for a hand-off. |
| 3 | `kind` | Kind of work, used to pick the default check and to spot repeating work. |
| 4 | `source` | `command`, `chat`, `plan`, `job-failure`, `checker`, `agent`, `run-now`. |
| 5 | `created_by` | Who added it (`owner:<name>`, `lead:<name>`, agent, `job:<name>`). |
| 6 | `priority`, `due` | 1 (high) to 3 (low); a date or empty. |
| 7 | `state` | `open`, `taken`, `review`, `reviewing`, `done`, `needs_person`, `set_aside`, `stopped`. |
| 8 | `state_reason` | One line on why it is in that state. |
| 9 | `check_name` | The proof check to use. Empty means the agent's default. |
| 10 | `needs_review` | 0 or 1. From the agent's default or from whoever creates the task. |
| 11 | `review_round` | 0 to 3. |
| 12 | `fail_count`, `same_output_count`, `last_output_hash` | For setting stuck work aside. |
| 13 | `job_name` | For tasks made from a failed job. A partial unique index allows one task per job in any state except `done` and `stopped`. |
| 14 | `parent_id` | The task that caused this one, if any. |
| 15 | `created_at`, `updated_at` | Times. |

Taking a task is one statement: `UPDATE tasks SET state='taken' ... WHERE id=? AND state='open' RETURNING id`.
Two runners can never take the same task. The SQLite connection sets a busy timeout so parallel runs wait.

**Table approvals**

| # | Field | Meaning |
|---|---|---|
| 1 | `id`, `task_id`, `agent` | The request and where it came from. |
| 2 | `kind` | Action kind, for example `email`. Must be on the enabled list and not tier 3. |
| 3 | `draft_path`, `draft_hash` | The exact draft file (copied into `state/drafts/`) and its SHA-256 at request time. |
| 4 | `summary` | The exact text posted to the chat tool. |
| 5 | `state` | `pending`, `approved`, `denied`, `performing`, `performed`, `refused`. |
| 6 | `decided_by`, `decided_at`, `performed_at`, `refusal` | Who answered, when, and why a perform was refused. |
| 7 | `requested_at` | Time. |

Task messages and run history are not tables. They are records (5.3). The design says two tables.

### 5.2 Company table (`company.toml`)

This file did not exist in the first company's data, so it is designed here (requirements 5). It is the
single source for the generator, the block rules and the role file headers. Its shape is frozen in wave 1
(`docs/COMPANY-TABLE.md`); later waves add fields, never rename them.

| # | Section | Fields |
|---|---|---|
| 1 | `[company]` | `name`, `skills_dir`, `scheduler_file`, `crash_log`, `runs_dir`, `auto_publish_kind` (optional), `owners` (owner names with their chat users), `skill_loop` (on or off), `stuck_after_hours` |
| 2 | `[[lead]]` | `name`, `chat_users` |
| 3 | `[[service]]` | `name`, `mcp` (the MCP server entry), `read_tools`, `draft_tools`, `write_tools`, `send_tools` |
| 4 | `[[agent]]` | `name`, `lead`, `description`, `model`, `tools`, `services` (list of `{name, mode}`, mode `read-only` or `full`), `checks`, `default_check`, `needs_review`, `kinds` (list of `{name, publishes}`; `publishes` is required, true or false), `helpers` (developer only) |
| 5 | `[approvals]` | `enabled` (list of kinds), `tiers` (optional override of the default tier list, design section 7) |
| 6 | `[adapters]` | `chat`, `sender`, `poster`, `model`, and one per enabled approval kind: a module path inside the company folder or a harness fake |
| 7 | `[runner]` | `agent_command` (default `claude -p` with flags, tests point it at the stub), `test_command` for `dev-task` |
| 8 | `[site_check]` | `desktop_width`, `phone_width`. The browser launcher comes from the environment variable `ACH_BROWSER`, never from a committed file. |

Skills of an agent are not listed per agent. They come from `homes/skills.json`: a skill whose home is the
agent, `lead:<its lead>` or `shared`. The generator joins each home entry to `skills-index.json` on
`id` = `skill` to get the path and the one-line description, and fails on a skill missing from either file.
`plan_owner` is read and kept but not used in the first build (question 16). Rules come from
`homes/rules.json` the same way. Each skill and each rule has exactly one home, so the table stays the
single source.

A task gets `needs_review = 1` when its kind has `publishes = true`, unless the kind is the company's
`auto_publish_kind`; nobody can switch that off. For other kinds the agent's `needs_review` default applies,
and whoever creates the task can set it either way. A kind not in the agent's `kinds`, or a check not in
its `checks`, is refused. `ach company check` fails on a kind without
the flag.

Service modes (question 7): `read-only` gives read and draft tools. `full` adds write tools. Send tools are
never put on any agent's list. Sending is only done by the approval program.

Developer helpers (design 6.2): `helpers` lists the explorer, tester, diff reviewer, desktop site check and
phone site check, each with its tools and the lighter model. The generator writes them as agent files in the
developer's run folder only, and only the developer gets the `Agent` tool. The role file says at most 4 at a time.

### 5.3 Records (`state/records/<date>.jsonl`)

One plain format for every step and handoff, so that a tracing tool or a replay script can read it later
(requirements 3, design 14). One JSON object per line, written with one append call so parallel runs never
mix lines:

| # | Field | Meaning |
|---|---|---|
| 1 | `ts`, `kind` | Time and record kind: `task`, `message`, `run_end`, `check`, `verdict`, `approval`, `skill_use`, `skill_update`, `note`, `chat_route`, `routing`, `tool_failure`. |
| 2 | `task_id`, `run_id` | Links. |
| 3 | `who`, `what` | Actor and a one-line description. |
| 4 | `input_ref`, `output_ref` | File paths relative to the company folder. |
| 5 | `tools_used` | List of tool names, from the run transcript. |
| 6 | `ended` | Exit code, check result, verdict or state. |
| 7 | `duration_s` | Seconds, for runs and checks. |
| 8 | `detail` | Optional object, for example the tree hash in a checker verdict. |

### 5.4 Run result contract

The agent writes `result.json` in its run folder: `status` (`done`, `blocked`, `question`), `summary`,
`outputs` (paths), `notes` (at most 3 lines), `message` (an answer or a question for the lead),
`approval_requests` (list of `{kind, draft, summary}`), `new_tasks` (list of `{agent, title, body}`),
`repo` (optional path of a git repository the work changed, for the push gate), `post_id` (optional, for
`post-live`), `screenshots` (optional `{desktop, phone}`), and for the checker `verdict` (`pass` or
`reject`) and `reasons`. The runner validates it. A missing or broken
file counts as a failed run (question 14: the safest reading, not the full later-phase item b).

### 5.5 Proof check protocol

A check gets the task and the run folder and returns `pass`, `fail` or `empty` (nothing to look at).
Company command checks use exit codes 0, 1 and 3. Built in:

| # | Check | Passes when |
|---|---|---|
| 1 | `file-nonempty` | Every output file exists and is not empty. No outputs means `empty`. |
| 2 | `json-valid` | Every output is valid JSON. No outputs means `empty`. |
| 3 | `page-live` | A URL in the result answers 200, or a local page file exists, is not empty and contains `<html`. |
| 4 | `content-gate` | A company command run on the outputs exits 0. |
| 5 | `post-live` | The result returns a post id and the poster adapter says the post page loads. Tested only against the fake poster. The example company enables no post kind: posts are tier 2 and email is the only enabled kind. |
| 6 | `dev-task` | The test command exits 0, and the result names a desktop and a phone screenshot that both exist and are not empty. The checker's pass covers the diff review (section 6, rule 6). |
| 7 | `handoff-done` | The project's build status file starts with `STATUS: DONE` and names the task id with tests passed. |

## 6. How a task moves, in code

1. `ach runner tick` takes every `open` task (no run limit yet, later item a) and every `review` task. For
   each it starts `ach runner run <task>` as a detached process and exits. `--wait` runs them one by one in
   the same process, for tests and for run-now.
2. The run makes a fresh empty folder under the runs folder and puts in it only what the run needs: the
   generated agent file, the generated settings (block rules, hooks), the generated service list and
   `prompt.md`.
3. The prompt is built in a fixed order: rules (shared, lead, agent; hard rules first), one line saying rules
   win over notes, the agent's short notes, the shared notes, the last 3 closed tasks, the facts index, the
   task with its messages. The checker's prompt holds the goal and the output files, not the maker's summary.
4. The agent command runs with the run folder as its working folder. Output is saved as `transcript.jsonl`.
5. The runner writes the end record (exit code, duration, tools used), the skill use records and any failed
   tool calls.
6. Exit not 0 or no valid result: `fail_count` goes up. Same outputs as the run before: `same_output_count`
   goes up. Either reaching 2 sets the task aside, with a reason. Otherwise it goes back to `open`.
7. `status` `question` or `blocked`: the agent's message is recorded on the task, the task goes to
   `needs_person` with the reason, and it does not count as a failure. A `message` from the agent's lead or
   an owner on a `needs_person` or `set_aside` task moves it back to `open`.
8. `status` `done`: the proof check runs. `pass`: done, or `review` if `needs_review` is set. `fail`: counts
   as a failed run (step 6). `empty` or no fitting check: `needs_person`. A task is never closed without a pass.
9. The checker run returns `pass` (task done) or `reject` (reasons go on the task as a message and into the
   maker's notes, task back to `open`, `review_round` goes up, `same_output_count` and `last_output_hash`
   reset so a rejection round is never counted as no progress). The third reject sends the task to
   `needs_person` instead of back to the maker. If the result names a `repo`, the runner (not the checker
   model) records `git rev-parse HEAD^{tree}` of that repository in the verdict record's `detail`, for the
   push gate.
10. Approval requests and new tasks in the result are filed. A kind not on the enabled list, or in tier 3, is
   refused and noted on the task. The task finishes the parts that need no approval.

**Other rules the builder needs.**

| # | Topic | Rule |
|---|---|---|
| 1 | Daily plan priority | Overdue: priority 1. Due within 1 day: at most 2. Otherwise unchanged. |
| 2 | Notes promote | The script copies the chosen line up into the target file and marks the source line `[promoted <date>]`. Nothing is deleted. |
| 3 | Notes archive | `ach notes archive` moves warm entries older than a given number of days to the cold archive file. It is a command the company schedules if it wants, not a limit enforced by code (decision 9). |
| 4 | Fixtures | Tests that change files copy `examples/harbor-bikes/` into `.tmp/` first. The committed example is never changed by a test. |
| 5 | Hand-off tasks | The tick never starts a run for a `project:<folder>` task. Each tick runs `handoff-done` on it: pass closes it as done; otherwise it stays `open`. The report lists hand-offs open longer than `stuck_after_hours`. |
| 6 | Developer work | `dev-task` proves the test command and both screenshots. "The diff is reviewed" is the checker's pass. The developer's kinds have `publishes = true`, so its tasks need both before they close. |
| 7 | Same output | The first run sets the hash. Each later run with the same hash counts 1. Count 2 sets the task aside: two runs in a row that produced nothing new. Pinned in `tests/test_stuck.py`. |
| 8 | Moving a task | `ach task move` changes agent, priority or due, or reopens a task. Only an `owner:` identity may set `done`, and only on a `needs_person` task (a person confirms it). Nothing else sets `done` except a passed check or checker. |
| 9 | Lead reach | A lead may add a task or a message for any agent (design 6.7). Run-now, move and stop work only on its own agents' tasks. The owner may do all of them on any task. |
| 10 | Run-now | Creates the task (or takes a given one), runs it in the same process, and keeps going through check and checker rounds until the task leaves `open`, `taken`, `review` and `reviewing` (at most 3 review rounds, at most 2 fails). Then it prints the state, the summary and the messages. |
| 11 | Checker's lead | The checker's `lead` is `owner-session`. It means no lead layer: the checker gets the shared and `checker` rules only. Rules homed `owner-session` go into no agent's files. `ach company check` refuses the home `lead:owner-session`. |
| 12 | Monitor-only jobs | A failure of a job with `monitor_only = true` makes no task. It appears as one line in the daily report. |
| 13 | Skill loop paths | Lessons go into a `## Lessons` section at the end of `<skills>/<skill>/SKILL.md`. Skill notes are `<skills>/<skill>/NOTES.md`. Worked examples (at most 400 characters each) go to `<skills>/<skill>/EXAMPLES.md`. New skill drafts go to `<skills>/_drafts/<name>/SKILL.md`, which no agent's list names. Backups go to `state/skill-backups/`. Nothing else is written. |
| 14 | Approval text | The chat post is built by code from the draft file: kind, recipient, subject and body verbatim, plus the draft hash. The agent's `summary` is shown only as a separate label. An owner approves what the draft says, not what the agent says about it. |
| 15 | Model calls with no tools | Promote, nightly additions, same-night check, facts step and role diagnosis go through the `model` adapter. The default real adapter runs `claude -p` with an empty tool list from an empty folder under `state/`. Probe 3 proves the empty tool list once. |
| 16 | Routing records | When the router integration is on, after each run the runner copies the router ledger entries of that run's time window into `routing` records. The report reads those. Tested with a fake ledger. |
| 17 | Generated paths | Generated settings and service lists hold the placeholder `${COMPANY}` instead of an absolute path. The runner fills it in when it makes the run folder. The drift check compares the files with the placeholder. |
| 18 | Example jobs | Harbor Bikes `jobs.toml` holds its business jobs (design Table 6: newsletter-prepare, inbox-sweep, margin-report, stock-sync, backup-push, error-review, and app-keepalive owned by `project:shop-app`) and the harness jobs: runner tick, failed jobs to tasks, daily plan, daily report, nightly skill additions and check, weekly promote, weekly curator, weekly reject count. Every harness job's `cmd` is an `ach` command. Business jobs point at small fixture scripts under `examples/harbor-bikes/scripts/`; test row 28 checks that each script exists. |
| 19 | No bytecode | `bin/` scripts set `sys.dont_write_bytecode`. The outside-write test also lists the checkout the install runs from. |
| 20 | Agent file | The generated agent file is: header (name, description, tools, model), then the role file verbatim (its six parts, in order), then a generated `## Skills` table. The role file format check asserts the six headings in order and no header. |

## 7. Waves

Each wave ends with: code, scripted checks green, a grill of the result by a fresh reviewer (at most 2
passes), fixes, one commit per task, push through the push script. Numbers in the last column are design
Table 11 checks.

| # | Wave | Builds | Proves |
|---|---|---|---|
| 0 | Skeleton | Layout, `bin/ach`, `bin/ach-check`, `.tmp/` for temp files, privacy lint (files, file names, commit messages, authors, untracked local folders, overlap with the reference copy), em dash lint, SQL lints, bug catalog and sources checks | The check command fails loudly on planted findings |
| 1 | First task to done | Board, migrations with probes, `task add`, runner tick and run, run folder, prompt builder (fixture rules and notes), result contract, records, proofs 1 to 4, stuck work, frozen `company.toml` shape, minimal Harbor Bikes with `content-writer`, stub agent. Then probes 1 and 2 (section 9) | 1 (command way), 3, 4, 8, 15 |
| 2 | Company table and generator | Homes and size check, generator (header, skill table, rule file in 3 layers, block rules with `Read(...)` and `Edit(...)` only, service list, developer helpers, `${COMPANY}` placeholder), drift check, role file format check (default level), full Harbor Bikes table, skills, homes, jobs (section 6.2), role file version 1 with a first review round, copy-only `ach-install` and a smoke test | 7 (tools line part), 11 (scripted part), 13 |
| 3 | Coordination | Checker loop, messages, run-now, move, stop, lead reach, chat router for tasks, failed jobs to tasks (with `monitor_only`), hand-off tasks evaluated by the tick, proofs 5 to 7 with the poster fake, `ach sitecheck` with a fake launcher | 1 (chat way), 2, 10 (scripted part), 12 |
| 4 | Approvals | Request filing, chat router reads `approve <id>` and `deny <id>`, enabled kinds, tier list with tier 3 blocked, owner-only identity, fake chat post, approve or deny with first answer winning, perform once, draft hash, email program to the outbox, push gate on tree hash | 9, 18, 19, 20 |
| 5 | Memory and skill loop | Default real `model` adapter and probe 3 first, then notes tiers, collect, weekly promote (no tools, script writes), delete a note, failed tool calls with a warning hook, skill usage, nightly additions with their limits, single writer with backups and restore, same-night check (its result stored for the report), curator, conduct notes kept from the graded agent, new skill drafts | 16 |
| 6 | Plan, report, feedback | Daily plan script (failed jobs, open tasks, due dates), daily report (all 7 parts, `routing` records written straight from a fake ledger in the test; the runner-side copy comes in wave 7, stuck `taken` tasks, open hand-offs, monitor-only failures, failed skill updates), file change snapshot, reject counts and role change proposals, accept with version and date, outside-text facts step (no tools) | 1 (plan way), 17 |
| 7 | Install, update, go-live | Update with manifest and recovery, company check mode, integrations config applied by the runner (off and on cases), `docs/GO-LIVE.md` with one step per go-live check and an undo for every step | Install and update write nothing outside the folder |
| 8 | Real and browser suites, roles | Tagged real-run suite, browser site check, role file review rounds 2 and 3 and dry runs for the 7 example agents, `ach roles check --final`, docs pass, final grill of the whole | 5, 6, 7, 10, 11, 14 |

Check 21 of the design (owner sessions stay open on a busy machine) cannot be proven in a repository. It is
a step in the go-live guide only.

## 8. The checks

`bin/ach-check` runs, in this order, and prints one line per group and a final count:

| # | Group | What it does |
|---|---|---|
| 1 | Privacy lint | Every tracked file and file name, every commit message and author: emails outside `example.com`, addresses outside the documentation ranges, home folder paths, key-like strings. Also: `reference/`, `.tmp/`, `state/` and the local steering files are not tracked; no run of 8 identical non-blank lines is shared with the reference copy (when that copy is present). |
| 2 | Docs lint | No em dashes in any tracked text file. |
| 3 | SQL lints | Allow-list for migrations, block-list for queries in code. |
| 4 | Unit and flow tests | `python3 -m unittest discover tests` with `TMPDIR` set to `.tmp/`. Stub agent, fakes, no model. The tagged suites skip here. |
| 5 | Example company | `ach company check`, `ach gen --check` and `ach roles check` on `examples/harbor-bikes/`. |
| 6 | Bug catalog | Every row in `docs/BUG-CATALOG.md` names a test that exists. |
| 7 | Sources | `docs/SOURCES.md` names every part folder. |

Design checks mapped to tests:

| # | Design check | Test file | Wave |
|---|---|---|---|
| 1 | Three ways to add a task, each to done on script proof | `tests/test_flow_add_ways.py` | 1, 3, 6 |
| 2 | Reject goes back with notes, 3 rounds then a person (same output each round) | `tests/test_checker_loop.py` | 3 |
| 3 | Fails twice or same output twice: set aside | `tests/test_stuck.py` | 1 |
| 4 | No fitting check or empty check: not closed | `tests/test_proofs.py` | 1 |
| 5 | Tool off the list is absent | `tests/real/test_suite.py` | 8 |
| 6 | Lead's rules loaded, main rules file not loaded | `tests/real/test_suite.py` | 8 |
| 7 | Read-only service cannot send | `tests/test_generator.py::TestHeaderAndTools` (tools line) and `tests/real/test_suite.py` (fixture service `harness/testing/fixture_mcp.py`) | 2, 8 |
| 8 | End record with exit code and duration | `tests/test_records.py` | 1 |
| 9 | Live site push refused without checker pass for that exact change | `tests/test_approvals.py::TestPushGate` (pass, amended after pass, no pass, pre-push hook) | 4 |
| 10 | Site check saves desktop and phone screenshots | `tests/test_site_check.py` (fake launcher: arguments, file pair) and `tests/browser/test_site_check_real.py` (real render through `ACH_BROWSER`; without it the suite exits non-zero with `UNPROVEN`, and that line goes into the build status file) | 3, 8 |
| 11 | Run loads only its tools and its generated rule file | `tests/test_generator.py::TestRunFolderUsesGeneratedFiles` and `tests/real/test_suite.py` (some Claude Code builds have no Glob or Grep tool; only those two may be missing) | 2, 8 |
| 12 | Job failing many nights keeps one open task | `tests/test_job_failures.py` | 3 |
| 13 | Files on disk equal the generator output | `tests/test_generator.py` and check group 5 | 2 |
| 14 | Role files passed review rounds and a dry run | `tests/test_roles.py`. Default level: log has rounds with reviewer, date, tasks walked and findings. `--final` level (wave 8 and the tagged suite): at least 3 rounds and a dry-run record that matches the current file hash | 2, 8 |
| 15 | Rules first, notes after | `tests/test_prompt.py` | 1 |
| 16 | Owner correction becomes one dated line, nothing else changes, restore works | `tests/test_skill_loop.py` | 5 |
| 17 | Failing update flagged in the daily report | `tests/test_skill_verify.py` (verify result, wave 5) and `tests/test_report.py` (flag in the report, wave 6) | 5, 6 |
| 18 | Approved email goes once, second refused, unapproved not sent | `tests/test_approvals.py` | 4 |
| 19 | Only enabled kinds can be requested | `tests/test_approvals.py` | 4 |
| 20 | Text changed after approval is refused | `tests/test_approvals.py` | 4 |
| 21 | Owner sessions stay open | Go-live guide step only | 7 |

Other behaviours with their own tests:

| # | Behaviour | Test file | Wave |
|---|---|---|---|
| 1 | Schema upgrade of an old database with rows | `tests/test_board_migrations.py` | 1 |
| 2 | Two takers never get the same task | `tests/test_board.py` | 1 |
| 3 | Homes: every job, skill and rule has exactly one valid home; size fixture of 12 agents, 70 jobs, 320 skills, 800 rules runs in seconds | `tests/test_company.py` | 2 |
| 4 | Block rules use only `Read(...)` and `Edit(...)` deny entries; send tools never generated; `Agent` tool and helper files only for `developer` | `tests/test_generator.py` | 2 |
| 5 | Lead may direct only its own agents; owner any; a `question` goes to `needs_person` and a lead message reopens it | `tests/test_leads.py` | 3 |
| 6 | Proofs 5 to 7 | `tests/test_proofs.py` | 3 |
| 7 | `auto_publish_kind` skips review only for that kind | `tests/test_checker_loop.py` | 3 |
| 8 | Approval identity: agent, lead and unknown user refused; first answer wins; run marker refused | `tests/test_approvals.py` | 4 |
| 9 | Tier 3 kinds refused with no bypass; tier override in the company table | `tests/test_tiers.py` | 4 |
| 10 | Unanswered approval stays on the "needs you" list, nothing approves itself | `tests/test_report.py` | 6 |
| 11 | Weekly promote and facts step call the model with no tools; the script writes the files | `tests/test_memory.py`, `tests/test_facts.py` | 5, 6 |
| 12 | Skill loop limits: 150 characters, 400-character example, 3 skills a night, header untouched, additions only, writes only inside the skills folder | `tests/test_skill_loop.py`, `tests/test_skill_verify.py` | 5 |
| 13 | Skill usage record and curator scores | `tests/test_skill_loop.py::TestUsageCuratorDrafts` | 5 |
| 14 | Conduct notes denied to the graded agent | `tests/test_generator.py` | 5 |
| 15 | Failed tool call warning before a retry | `tests/test_tool_failures.py` and `tests/real/test_suite.py` (the warning reaches a real agent) | 5 |
| 16 | Daily plan makes tasks and calls no model | `tests/test_plan.py` | 6 |
| 17 | Daily report has all 7 parts | `tests/test_report.py` | 6 |
| 18 | Install: empty folder, existing project with `--into`, refusal cases; update keeps company files and refuses edited harness files; nothing written outside (home folder pointed at an empty folder, parent folder listed before and after) | `tests/test_install.py` | 2, 7 |
| 19 | Integrations off change nothing in the run; each one on adds exactly its entries | `tests/test_integrations.py` | 7 |
| 20 | Hand-off task: open, status file changed, done on the next tick | `tests/test_handoff.py` | 3 |
| 21 | Two ticks never start two checker runs for one task | `tests/test_board.py` | 3 |
| 22 | Only an owner sets a `needs_person` task to done; leads cannot run-now, move or stop another department's task | `tests/test_leads.py` | 3 |
| 23 | Monitor-only job failure makes no task, only a report line | `tests/test_job_failures.py`, `tests/test_report.py` | 3, 6 |
| 24 | The chat post holds the draft text verbatim, not the agent's summary | `tests/test_approvals.py` | 4 |
| 25 | No rule homed `owner-session` reaches any agent; checker gets shared and checker layers only | `tests/test_generator.py` | 2 |
| 26 | Company mode passes on real-looking company data; installed copy defaults to it | `tests/test_update.py::TestCompanyModeOnRealData` and `TestUpdate.test_company_mode_is_the_default_in_the_installed_copy` | 7 |
| 27 | Go-live guide names checks 7, 9, 10, 11, 14, 18 and 21, and every step has Changes and Undo | `tests/test_golive_doc.py` | 7 |
| 28 | Every job in the example scheduler file maps to an existing command | `tests/test_company.py` | 2 |
| 29 | A runs folder with a rules file between it and the company folder's parent is refused (if probe 2 shows parent rules load) | `tests/test_company.py` | 2 |

## 9. Real runs

1. Real runs cost shared quota. Limit: 10 for one full pass of the tagged suite, 30 in total.
2. `bin/ach-check --real` refuses to start unless `ACH_REAL_RUNS=1` is set. It counts every run in
   `.tmp/real-runs.log` and in a `Real runs used:` line of the build status file, takes the larger of the
   two, and refuses past 30.
3. Every real run starts from an empty folder under `.tmp/real/` inside the project. The suite never leaves
   the project.
4. Three probe runs, outside any suite pass: probes 1 and 2 end wave 1, probe 3 starts wave 5 (when the
   model adapter exists). Probe 1 confirms the flags the runner passes to
   `claude -p` (agent file, tools, service list, settings). Probe 2 tests rules files above the run folder
   at three levels: a fixture company rules file with a marker, directly above the run folder (controlled);
   this project's own local rules file (seen by a phrase it holds, not edited); and the user-level files
   (cannot be planted, outside the project). It records which levels the run sees. The verdict goes into
   the questions file.
5. The two outcomes of probe 2, written down before the probe runs:
   - Parent rules files do not load: the default `runs_dir` stays `state/runs/`. Check 6 places the fixture
     company's marked rules file directly above the run folder and asserts the run does not see it.
   - Parent rules files load: `ach company check` refuses a `runs_dir` with a rules file in any folder from
     it up to the company folder's parent, and the go-live guide tells a company to set `runs_dir` to a
     folder with no rules file above it. Check 6 places the run folder as a sibling of the fixture company
     (both under `.tmp/real/`, nothing marked above the run folder) and asserts the run sees its lead's
     rules and not the fixture company's main rules file. Test row 29 proves the refusal.
   The levels the suite cannot control (this project's own local rules file, user-level files) are written
   as known limits in the questions file and the go-live guide.
6. Probe 3 runs the default real `model` adapter command once from an empty folder and asserts from its
   transcript that the tool list is empty.
7. Wave 8 suite: one fixture agent with a read tool, a send tool of a read-only service, and one tool left
   off its list, plus marked lead rules. 3 runs per pass cover design checks 5, 6, 7 and 11.
8. Role file dry runs (design check 14): 7 runs, one per example agent, once, through
   `tests/real/dry_runs.py` (fixture services, fake adapters, the checker reviews the content-writer's real
   work). Role files are frozen after their dry run. Any later change to a role file, an accepted proposal
   included, needs a new dry run and spends a spare run; `tests/test_roles.py` fails until it has one.
9. Budget: 3 probes (not part of a pass), 2 suite passes (6), 7 dry runs, 14 spare. One full pass of suite
   plus dry runs is 10.

## 10. Install and update

1. `bin/ach-install <folder>`: the folder must not exist or be empty. `--into` allows an existing non-empty
   folder (a company project) as long as it has no `harness/` yet. It copies `harness/` and `bin/` into
   `<folder>/harness/`, writes `VERSION` and `MANIFEST.json`, and copies each missing company file from
   `examples/blank/`. It never overwrites a company file.
2. `bin/ach-update <folder>`: the new version is the checkout the command runs from. It checks the
   manifest. A harness file edited locally stops the update with a list. Otherwise it writes and verifies
   the new copy in `harness.new/`, renames the old copy to `harness.old/`, renames the new one into place,
   and removes `harness.old/` last. The two renames are not one atomic step: if the update stops between
   them, the next run of `ach-update` finds `harness.old/` and puts it back first. It prints the two commands
   to run next: `ach gen` and `bin/ach-check`. Company files are never touched.
3. Both resolve every path and refuse any write that lands outside the folder, symlinks included.
4. Neither touches the machine: no shell profile, no scheduler entry, no file under the home folder, no
   global Claude Code setting.
5. The go-live guide (`docs/GO-LIVE.md`) lists each step a company takes: add the runner job to its
   scheduler, put the chat router in front of its chat bridge (and write its chat adapter), add the "needs
   you" section to its digest, wire the push gate as a hook in its site repository, switch on integrations
   one at a time, run each go-live check of design Table 11 (checks 7, 9, 10, 11, 14, 18, 21) with its exact
   command, dry-run every role file. Each step says what it changes outside the folder and how to undo it.

## 11. Integrations

`integrations.toml` has one block per tool, each `enabled = false` by default: model router (base address,
ledger file for the report), session memory (its MCP server entry, plus the prompt lines "search session
memory first" and "save state on top, evidence below"), context tools (caveman, lean-ctx, RTK, headroom:
settings or environment entries), tracing (environment entries), code tools (for `developer` only). The
runner applies a block only when it is on. A test proves that with every block off the run folder and the
environment are the same as without the file.

## 12. Left for the later phase

Not built, with the room left for each:

| # | Item | Room left |
|---|---|---|
| a | Run limits | The tick takes every waiting task in one function, the one place to change. |
| b | Honest run endings | The result contract already has `status`. The end record already has the exit code. |
| c | Stop nudge | Hook slot in the generated settings. |
| d | Who started it | `created_by` and `source` are on the task. The run record can copy them. |
| e | Unanswered approvals reminder | Pending approvals already stay on the "needs you" list. No reminder is sent. |
| f | One alert per failure | One open task per job already exists. Alerts are not built. |
| g | Memory limits by code | Limits are written in each notes file header only. |
| h | Evaluation and scoring layer | Every step leaves a record in one plain format (5.3). |
| i | History replay checker | Not built. The records and the company table are what it will read. |

Also cut: a real Slack adapter (needs credentials, question 11), a Postgres driver (the SQL is portable,
the driver is a go-live adapter), a weekly report command (the reject count lives in `roles proposals`),
copying docs into the company folder, and a recurring-task file for the daily plan (the design's plan
script reads failed jobs, open tasks and due dates only; recurring work is a scheduler job that runs
`ach task add`).

## 13. Readings taken on open questions

Full list with reasons in the questions file. In short:

| # | Question | Reading taken |
|---|---|---|
| 1 | Replay checker: design section 15 ships it, owner decision 14 defers it | Deferred. Not built. |
| 2 | Memory limits in the design differ from the SDD harness | SDD numbers: hot 50 lines, warm 50 entries, meta 70 lines. |
| 3 | Rule layers: design names two, the checker uses its own home | Three layers: shared, lead, agent. |
| 4 | Where task messages live | Records, not a third table. |
| 5 | Housekeeping is "the SDD harness run" | Not built. Limits are written in file headers. |
| 6 | Service modes against "send tools are left off" | `full` adds write tools. Send tools are never generated. |
| 7 | Nested run folders and the parent rules file | Decided by the wave 1 probe. |
| 8 | Checker "adds a task" (design 2.7) or returns the same task (3.6) | Same task returns. The checker may add other tasks through `new_tasks`. |

## 14. Grill log

### Pass 1

Found 8 serious and 14 minor items.

| # | Found | Change |
|---|---|---|
| 1 | 4 suite runs plus 7 dry runs is 11 per pass | Suite merged into 3 runs with one fixture agent. Role files frozen after their dry run. |
| 2 | Fallback for nested rules loading left the project | Suite always stays in `.tmp/`; only the documented company default moves. |
| 3 | Browser check had no sanctioned path and was a skip | Site check uses a launcher named in config; the pair and width logic is in the default check; the browser suite fails loudly without a launcher. No pip. |
| 4 | Agents could approve their own requests | Owner-only identity, `Bash(...)` deny entries, a run marker the approval commands refuse, and a plain statement that this is not a wall. Tests added. |
| 5 | Same-output counter set a rejected task aside at round 2 | A reject resets the counter and hash. Test pins 3 rounds with the same output. |
| 6 | Schema upgrades had no mechanism | Probe line per migration file, no ledger table. Upgrade test with rows. |
| 7 | Push gate unspecified | Verdict records the tree hash; the gate compares; three fixture cases; hook wiring is a go-live step. |
| 8 | Many behaviours had no test | Second test table in section 8, 19 rows. |
| 9 | Developer helpers had no step | `helpers` in the table, generated for `developer` only, tested. |
| 10 | "No valid result is a failure" touches later item b | Kept as the safest reading, question 14. |
| 11 | Detached processes and parallel writes | `tick --wait`, one append call per record, busy timeout. |
| 12 | Killed runs leave tasks taken | The report lists `taken` and `reviewing` tasks older than `stuck_after_hours`. |
| 13 | Privacy lint missed commits and copying | Lint covers commit messages, authors, untracked local folders and overlap with the reference copy. |
| 14 | SQL lint was a block-list | Allow-list for migrations, block-list for code queries in one folder. |
| 15 | Install refusal rule unclear | Rewritten in section 10.1, one test per case. |
| 16 | Wave order rework | Table shape frozen in wave 1, prompt test uses fixture notes, install smoke test in wave 2. |
| 17 | `dev-task` and `post-live` dependencies | Poster fake adapter; `dev-task` checks files only. |
| 18 | `page-live` unclear | URL or local file rule written, URL tested on a local server inside the test. |
| 19 | Checker task or same task | Question 15, reading in section 13. |
| 20 | Role review only at the end | Round 1 in wave 2, rounds 2 and 3 in wave 8, log fields checked. |
| 21 | Cuts | Weekly report command and docs copy cut. Tier override kept: the design allows it (section 7). |
| 22 | Go-live checks not mapped | Section 10.5 names each check. |

Rejected: none outright. Item 21's tier override cut was declined, because design section 7 says a company may
change its tiers in its configuration.

### Pass 2

Found 5 serious and 8 minor items.

| # | Found | Change |
|---|---|---|
| 1 | Real runs also see rules files of the project and the user level; the sibling-folder fallback wrote outside the install folder | Probe 2 tests three levels and records which are seen. Check 6 asserts only the controlled level. Runs stay in `state/runs/` by default; a company sets `runs_dir` at go-live. Uncontrolled levels are listed as known limits. |
| 2 | `Bash(...)` deny entries contradicted the "Read and Edit only" test | Dropped. Owner-only identity and the run marker stay. |
| 3 | `question` and `blocked` had no state | Section 6 step 7: `needs_person`, not a failure, a lead or owner message reopens. Test added. |
| 4 | "Publishes or sends" had no data source | `kinds` entries carry a required `publishes` flag; company check fails without it. |
| 5 | Browser launcher path would be a machine path | `ACH_BROWSER` environment variable; without it the browser suite reports `UNPROVEN` and fails. |
| 6 | Run counter reset on a clean checkout | Counter also kept in the build status file; the larger count wins. Probes are outside a pass. |
| 7 | Accepted proposals break the dry-run hash | Stated: any role change needs a new dry run from the spare budget. |
| 8 | Skills index and homes had no join | Join on `id` = `skill`; `plan_owner` kept but unused (question 16). |
| 9 | Tree hash had no source | Result names `repo`; the runner records the tree hash in the verdict record. |
| 10 | Commit trailer email against the privacy lint | Build commits carry no trailer (the brief asks for no names of companies in commit messages). |
| 11 | Ambiguities | Third reject goes to a person; open states of the job index spelled out; priority rule, promote, archive and fixture rules in section 6. |
| 12 | Too many guards; update source and renames | Guards cut to two. Update source and rename recovery written in section 10.2. |
| 13 | `post-live` had no producer | Tested only against the fake poster; no post kind enabled in the example. |

### Pass 3

Found 8 serious and 20 minor items.

| # | Found | Change |
|---|---|---|
| 1 | Hand-off tasks had no flow | Section 6 rule 5: the tick evaluates `handoff-done`, never starts a run. Test row 20. |
| 2 | `dev-task` waited for a checker pass that comes after it | Split: the check proves tests and screenshots; the checker covers the diff (rule 6). |
| 3 | Site check had no part | `harness/sitecheck`, `ach sitecheck`, wave 3 with a fake launcher, wave 8 real render. |
| 4 | Agent controlled the posted approval text | Post is built from the draft file plus its hash; summary is only a label (rule 14). Test row 24. |
| 5 | Run folder default contradicted question 10; check 6 unclear | Both probe outcomes written in section 9.5, with the company check guard and test row 29. Question 10 updated. |
| 6 | Check command after an update would refuse real company data | Company mode of `ach-check`; installed copy defaults to it; test row 26. |
| 7 | Checker's lead against the `owner-session` home | Rule 11 and test row 25. |
| 8 | "No tools" only proven against a fake | Probe 3 and rule 15. Budget now 3 probes, 14 spare. |
| 9 | Same-output off-by-one | Rule 7: count 2 means two runs in a row with nothing new. |
| 10 | Check 17 before the report exists | Report flag tested in wave 6. |
| 11 | Install smoke test before install exists | Copy-only install in wave 2. |
| 12 | Role check would be red until wave 8 | Default and `--final` levels. |
| 13 | Review take not atomic | Same one-statement take; test row 21. |
| 14 | Block-list against the connection code | Connection lines carry a marker the lint skips. |
| 15 | Routing decisions not recorded; record kind clash | `routing` records copied from the ledger (rule 16); chat record renamed `chat_route`. |
| 16 | Integrations only tested off | On cases added to test row 19. |
| 17 | Bytecode written by install | Rule 19. |
| 18 | Installed tree unclear | Drawn in section 3. |
| 19 | Absolute paths in generated files | `${COMPANY}` placeholder (rule 17). |
| 20 | Move could close tasks | Rule 8 and test row 22. |
| 21 | `monitor_only` undefined | Rule 12 and test row 23. |
| 22 | Run-now with review undefined | Rule 10. |
| 23 | Skill loop paths unnamed | Rule 13; drafts inside the skills folder so the loop writes nowhere else. |
| 24 | Lead reach contradicted design 6.7 | Rule 9. |
| 25 | Go-live guide completeness unchecked | Test row 27. |
| 26 | Example jobs not listed | Rule 18 and test row 28. |
| 27 | Over-build | Recurring-task file cut (section 12). Update recovery kept: about ten lines, protects company installs from a half update. |
| 28 | Agent file composition vague | Rule 20. |

### Pass 4 (last)

Found 1 serious and 8 minor items.

| # | Found | Change |
|---|---|---|
| 1 | Probe count and order disagreed; probe 3 needs the model adapter of wave 5 | Probes 1 and 2 end wave 1; the real model adapter and probe 3 start wave 5. Sections 7, 9 and the summary agree. |
| 2 | Commit trailer against the privacy lint | No trailer, written in question 18. |
| 3 | Wave 6 report needs routing records the runner writes only in wave 7 | Wave 6 test writes them from the fake ledger; runner copy in wave 7. |
| 4 | Chat router approve and deny had no wave | Added to wave 4. |
| 5 | Worked examples had no path | `EXAMPLES.md` in rule 13. |
| 6 | Claude Code writes session files under the home folder | Known exception in rule 1.3 and question 17. |
| 7 | Two sources of `needs_review` | Either one flags the task, unless the kind is the auto-publish kind; an explicit choice wins. |
| 8 | Business jobs had no commands | Fixture scripts in the example, checked by test row 28. |
| 9 | Section 3 numbering | Fixed. |

Phase B stops here: 4 passes done. No serious item is open. Open minor points live in the questions file.
