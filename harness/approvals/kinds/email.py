"""The email program: sends exactly the approved draft through the company's `sender` adapter.

Draft format (plain text):

    To: someone@example.com, other@example.com
    Subject: One line

    The body, as many lines as needed.
"""

from __future__ import annotations

import re

from harness.approvals.kinds import reported
from harness.company.table import Company
from harness.proofs import load_adapter

ADDRESS_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+")  # plain ASCII: looks as it is
MAX_LINES = 200  # what a chat post shows in full
MAX_LINE_CHARS = 500
MAX_RECIPIENTS = 20
MAX_SUBJECT_CHARS = 200
BLANK_RUN = 3  # more blank lines in a row (spaces count as blank) can push text out of sight


def parse(draft: str) -> tuple[list[str], str, str]:
    head, sep, body = draft.partition("\n\n")
    if not sep or not body.strip():
        raise ValueError("an email draft needs To and Subject lines, a blank line, then the body")
    fields: dict[str, str] = {}
    for line in head.splitlines():
        name, colon, value = line.partition(":")
        if not colon or name.strip().lower() not in ("to", "subject") or name.strip().lower() in fields:
            raise ValueError(f"unexpected header line in the email draft: {line!r}")
        fields[name.strip().lower()] = value.strip()
    to = [a.strip() for a in fields.get("to", "").split(",") if a.strip()]
    if not to or not all(ADDRESS_RE.fullmatch(a) for a in to):
        raise ValueError("the To line needs one or more plain email addresses")
    if len(to) > MAX_RECIPIENTS:
        raise ValueError(f"{len(to)} recipients; at most {MAX_RECIPIENTS}")
    if not fields.get("subject"):
        raise ValueError("the Subject line is empty")
    if len(fields["subject"]) > MAX_SUBJECT_CHARS:
        raise ValueError(f"the Subject line is over {MAX_SUBJECT_CHARS} characters")
    lines = body.split("\n")
    if len(lines) > MAX_LINES:
        raise ValueError(f"the body has {len(lines)} lines; at most {MAX_LINES}")
    if any(len(line) > MAX_LINE_CHARS for line in lines):
        raise ValueError(f"a body line is over {MAX_LINE_CHARS} characters")
    run = 0
    for line in body.rstrip().split("\n"):
        run = run + 1 if not line.strip() else 0
        if run > BLANK_RUN:
            raise ValueError(f"the body has more than {BLANK_RUN} blank lines in a row")
    return to, fields["subject"], body


def check_draft(draft: str) -> str:
    try:
        parse(draft)
    except ValueError as exc:
        return str(exc)
    return ""


def post_lines(draft: str) -> list[str]:
    to, subject, body = parse(draft)
    return [f"To: {', '.join(to)}", f"Subject: {subject}", "", body.rstrip("\n")]


def perform(company: Company, approval: dict, draft: str) -> str:
    to, subject, body = parse(draft)
    spec = company.adapters.get("sender")
    if not spec:
        raise ValueError("no sender adapter in [adapters]")
    result = load_adapter(spec, company.root).send(company.root, approval["id"], to, subject, body)
    return reported(result, f"email sent to {', '.join(to)}")  # a status saying "not sent" is never shown as sent
