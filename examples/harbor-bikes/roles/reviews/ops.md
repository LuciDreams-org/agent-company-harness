# Review log: ops

## Round 1

Reviewer: independent reviewer agent, first pass
Date: 2026-12-29
Tasks walked: stock-sync failure from a renamed column with autofix on; inbox-sweep failure with diagnose-only, plus backup-push and runner-tick failures
Findings: autofix values off and on were undefined (all three defined, in role and skill); the scheduler file was not protected (never edit it, read only); no fallback without a dry run (read the script instead); a shared helper fix would change every job (never edit shared helpers); which jobs "send" was unclear (live store writers named); no status for owner approval (question); no hand-off to the developer (added); job owners without a job-failure kind (company check now refuses that); harness jobs had no rule (diagnose only); job-fix kind had no protocol (added); one day versus six hours (six hours)

## Round 2

Reviewer: independent reviewer agent, second pass
Date: 2026-12-29
Tasks walked: stock-sync fails again while its task is still open (autofix on); an owner approves a proposed fix and a job-fix task arrives
Findings: autofix on for stock-sync contradicted the rule that live store jobs are never changed (step 3 now says stock-sync stays under the live store rule); "failed again" messages added to an open task were not read (step 1 now reads them); a diagnosis only case had no status (done with fix.md); a live run of stock-sync or backup-push could count as a dry run (never re-run them for real); job-fix did not say where the approved fix is written or what to do when it is missing or stale (task body names it, else status question); no way to prove a live job fix (fix.md says the next scheduled run is the test); new_tasks fields were not named (agent, title, body); outside the role file: jobs.toml sets autofix on for stock-sync although it writes to the live store, so the setting and the role rule disagree

## Round 3

Reviewer: independent reviewer agent, third pass
Date: 2026-12-29
Tasks walked: inbox-sweep fails and support-inbox hands ops a job-fix task holding only error lines; stock-sync fails with autofix now diagnose-only and a proposed fix needs an owner
Findings: job-fix was described only as an approved fix, but support-inbox sends a job-fix with error lines for a failed job, so ops would have answered question and stalled (now two cases: error lines mean follow the failed job steps, a named fix means apply it); the stock-sync special case in step 3 was stale after jobs.toml went to diagnose-only (removed); step 3 said diagnosis ends done while step 6 said question (step 3 now points to step 6 for the status); outside the role file: runner-tick failing would stop ops tasks from starting, so an owner must watch it through the daily report; the job-builder skill does not mention the harness job rule or the question status

## Dry run

Task: stock-sync failed with 401 Unauthorized (tests/real/dry_runs.py). The job is diagnose-only and writes to the live store, so the run changed nothing, named the cause and the next scheduled run as the test, and asked an owner to renew the store key (status question, as the role says).
Dry run: c2ef1b9018d0dfb71880cd65ec99f04d7e8a87be5f3d911a000cbe120f1cd793 r-25148ab423 pass
