# Changelog

One section per version, newest first. `bin/ach-update` prints the "Must do" lines of every version after the
installed one, up to the new one. The version in `harness/VERSION` goes up with every pushed change that a
company must act on.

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
