# Review log: content-writer

## Round 1

Reviewer: independent reviewer agent, first pass
Date: 2026-12-29
Tasks walked: product guide on choosing a city bike from three catalog entries; Thursday newsletter with a sale that has no end date, and a failed newsletter-prepare job
Findings: the content gate was not the check for guides and newsletters (now the kind check); the gate matched words that only contain TODO (word match now); the sale list and catalog had no source (fact files added); no route for a failed owned job (job-failure kind and a hand-off to ops added); blocked versus question for a sale without end date (now: leave it out and ask the lead); newsletter recipients unnamed (summary names the list); checker reasons location unclear (task messages)

## Round 2

Reviewer: independent reviewer agent, second pass
Date: 2026-12-29
Tasks walked: weekly newsletter with an owner approval and a missing sale file; product guide on choosing a commuter bike with a product not in the catalog
Findings: the newsletter draft was plain markdown but the email program needs To and Subject lines, at most 20 addresses, a blank line, then the body (now stated, with size limits, and a question if the task gives no address); the approval request fields were not named (now kind, draft, summary shown); the sale list, catalog and stock files had no path (now exports/sales.csv, exports/catalog.csv, exports/stock.csv, blocked or question if missing); opening hours step from the newsletter skill was missing (now added); the guide skill's four product limit was missing (added); the stock levels line sent the agent to another agent for data it can read (fixed); the new_tasks fields were not named (agent, title, body shown, no kind); a rejected newsletter needs a new approval request for the new text (added). Outside the role file: the exports folder is not in the example, and the generated agent file must be rebuilt with ach gen because the role text changed

## Round 3

Reviewer: independent reviewer agent, third pass
Date: 2026-12-29
Tasks walked: research note for the marketing lead on what shoppers ask about e-bikes, with no web tools; newsletter fix after the checker rejected it for a missing end date, with the first approval request still open
Findings: research had no source rule and the agent has no web tools (now: company files only, question if outside facts are needed); the sale list was missing from the allowed fact sources (added); opening hours did not say which shops (now every shop in the table); the subject limit of 200 characters, the summary limit of 200 characters and the rule that the same draft cannot be asked twice were missing (added); the 3000 character figure is a safe margin under the 4000 character chat post limit, kept. Round 2 changes checked, no contradictions. Outside the role file: none new

## Dry run

Task: product guide for the Air Shell helmet from exports/catalog.csv, at most 250 words (tests/real/dry_runs.py). The first run asked for the product page address instead of guessing it, because the example catalog had no page column; the column was added to the example data and the run repeated. The second run passed the content gate and went to the checker.
Dry run: 633edcc158bc88d217fe8c35d56e6cc5b598b2c23c447b01ff71051ed6504f34 r-67cfdaa71f fail
Dry run: 633edcc158bc88d217fe8c35d56e6cc5b598b2c23c447b01ff71051ed6504f34 r-dc8c7eb837 pass
