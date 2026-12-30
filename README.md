# agent-company-harness

A small harness for running a company with a team of AI agents on top of Claude Code.

Agents take work from a task board, work inside clear limits, get checked, and report to the owners.
Risky actions wait for a person. The harness is files, scripts and hooks. It has no server.

The limits stop mistakes, not a determined agent: agents run under the same login as the harness and have a
shell. A company that needs a hard wall runs the agents under a separate login (`docs/GO-LIVE.md` section 5).

Status: pre-release. Every part in `docs/DESIGN.md` is built and checked; no company runs it yet.

A company keeps its own data (its agents, rules, skills and jobs) in its own private folder and pulls this
harness into it. Nothing company-specific belongs in this repository. The example company in `examples/` is
made up.

1. Install into a company folder: `bin/ach-install <company folder>` (add `--into` for an existing
   project). It copies the harness to `<company folder>/harness/` and writes nothing outside that folder.
2. Update later from a newer checkout: `bin/ach-update <company folder>`, then `harness/bin/ach gen` and
   `harness/bin/ach-check` from the company folder.
3. Go live step by step, each step with its undo: `docs/GO-LIVE.md`.
4. Check this repository: `bin/ach-check` (no model calls).
5. Tagged suites, never in the default check:
   - `ACH_REAL_RUNS=1 bin/ach-check --real`: 3 real `claude -p` runs that prove an agent gets exactly its
     tools, its lead's rules and the failed-call warning, and never a send tool.
   - `ACH_BROWSER=<python with Playwright> bin/ach-check --browser`: the site check against a real browser.
   - `ACH_REAL_RUNS=1 python3 -m tests.real.dry_runs`: one real dry run per example agent, nothing sent.
     A changed example role file needs 3 review rounds and a new passing dry run (`ach roles check --final`).

License: MIT. Parts are adapted from the SDD harness with its maintainer's permission: see `NOTICE`.
