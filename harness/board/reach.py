"""Who may do what on the board (docs/BUILD-PLAN.md section 6, rules 8 and 9).

Identities: `owner:<name>` (named in `[company].owners`), `lead:<name>` (a lead in the table), an agent name,
`job:<name>` and `runner`. A lead may add a task or a message for any agent. Run-now, move and stop work
only on its own agents' tasks. An owner may do all of them on any task. Identity is not a wall: these
guards stop mistakes, not deliberate misuse (plan section 4).
"""

from __future__ import annotations

from harness.board.tasks import TaskError
from harness.company.table import Company


class ReachError(TaskError):
    """The identity may not do this."""


def check_identity(company: Company, who: str) -> str:
    kind, _, name = who.partition(":")
    if who == "runner" or who in company.agents:
        return who
    if kind == "owner" and name in company.owners:
        return who
    if kind == "lead" and name in company.leads:
        return who
    if kind == "job" and name:
        return who
    raise ReachError(f"unknown identity {who!r}: use owner:<name>, lead:<name>, an agent name or job:<name>")


def default_identity(company: Company) -> str:
    """The command line default: the first owner in the table (an owner types the command)."""
    if not company.owners:
        raise ReachError("the company table names no owner; pass --as")
    return f"owner:{next(iter(company.owners))}"


def is_owner(company: Company, who: str) -> bool:
    return who.startswith("owner:") and who[6:] in company.owners


def lead_of(company: Company, task: dict) -> str:
    agent = company.agents.get(task["agent"])
    return f"lead:{agent.lead}" if agent and agent.lead != "owner-session" else ""


def may_direct(company: Company, who: str, task: dict) -> bool:
    """Run-now, move and stop: an owner on any task, a lead on its own agents' tasks."""
    return is_owner(company, who) or (bool(lead_of(company, task)) and who == lead_of(company, task))


def require_direct(company: Company, who: str, task: dict, action: str) -> None:
    check_identity(company, who)
    if not may_direct(company, who, task):
        raise ReachError(f"{who} may not {action} task {task['id']} (agent {task['agent']}): "
                         "only an owner or that agent's lead may")


def may_reopen_by_message(company: Company, who: str, task: dict) -> bool:
    """A message from the agent's lead or an owner on a needs_person or set_aside task reopens it."""
    return task["state"] in ("needs_person", "set_aside") and may_direct(company, who, task)
