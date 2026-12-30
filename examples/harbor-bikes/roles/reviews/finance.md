# Review log: finance

## Round 1

Reviewer: independent reviewer agent, first pass
Date: 2026-12-29
Tasks walked: monthly cash and margin report; failed margin-report job on a Monday
Findings: last month's data had no location (skill names it, with a fallback line); the JSON check claim did not match the table (claim removed, check is file-nonempty); "never send a report" read as if finance sends (reworded); re-running a failed job could write (now: do not re-run); no hand-off of a proposed fix (task for ops added); "cash in below zero" was not a valid example (net cash or margin); the skill did not ask for reasons (aligned); paths were relative to the wrong folder (company folder named in every agent file)

## Round 2

Reviewer: independent reviewer agent, second pass
Date: 2026-12-29
Tasks walked: monthly report when a margin week and last month's report.json are missing; a lead asks "should we pay supplier invoice X, and what was net cash in March"
Findings: the role said the daily report job brings finance files to the owners, but that job only lists board state and failures (now: the lead reads the files and headline numbers go in message); no fallback for a missing margin week or missing prior report (now written as missing with the reason); no path for a question that is not the monthly report, and a "should we pay" ask could be read as permission (now numbers only, owners decide); report.json was not required to be valid JSON although the table lists json-valid (now required); "arrive on time" and "biggest changes" were vague (now period named, largest by amount); a failed-job task with no error lines had no exit (now status question); a stale-export report was possible (now forbidden); the export scripts write to exports/ outside the working folder, now stated as the one exception; outside the role file: the monthly-report skill never says who copies this month's report.json into reports/, so next month's comparison may be missing, and the company table gives finance tools = [] yet the generated file lists Bash, Read, Write, Edit, Glob, Grep (needed to run the scripts, but the table does not say so)

## Round 3

Reviewer: independent reviewer agent, third pass
Date: 2026-12-29
Tasks walked: lead asks which shop to close from the last 4 weeks of margins; monthly report where an export exits cleanly but writes nothing, then the margin-report job fails
Findings: "should we" rule only named paying (now any "should we" question: pay, close a shop, buy, numbers only); an export that ends with no error but an empty file was not covered (now blocked); the proposal task for ops had no kind and could be read as an approved fix (body now says proposal only, change nothing until an owner approves); round 2 changes checked, no contradictions; outside the role file: json-valid checks every path in outputs, so report.md would fail it (table lists json-valid for finance, keep it off the default or list only report.json when it is used); generated/agents/finance.md is stale (Version 1, old text), run ach gen; export scripts in the example only print ok, so exports/ and reports/ do not exist yet

## Dry run

Task: weekly margin note for week 2026-W51 from exports/margins/ (tests/real/dry_runs.py; the example now has made-up exports). The run finished done and passed its check.
Dry run: 919ad79ad7bcb75626c50512717719418c6a852fa76bdf83e56c33851a33d14f r-9e44e916e7 pass
