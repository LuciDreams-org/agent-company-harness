# The company table

`company.toml` is the company's own data. It is the single source for every generated file: agent headers,
skill tables, rule files, block rules and service lists. To change what an agent may use, change this file
and run `ach gen`. The example is `examples/harbor-bikes/company.toml`. The runner refuses to start a run
while the generated files are missing or differ from what `ach gen` would write now; the task goes to a
person with the message "run `ach gen`".

The shape is frozen. Later versions of the harness add fields. They never rename or remove one.

## 1. `[company]`

| # | Field | Required | Meaning |
|---|---|---|---|
| 1 | `name` | yes | The company's name. |
| 2 | `owners` | yes | List of `{ name, chat_users }`. Only owners approve or deny actions. |
| 3 | `skills_dir` | no, `skills` | The skills folder, inside the company folder. The skill loop writes only here. |
| 4 | `scheduler_file` | no, `jobs.toml` | The scheduler file. |
| 5 | `crash_log` | no, `state/crash.jsonl` | The scheduler's crash log: one line per failure, `{"job": "<name>", "ts": "<ISO time>", "exit": <code>, "output": "<last lines>"}`. `ach jobs failures` reads it. |
| 6 | `runs_dir` | no, `runs` | Where each run gets its own empty folder. Must have no Claude Code rules file above it (section 7), and must not be under `state/` (agents may not read any of `state/`). |
| 7 | `auto_publish_kind` | no | One kind of work that publishes on its own automated gate instead of the checker. |
| 8 | `skill_loop` | no, `true` | Switch the nightly skill loop off with `false`. |
| 9 | `stuck_after_hours` | no, `6` | The daily report lists taken tasks and hand-offs older than this. |
| 10 | `blocked_paths` | no | More paths no agent may open with the Read and Edit tools, for example `["/srv/shop-keys/**"]`. A path is absolute or relative to the company folder. The only glob signs are `*`, `**` and `?`; `~`, brackets, `..` and a trailing `/` are refused. Paths outside the company folder are allowed. `ach gen` adds a Read and an Edit deny entry for each. `ach company check` and `ach gen` refuse a path that would block what a run needs: anything in the runs folder (so `**/.env` is refused when the runs folder is inside the company folder), its own rules and helpers, every file in its skill folders, and its facts. The check compares paths as written and does not follow links. Like every deny entry, it binds the file tools only, not the shell: an agent with Bash can still read the path unless its login has no access to it (`docs/GO-LIVE.md`, section 5). |

## 2. `[[lead]]`

One block per department lead. A lead is a persona of the owner session, not an agent.

| # | Field | Meaning |
|---|---|---|
| 1 | `name` | The lead's name, used in `agent.lead` and in homes as `lead:<name>`. |
| 2 | `chat_users` | Chat users who speak as this lead. |

## 3. `[[service]]`

One block per connected service (an MCP server).

| # | Field | Meaning |
|---|---|---|
| 1 | `name` | The service name. |
| 2 | `mcp` | The MCP server entry, as Claude Code expects it in an MCP config file. |
| 3 | `read_tools` | Tools that only read. |
| 4 | `draft_tools` | Tools that make drafts nobody sees until a person acts. |
| 5 | `write_tools` | Tools that change data inside the service. |
| 6 | `send_tools` | Tools that reach someone outside. Never generated onto any agent: sending goes through approvals. |

## 4. `[[agent]]`

| # | Field | Meaning |
|---|---|---|
| 1 | `name` | The agent's name. `checker` reviews work; `developer` is the only agent that may start helpers. |
| 2 | `lead` | A lead name, or `owner-session` (no lead layer of rules). |
| 3 | `description` | One line, used in the generated header. |
| 4 | `model` | The model for its runs. |
| 5 | `tools` | Tools on top of the base set every agent has: Bash, Read, Write, Edit, Glob, Grep. |
| 6 | `services` | List of `{ name, mode }`. `read-only` gives read and draft tools. `full` adds write tools. |
| 7 | `checks` | The usual proof checks for its work: built-in names or `command:<path inside the company folder>`. |
| 8 | `default_check` | One of `checks`. Empty means a person must confirm its tasks. |
| 9 | `needs_review` | Default for its tasks: the checker reviews them. |
| 10 | `kinds` | List of `{ name, publishes }`. `publishes` is required. A publishing kind always needs the checker, unless it is the `auto_publish_kind`. |
| 11 | `helpers` | Developer only. List of `{ name, description, tools, model }`. |
| 12 | `blocked_paths` | Optional. More paths this agent only may not open with the Read and Edit tools, on top of `[company] blocked_paths`. Same rules as there (section 1, row 10). |
| 13 | `leads` | Optional. Makes this agent a lead agent (`docs/DESIGN.md`, section 18): the roster agents it hands parts to and reviews. Not the checker, not itself; each agent has at most one lead agent; a lead agent is not led and has no `helpers`. Its tasks need a kind of their own, for example `campaign`; it needs no check. |
| 14 | `work_copies` | Optional, off when missing. The folder (absolute, or relative to the company folder) that holds this agent's copies of code projects, one folder each (`docs/DESIGN.md`, section 20). A task may then name one copy with `ach task add --project <name>`, and its run starts inside that copy. Only a maker: not the checker, not a lead agent. Refused: `~`, `..`, a folder that holds the company folder, and one in its `state/` or runs folder. `ach company check` names any Claude Code rules file above the folder (skipped with `--skip-runs-dir`). Before each such run the copy's own `.claude` folders and `CLAUDE.md` files are checked; one finding sends the task to a person. |

