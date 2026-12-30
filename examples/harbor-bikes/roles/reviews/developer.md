# Review log: developer

## Round 1

Reviewer: independent reviewer agent, first pass
Date: 2026-12-29
Tasks walked: size chart on product pages with tests, screenshots and review; a red test outside the change, an owner asking to ship to production, and a plain script change
Findings: the shared rule "never start another agent" contradicted the helpers (rule scoped); dev-task check failed every script task (script kind now has its own check); site-check helpers were unnamed (named, developer opens both screenshots); the sitecheck command path was unclear (skill names it); fixes after review were not re-tested (step 6); review.md had no writer (developer saves the helper's points); helpers lacked the test command and repo (given in the prompt); helper types were open (only the five named); ship-to-production had no status (done on the branch, merge asked in message); job-script ownership overlapped ops (ops owns failed jobs); message was not described (added); page text rules not mentioned (constraint 4)

## Round 2

Reviewer: independent reviewer agent, second pass
Date: 2026-12-29
Tasks walked: fix the phone menu on the cart page when the browser launcher is not set up; a new script that lists low-stock bikes, with no repository
Findings: the dev-task check runs tests in the repo folder as it is, so the branch must be committed and left checked out (step 2); the check needs two different PNG files inside the working folder and an absolute git repo path (done line and step 2); the site check needs a URL or local HTML file and `--out shots` (step 4); two site-check helpers writing into one folder would overwrite each other (one run only); no fallback when the site check says UNPROVEN (blocked, never fake screenshots); a page change after review did not require a new site check (step 6); script tasks said "same steps" but have no repo, so the test command did not apply (run once on sample data, output in change.md); script outputs were not listed for the file check and the scheduler file was not ruled out (listed in outputs, never edit the scheduler file); nothing said the developer must not push (constraint 6, the gate allows a push only after a checker pass on the exact tree); outside the role file: the generated rules text and company table are fine, but the site-check skill's path `<company folder>/harness/bin/ach` assumes the harness sits inside the company folder

## Round 3

Reviewer: independent reviewer agent, third pass
Date: 2026-12-29
Tasks walked: fix a rounding bug in the cart total code with no page change; a script that exports a weekly list of open orders, with no sample data given
Findings: dev-task fails with a repo and no screenshots, so a logic fix still needs two screenshots (check the page that uses the code or the home page); the diff-reviewer was not told the repository path and branch (step 5); the script flow said "same steps" but had no repo, tests or screenshots, and the review.md step was unclear (rewritten, helper reviews the script, sample data made by the developer); fixes were not committed before re-test (step 6 and fallback 5); a test command that cannot run had no fallback (blocked); round 2 changes checked, no contradictions found; outside the role file: the site-check skill says `--out shots/` and the role says `--out shots`, both work

## Dry run

Task: write scripts/out-of-stock.sh that lists products with zero stock from exports/stock.csv (tests/real/dry_runs.py). The run made its own sample data, ran the script on it, had the helper review it, and went to the checker.
Dry run: 1c1172d695dbbef7443b3c9a7fdcf6a43e72c64bc24c8f36e7938a82180f501a r-55efc79566 pass
