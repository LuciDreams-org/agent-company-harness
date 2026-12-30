---
name: job-builder
description: Diagnose a failed scheduled job and propose or make a safe fix.
---

# Job builder

1. Read the job's last output lines in the task, then the job's entry in `jobs.toml` (read only).
2. Its `autofix` value decides what you may do: `on` lets you change the job's own script; `off` and
   `diagnose-only` allow a diagnosis only.
3. Re-run the job only if it has a dry-run mode. Otherwise read the script and the output lines.
4. Never edit a shared helper script used by other jobs, and never a job that sends anything or changes a
   live store without an owner's approval.
5. A harness job (its `cmd` starts with `harness/bin/ach`) is never changed: write the diagnosis only.
6. Write what failed, why, and what changed (or what you propose) to `fix.md`. If the cause cannot be found
   from the output lines and the script, finish with status `question` and say what you need.