## 5. `[approvals]`, `[adapters]`, `[runner]`, `[site_check]`

| # | Field | Meaning |
|---|---|---|
| 1 | `approvals.enabled` | Action kinds agents may request. Each needs its own tested program, or one service tool (row 2c). A kind is requestable only when it is enabled, in tier 2 and has a program or a service tool. |
| 2c | `[approvals.service_tools]` | Optional table `kind = "mcp__<service>__<tool>"` (`docs/DESIGN.md`, section 19). An approved request of that kind is carried out by the runner's side with one call of that tool, with the approved draft (one JSON object) as its input; no agent calls it. The tool must be one of a `[[service]]`'s `send_tools`: those are never on an agent's list, so no agent can call it unapproved. A kind has a program in `[adapters]` or a service tool, never both. The service's `mcp` entry is a local program (`command`, `args`, `env`) or an HTTP address (`type = "http"`, `url`, `headers`), and runs with the runner's environment. |
| 2 | `approvals.tiers` | Optional table `kind = tier` that changes the default tier list (`harness/approvals/tiers.py`). A kind blocked in the default list (tier 3: `money-out`, `delete-backup`) stays blocked; there is no bypass. |
| 2a | `approvals.agent_approval` | Optional, `false` by default. The one switch for approver agents: `false` turns every `[[approvals.approver]]` row off at once, and an agent's approval that is not carried out yet goes back to the owners on the next pass. |
| 2b | `[[approvals.approver]]` | Optional rows that hand a kind of request to one approver agent (`docs/DESIGN.md`, section 17). Fields: `kind` (an enabled kind, never a tier 3 one), `agent` (a roster agent, not `checker`; or `"lead"`: the requesting agent's lead agent, so each lead approves for its own agents only and a request from an agent with no lead agent goes to the owners), `for` (optional list of requesting agents; empty or missing means every agent; a row that names the agent wins over one for every agent), `daily_limit` (required, 1 to 100 answers a UTC day; past it requests go to the owners; an agent with several rows is held to the smallest) and `wait_minutes` (optional, 0 to 1440, default 10: how long an agent's approval waits before it is carried out, so an owner can deny it). One row per kind and requesting agent; an agent in its own `for` list is refused. Nothing is handed over unless a row says so. |
| 3 | `adapters.*` | `module:attribute` of each adapter: `chat` (`post(company_root, text)`), `sender` (`send(company_root, approval_id, to, subject, body)`, plus a `thread=None` keyword argument to reply in threads: `{"in_reply_to": "<id>", "references": ["<id>", ...]}`; a sender without it (a `thread` with no default or a positional-only one counts as without) is never called for a reply; one with `**kwargs` is called with it and must not drop it, and the request stays approved with the note "the sender cannot reply in a thread"), `poster` (`post(company_root, approval_id, text)` returning a post id, and `post_loads(post_id)`), `model` (`ask(company_root, prompt)` returning text; see section 7), and one program per enabled kind (`perform(company, approval, draft_text)`). A sender or a poster may return a status, `{"sent": True, "status": "one short line"}` or `{"sent": False, "status": "..."}` (one line of at most 200 characters, exactly these two keys). The approval reply, `ach approve list` and the request's record then carry the status. `"sent": False` means nothing left (for example a sender that only writes the mail to a file): the request is never shown as sent or performed; it stays approved with the status as its note, as when the program raises `NotSent`. `"sent": True` is the adapter's claim, which the harness trusts. A status that cannot be read leaves the outcome unknown (`ach approve resolve`). A dict with neither key, and any other return value, keeps its old meaning: the sender's is ignored ("email sent"), the poster's is the post id. A company's own adapter lives in the company folder as one file, `adapters/<name>.py` (lower-case name), and is named `adapters.<name>:<attribute>`, for example `chat = "adapters.mychat:Chat"`. It is loaded by its path (neither `adapters/` nor the file may be a link), never through the harness's import path, so no company file is found in place of a harness module or a standard library module of the same name; an edited file is loaded again. It may import the standard library, the harness and installed packages; an import of another company file fails with an ImportError. Its code runs with the harness's rights, like any adapter. Keep company code there, not in `harness/` (an update refuses edited harness files). The generated settings deny the agents' file tools any edit under `adapters/`, but that rule does not bind Bash: an agent with Bash under the same login could still write there, so for a hard wall run the agents under a login with no write access to `adapters/` (`docs/GO-LIVE.md`, section 5). Any other name is a normal import. |
| 4 | `runner.agent_command` | The command that starts one run. Placeholders: `{agent}`, `{mcp_config}`, `{run_dir}`, `{prompt_file}`, `{company}`, `{python}`, `{harness}`. The prompt arrives on standard input. The environment variable `ACH_AGENT_COMMAND` (a JSON list) replaces this field when it is set; the quick start in the README uses it to switch on the stub agent. Without it, the default command runs real `claude -p` with permission prompts off. |
| 5 | `runner.test_command` | The command the `dev-task` check runs. It runs in the repository the agent names, with the runner's own environment: keep it to the company's own repositories (see `docs/GO-LIVE.md` section 5). |
| 6 | `runner.pass_env` | Extra environment names a run may see, for example a model login such as `AWS_PROFILE`. By default a run sees only basic names (`PATH`, `HOME`, `LANG`, locale, proxy and certificate names), names starting with `ANTHROPIC_`, `CLAUDE_` or `XDG_`, `ACH_BROWSER`, the run's own `ACH_` markers, and the integrations' env. The keys of the sender, the poster and every other program stay out of the run. `ACH_` names cannot be listed. |
| 7 | `runner.run_timeout_s` | Off unless set: by default a run has no time limit. Set a number of seconds to stop longer runs (their task then counts a failed run). The daily report lists runs that look stuck either way. |
| 8 | `site_check.desktop_width`, `site_check.phone_width` | Screenshot widths. The browser launcher comes from the `ACH_BROWSER` environment variable. |

