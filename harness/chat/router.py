"""`ach chat route --from <chat user> --text <message>`: read one chat message and act on it.

The bridge calls this for every message and posts the reply it prints. Messages it reads:

1. `task for <agent>: <goal>` adds a task. `task for <agent> [<kind>]: <goal>` names the kind; an agent with
   one kind (not counting `job-failure`, which only the failed-jobs script uses) needs none. The first line (up to 80 characters) is the title; the whole message is the body.
2. `approve <id>` or `deny <id>` answers an approval request. Only an owner may answer; the first answer
   wins; approving performs the action once (harness/approvals/requests.py).
Anything else gets a short help reply and changes nothing.

The chat user becomes the identity through the company table: a name in an owner's `chat_users` is
`owner:<name>`, a name in a lead's `chat_users` is `lead:<name>` (owner wins if both). Any other user is
refused. Every message read leaves a `chat_route` record.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from harness import records
from harness.approvals import requests
from harness.board import actions, db
from harness.board import tasks as board
from harness.company.check import JOB_FAILURE_KIND
from harness.company.table import Company

TASK_RE = re.compile(r"^\s*task\s+for\s+([a-z][a-z0-9:-]*)\s*(?:\[([a-z][a-z0-9-]*)\])?\s*:\s*(.+)\Z",
                     re.IGNORECASE | re.DOTALL)
ANSWER_RE = re.compile(r"^\s*(approve|deny)\s+(a-[0-9a-f]{10})\s*\Z", re.IGNORECASE)
TITLE_CHARS = 80
HELP = ("I read `task for <agent>: <goal>` (add `[<kind>]` after the agent name when it has several kinds), "
        "and, from owners, `approve <id>` and `deny <id>`.")


@dataclass
class Reply:
    ok: bool
    text: str


def identity_of(company: Company, chat_user: str) -> str:
    for owner in company.owners.values():
        if chat_user in owner.chat_users:
            return f"owner:{owner.name}"
    for lead in company.leads.values():
        if chat_user in lead.chat_users:
            return f"lead:{lead.name}"
    return ""


def _title(goal: str) -> str:
    first = (goal.strip().splitlines() or [""])[0].strip()
    return first if len(first) <= TITLE_CHARS else first[: TITLE_CHARS - 3].rstrip() + "..."


def _answer(company: Company, who: str, approve: bool, approval_id: str) -> Reply:
    word = "approve" if approve else "deny"
    conn = db.connect(company.root)
    try:
        done = requests.decide(conn, company, approval_id, who=who, approve=approve)
    except requests.ApprovalError as exc:
        records.write(company.root, "chat_route", who=who, what=f"{word} {approval_id} refused: {exc}"[:300],
                      ended="refused")
        return Reply(False, f"Not done: {exc}")
    finally:
        conn.close()
    records.write(company.root, "chat_route", who=who, what=f"{word} {approval_id}: {done['state']}",
                  task_id=done["task_id"], ended=done["state"])
    if done["state"] == "refused":
        return Reply(False, f"Approved {approval_id}, but it was not performed: {done['refusal']}")
    if approve and done["state"] == "approved":  # the program proved nothing left; the approval stands
        return Reply(False, f"Approved {approval_id}, but nothing was sent ({done['refusal']}). It stays approved: "
                            f"an owner runs `ach approve perform {approval_id}` to try again.")
    if done["state"] == "performed" and done.get("outcome"):  # what the program said it did, word for word
        return Reply(True, f"Request {approval_id} performed: {done['outcome'].rstrip('.')}.")
    return Reply(True, f"Request {approval_id} {done['state']}.")


def route(company: Company, chat_user: str, text: str) -> Reply:
    who = identity_of(company, chat_user)
    if not who:
        records.write(company.root, "chat_route", who=f"chat:{chat_user or '?'}", what="refused: unknown chat user",
                      ended="refused")
        return Reply(False, "Sorry, you are not on this company's list of owners or leads.")
    answer = ANSWER_RE.match(text or "")
    if answer:
        return _answer(company, who, answer.group(1).lower() == "approve", answer.group(2))
    match = TASK_RE.match(text or "")
    if not match:
        records.write(company.root, "chat_route", who=who, what="not a command", ended="help")
        return Reply(False, HELP)
    agent_name, kind, goal = match.group(1).lower(), (match.group(2) or "").lower(), match.group(3).strip()
    refusal = ""
    if not goal:
        refusal = "the task has no goal text"
    elif kind == JOB_FAILURE_KIND:
        refusal = f"kind {JOB_FAILURE_KIND} is made only by the failed-jobs script"
    if refusal:
        records.write(company.root, "chat_route", who=who, what=f"task refused: {refusal}", ended="refused")
        return Reply(False, f"Not added: {refusal}")
    agent = company.agents.get(agent_name)
    usual = [k.name for k in agent.kinds if k.name != JOB_FAILURE_KIND] if agent else []
    if not kind and len(usual) == 1:
        kind = usual[0]
    conn = db.connect(company.root)
    try:
        task = actions.add(conn, company, who=who, agent=agent_name, title=_title(goal), body=goal,
                           source="chat", kind=kind)
    except board.TaskError as exc:
        records.write(company.root, "chat_route", who=who, what=f"task refused: {exc}", ended="refused")
        return Reply(False, f"Not added: {exc}")
    finally:
        conn.close()
    records.write(company.root, "chat_route", who=who, what=f"task added for {agent_name}", task_id=task["id"],
                  ended="task")
    return Reply(True, f"Added task {task['id']} for {agent_name}: {task['title']}")
