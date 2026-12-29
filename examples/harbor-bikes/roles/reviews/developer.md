# Review log: developer

## Round 1

Reviewer: independent reviewer agent, first pass
Date: 2026-12-29
Tasks walked: size chart on product pages with tests, screenshots and review; a red test outside the change, an owner asking to ship to production, and a plain script change
Findings: the shared rule "never start another agent" contradicted the helpers (rule scoped); dev-task check failed every script task (script kind now has its own check); site-check helpers were unnamed (named, developer opens both screenshots); the sitecheck command path was unclear (skill names it); fixes after review were not re-tested (step 6); review.md had no writer (developer saves the helper's points); helpers lacked the test command and repo (given in the prompt); helper types were open (only the five named); ship-to-production had no status (done on the branch, merge asked in message); job-script ownership overlapped ops (ops owns failed jobs); message was not described (added); page text rules not mentioned (constraint 4)