**Approval requests.** A run result may list `approval_requests`: `{kind, draft, summary}`, at most 3 a
run, filed only when the run's work counted. `draft` is a file in the run folder. An email draft is `To:`
and `Subject:` lines, a blank line, then the body. A reply in an existing thread adds `In-Reply-To:` (the
message id it answers, such as `<abc@example.com>`) and, if wanted, `References:` before the blank line;
the chat post then starts with "Reply in thread: <subject>", and the sender gets the ids as its `thread`
argument (a sender with no `thread` argument sends no reply, see `adapters.*` above). A post draft is the
post text (at most 280 characters). A draft for a kind with a service tool is one JSON object, the tool's
input; the chat post shows the tool and the input.
The draft is copied to `state/drafts/<request id>/` and hashed. The chat post shows the draft verbatim with
its hash; the agent's `summary` is shown only as a label. An owner answers with `approve <id>` or
`deny <id>` in chat, or `ach approve <id>` / `ach deny <id>`. Approving performs the action once; a draft
that changed since the request is refused. `ach gate push --repo <path>` passes only when the newest checker
verdict on that repository's current tree is `pass`.

## 6. Homes, skills index and scheduler file

| # | File | Shape |
|---|---|---|
| 1 | `homes/skills.json` | JSON list of `{ id, home, kind, hard, one_line, confidence, note? }`. `id` is a skill name. |
| 2 | `homes/rules.json` | Same shape. `kind = rule` entries are rules; `kind = reference` entries are facts, kept out of runs and listed in a facts index. |
| 3 | `skills-index.json` | JSON list of `{ skill, place, path, desc, plan_owner }`. Joined to `homes/skills.json` on `skill` = `id`. |
| 4 | `jobs.toml` | One `[[job]]` per job: `name`, `owner`, `desc`, `cron`, `cmd`, `managed`, `criticality`, `timeout`, `catchup`, `autofix`, optional `monitor_only`. |

Allowed values of `home`: an agent name; `lead:<lead>`; `shared`; `owner-session` (the owners' chat only, goes
to no agent); `project:<folder>` (outside the roster). Every skill, rule and job has exactly one home.

