"""The post program: publishes exactly the approved draft text through the company's `poster` adapter."""

from __future__ import annotations

from harness.approvals.kinds import reported
from harness.company.table import Company
from harness.proofs import load_adapter

MAX_CHARS = 280


def check_draft(draft: str) -> str:
    text = draft.strip()
    if not text:
        return "the post draft is empty"
    if len(text) > MAX_CHARS:
        return f"the post is {len(text)} characters; at most {MAX_CHARS}"
    return ""


def post_lines(draft: str) -> list[str]:
    return [draft.strip()]


def perform(company: Company, approval: dict, draft: str) -> str:
    spec = company.adapters.get("poster")
    if not spec:
        raise ValueError("no poster adapter in [adapters]")
    result = load_adapter(spec, company.root).post(company.root, approval["id"], draft.strip())
    # A plain return value is the post id, as before; a status saying "not sent" is never shown as posted.
    is_status = isinstance(result, dict) and bool({"sent", "status"} & set(result))
    return reported(result, "posted" if is_status else f"posted as {result}")
