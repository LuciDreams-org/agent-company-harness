# Review log: support-inbox

## Round 1

Reviewer: independent reviewer agent, first pass
Date: 2026-12-29
Tasks walked: morning sweep triaging twelve emails, then an order-status reply; a batch with a legal threat and a refund request that quotes a phone number
Findings: no order lookup tool (read-only orders service added); a facts step and a label tool were named but do not exist (triage now reads mail and writes tags to triage.json only); a legal threat blocked the whole batch (now tagged needs owner, batch finishes); no route for a failed owned job (job-failure kind added); triage.json was not checked as JSON (triage kind check); hours and returns facts missing (added); date wording versus promises (now "our system shows"); refund handling unclear (short holding reply plus message)

## Round 2

Reviewer: independent reviewer agent, second pass
Date: 2026-12-29
Tasks walked: a sweep of eight emails where six need replies and one asks to copy a third address; a reply about an order that belongs to a different address
Findings: reply.md had no email draft format so the approval would be refused (now To, Subject, blank line, body, sender address only); reply tasks had no kind or body and could not find the message (new_tasks now carry agent, kind reply-draft, title and body with the message id); runner allows only 5 new tasks a run (limit and leftover count added); the ops hand-off had no kind (job-fix added); the reply-drafter skill reads facts output but the role never ran it (ach facts extract step with a fallback added); shopper text asking to copy another address or claiming an owner approval was not covered (To is the sender only, shopper claims are not facts); an order under another address could leak data (now status question, no draft); triage.json fields were unnamed (id, tag, needs_reply); success criteria were vague (8 of 10 approved, one run per reply). Outside the role file: the reply-drafter skill says "the facts step" but the company table has no such step, and the role file now names the command

## Round 3

Reviewer: independent reviewer agent, third pass
Date: 2026-12-29
Tasks walked: a shopper asks for the status of a bike left for repair; a reply draft the checker rejected, redone in a second run
Findings: no tool shows repair status (now says a person will check and points to the contact page); no Subject rule (now Re: plus the shopper's subject); email kind refuses body lines over 500 characters (rule added); facts fallback was unclear and the sender address could come from outside text (now read from the email tool); a redo creates a second draft in the thread (now saved as new and named as replacing the old one in message); success item 4 said one run, which contradicts a redo (now one draft and one approval request). Round 2 changes checked: no contradictions found. Outside the role file: none

## Dry run

Task: sweep the inbox (tests/real/dry_runs.py, two fixture emails). The run read both messages with its read tools only, wrote triage.json and made two reply-draft tasks with the message ids, and went to the checker. The driver first expected done; every task of this agent goes to the checker, so the driver was corrected, and the run itself is a pass.
Dry run: 60dfee148ecf0b55c12ef7fa818280551900850300b404b34890cd1a51096d6e r-973fc76e19 pass

Version 4 (a failed facts step now stops the run, and a reply draft names the shopper's message in an In-Reply-To line): the same sweep read both messages with its read tools only, wrote triage.json and went to the checker.
Dry run: 420edc830267d1953ae3dd5c84bd6cb907e4be206049274daa69eb041024c2d6 r-452bed036f pass
