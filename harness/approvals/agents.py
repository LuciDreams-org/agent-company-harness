"""Approver agents: which agent may answer a request first, and what its answer does (design section 17).

The company table hands a kind of request (from every agent, or from the agents it names) to one approver
agent. Nothing is handed over unless the table says so, and `[approvals] agent_approval = false` turns
every row off at once. The approver's run is in `harness/runner/approver.py`; this module holds the rules.

| # | Rule | Where |
|---|---|---|
| 1 | No agent answers its own request, or a request of a task it worked on (made, filed, or an earlier task in its chain). | `reason_for_owners` |
| 2 | An approver's own requests go to the owners: no chains, no two agents approving for each other. | `reason_for_owners` |
| 3 | Past its daily limit (UTC day), an approver's requests go to the owners. | `reason_for_owners` |
| 4 | A request waiting for the checker waits; an approver answers only what an owner could approve now. | `due_requests` |
| 5 | An approve waits `wait_minutes`, then the pass carries it out, unless an owner denied it meanwhile. | `carry_out_due` |
| 6 | Agent approval turned off, or a table that no longer names that approver: an approve not carried out goes back to the owners. | `take_back` |
| 7 | Every answer is an `approval` record (who, what, the reason) and a chat line naming the approver. | `apply` |
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from harness import records
from harness.approvals import requests, tiers
from harness.board import tasks as board
from harness.company.table import LEAD_APPROVER, Approver, Company
from harness.memory.notes import clean_line

DECISIONS = ("approve", "deny", "owner")
REASON_CHARS = 200
STALE_AFTER = timedelta(hours=2)  # an approver run that never ended: the request goes to the owners
MAX_CHAIN = 20  # parent tasks looked at for rule 1


def _now() -> datetime:
    return datetime.now(UTC).replace(microsecond=0)


def _iso(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse(ts: object) -> datetime | None:
    try:
        return datetime.strptime(str(ts), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
    except ValueError:
        return None


def worked_on(conn, company: Company, task: dict, agent: str) -> bool:
    """True when the agent made or filed this task, one of its parent tasks or a task filed under it, or ran
    on it (rule 1)."""
    # A lead agent files the parts of its own task: delegating is not doing (design section 18), so for the
    # part's lead its filing and its own task above do not count. It never does a part itself.
    delegated = agent == company.lead_of(task["agent"]) and bool(task.get("parent_id"))
    current: dict | None = task
    for _ in range(MAX_CHAIN):
        if current is None:
            break
        mine = (current["agent"],) if delegated and current is task else (current["agent"], current["created_by"])
        skip = delegated and current.get("id") == task.get("parent_id") and current["agent"] == agent
        if agent in mine and not skip:
            return True
        parent = current.get("parent_id")
        current = board.get(conn, parent) if parent else None
    if current is not None:
        return True  # a chain too long to follow: treated as worked on
    child = conn.execute("SELECT 1 FROM tasks WHERE parent_id = ? AND (agent = ? OR created_by = ?) LIMIT 1",
                         (task["id"], agent, agent)).fetchone()
    if child is not None:
        return True
    for r in records.read(company.root, task_id=task["id"]):
        detail = r.get("detail") if isinstance(r.get("detail"), dict) else {}
        if r.get("who") == agent and r.get("kind") in ("run_end", "verdict") and not detail.get("approver_run"):
            return True
    return False


def answers_today(company: Company, agent: str, now: datetime) -> int:
    """The approver's own answers this UTC day (approve, deny, owner). A run that gave no usable answer
    and an answer that came too late do not count."""
    day = now.strftime("%Y-%m-%d")
    return sum(1 for r in records.read(company.root, kind="approval", since=f"{day}T00:00:00Z")
               if r.get("who") == agent and isinstance(r.get("detail"), dict)
               and r["detail"].get("agent_decision") in DECISIONS and not r["detail"].get("harness_reason")
               and not r["detail"].get("late") and str(r.get("ts", ""))[:10] == day)


def daily_limit(company: Company, agent: str) -> int:
    """The smallest `daily_limit` of the agent's rows (a `lead` row counts for every lead agent): one count
    per agent, so the strictest row holds."""
    lead = bool(company.agents.get(agent) and company.agents[agent].leads)
    return min((a.daily_limit for a in company.approvers
                if a.agent == agent or (lead and a.agent == LEAD_APPROVER)), default=0)


def reason_for_owners(conn, company: Company, approval: dict, row: Approver, now: datetime) -> str:
    """Why this request goes to the owners and not to the approver agent; empty when the agent may answer."""
    if approval["agent"] == row.agent:
        return f"{row.agent} filed it, and no agent answers its own request"
    if company.is_approver(approval["agent"]):
        return f"{approval['agent']} is itself an approver agent, so its requests go to the owners"
    if tiers.why_not_requestable(company, approval["kind"]):
        return tiers.why_not_requestable(company, approval["kind"])
    task = board.get(conn, approval["task_id"])
    if worked_on(conn, company, task, row.agent):
        return f"{row.agent} worked on task {task['id']}, so it does not answer its requests"
    limit = daily_limit(company, row.agent)
    if answers_today(company, row.agent, now) >= limit:
        return f"{row.agent} reached its daily limit of {limit} answers"
    return ""


def _tell(company: Company, text: str) -> None:
    requests._tell_owners(company, text)


def due_requests(conn, company: Company) -> list[dict]:
    """Requests an approver agent has not looked at yet that an owner could approve now (rule 4): not
    waiting for the checker, and not a part waiting for its lead to accept it."""
    rows = conn.execute("SELECT * FROM approvals WHERE state = 'pending' AND agent_step = '' "
                        "AND review IN ('none', 'passed') ORDER BY requested_at, id").fetchall()
    return [dict(r) for r in rows if company.approver_for(r["kind"], r["agent"])
            and not requests.waiting_for_lead(conn, company, r["task_id"])]  # a part waits for its lead first


def to_owners(conn, company: Company, approval: dict, why: str, *, from_step: str = "") -> bool:
    """Send a pending request to the owners with the reason; False when it moved on meanwhile."""
    cur = conn.execute("UPDATE approvals SET agent_step = 'owners', agent_reason = ? WHERE id = ? "
                       "AND state = 'pending' AND agent_step = ?", (why[:500], approval["id"], from_step))
    conn.commit()
    if not cur.rowcount:
        return False
    line = f"Request {approval['id']} goes to an owner: {why}. Reply `approve {approval['id']}` or `deny {approval['id']}`."
    records.write(company.root, "approval", who="runner", what=line[:300], task_id=approval["task_id"],
                  ended="pending", detail={"approval_id": approval["id"], "to_owners": why[:300]})
    _tell(company, line)
    return True


def claim(conn, approval: dict, now: datetime) -> bool:
    cur = conn.execute("UPDATE approvals SET agent_step = 'running', agent_started_at = ? WHERE id = ? "
                       "AND state = 'pending' AND agent_step = ''", (_iso(now), approval["id"]))
    conn.commit()
    return bool(cur.rowcount)


def apply(conn, company: Company, approval: dict, row: Approver, decision: str, reason: str, run_id: str,
          now: datetime | None = None, *, harness_reason: bool = False) -> str:
    """Apply an approver agent's answer to a request it claimed. An owner's answer meanwhile wins: then the
    agent's answer is only noted. `harness_reason`: the run gave no usable answer and `reason` is the
    harness's, never shown as the agent's words. Returns the chat line."""
    now = now or _now()
    reason = clean_line(reason, REASON_CHARS) or "no reason given"
    if decision not in DECISIONS:
        decision, reason, harness_reason = "owner", "its answer could not be read", True
    aid = approval["id"]
    detail = {"approval_id": aid, "agent_decision": decision, "reason": reason, "run_id": run_id,
              "draft_hash": approval["draft_hash"], "requester": approval["agent"]}
    if harness_reason:
        detail["harness_reason"] = True
    if decision == "owner":
        cur = conn.execute("UPDATE approvals SET agent_step = 'owners', agent_reason = ? WHERE id = ? "
                           "AND state = 'pending' AND agent_step = 'running'", (reason, aid))
        line = (f"Request {aid} goes to an owner: {reason}." if harness_reason
                else f"Approver agent {row.agent} sent request {aid} to an owner (its reason: {reason}).")
        line += f" Reply `approve {aid}` or `deny {aid}`."
        ended = "pending"
    else:
        state = "approved" if decision == "approve" else "denied"
        # The copy must still hash to the request: what the agent approved is what is carried out.
        same = requests.draft_hash(company.root / approval["draft_path"]) == approval["draft_hash"]
        if not same and decision == "approve":
            return apply(conn, company, approval, row, "owner", "the draft copy changed after it was filed", run_id,
                         now, harness_reason=True)
        at = _iso(now + timedelta(minutes=row.wait_minutes))
        cur = conn.execute(
            "UPDATE approvals SET state = ?, decided_by = ?, decided_at = ?, agent_step = ?, agent_reason = ?, "
            "agent_carry_out_after = ? WHERE id = ? AND state = 'pending' AND agent_step = 'running' "
            "AND review IN ('none', 'passed')",
            (state, requests.AGENT_PREFIX + row.agent, _iso(now), state, reason,
             at if decision == "approve" else None, aid))
        ended = state
        if decision == "approve":
            line = (f"Approver agent {row.agent} approved request {aid} (its reason: {reason}). It is carried out "
                    f"after {at} unless an owner replies `deny {aid}` first.")
            detail["carry_out_after"] = at
        else:
            line = (f"Approver agent {row.agent} denied request {aid} (its reason: {reason}). An owner may still "
                    f"reply `approve {aid}`.")
    conn.commit()
    if not cur.rowcount:
        late = f"approver agent {row.agent} answered request {aid} ({decision}) after it moved on; its answer is not used"
        records.write(company.root, "approval", who=row.agent, what=late[:300], task_id=approval["task_id"],
                      ended="ignored", detail={**detail, "late": True})
        # Still pending but changed during the run (for example held again for the checker): the owners
        # answer it, so it never stays with the approver.
        to_owners(conn, company, approval, "it changed during the approver run", from_step="running")
        return late
    records.write(company.root, "approval", who=row.agent, what=f"agent {decision}: {reason}"[:300],
                  task_id=approval["task_id"], ended=ended, run_id=run_id, detail=detail)
    _tell(company, line)
    return line


def take_back(conn, company: Company) -> list[str]:
    """Rule 6 and stale runs: an agent's approve that is not carried out goes back to the owners when agent
    approval is off or the table no longer names that approver for it; a run that never ended too."""
    lines = []
    for approval in (dict(r) for r in conn.execute(
            "SELECT * FROM approvals WHERE state = 'approved' AND decided_by LIKE 'agent:%'").fetchall()):
        row = company.approver_for(approval["kind"], approval["agent"])
        agent = requests.approver_of(approval)
        if row and row.agent == agent:
            continue
        why = "agent approval is off" if not company.agent_approval else f"{agent} is no longer its approver"
        cur = conn.execute("UPDATE approvals SET state = 'pending', decided_by = NULL, decided_at = NULL, "
                           "agent_step = 'owners', agent_reason = ? WHERE id = ? AND state = 'approved' "
                           "AND decided_by = ?", (f"taken back: {why}", approval["id"], approval["decided_by"]))
        conn.commit()
        if cur.rowcount:
            line = (f"Request {approval['id']} was approved by agent {agent} but not carried out; {why}, so it "
                    f"goes back to an owner. Reply `approve {approval['id']}` or `deny {approval['id']}`.")
            records.write(company.root, "approval", who="runner", what=line[:300], task_id=approval["task_id"],
                          ended="pending", detail={"approval_id": approval["id"], "taken_back": agent})
            _tell(company, line)
            lines.append(line)
    cutoff = _iso(_now() - STALE_AFTER)
    for approval in (dict(r) for r in conn.execute(
            "SELECT * FROM approvals WHERE state = 'pending' AND agent_step = 'running' "
            "AND agent_started_at < ?", (cutoff,)).fetchall()):
        if to_owners(conn, company, approval, "the approver run did not end", from_step="running"):
            lines.append(f"request {approval['id']}: the approver run did not end; it goes to an owner")
    return lines


def carry_out_due(conn, company: Company, now: datetime | None = None) -> list[str]:
    """Rule 5: carry out each agent's approve whose wait has passed, at most once. The wait is the later of
    the time the chat line named and the table's wait now. An owner's deny meanwhile wins. The pass tries
    once (`agent_step` becomes `tried` first): when nothing was sent, or the try failed, an owner decides
    what happens next; nothing retries by itself."""
    now = now or _now()
    lines = []
    for approval in (dict(r) for r in conn.execute(
            "SELECT * FROM approvals WHERE state = 'approved' AND decided_by LIKE 'agent:%' "
            "AND agent_step = 'approved' ORDER BY decided_at, id").fetchall()):
        agent = requests.approver_of(approval)
        row = company.approver_for(approval["kind"], approval["agent"])
        decided, named = _parse(approval["decided_at"]), _parse(approval["agent_carry_out_after"])
        if not row or row.agent != agent or decided is None or named is None:
            continue
        if now < max(named, decided + timedelta(minutes=row.wait_minutes)):
            continue
        cur = conn.execute("UPDATE approvals SET agent_step = 'tried' WHERE id = ? AND state = 'approved' "
                           "AND decided_by = ? AND agent_step = 'approved'", (approval["id"], approval["decided_by"]))
        conn.commit()
        if not cur.rowcount:
            continue  # an owner answered it, or another pass took it
        aid = approval["id"]
        try:
            done = requests.carry_out(conn, company, aid, by_agent=agent)
        except requests.ApprovalError as exc:
            current = requests.get(conn, aid)
            if requests.approver_of(current) != agent:
                continue  # an owner answered or performed it meanwhile
            line = (f"Request {aid} (approved by approver agent {agent}) was not carried out: {exc}. An owner "
                    f"replies `deny {aid}`, or runs `ach approve perform {aid}`.")
        else:
            outcome = done.get("outcome") or done.get("refusal") or requests.shown_state(done)
            line = f"Request {aid} {requests.shown_state(done)} (approved by approver agent {agent}): {outcome}"
            if done["state"] == "approved":  # the program proved nothing left: an owner retries, never the pass
                line += f". Nothing was sent; an owner runs `ach approve perform {aid}` to try again."
        records.write(company.root, "approval", who="runner", what=clean_line(line, 300), task_id=approval["task_id"],
                      ended="noted", detail={"approval_id": aid, "carried_out_for": agent})
        _tell(company, clean_line(line, 500))
        lines.append(line)
    return lines
