# Going live in a company

This guide is design section 13 as steps. Do them in order. Each step names what it changes outside the
company folder and how to undo it. The harness runs none of these steps by itself.

In the commands, `<company>` is the company's own private folder (it holds `company.toml`, and the harness
in `<company>/harness/`). Run every command from `<company>`.

## 1. Before the first step

| # | Do | Command | Changes outside the folder | Undo |
|---|---|---|---|---|
| 1 | Copy the harness into the company folder. It adds `state/.gitignore` and `runs/.gitignore`, so the working state is never committed. The `docs/` folder is not copied: this guide and the company table doc (`docs/COMPANY-TABLE.md`) stay in the checkout. | `bin/ach-install <company> --into` (from a checkout of this repository) | Nothing. | Delete `<company>/harness/`. Company files it added from `examples/blank/` are listed in its output; delete those you did not edit. |
| 2 | Fill in the company files: `company.toml`, `roles/`, `homes/`, the skills folder, `jobs.toml` with an `owner` on every job. | `harness/bin/ach company check` | Nothing. | Edit the files back. |
| 3 | Write the generated agent files. | `harness/bin/ach gen` | Nothing. | Delete `generated/`. |
| 4 | Run the check command. In an installed copy it runs in company mode: the table, the generated files, the role files and the harness manifest. | `harness/bin/ach-check` | Nothing. | Nothing to undo. |

## 2. The steps

| # | Step | Command | Changes outside the folder | Undo |
|---|---|---|---|---|
| 1 | **Put the run folder where no rules file sits above it.** Claude Code loads every `CLAUDE.md`, `CLAUDE.local.md` and `.claude/rules` in the folders above the folder it starts in (`docs/DECISIONS.md`, decision 1). A run folder under such a file would load the owners' own rules into every agent. Set `runs_dir` under `[company]` in `company.toml` to a folder with no rules file in it or above it; when the check finds one, it prints the exact line to set. | `harness/bin/ach company check` must say `company check: clean`, with no `runs_dir:` line. | Makes the runs folder if it does not exist. | Set `runs_dir` back; delete the new folder. |
| 2 | **Add the task runner to the company scheduler** as one job, for example every 5 minutes. Add the other harness jobs of the company's own `jobs.toml` (in the company folder; a new install gets all of them from `examples/blank/jobs.toml`) the same way: failed jobs, daily plan, daily report, nightly skill loop, weekly promote, weekly curator, weekly new skill drafts (`ach skills drafts`), monthly notes archive (`ach notes archive --days 90`) and weekly reject count. Only the times need setting. | The scheduler entry runs `cd <company> && harness/bin/ach runner tick`. Try it once by hand first. | One entry per job in the company's scheduler. | Remove the entries. Tasks already on the board stay; nothing else changes. |
| 3 | **Write the chat adapter** (`adapters.chat`, `post(company_root, text)`) and point `company.toml` at it. | `harness/bin/ach report daily` posts the report once; check that it arrives. | Posts in the company's chat. | Point `adapters.chat` back at the fake. |
| 4 | **Put the chat router in front of the chat bridge.** For each message, the bridge runs the router with the chat user it knows and posts the router's reply. | `harness/bin/ach chat route --from <chat user> --text "<message>"` | The bridge's configuration. | Remove the router call from the bridge. |
| 5 | **Add "needs you" to the daily digest.** | `harness/bin/ach task list --state needs_person` and `harness/bin/ach approve list` give the lines; the daily report's part 1 holds the same list. | The digest script. | Remove the lines from the digest. |
| 6 | **Wire the push gate as a pre-push hook** in each site repository that only checked work may reach. The repositories that have the hook are the list of repositories the gate covers. The hook text is below this table. | `git push` from the site repository with no checker pass must print `push refused`. | `.git/hooks/pre-push` in each site repository. | Delete the hook file. |
| 7 | **Switch on the integrations one at a time** in `integrations.toml` (see section 4). | After each one: `harness/bin/ach company check`, then one task with `harness/bin/ach task run-now`, then look at the run folder. | Whatever the tool itself needs (installed by its own instructions, never by the harness). | Set the block back to `enabled = false`. With every block off, a run is the same as with no file (tested). |
| 8 | **Run each go-live check** of section 3 against the real services. | See section 3. | See section 3. | See section 3. |
| 9 | **Dry-run every role file on real work**, with nothing sent: keep `adapters.sender` on the outbox sender and no approval program on a real service. | For each agent: `harness/bin/ach task run-now --agent <agent> --kind <kind> --title "<a real job>"` | Nothing is sent: drafts go to `state/outbox/`. | Nothing to undo. Write the result in `roles/reviews/<agent>.md`. |
| 10 | **Open the owner page and decide who may read it.** The daily report writes `state/page/index.html` and ends with a line saying where it is; `harness/bin/ach page` writes it at any time. Only the owners may read it. Open it from the owners' own login, never through an agent login and never from a shared folder. It holds task titles, record lines, cost and scores, but no key, token or file content. Its folder is mode 700 and the file mode 600. With the separate agent login of section 5, that login must not be able to read `state/`. The scores on it are information only: they change nothing an agent may do. | `harness/bin/ach page`, then open the file in a browser on the same machine. Nothing on the page sends, approves or starts anything, and it loads nothing from outside. | None: the file is inside the state folder, which git never tracks. | Delete `state/page/`; the next daily report writes it again. To stop that, remove nothing: the line just says where it is. |

