# Review log: marketing-lead

## Round 1

Reviewer: independent reviewer agent, first pass
Date: 2026-12-30
Tasks walked: spring tune-up day campaign for one shop with a guide and a post; a post about a helmet sale that is not on the sale list, then a question from the social agent
Findings: no check of a named sale against exports/sales.csv (added, a missing sale is left out and named to the owner); the files the lead may read were not named (named); no rule for a missing shop or event date (status question, no parts); a product-guide brief could name no products (names products or says care only, no price, phone or delivery date); acceptance checks were vague and the kinds that need the checker were not named (listed); no send_on example and no rule for sale questions (added); summary and status on later runs were unclear (always done, summary only when all accepted); parts could depend on each other (never); job-failure had no handling (blocked, name the job); version raised to 2

## Round 2

Reviewer: independent reviewer agent, second pass
Date: 2026-12-30
Tasks walked: this week's newsletter for all shops plus one post per shop about its main story; a review run with a 300 character post the checker passed and a question about last month's helmet discount
Findings: a post about the newsletter's story depends on another part (file the first part only and tell the owner the rest is a new task); the no-email check failed every newsletter's To line (excepted); the names-the-shop check did not fit an all-shops newsletter (lists every shop's hours); a newsletter brief had no addresses (copy the task's, else question); briefs did not tell the agents to leave out unlisted sales (every brief says so); the lead relied on the checker for the 280 limit (count it yourself, say how much to cut); reply was a checked kind but never filed (added for a quoted comment); the campaign kind was not named (named in Role); no rule for a stopped part or one with a person (no summary, name it in message); version raised to 3

## Round 3

Reviewer: independent reviewer agent, third pass
Date: 2026-12-30
Tasks walked: a care guide for the Trail 29 bike plus a reply to a riverside comment asking about a winter sale and a missing order; a review run where the guide failed the checker and was already sent back twice
Findings: a task mentioning an order was blocked whole (only a task about nothing but an order is blocked; a quoted comment is still a reply part); the unlisted-sale answer contradicted the social reply rule (do not confirm, follow the agent's own rule; reply briefs say so); order numbers and customer names were not kept out of briefs and checks (added); an account without a shop name led to a question (the account gives its shop); the guide check "names the shop" was not in the brief (brief says so); the round in the part heading was not used (at round 3 the notes are for a person); the claim that message is lost on later runs was checked and is wrong: the runner records message on every run; rounds 1 and 2 hold with no contradictions; version raised to 4

## Dry run

Task: a helmet sale week for the harbor-street shop, a care guide for the Air Shell helmet and one post about the helmet sale in exports/sales.csv (tests/real/dry_runs.py). The lead filed two parts, a product-guide for content-writer and a post for social for the harbor-street account, did neither itself, and its task waits for them.
Dry run: 87e321f889628fe8182b9da6bfffd74bf442e8aaab958899557ef8c9b3037b4c r-f5de122bb9 pass
