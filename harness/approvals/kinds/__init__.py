"""Approval kind programs. Each one is `perform(company, approval, draft_text) -> str` and, optionally,
`check_draft(draft_text) -> str` (empty when the draft is well formed) and `post_lines(draft_text)` (the lines
shown to the owner). The program is named in the company table's `[adapters]` under the kind's name.

A company's sender or poster may return a status, `{"sent": True or False, "status": "one short line"}`.
The returned line then carries the status, and `"sent": False` means nothing left: the request is not
performed (it stays approved, as for `NotSent`). `"sent": True` is the adapter's claim, which the harness
trusts. A dict with neither key, and any other return value, keeps the old meaning."""

from __future__ import annotations

from harness.approvals.requests import NotSent
from harness.company.table import one_line

STATUS_CHARS = 200
STATUS_KEYS = frozenset({"sent", "status"})


class StatusError(ValueError):
    """The adapter returned a status that cannot be read. It ran, so whether it sent is unknown."""


def reported(value: object, sent_line: str) -> str:
    """The line an owner reads for what a sender or poster returned. Raises `NotSent` for a status that
    says nothing left, and `StatusError` for a malformed status (the outcome is then unknown)."""
    if not isinstance(value, dict) or not STATUS_KEYS & set(value):  # an API answer, say: the old meaning
        return sent_line
    sent, status = value.get("sent"), value.get("status")
    if (set(value) != STATUS_KEYS or not isinstance(sent, bool) or not isinstance(status, str)
            or not status.strip() or not one_line(status) or len(status) > STATUS_CHARS):
        raise StatusError(f"the adapter returned a status that is not {{'sent': true or false, 'status': "
                          f"'one line of at most {STATUS_CHARS} characters'}}: {value!r}"[:300])
    if not sent:
        raise NotSent(status.strip())
    return f"{sent_line}: {status.strip()}"
