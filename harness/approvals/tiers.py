"""Approval tiers (design Table 8). 0 free, 1 automatic and checked, 2 ask a person, 3 blocked.

A company may change tiers in `[approvals] tiers`, with one limit: a kind blocked here (tier 3) stays
blocked. There is no bypass. A kind not named anywhere is tier 2: a person is asked.
"""

from __future__ import annotations

import re

from harness.company.table import Company

KIND_RE = re.compile(r"[a-z][a-z0-9-]*")  # one spelling per kind: no case or space tricks around tier 3

DEFAULT_TIERS: dict[str, int] = {
    "guide-edit": 1, "site-page": 1, "dev-branch": 1, "site-push": 1,
    "email": 2, "message": 2, "post": 2, "invoice": 2, "payment": 2, "payroll": 2, "bank-write": 2,
    "contract": 2, "crm-delete": 2, "shop-live": 2, "deploy": 2, "merge-main": 2, "ad-budget": 2,
    "credentials": 2,
    "money-out": 3, "delete-backup": 3,
}
ASK, BLOCKED = 2, 3


def tier(company: Company, kind: str) -> int:
    default = DEFAULT_TIERS.get(kind, ASK)
    if default == BLOCKED:
        return BLOCKED
    return company.tier_overrides.get(kind, default)


def why_not_requestable(company: Company, kind: str) -> str:
    """Empty when an agent may request this kind; otherwise the reason it is refused."""
    if not KIND_RE.fullmatch(kind):
        return f"kind {kind!r} is not a plain lower-case kind name"
    found = tier(company, kind)
    if found == BLOCKED:
        return f"kind {kind} is blocked (tier 3), with no bypass"
    if kind not in company.approvals_enabled:
        return f"kind {kind} is not on the enabled list"
    if found < ASK:
        return f"kind {kind} is tier {found}: it needs no person, so no request"
    adapter = company.adapters.get(kind, "") or company.service_tools.get(kind, "")
    if not adapter:
        return f"kind {kind} has no program in [adapters] and no tool in [approvals.service_tools]"
    return ""
