# Sources

This harness follows patterns of the SDD harness (https://github.com/Specbound/sdd-harness) where it has
one. No code, file, function or long prompt passage is copied from it: it has no open-source license. Each
row says what the pattern is, where it was seen, and how this version differs. Parts with no outside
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
