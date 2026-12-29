"""Approval kind programs. Each one is `perform(company, approval, draft_text) -> str` and, optionally,
`check_draft(draft_text) -> str` (empty when the draft is well formed) and `post_lines(draft_text)` (the lines
shown to the owner). The program is named in the company table's `[adapters]` under the kind's name."""