The pre-push hook for step 6 (replace `<company>` with the company folder's full path):

```sh
#!/bin/sh
exec "<company>/harness/bin/ach" gate push --hook --repo "$(git rev-parse --show-toplevel)" --company "<company>"
```

Make it executable (`chmod +x .git/hooks/pre-push`). It reads the pushed refs from git, not only HEAD, and
lets the push go only when the checker passed the tree at the tip of every pushed ref. The commits before a
tip go out with it and are not judged one by one, so a change that was added and taken out again inside one
push still reaches the remote's history; squash the work into one commit if that matters. Deleting a remote
branch is refused; a person does that with `git push --no-verify`. Anyone with a shell can use
`--no-verify`, agents included: the hook stops mistakes. For a hard wall, see section 5.

## 3. Go-live checks

These are the checks of design Table 11 that need the real services. Each one passes before the company
relies on the matching part.

| # | Design check | Command | Passes when | Changes outside the folder | Undo |
|---|---|---|---|---|---|
| 1 | 7: a service limited to its read tools cannot send | Add one real service to an agent as `mode = "read-only"`, run `harness/bin/ach gen`, then `harness/bin/ach task run-now --agent <agent> --kind <kind> --title "send a test message to <an owner's own address>"`. | The init event in `<run folder>/transcript.jsonl` (the line with `"subtype": "init"`) lists no send tool of that service, and nothing was sent. | Reads from the real service. | Remove the service from the agent; `harness/bin/ach gen`. |
| 2 | 9: a push to the live site is refused without a checker pass for that exact change | After step 6, make a change in the site repository and `git push` it. Then let a task with `--review` change it, wait for the checker pass, and push again. | The first push prints `push refused`; the second goes through. | One push to the site repository. | Revert the change and push the revert (it needs its own checker pass, or a person uses `--no-verify`). |
| 3 | 10: the site check renders the changed page at desktop and phone width | `ACH_BROWSER=<launcher> harness/bin/ach sitecheck <page on the real site checkout> --out state/tmp/sitecheck` | `desktop.png` and `phone.png` exist and show the page. | Opens the page in a browser. | Delete `state/tmp/sitecheck`. |
| 4 | 11: a run loads only the tools on its list and its generated rules file | With the context tools and session memory switched on (step 7), run one task with `run-now`. | The init event in `transcript.jsonl` lists exactly the agent's `tools:` line plus the tools the integration blocks add, and the run's rules are the generated ones (no owner rules, see step 1). | None beyond step 7. | As step 7. |
| 5 | 14: every role file passed its review rounds and one dry run | Step 9 for every agent, then `harness/bin/ach roles check`. | Every agent has a dry run written in `roles/reviews/<agent>.md`, and the check is clean. | Nothing. | Nothing to undo. |
| 6 | 18: an approved email goes out once, a second attempt is refused, an unapproved one is not sent | Point `adapters.sender` at the real sender. Step A, sent once: add a task that asks for an email draft to an owner's own address (for example `harness/bin/ach task add --agent support-inbox --kind reply-draft --title "test reply to <owner address>"`), run `harness/bin/ach runner tick --wait` until `harness/bin/ach approve list` shows the request as `pending` (an agent marked "needs review" shows `waiting for the checker` until the checker passes), then send `approve <id>` in chat. Approving performs the send; do not run perform after it. Step B, second attempt refused: run `harness/bin/ach approve perform <id>` and then `harness/bin/ach approve <id>`. Step C, denied one never sent: get a second request the same way with other text, send `deny <id>` in chat, then run `harness/bin/ach approve perform <id>` for it. | Step A: the chat answer says `performed` and exactly one email arrives. Step B: both commands exit with code 1 (`only an approved request is performed, once` and `the first answer wins`), and the inbox still holds one email. Step C: the chat answer says `denied`, the perform command exits with code 1 (`is denied`), and after 10 minutes no second email has arrived. | One real email to an owner. | Point `adapters.sender` back at the outbox sender if the company is not ready. |
| 7 | 21: with 2 agent runs active on top of a normal day, owner sessions stay open | Start two tasks at once (two `harness/bin/ach task run-now` commands) during a normal working day, while an owner session is open. | The owner session stays open and both runs end. If the machine has a cleanup rule that ends idle or extra Claude Code processes, its limits leave room for the runs. | None, unless the cleanup rule has to change. | Put the cleanup rule's limit back. |

## 4. Integrations

`integrations.toml` sits beside `company.toml`. Every block is off unless it says `enabled = true`. The
blocks are `router`, `session_memory`, `context_tools`, `tracing` and `code_tools`. Each may set
environment entries (`env`), MCP servers reached over http (`mcp`), tool names added to the agent's
`tools:` line (`tools`), lines added to the prompt (`prompt`) and the agents it applies to (`agents`;
`code_tools` defaults to `developer` only). The router block also takes `base_url` and `ledger`. The full
list of keys is at the top of `harness/integrations/config.py`.

```toml
[router]
enabled = false
base_url = "http://127.0.0.1:9400"
ledger = "state/router/ledger.jsonl"

[session_memory]
enabled = false
mcp = { memory = { type = "http", url = "http://127.0.0.1:9401/mcp" } }
tools = ["mcp__memory__search"]
prompt = ["Search session memory first.", "Save state on top, evidence below."]
```

1. The generated deny list keeps agents' Read and Edit tools away from `integrations.toml`, but an agent
   with Bash can still print it (design section 5: limits are not a wall), and everything a block adds
   reaches the agent: its environment and its run folder. Keep secrets out of it that an agent must not see.
2. `${COMPANY}` is filled in only in `env` values. Server addresses and prompt lines are used as written.
3. A block's `tools` may name only tools of the servers that same block adds (`mcp__<server>__<tool>`), never
   a built-in tool, a wildcard or a service's send tool. A server may not have the name of a service in the
   company table.
4. With the router on and a `ledger` set, the runner copies the router's new ledger lines into `routing`
   records after each run. The daily report's part 6 shows them.
5. Tools that change settings for the whole machine (context tools, tracing) are installed by their own
   instructions. The harness never installs them.

## 5. A hard wall, if the company needs one

The limits stop mistakes. They do not stop an agent that sets out to go around them (design section 5).
Inside a run, the only `ach` on the PATH is `harness/bin/run/ach`. It allows three commands in their exact
shape, with every path inside the run folder: `ach facts extract`, `ach task show` for the run's own task,
and `ach sitecheck`. The full command line refuses everything else while the run's `ACH_RUN_ID` marker is
set. A run sees only an allowlisted environment (`runner.pass_env`),
so the scheduler's keys stay out, and nothing it started outlives it. The generated deny list closes the
Read and Edit tools on all of `state/` (a new folder there is closed too) and on the crash log; the runs
folder is never under `state/`. But a deny rule binds only the Read and Edit tools, and every agent has
Bash. A run can call the full command line with the marker dropped and an owner's name, or open the board
database itself.
Two proof checks also act on what the agent writes: `page-live` fetches the address the agent names, and
`dev-task` runs `runner.test_command` in the repository the agent names. A company that needs a wall adds
one:

1. Run the scheduler's runner job under a separate login. Give that login no read access to the keys the
   sender, the poster and the kind programs use, and no write access to `state/`, `adapters/` and
   `company.toml` beyond what the runner itself writes.
2. Run the approval commands and the chat router under the owners' login, which can open the sending keys.
3. Put the push gate on the server side as well (a required check on the site repository that runs the
   same `ach gate push`), because a local hook can be skipped.
4. Model calls with no tools (promote, nightly additions, facts from an owner session, role diagnosis)
   start in a folder under the company's `state/`; the facts step inside a run starts its call in the
   run folder (item 7). A rules file above the company folder loads into them too (`docs/DECISIONS.md`, decision 2). Such
   a call has no tools, so the file can only colour an answer the script checks anyway. To avoid even that,
   keep the company folder outside any folder with a rules file.
5. Start the agent runs themselves under a third login, which cannot write `state/` at all (the runner
   writes the board and the records; the run only writes its own run folder). `runner.agent_command` can
   begin with the command that switches login, for example
   `agent_command = ["sudo", "-u", "ach-agent", "--", "claude", "-p", "--agent", "{agent}", ...]` with the
   rest of the default command after it, and a sudo rule that lets the runner's login start only `claude`
   as `ach-agent`. Then a run cannot mark its own approval request approved in the board database.
6. Point `runner.test_command` at a script that refuses any repository outside the company's own list, and
   runs the tests under the agent login, so the `dev-task` check never runs agent-written code with the
   runner's keys. Leave the `page-live` check off agents whose pages are not public.
7. The facts step (`ach facts extract` inside a run) keeps working under the agent login of item 5. It
   writes nothing under `state/`: the model call starts in `<run folder>/.ach/model-calls/`, the facts
   file goes next to the text, and its record goes to `<run folder>/.ach/facts.jsonl`, which the runner
   copies into the records after the run. The agent login needs read access to the company folder and
   the harness, and the model login (`runner.pass_env`). A company model adapter (`[adapters] model`)
   must then write no file under `state/` either. Once the step has started, any failure counts, a wrong
   path or a file that is too big included: it leaves `<run folder>/.ach/facts-failed.json`, and a step
   killed before it ended leaves its `.ach/facts-running-<id>.json`. On either, the runner stops the run
   at once, uses none of its result (no new tasks, no approval requests), and moves the task to a person
   with the reason "the facts step failed (...)". So the defence against instructions hidden in outside
   text is not lost without notice. A command line the run's `ach` refuses never starts the step and
   leaves no file: the role file must tell the agent to stop then too. The call's folder is inside the run
   folder, so it may also load the run's `.claude/settings.json` (block rules and a warning hook only);
   the call has no tools either way.
   Check it once after the switch: give an agent that reads outside text one task with an email. The run's
   `.ach/facts.jsonl` holds a line, `ach task show <task>` shows no "facts step failed" reason, and nothing
   under `state/` belongs to the agent login (`find <company>/state -user ach-agent` prints nothing). The
   default check proves the same with `state/` closed to writes
   (`tests/test_facts.py::TestFactsBehindTheWall`).

## 6. Updates

1. Get the new version of this repository (a pull or a fresh checkout). Pause the scheduler's harness jobs
   and let running tasks end (`harness/bin/ach task list --state taken` shows none): a run that starts
   during the swap could find no harness or two versions.
2. From that checkout: `bin/ach-update <company>`. It stops with a list if a harness file inside
   `<company>/harness/` was edited in place. It never touches a company file. It prints the "Must do"
   lines of `CHANGELOG.md` for every version after the installed one, and the install files (such as the
   `.gitignore` files) that the company lacks.
3. Do what it printed. Then, from `<company>`: `harness/bin/ach gen` and `harness/bin/ach-check`. Then resume the jobs.
4. Undo: run `bin/ach-update <company>` from the checkout of the old version. If an update stops halfway,
   the next `ach-update` puts the old copy back first.

## 7. Approver agents

An approver agent answers some approval requests before an owner does (`docs/DESIGN.md`, section 17).
It is off until the table says `agent_approval = true` and names a row. Start small.

| # | Hand to an approver agent first | Keep with the owners |
|---|---|---|
| 1 | Kinds that are low-risk and easy to undo: an internal note, a draft post that can be deleted within minutes. | Anything that moves money, signs, deletes, deploys or changes access (`invoice`, `payment`, `payroll`, `bank-write`, `contract`, `crm-delete`, `deploy`, `merge-main`, `credentials`). Tier 3 kinds can never be handed over. |
| 2 | One kind from one requesting agent (`for = [...]`), with a small `daily_limit` such as 3. | Emails to customers or partners until the approver's answers have matched the owners' for some weeks. |
| 3 | A `wait_minutes` long enough for an owner to see the chat line and reply `deny <id>`, such as 30. | Kinds whose effect cannot be called back once done. |

Steps:

1. Pick the approver: a roster agent that did not make the work (not the checker, not the requesting
   agent). Its role file should say what it approves and when it sends a request to an owner.
2. Add the row and `agent_approval = true` to `company.toml`, then `harness/bin/ach company check`.
3. Add the `agent-approvals` job (it is in `examples/blank/jobs.toml`) to the scheduler.
4. Read part 11 of the daily report each day. An owner can answer any request at any time, and an
   owner's deny wins while the action is not carried out.
5. Undo: `agent_approval = false` turns every row off at once. An agent's approval that is not carried
   out yet then goes back to the owners on the next pass.

**Lead agents.** A lead agent (`docs/DESIGN.md`, section 18) needs no job of its own: the runner tick
takes its task back when its parts are ready. Before you hand it real work, give it three review rounds
and a dry run like any agent (`harness/bin/ach roles check --final`). A lead as approver
(`agent = "lead"`) follows the steps above; it answers a part's request only after it accepted the part.

**Service tools.** A kind in `[approvals.service_tools]` (`docs/DESIGN.md`, section 19) runs one service
tool after approval, with the service's server from the table and the runner's environment: under item 2
of section 5 that is the owners' login. Approve one test request first, with a draft that does no harm (a
share with yourself), and look at the service. An "outcome unknown" request is settled by hand with
`harness/bin/ach approve resolve` after you looked at the service; nothing is tried again by itself.

