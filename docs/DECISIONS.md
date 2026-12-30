# Decisions

Where the design left a choice, or a probe or review changed the plan, the reading taken is written here
with its reason. Other files point here by number ("decision 4"). A decision is never renumbered; a changed
one gets a new line under it.

| # | Decision | Why |
|---|---|---|
| 1 | Claude Code loads every `CLAUDE.md`, `CLAUDE.local.md`, `.claude/CLAUDE.md` and `.claude/rules` in the folders above the folder a run starts in. So `ach company check` refuses a `runs_dir` with such a file in it or above it, names the file, and prints a line that fixes it. | A probe run in a fixture company loaded the rules files of every folder above the run folder. A run under the owners' rules file would follow the owners' rules, not its role. |
| 2 | Model calls with no tools (notes promote, nightly skill additions, the facts step, role diagnosis) start in a folder under the company's `state/`, not under `runs_dir`. A rules file above the company folder loads into them too. | Agents may read `runs_dir`, and these prompts hold every agent's notes. A call with no tools can only colour an answer the script checks anyway. |
| 3 | Service modes: `read-only` gives a service's read and draft tools, `full` adds its write tools. Send tools are never generated onto any agent. | Sending goes only through an approval request and its program. |
| 4 | A run that leaves no valid `result.json` counts as a failed run. | Counting it as a success could close or loop a task on nothing. |
| 5 | The chat adapter interface and a fake are built; a real chat adapter (for example Slack), a real sender and poster, and a Postgres driver are not. A company brings its own. | They need credentials and a real service, which a public repository cannot hold. The SQL is kept portable. |
| 6 | When the checker rejects work, the same task goes back to its maker. The checker may add other tasks through `new_tasks`. | The detailed flow in design section 3 sends the same task back. |
| 7 | `plan_owner` in the skills index is read and kept but not used. | Nothing in the design reads it yet. |
| 8 | During a real run, Claude Code writes its own session files under the user's home folder. This is a known exception to "nothing is written outside the folder". The harness's own code never writes outside the company folder. | It is the tool's own behaviour, not the harness's. |
| 9 | Build commits carry no attribution trailer and no names of people or companies. | The privacy lint refuses emails outside the example domains, and the repository is public. |
| 10 | Code adapted from the SDD harness lives only under `vendor/sdd-harness/`, with a first comment naming its source, a row in `docs/SOURCES.md`, and `NOTICE`. | Adapted with its maintainer's permission; the overlap lint skips only `vendor/`. |
| 11 | An owner may stop a task a run holds (`ach task stop`): the task is set aside first, then the run's process group gets SIGTERM and, after 5 seconds, SIGKILL. Leads, agents and any command inside a run are refused. | An owner must be able to end a run that goes wrong without waiting for it. |
| 12 | A kind program that proves nothing left (`NotSent`) sends the request back to `approved` with the reason. An owner performs it again; nothing retries by itself. | The owner's approval still stands, and an automatic retry could send twice. |
| 13 | An approval request of a task marked "needs review" waits for the checker. Until the checker passes the round that filed it, an approve is refused ("waiting for the checker"); a reject withdraws the round's requests. The draft must be one of the run's outputs, the checker's prompt names it as text that will be sent, and the approved hash is the hash of the bytes the checker saw. | An independent review saw rejected text reach the outbox. |
| 14 | No time limit per run unless `[runner] run_timeout_s` is set. The daily report still lists runs that look stuck. | The first build has no time limit; the option stays for a company that wants one. |
| 15 | The default runs folder is `runs/`, and a runs folder under `state/` is refused. Agents are denied the Read and Edit tools on all of `state/`. | A deny rule always wins over an allow rule, so it cannot leave a hole for a runs folder inside `state/`; naming `state/` paths one by one left new folders open. |
| 16 | A lead may add a task for any agent, but may message, move, stop and run-now only its own agents' tasks. An owner may do all of them on any task. | A message reaches the agent's next prompt, so it directs the work like a move does. |
| 17 | The checks run on Python 3.13. Older versions are not tested. | Only that version is on the build machine. |
| 18 | The README quick start is run by a test with one change: `company check` gets `--skip-runs-dir`. | The test's scratch folder must stay inside the checkout, and a checkout may sit under a rules file that the check would rightly name. |
| 19 | The Claude Code build the tagged suite ran on exposes no Glob or Grep tool. The real suite allows exactly those two to be missing from a run's init event, and nothing else. | The run's own transcript showed it; no deny rule removed them. |
| 20 | Real agent runs are counted in `.tmp/real-runs.log` and capped at 30, never in the default check. | They cost shared model quota. |