A `project:<folder>` lives at `<company>/projects/<folder>` (make it a link if the project sits elsewhere).
A task for it is a hand-off: no agent runs it, and each runner tick checks the project's
`docs/BUILD-STATUS.md`. The task closes when that file starts with `STATUS: DONE` and has a line
`- <task id>: tests passed` or `- <task id>: <what was built>, tests passed`, with no negation in it.

## 7. Memory and the skill loop

The harness writes these files. The company table needs no field for them; `skill_loop = false` in
`[company]` turns off the nightly additions, the same-night check, the curator and the drafts.

| # | File | What it holds | Written by |
|---|---|---|---|
| 1 | `memory/agents/<agent>/log.md` | Notes log (warm): up to 3 notes a run and every rejection reason | the runner |
| 2 | `memory/agents/<agent>/short.md` | Short notes (hot, 50 lines), in every run of the agent | the runner (rejections), `ach notes promote`, `ach notes add` |
| 3 | `memory/shared.md` | Shared notes (30 lines), in every run | `ach notes promote`, `ach notes add` |
| 4 | `<skills>/<skill>/NOTES.md` | Skill notes (20 lines), read with the skill | the skill writer |
| 5 | `memory/conduct/<agent>.md` | Conduct notes, in the checker's prompt for that agent's work only | `ach notes promote`, an owner |
| 6 | `memory/archive.md` | Archive (cold) | `ach notes archive`, `ach notes delete` |
| 7 | `memory/corrections.jsonl` | Owner corrections, the first signal of the nightly run | `ach notes correct` (owner only) |
| 8 | `memory/tool-failures.jsonl` | Failed calls by call shape; the warning hook of every run reads it | the runner |
| 9 | `<skills>/<skill>/SKILL.md` `## Lessons`, `EXAMPLES.md` | Nightly lessons (150 characters, source and date) and worked examples (400 characters) | the skill writer |
| 10 | `<skills>/_drafts/<name>/SKILL.md` | New skill drafts, on no agent's list | the skill writer |
| 11 | `state/skill-backups/` | A backup before every skill write; `ach skills backups`, `ach skills restore <id>` | the skill writer |
| 12 | `state/skill-loop/<day>.json`, `<day>.seen.json` | The night's updates, the result of the same-night check, and the signals already handled (a rerun skips them) | `ach skills nightly`, `ach skills verify` |
| 13 | `state/reports/curator-<day>.md` | The weekly curator sweep | `ach skills curate` |
| 14 | `state/model-calls/<id>/` | Prompt and transcript of each model call with no tools | the `model` adapter |

The `model` adapter has `ask(company_root, prompt) -> text`. Without one, the harness uses
`harness.model:ClaudeModel`, which runs `claude -p --tools ""` with no MCP servers from an empty folder.

Conduct notes come only from the checker's rejection notes or an owner's notes, never from an agent's own
run notes. `ach skills nightly` with no `--date` handles yesterday and today (UTC).

**Stopping a running task.** `ach task stop <id> --as owner:<name>` works while a run holds the task. The
task is set aside for a person, the run's process group ends (SIGTERM, then SIGKILL after 5 seconds), and a
`run_end` record with `ended` "stopped by owner" names who stopped it. Leads and agents are refused. While
an agent runs, `state/work/running/<task id>.json` names its process.

**A send that provably did not happen.** When a kind program raises `NotSent`, the request goes back to
`approved` with the reason, and an owner may run `ach approve perform <id>` again. Nothing retries by
itself. Any other failure inside the program leaves the outcome unknown.

## 8. Plan, report and feedback

None of these needs a field in the company table. The daily report uses `stuck_after_hours` from
`[company]` and the `chat` adapter.

