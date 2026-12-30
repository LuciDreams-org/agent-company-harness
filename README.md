# agent-company-harness

A small harness for running a company with a team of AI agents on top of Claude Code.

Agents take work from a task board, work inside clear limits, get checked, and report to the owners.
Risky actions wait for a person. The harness is files, scripts and hooks. It has no server.

The limits stop mistakes, not a determined agent: agents run under the same login as the harness and have a
shell. A company that needs a hard wall runs the agents under a separate login (`docs/GO-LIVE.md` section 5).

Status: pre-release. Every part in `docs/DESIGN.md` is built and checked with stand-ins; no company runs it
yet. A company must still bring its own:

1. Chat adapter (the example posts to a file, `harness.testing.fakes:FakeChat`).
2. Sender and poster for approved emails and posts (the example writes them to `state/outbox/`).
3. Postgres driver, only if it wants Postgres instead of the built-in SQLite board.

Adapters are named in `[adapters]` of the company table (`docs/COMPANY-TABLE.md`).

## Prerequisites

1. Python 3.13 (standard library only, nothing to install with pip). The checks run on 3.13; older
   versions are not tested.
2. Git.
3. The `claude` command (Claude Code), logged in, for real agent runs. The quick start below needs no
   `claude` command and makes no model call.

## Quick start (no model call)

This tries the example company in a scratch folder with the stub agent, a small program that stands in for
`claude -p` and plays scripted steps. Run it from a fresh clone of this repository.

Warning: without the two `export` lines below, `ach runner tick` starts real `claude -p` runs, with
permission prompts off (`--permission-mode bypassPermissions`), as your own login. The example's
`integrations.toml` also points its agents at a made-up local model router: real runs of the example need
`enabled = false` there.

```sh
CLONE=$PWD
TRY=$(mktemp -d)/harbor-bikes
cp -r examples/harbor-bikes "$TRY"
bin/ach-install "$TRY" --into
cd "$TRY"
harness/bin/ach company check
harness/bin/ach gen
export ACH_AGENT_COMMAND='["{python}", "{harness}/testing/stub_agent.py"]'
export ACH_STUB_PLAN="$CLONE/examples/stub-plans/quick-start.json"
harness/bin/ach task add --agent support-inbox --kind reply-draft --title "Reply to Ada about her wheel"
harness/bin/ach runner tick --wait
harness/bin/ach approve list
harness/bin/ach runner tick --wait
harness/bin/ach approve list
ID=$(harness/bin/ach approve list | cut -d' ' -f1)
harness/bin/ach approve "$ID"
cat "state/outbox/$ID.eml"
harness/bin/ach report daily
tail -c 400 state/outbox/chat.jsonl
```

What happens, step by step:

1. `ach-install --into` copies the harness into `$TRY/harness/` and adds `state/.gitignore`. It writes
   nothing outside that folder. The `docs/` folder is not copied: read the docs in this checkout.
2. `company check` checks the company table, the homes, the jobs file and where runs happen. `gen` writes
   the generated agent files.
3. The first `runner tick` runs the support-inbox agent. It drafts a reply and files an email approval
   request. The agent needs review, so `approve list` shows the request as `waiting for the checker`.
4. The second `runner tick` runs the checker, which passes. Now `approve list` shows `pending`.
5. `approve <id>` approves and performs the send once. The example sender writes the email to
   `state/outbox/<id>.eml`.
6. `report daily` builds the owner report and posts it through the example chat adapter, which appends to
   `state/outbox/chat.jsonl`. Its last part is the cost of the two runs (the stand-in agent reports fixed
   made-up figures), and its last line says where the owner page is: `state/page/index.html`.

Settings used above:

1. `harness/bin/ach` finds its company folder by itself when it is installed in one. Elsewhere, pass
   `--company <folder>` or set `ACH_COMPANY_DIR=<folder>`.
2. `runner tick --wait` waits for the runs it started to end. Without `--wait`, the tick starts the runs in
   the background and returns at once (this is how the scheduler calls it).
3. `ACH_AGENT_COMMAND` is a JSON list that replaces `[runner] agent_command` of the company table.
   `{python}` is the Python that runs the harness and `{harness}` is the installed harness code folder.
