# Changelog

One section per version, newest first. `bin/ach-update` prints the "Must do" lines of every version after the
installed one, up to the new one. The version in `harness/VERSION` goes up with every pushed change that a
company must act on.

## 0.8.0 (2026-12-30)

Changed:
- Runs inside a code project (`docs/DESIGN.md` section 20): an agent row may name `work_copies`, the folder of its copies of code projects, and `ach task add --project <name>` names one copy. That run starts inside the copy, so the project's own `CLAUDE.md`, commands and helper agents load. Off unless the table says so; only a maker may have it.
- Before each such run the copy is checked, and the run is refused (the task goes to a person with the reason) when a project file could add a tool, a server, a permission or a hook: settings keys outside a short list, helper agents, skills or commands with other front matter keys or with tools the agent lacks, links in `.claude` folders, and `CLAUDE.md` imports from outside the copy. A project helper that passes may be started by the agent.
- The harness's own agent, block rules and services come in with `--agents`, `--settings` and `--strict-mcp-config`; a real run showed they win over the project's. What Claude Code does not guarantee is listed in the design, with what covers it.
- The board's tasks table gets one column (`project`), added on first open. `ach company check` names a rules file above a `work_copies` folder.
- The run prompt names the task's kind (`Kind: <kind>`), the lead's prompt too.
- Service tools after approval (`docs/DESIGN.md` section 19): `[approvals.service_tools]` may give an approval kind one service tool instead of a program. After approval the harness calls it once, with the approved draft (one JSON object) as its input and the same hash; no agent calls it. A call that sent nothing stays approved; one the service says failed is refused with its words; one with no clear answer is outcome unknown. Never tried again by itself.
- The example company: the developer has `work_copies = "work"` with a made-up project `work/shop-site`, and a `file-share` kind runs the made-up drive service's `share_file` tool.