| # | Command | What it does | Files |
|---|---|---|---|
| 1 | `ach plan daily` | Adds a task for each failed job, then sets priorities: overdue 1, due within 1 day at most 2. No model. A due value is `YYYY-MM-DD` or an ISO time. | none |
| 2 | `ach report daily` | The owners' report in 12 parts (needs you, failed jobs, runs, changed agent and skill files, new notes and skill updates, routing, failed checks, approval requests refused or withdrawn, cost, trust scores that fell, what approver agents approved and denied, what lead agents delegated, accepted and sent back), posted through the chat adapter. It writes the owner page first and ends with one line saying where it is. No model. Its window and file changes start at the last delivered report (with one report a day: the day before). A report whose post failed, with a broken part, or run with `--no-post` is not delivered, so the next one holds the same items again. | `state/reports/daily-<time>.md`, `state/snapshots/<time>.json` |
| 3 | `ach roles proposals` | Counts rejected reviews and failed runs per agent over 7 days; for at most 2 agents with 2 or more, one model call with no tools proposes exact line changes to the role file. | `state/reports/rejects-<day>.md`, `state/roles/proposals.json` |
| 4 | `ach roles accept <id>`, `ach roles drop <id>` | An owner decides one proposal. Accept changes the line, sets the next version and today's date, and writes the generated files again. | `roles/<agent>.md`, `generated/` |
| 5 | `ach facts extract <file>` | Outside text to plain facts, by a model call with no tools; agents run it before working from an email or a page. The facts file name ends with `.facts.md` and is never written through a link. Inside a run, the text and the facts file must be in the run's own folder. | `<file>.facts.md` or `--out` |
| 6 | `ach page` | The owner page from the board and the records (`docs/DESIGN.md` section 16). No model; it changes nothing. | `state/page/index.html` (mode 600) |
| 7 | `ach cost [--days N \| --from D --to D]` | Cost per agent, per model (with the agent runs on it and who ran them) and per day; each figure reported, worked out or unknown. | none |
| 8 | `ach scores trust` | The daily job (`trust-score` in the jobs file): trust scores for the whole days not scored yet. Information only. | `score` records |
| 9 | `ach scores show \| quality \| briefs` | Trust scores with 7-day change and reasons; run quality per day; the lowest brief scores. | none |
| 10 | `ach notes correct --text ... --agent <a> [--again <note id or role>]` | An owner correction for one agent. `--again` names the note or the role file the agent already held on the matter; the same words twice count too. That is the strongest drain of its trust score. | `memory/corrections.jsonl` |
| 11 | `ach approve agents` | The approver pass (job `agent-approvals`): one approver agent run per request the table hands over, then carries out agent approvals whose wait has passed (`docs/DESIGN.md` section 17). Refused inside an agent run. With `agent_approval = false` it only takes back agent approvals not carried out. | `approval` and `run_end` records |

Two optional files next to `company.toml`, both read by script only:

| # | File | What it holds |
|---|---|---|
| 1 | `prices.toml` | `[[price]]` rows: `model`, `from` (a date), `in`, `out`, `cache_read`, `cache_write` in dollars per million tokens. A row is in force from its date; add rows, never change one. Used only when the model program reports no cost. Format: `harness/cost/prices.toml`. |
| 2 | `scores.toml` | `[trust]` weights that replace the defaults of `harness/scores/weights.toml` (`start`, `day_cap`, and one weight per event). An unknown name is refused. |

Agents cannot read `state/reports/`, `state/snapshots/` or `state/roles/`.

## 8a. `integrations.toml`

An optional file beside `company.toml`. Every block is off unless it says `enabled = true`; with no file
or with every block off, a run is the same as without it. `ach company check` checks every block, on or off.
The generated deny list keeps agents' Read and Edit tools away from the file. The steps to switch a block on are in `docs/GO-LIVE.md`, section 4.

| # | Block | Typical use |
|---|---|---|
| 1 | `router` | The model router: `base_url` (set as `ANTHROPIC_BASE_URL` in each run) and `ledger` (its decision log, copied into `routing` records after each run). |
| 2 | `session_memory` | A session memory server (`mcp`), its tool names (`tools`) and prompt lines such as "search session memory first". |
| 3 | `context_tools` | Environment entries of context-saving tools. |
| 4 | `tracing` | Environment entries of a tracing tool. |
| 5 | `code_tools` | Code servers for the `developer` only (unless `agents` says otherwise). |

Every block may hold `enabled`, `agents`, `env`, `mcp` (http or sse servers only), `tools` (only
`mcp__<server>__<tool>` names of the block's own servers) and `prompt`. With no `agents` key a block
applies to every agent except the `checker`; name `checker` to include it. Two blocks that apply to the
same agent may not set the same environment entry (even to the same value) or server. A block may not set `PATH`, `HOME` or any name that
starts with `ACH_`, and a server may not have the name of a company table service. Other environment names
are the owners' choice; the file is theirs.

## 9. Where runs happen

Claude Code loads every rules file (`CLAUDE.md`, `CLAUDE.local.md`, `.claude/CLAUDE.md`, `.claude/rules/`) in
the folders above its working folder. A run folder inside a company project would load the owners' own
rules. `ach company check` refuses a `runs_dir` with such a file in it or in any folder above it. Put
`runs_dir` in a folder with nothing above it, for example `/srv/agent-runs`. The user-level rules file in
the home folder's `.claude/` loads in every run anyway; keep it free of owner-only rules or run agents
under their own login.
