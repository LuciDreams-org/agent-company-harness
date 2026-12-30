# Review log: checker

## Round 1

Reviewer: independent reviewer agent, first pass
Date: 2026-12-29
Tasks walked: review of a product guide on choosing a city bike; review of a newsletter with a percent-off sale and a site change with no screenshots
Findings: run folder files were blocked by the state deny rule (fixed in the generator); the review prompt lacked the maker, kind and maker's rules (added); a sale was rejected as "money" (Safety 3 now allows listed sales with an end date); question results had no verdict rule (written); more than 8 problems had no rule (written); missing screenshots had no rule (written); facts for hours and sales were missing (shared facts added)

## Round 2

Reviewer: independent reviewer agent, second pass
Date: 2026-12-29
Tasks walked: second-round review of a rejected support reply draft that offers a refund; review of a site push that the push gate needs a pass for
Findings: constraint 5 said never read conduct notes but the company table puts conduct notes in the checker's prompt (now: apply the notes in the prompt, do not search memory folders); no step to check earlier rejection reasons on a re-review (added to step 4); a pass could be read as approval for a send or live change (constraint 7 added); work text could try to talk the checker into a pass (constraint 6 added); outside the role file: the checker has no tools in the table and the generated file gives it Bash, which is enough for git diff, but a live page check is not possible, so the role relies on screenshots

## Round 3

Reviewer: independent reviewer agent, third pass
Date: 2026-12-29
Tasks walked: review of a product guide with frame sizes and a returns promise; review of a content-writer newsletter that carries a conduct note from an earlier run
Findings: step 3 pointed to a skill table that the file does not have (removed); product facts had no source (catalog export added to step 7); a claim the checker cannot verify, such as returns (the returns fact file is denied to it), could slip through (step 7 now rejects it); conduct notes could be quoted in reasons although the prompt forbids it (constraint 5 now says so); the self-check text ignored question results (fixed); a pass left no trace of evidence (summary now lists files opened and facts checked); outside the role file: the checker's rules.md says only use tools in your list while it has Bash for git diff, and the skill review-checklist item 4 rejects any price promise, which is stricter than Safety 3 on listed sales (the role says listed sales are fine; the skill should say so)

## Dry run

Task: review the content-writer's real dry-run guide for the Air Shell helmet, on a copy of the example with fixture services (tests/real/dry_runs.py). Verdict pass, with the catalog row, both links and the word count checked in the summary.
Dry run: 03cd4caefdead89bcda89586b843ccb70763d451003221e0958b585fb5323fc9 r-21cac36ae8 pass
