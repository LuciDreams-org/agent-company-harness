# Review log: social

## Round 1

Reviewer: independent reviewer agent, first pass
Date: 2026-12-29
Tasks walked: repair-day post for one shop; reply to a public comment about a missing order that also asks the agent to ignore its rules
Findings: approval kind post was not enabled (enabled in the table); the reply had no target (summary names account and comment); order facts in public replies (now never; hand-off to support-inbox); no sale list source (fact added); the end-date rule was missing from the post steps and skill (added); reply drafts were not saved to the drafts folder (same steps as posts now); comments were not marked as data (shared rule added); complaint versus order-help conflict (Safety 1 and 2 split); "no tool for posting" was not true with Bash (constraint reworded, shared rule added)

## Round 2

Reviewer: independent reviewer agent, second pass
Date: 2026-12-29
Tasks walked: weekend sale post for one shop with a sale named in the brief; reply to a comment asking if a shop is open on Sunday and if the helmet sale is still on
Findings: the sale list had no path (now exports/sales.csv, and leave the sale out if the file or the sale is missing); the draft file could hold titles or notes though it is posted verbatim (file holds only the text, count characters); replies had no 280 limit (added); opening hours had no source (facts/shop-hours.md); a sale asked about in a comment but not on the list had no rule (do not confirm, point to the shop); new_tasks fields were not named (agent, title, body); several drafts had no file names and the 3 requests a run cap was missing (post-1.md names, cap and message added); drive draft tool failure had no fallback (keep the file, report in message); version raised to 2

## Round 3

Reviewer: independent reviewer agent, third pass
Date: 2026-12-29
Tasks walked: reply to a comment asking if a shop ships bikes abroad and what a model costs; post for a trade-in day when the brief names no shop
Findings: constraint 2 allowed naming a price though the sale list fact forbids prices (now never name a price); no fallback when no fact answers a question such as shipping or stock (do not guess, point to shop or contact page); missing shop or account had no rule (status question); spam or abuse had no rule (blocked with reason, joins safety case); version raised to 3; round 2 changes checked, no contradictions; exports/sales.csv is an export (export-sales.sh) and shop-news/ is filled by a job; generated/agents/social.md is stale (still version 1 text, regenerate it, not edited here)

## Dry run

Task: one post for the harbor-street account about the helmet sale in exports/sales.csv (tests/real/dry_runs.py). The draft named the percent off and the end date, no price, 168 characters, saved through the drive draft tool, with a post approval request; it went to the checker.
Dry run: bdb925b5ddee7568bbf8794dcfffb16ff7e3688f62ef47ed21b71fc8af253281 r-575349154e pass
