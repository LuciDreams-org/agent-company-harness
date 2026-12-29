# agent-company-harness

A small harness for running a company with a team of AI agents on top of Claude Code.

Agents take work from a task board, work inside clear limits, get checked, and report to the owners.
Risky actions wait for a person. The harness is files, scripts and hooks. It has no server.

Status: pre-release, under construction. See `docs/DESIGN.md`.

A company keeps its own data (its agents, rules, skills and jobs) in its own private folder and pulls this
harness into it. Nothing company-specific belongs in this repository. The example company in `examples/` is
made up.

1. Install into a company folder: `bin/ach-install <company folder>` (add `--into` for an existing
   project). It copies the harness to `<company folder>/harness/` and writes nothing outside that folder.
2. Update later from a newer checkout: `bin/ach-update <company folder>`, then `harness/bin/ach gen` and
   `harness/bin/ach-check` from the company folder.
3. Go live step by step, each step with its undo: `docs/GO-LIVE.md`.
4. Check this repository: `bin/ach-check` (no model calls).

License: MIT. Parts are adapted from the SDD harness with its maintainer's permission: see `NOTICE`.
