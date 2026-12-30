"""The email program: sends exactly the approved draft through the company's `sender` adapter.

Draft format (plain text):

    To: someone@example.com, other@example.com
    Subject: One line
    In-Reply-To: <message-id@example.com>          (optional: a reply in that thread)
    References: <first@example.com> <message-id@example.com>   (optional, with In-Reply-To only)

    The body, as many lines as needed.

A reply goes to the sender as the keyword argument `thread={"in_reply_to": "<id>", "references": [...]}`.
A sender whose `send` takes no `thread` argument cannot reply in a thread: the request is not sent (it
stays approved with that note), never sent as a new thread. The draft hash covers these lines like the rest.
"""

from __future__ import annotations

import inspect
import re

from harness.approvals.kinds import reported
from harness.approvals.requests import NotSent
from harness.company.table import Company
from harness.proofs import load_adapter

ADDRESS_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+")  # plain ASCII: looks as it is
MAX_LINES = 200  # what a chat post shows in full
MAX_LINE_CHARS = 500
MAX_RECIPIENTS = 20
MAX_SUBJECT_CHARS = 200
BLANK_RUN = 3  # more blank lines in a row (spaces count as blank) can push text out of sight
HEADERS = ("to", "subject", "in-reply-to", "references")
MESSAGE_ID_RE = re.compile(r"<[!-;=?-~]{1,250}@[!-;=?-~]{1,250}>")  # printable ASCII, no space, < or >
MAX_REFERENCES = 20


def thread_of(draft: str) -> dict | None:
    """The thread a reply draft names, or None for a new mail."""
    fields = _headers(draft.partition("\n\n")[0])
    if "in-reply-to" not in fields:
        if "references" in fields:
            raise ValueError("a References line needs an In-Reply-To line")
        return None
    reply_to = fields["in-reply-to"]
    if not MESSAGE_ID_RE.fullmatch(reply_to):
        raise ValueError("the In-Reply-To line needs one message id, such as <abc@example.com>")
    references = fields.get("references", "").split()
    if len(references) > MAX_REFERENCES or not all(MESSAGE_ID_RE.fullmatch(r) for r in references):
        raise ValueError(f"the References line needs up to {MAX_REFERENCES} message ids, separated by spaces")
    # The standard: References ends with the message replied to (moved there when listed elsewhere).
    references = [r for r in dict.fromkeys(references) if r != reply_to] + [reply_to]
    return {"in_reply_to": reply_to, "references": references}


def _headers(head: str) -> dict[str, str]:
    fields: dict[str, str] = {}
    for line in head.splitlines():
        name, colon, value = line.partition(":")
        if not colon or name.strip().lower() not in HEADERS or name.strip().lower() in fields:
            raise ValueError(f"unexpected header line in the email draft: {line!r}")
        fields[name.strip().lower()] = value.strip()
    return fields


def parse(draft: str) -> tuple[list[str], str, str]:
    head, sep, body = draft.partition("\n\n")
    if not sep or not body.strip():
        raise ValueError("an email draft needs To and Subject lines, a blank line, then the body")
    fields = _headers(head)
    thread_of(draft)  # a reply header that is not well formed refuses the draft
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
    thread = thread_of(draft)
    head = [f"Reply in thread: {subject}", f"In-Reply-To: {thread['in_reply_to']}",
            f"References: {' '.join(thread['references'])}"] if thread else []
    return [*head, f"To: {', '.join(to)}", f"Subject: {subject}", "", body.rstrip("\n")]


def takes_thread(send) -> bool:
    """True when `send` takes `thread` as a keyword with a default (a new mail is sent without it), or has
    `**kwargs`. A sender that takes `**kwargs` and drops `thread` cannot be told apart: its docs must say."""
    try:
        params = inspect.signature(send).parameters.values()
    except (TypeError, ValueError):
        return False
    keyword = (inspect.Parameter.POSITIONAL_OR_KEYWORD, inspect.Parameter.KEYWORD_ONLY)
    return any((p.name == "thread" and p.kind in keyword and p.default is not inspect.Parameter.empty)
               or p.kind is inspect.Parameter.VAR_KEYWORD for p in params)


def perform(company: Company, approval: dict, draft: str) -> str:
    to, subject, body = parse(draft)
    thread = thread_of(draft)
    spec = company.adapters.get("sender")
    if not spec:
        raise ValueError("no sender adapter in [adapters]")
    sender = load_adapter(spec, company.root)
    if thread is None:
        result = sender.send(company.root, approval["id"], to, subject, body)
        return reported(result, f"email sent to {', '.join(to)}")  # "not sent" is never shown as sent
    if not takes_thread(sender.send):  # checked before the call: nothing left, and never a new thread
        raise NotSent("the sender cannot reply in a thread (its send takes no `thread` argument); a new thread "
                      "was not started")
    result = sender.send(company.root, approval["id"], to, subject, body, thread=thread)
    return reported(result, f"email sent to {', '.join(to)} in reply to {thread['in_reply_to']}")
