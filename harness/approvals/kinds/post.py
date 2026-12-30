"""The post program: publishes exactly the approved draft text through the company's `poster` adapter."""

from __future__ import annotations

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
    post_id = load_adapter(spec, company.root).post(company.root, approval["id"], draft.strip())
    return f"posted as {post_id}"