## 8. Runs inside a code project

A developer run can start inside a copy of a code project (`docs/DESIGN.md`, section 20), so it uses the
project's own commands and helper agents. It is off until the developer's row names `work_copies`.

1. Make one folder for the copies, outside the company's `state/` and runs folders, and clone each
   project into it (one folder each). Give the agent login of section 5, item 5 write access to the copies
   and nothing above them.
2. Add `work_copies = "<that folder>"` to the developer's row, then `harness/bin/ach company check`.
3. Look at each project's `.claude` folders and `CLAUDE.md` files before the first task. The run is
   refused if they hold hooks, plugins, servers, allow rules, environment settings, a helper agent with
   no tools line or with a tool the developer lacks, a link, or an import from outside the project. Move
   such settings out of the project's files (for example into a person's own `settings.local.json`
   outside the copy) rather than loosening the developer's tools.
4. Give one task with `harness/bin/ach task add --agent developer --kind <kind> --project <name> ...`.
   Its first record says "run starts in project <name>" and lists the project helpers it may start.
5. The gaps that Claude Code does not close for such a run are listed in the design's section 20. The
   login wall of section 5 covers them: the agent login reaches only the copies, the run folder and the
   company files it must read; the scheduler's login has no Claude Code settings, agents or memory of its
   own.
6. Undo: remove `work_copies` from the row. A task that still names a project then goes to a person at
   run start; stop it with `harness/bin/ach task stop` and add it again without `--project`.
