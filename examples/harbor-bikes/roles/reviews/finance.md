# Review log: finance

## Round 1

Reviewer: independent reviewer agent, first pass
Date: 2026-12-29
Tasks walked: monthly cash and margin report; failed margin-report job on a Monday
Findings: last month's data had no location (skill names it, with a fallback line); the JSON check claim did not match the table (claim removed, check is file-nonempty); "never send a report" read as if finance sends (reworded); re-running a failed job could write (now: do not re-run); no hand-off of a proposed fix (task for ops added); "cash in below zero" was not a valid example (net cash or margin); the skill did not ask for reasons (aligned); paths were relative to the wrong folder (company folder named in every agent file)