4. `ACH_STUB_PLAN` names the stub agent's plan: `{"<task title>": [step, ...], "checker:<task title>":
   [step, ...]}`. A step holds `files` (`{path: text}` written into the run folder) and `result` (the
   `result.json` object). The full step format is at the top of `harness/testing/stub_agent.py`.

## Use

A company keeps its own data (its agents, rules, skills and jobs) in its own private folder and pulls this
harness into it. Nothing company-specific belongs in this repository. The example company in `examples/` is
made up.

1. Install into a company folder: `bin/ach-install <company folder>` (add `--into` for an existing
   project). It copies the harness to `<company folder>/harness/` and writes nothing outside that folder.
   The company table is described in `docs/COMPANY-TABLE.md` of this checkout.
2. Update later from a newer checkout: `bin/ach-update <company folder>`. It prints what the company must do
   for each newer version (from `CHANGELOG.md`) and any install file the company lacks. Do that, then run
   `harness/bin/ach gen` and `harness/bin/ach-check` from the company folder. While a company folder still
   sits under a rules file (being built and tried), `harness/bin/ach-check --skip-runs-dir` skips the runs
   folder check and says so; real runs there load those rules files.
3. Go live step by step, each step with its undo: `docs/GO-LIVE.md`.
4. Check this repository: `bin/ach-check` (no model calls).
5. Tagged suites, never in the default check:
   - `ACH_REAL_RUNS=1 bin/ach-check --real`: 5 real `claude -p` runs that prove an agent gets exactly its
     tools, its lead's rules and the failed-call warning, never a send tool, that the developer starts
     only its own helpers, and that a run can work in its own folder but cannot read `state/`.
   - `ACH_BROWSER=<python with Playwright> bin/ach-check --browser`: the site check against a real browser.
   - `ACH_REAL_RUNS=1 python3 -m tests.real.dry_runs`: one real dry run per example agent, nothing sent.
     A changed example role file needs 3 review rounds and a new passing dry run (`ach roles check --final`).

## Owner page, cost and scores

Every number here is worked out by a script from the board and the records. There is no model call and no
judge. Scores are information only: no score changes what an agent may do, which tier it has, or what needs
approval.

| # | Command | What it shows |
|---|---|---|
| 1 | `ach page` | Writes one page for the owners, `state/page/index.html`. It loads nothing from outside, needs no server and changes nothing. It shows what needs an owner now, one row per agent, the board, jobs, cost, skills, notes and a timeline you can filter. The daily report writes it too and ends with a line saying where it is. |
| 2 | `ach cost [--days 7]` | Cost per agent and per day. Each figure is marked reported (by the model program), worked out (from a dated price table) or unknown (tokens only). |
| 3 | `ach scores show` | Each agent's trust score, its change over 7 days and the reason lines. The job `ach scores trust` works it out once a day. |
| 4 | `ach scores quality` | Run quality per agent per day, 1 to 5. |
| 5 | `ach scores briefs` | The lowest-scoring briefs of tasks agents filed for each other, and of helpers they started. |

The rules and formulas are in `docs/DESIGN.md` section 16. This picture shows the example company's page,
built from made-up records (`python3 -m harness.testing.sample_state <copy of examples/harbor-bikes>`):

![The owner page of the made-up example company](docs/pictures/owner-page.png)

## Approver agents

By default only an owner answers an approval request. The company table may hand one kind of request
to an approver agent, which then answers first: approve, deny, or "send to an owner". It is off until
`company.toml` says `agent_approval = true` and has a `[[approvals.approver]]` row. An owner can still
answer any request, and an owner's deny wins until the action is carried out. No agent answers its own
request, and an approver's own requests always go to the owners. Rules: `docs/DESIGN.md` section 17.
What to hand over first: `docs/GO-LIVE.md` section 7.

## Lead agents

A lead agent takes one owner task, splits it into parts for the agents it leads, reviews each part
(accept, or send back with notes), answers their questions, and reports one result in chat. It does none
of the parts itself. Give an agent `leads = ["agent-a", "agent-b"]` in `company.toml`; the example
company's `marketing-lead` leads the content writer and the social agent. Who looks at a piece of work,
and in what order, is one small table in `docs/DESIGN.md` section 18. An approver row with
`agent = "lead"` lets each lead answer the approval requests of its own agents.

## Runs inside a code project

A developer run can start inside a copy of a code project, so it uses the project's own `CLAUDE.md`,
commands and helper agents. Name the folder of copies with `work_copies` on the agent's row, then give a
task `ach task add --agent developer --kind script --project <name> ...`. The harness's own limits win:
before each run the copy is checked, and a project file that would add a tool, a server, a permission or a
hook stops the run. The example company's developer has one made-up project, `work/shop-site`. See
`docs/DESIGN.md` section 20 and `docs/GO-LIVE.md` section 8.

## Service tools after approval

An approval kind may name one service tool in `[approvals.service_tools]`. After an owner (or an approver
agent) approves a request of that kind, the harness calls that tool once, with the approved draft as its
input. No agent calls it. The example's `file-share` kind uses the made-up drive service's `share_file`
tool. See `docs/DESIGN.md` section 19.

Decisions taken where the design left a choice are in `docs/DECISIONS.md`.

License: MIT. Parts are adapted from the SDD harness with its maintainer's permission: see `NOTICE`.