Must do:
- Nothing unless you want either feature. For runs inside a project, read `docs/GO-LIVE.md` section 8 first, then add `work_copies` to the developer's row and run `harness/bin/ach company check`.
- For a service tool kind, add the kind to `[approvals] enabled` and `[approvals.service_tools]`, check that the service's `mcp` entry starts with the runner's (owners') login, and approve one harmless test request first (`docs/GO-LIVE.md` section 7).
- Run `harness/bin/ach gen` after the update (the board's new column is added on first open).

## 0.7.0 (2026-12-30)

Changed:
- Approver agents: the company table may hand a kind of approval request (from every agent, or from the agents it names) to one approver agent, with `[approvals] agent_approval = true` and `[[approvals.approver]]` rows (`kind`, `agent`, `for`, `daily_limit`, `wait_minutes`). Off by default; nothing is handed over unless a row says so, and tier 3 kinds stay blocked.
- New command `ach approve agents` (job `agent-approvals`): one run of the approver agent per request, with the checker's view (the exact text, the goal, the checker's verdict; never the maker's reasoning). It answers approve, deny or owner with one short reason; a failed or unclear run sends the request to an owner.
- Limits in code: no agent answers its own request or one of a task it worked on; an approver's own requests go to the owners; a daily limit per approver; the hash approved is the hash carried out.
- An agent's approve waits `wait_minutes` (default 10) before it is carried out, and an owner's deny wins until then. An owner may also approve what an agent denied. `agent_approval = false` takes back every agent approve not carried out.
- The chat posts name the approver agent; every answer is an `approval` record with the reason; the daily report has 11 parts (new: what approver agents approved and denied); `ach approve list` shows "approved by agent <name>".
- An owner answer that overrules an approver agent is a drain on that agent's trust score (`approval_overruled`, weight -2.0).
- The board's approvals table gets four columns (`agent_step`, `agent_reason`, `agent_started_at`, `agent_carry_out_after`), added on first open.
- Lead agents (`docs/DESIGN.md` section 18): an agent with `leads = [...]` splits an owner's task into 1 to 5 parts for the agents it leads, reviews each finished part (accept, or send back with notes; the third send back goes to a person), answers their questions or sends them on, and reports one result in chat when every part is accepted. It does none of the parts. A part's approval request waits for its lead to accept the part.
- An approver row may name `agent = "lead"`: each lead agent answers the requests of its own agents only.
- Every lead step is a `lead` record; the daily report has 12 parts (new: what lead agents delegated, accepted and sent back).
- The board's tasks table gets two columns (`lead_step`, `lead_round`), added on first open.
- The example company has a lead agent, `marketing-lead`, which leads `content-writer` and `social`. It runs on `opus`; the example's new `integrations.toml` turns the model router on for every other agent but the checker, so the lead keeps its own model.
- `ach cost` has a "Per model" part, and part 9 of the daily report has one line per model, each with the agent runs on that model and who ran them.

Must do:
- Nothing for lead agents unless you add one. To add one, give it a role file, a review log and a kind of its own (see `examples/harbor-bikes`), then run `ach gen`.
- If you route models: to keep a lead on its own `model`, list in `[router] agents` every agent but the lead (`examples/harbor-bikes/integrations.toml`).
- Add the new `agent-approvals` job of `examples/blank/jobs.toml` (`harness/bin/ach approve agents`, every 5 minutes) to your `jobs.toml` and your scheduler. With agent approval off it changes nothing.
- Before you turn agent approval on, read `docs/GO-LIVE.md` section 7: hand over low-risk kinds that are easy to undo first, and keep the rest with the owners.
- A company `scores.toml` that lists every weight may add `approval_overruled`; without it the default (-2.0) is used.

## 0.6.0 (2026-12-30)

Changed:
- Cost: every run end, the harness's own model calls and the facts step keep the model, tokens, turns and the reported cost (`run_end`, `model_call` and `facts` records). `ach cost` shows cost per agent and per day; each figure is marked reported, worked out (from a dated price table) or unknown (tokens only).
- Trust score per agent, worked out once a day from the records by the new job `ach scores trust` (start 50, at most 4.5 a day, reasons kept). `ach scores show` lists scores, 7-day change and reasons. Weights are data; a company may change them in `scores.toml`.
- `ach notes correct` takes `--agent` and `--again <note id or role>`: an owner correcting an agent on a matter it already held is the strongest drain of its trust score.
- Brief quality: a task one agent files for another gets a `brief_score` (a new board column, added on first open), and each helper brief is scored; `ach scores briefs` shows the lowest. Run quality per agent per day: `ach scores quality`. All marked "worked out by rule, not judged".
- `ach page` writes the owner page, `state/page/index.html` (mode 600): one self-contained file that loads nothing from outside and changes nothing.
- The daily report has 10 parts (new: cost, trust scores that fell), writes the owner page, and ends with a line saying where it is.
- Scores are information only: no score changes what an agent may do, its tier, or what needs approval.

Must do:
- Add the new `trust-score` job of `examples/blank/jobs.toml` (`harness/bin/ach scores trust`, daily, before the daily report) to your `jobs.toml` and to your scheduler.
- If your model program reports no cost, put the prices you pay in `prices.toml` next to `company.toml` (format in `harness/cost/prices.toml`). Until then those figures show "unknown".
- Read `docs/GO-LIVE.md` step 10: only the owners may read `state/page/`; an agent login must not reach it.
- A company model adapter may set `last_usage` (a dict with `model`, `tokens_in`, `tokens_out`, `cached_tokens`, `turns`, `cost_usd`) after each call so its cost is counted; without it, its calls show no cost.

## 0.5.0 (2026-12-30)

Changed:
- An email draft may carry `In-Reply-To:` and `References:` lines to reply in an existing thread. The chat post shows "Reply in thread: <subject>", the draft hash covers the lines, and the sender gets them as `thread={"in_reply_to": ..., "references": [...]}`. A sender whose `send` takes no `thread` argument is not called for a reply: the request stays approved with a note, never sent as a new thread.
- The checker's summary, message and notes are kept on its verdict record; `ach task show` lists the verdicts with the summary for owners (not inside a run).
- `ach roles check --final` judges the latest dry-run line of the current role file; a later failed line fails the check.
- Inside a run, `ach facts extract` writes nothing under `state/` (model call folder and record in `<run>/.ach/`), so it works behind the separate agent login of `docs/GO-LIVE.md` section 5. A failed facts step stops the run, its result is not used, and the task goes to a person.
- Run outputs may not name `.ach/`.

Must do:
- If your sender should reply in threads, give its `send` a `thread=None` keyword argument and set the reply headers from it (`thread["in_reply_to"]`, `thread["references"]`). Until then, approved replies stay approved with the note "the sender cannot reply in a thread".
- If a role file tells an agent to go on without facts when `ach facts extract` fails, change it: the run is now stopped. Then do a new dry run of that role file before the final role check.
- Behind the separate agent login, run the check in `docs/GO-LIVE.md` section 5, item 7. A company model adapter must write no file under `state/` when the facts step uses it.

## 0.4.0 (2026-12-30)

Changed:
- `blocked_paths`, under `[company]` for all agents and under `[[agent]]` for one, adds Read and Edit deny entries for more paths, inside or outside the company folder. `ach company check` and `ach gen` refuse a path that would block a run's own folder, rules, skills or facts. The shell is still not covered.
- A sender or poster may return `{"sent": True or False, "status": "one short line"}`. The approval reply, `ach approve list` and the request's record carry the status; `"sent": False` is never shown as sent (the request stays approved). Returning anything else keeps the old meaning.
- The board gets an `outcome` column on approval requests (added on the first open, nothing to run).
- The checker's prompt names the review round and quotes its reasons of the earlier rounds of the task.

Must do:
- After you add `blocked_paths`, run `harness/bin/ach company check` and `harness/bin/ach gen` (no run starts while the generated files differ from the table).
- If your sender has a mode that only writes mail to a file (or your poster one that publishes nothing), make it return `{"sent": False, "status": "<what it did>"}` in that mode; otherwise the owner reads "email sent".
- If you kept agents away from more paths by hand-editing generated settings, move those paths to `blocked_paths` in `company.toml`.

## 0.3.0 (2026-12-30)

Changed:
- `harness/bin/ach-check` in company mode takes `--skip-runs-dir` and passes it on to the company check; its line then says the runs folder check was skipped and that real runs in the folder load the rules files above it. The default stays strict.
- A company's own adapter can live in the company folder: the file `adapters/<name>.py`, named `adapters.<name>:<attribute>` in `[adapters]`. It is loaded by its path (links refused), never through the import path, so no company file is found in place of a harness or standard library module.
- A program that calls `harness.proofs.load_adapter` or `harness.model.adapter` itself must now pass the company folder as well.

Must do:
- If you wrapped `ach-check` to skip the runs folder check, drop the wrapper and use `harness/bin/ach-check --skip-runs-dir`.
- If you wrapped `ach` calls to put company adapter modules on the import path, move each adapter to `adapters/<name>.py` in the company folder, name it `adapters.<name>:<attribute>` in `[adapters]`, and drop the wrapper.

## 0.2.0 (2026-12-30)

Changed:
- Agents are denied Read and Edit on all of `state/`. The default runs folder is `runs/`, and a `runs_dir` under `state/` is refused.
- A run has no time limit unless `[runner] run_timeout_s` is set.
- An approval request of a task that needs review waits for the checker. A reject, a review with no verdict, or a task that leaves the review withdraws it. A request filed by 0.1.0 on such a task is held the same way.
- A run whose approval request is refused goes back to its maker as one of the three rounds; a full request queue sends the task to a person; a request already filed or done is skipped with a note. The daily report has an eighth part: requests refused or withdrawn.
- The developer's tools line names its helpers (`Agent(<helpers>)`); an `Agent` tool with no helpers is refused.
- A lead may message only its own agents' tasks.
- Two more harness jobs: `skill-drafts` and `notes-archive`.

Must do:
- If `runs_dir` in `company.toml` is under `state/` (0.1.0 default `state/runs`), set `runs_dir = "runs"` (or a folder outside every rules file) under `[company]`, then run `harness/bin/ach company check`.
- If you relied on the old default run limit of 3600 seconds, set `run_timeout_s` under `[runner]`.
- Add the `skill-drafts` and `notes-archive` jobs to your jobs file (see `examples/blank/jobs.toml`).
- If an agent other than `developer` lists `Agent`, or the developer has no helpers, fix `company.toml`; `ach gen` refuses it.
- Run `harness/bin/ach gen`, then `harness/bin/ach-check`.

## 0.1.0 (2026-12-29)

Changed:
- First release.

Must do:
- Nothing: install with `bin/ach-install`.
