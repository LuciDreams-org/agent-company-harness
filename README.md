# agent-company-harness

A small harness for running a company with a team of AI agents on top of Claude Code.

Agents take work from a task board, work inside clear limits, get checked, and report to the owners.
Risky actions wait for a person. The harness is files, scripts and hooks. It has no server.

Status: pre-release, under construction. See `docs/DESIGN.md`.

A company keeps its own data (its agents, rules, skills and jobs) in its own private folder and pulls this
harness into it. Nothing company-specific belongs in this repository. The example company in `examples/` is
made up.

License: MIT. Parts are adapted from the SDD harness with its maintainer's permission: see `NOTICE`.
