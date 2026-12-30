"""What each agent did on each UTC day, counted from the records the harness already keeps. No model.

| # | Event | Record |
|---|---|---|
| 1 | `first_pass` | `verdict` ended `pass` in round 1, for the task's agent |
| 2 | `passed_later` | `verdict` ended `pass` in a later round |
| 3 | `sent_back` | `verdict` ended `reject` before the last round |
| 4 | `all_rounds` | `verdict` ended `reject` in the last round (the task went to a person) |
| 5 | `run` | `run_end` of the agent |
| 6 | `failed_run` | `run_end` of the agent that ended with a code other than 0 (a time-out is 124) |
| 7 | `to_person` | `task` record that moved one of the agent's tasks to `needs_person` |
| 8 | `approval_approved`, `approval_denied` | `approval` ended `approved` or `denied`, for the task's agent |
| 9 | `approval_refused`, `approval_withdrawn` | `approval` ended `refused` at filing, or `withdrawn` |
| 10 | `repeated_failed_call` | `tool_failure` of the agent with the same call signature as an earlier one of the agent |
| 11 | `failed_job` | `job_failure` of a job the agent owns (jobs file) |
| 12 | `corrected_again` | owner `correction` for the agent that names a note or rule it already held (`again`) |
| 13 | `approval_overruled` | owner `approval` record that overrules an approver agent's answer, for that approver (design section 17) |

An approver agent's answer that an owner later overruled or answered again, or that was taken back to the
owners, does not count for the maker: the owner's answer does.
"""

from __future__ import annotations

from collections import Counter, defaultdict

from harness import records
from harness.board import db
from harness.company.check import load_jobs
from harness.company.table import Company, CompanyError
from harness.memory import failures
from harness.runner.review import MAX_REVIEW_ROUNDS

Days = dict[str, dict[str, Counter]]  # day: {agent: Counter(event: count)}


def task_agents(company: Company) -> dict[str, str]:
    if not (company.state / "board.sqlite").is_file():
        return {}
    conn = db.connect(company.root)
    try:
        return {row["id"]: row["agent"] for row in conn.execute("SELECT id, agent FROM tasks")}
    finally:
        conn.close()


def job_owners(company: Company) -> dict[str, str]:
    try:
        jobs = load_jobs(company)
    except CompanyError:
        return {}
    return {str(j.get("name", "")): str(j.get("owner", "")) for j in jobs if isinstance(j, dict)}


def _int(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def count(company: Company, since_day: str = "") -> Days:
    """Every agent's events per day from `since_day` (a date) on. Only agents on the roster count."""
    agents_of = task_agents(company)
    owners = job_owners(company)
    roster = set(company.agents)
    seen_calls: set[tuple[str, str]] = set()
    days: Days = defaultdict(lambda: defaultdict(Counter))
    found_records = list(records.read(company.root))
    overruled = {str(r["detail"].get("approval_id", "")) for r in found_records
                 if r.get("kind") == "approval" and isinstance(r.get("detail"), dict)
                 and (r["detail"].get("overrules") or r["detail"].get("agrees_with")
                      or r["detail"].get("taken_back"))}
    for r in found_records:
        day, kind, detail = str(r.get("ts", ""))[:10], r.get("kind"), r.get("detail") or {}
        if not isinstance(detail, dict):
            detail = {}
        found: list[tuple[str, str]] = []  # (agent, event)
        task_agent = agents_of.get(str(r.get("task_id", "")), "")
        if kind == "verdict" and r.get("who") == "checker":
            rounds = _int(detail.get("round")) or 1
            if r.get("ended") == "pass":
                found.append((task_agent, "first_pass" if rounds == 1 else "passed_later"))
            elif r.get("ended") == "reject":
                found.append((task_agent, "all_rounds" if rounds >= MAX_REVIEW_ROUNDS else "sent_back"))
        elif kind == "run_end":
            agent = str(r.get("who", ""))
            found.append((agent, "run"))
            if r.get("ended") != 0:
                found.append((agent, "failed_run"))
        elif kind == "task" and r.get("ended") == "needs_person":
            found.append((task_agent, "to_person"))
        elif kind == "approval":
            ended = r.get("ended")
            replaced = detail.get("agent_decision") and str(detail.get("approval_id", "")) in overruled
            if replaced:
                pass  # the owner's later answer counts for the maker, not the replaced agent answer
            elif ended in ("approved", "denied", "withdrawn"):
                found.append((task_agent, f"approval_{ended}"))
            elif ended == "refused" and detail.get("stage") == "filing":
                found.append((task_agent, "approval_refused"))
            if isinstance(detail.get("overrules"), str):  # an owner overruled an approver agent (design 17)
                found.append((detail["overrules"], "approval_overruled"))
        elif kind == "tool_failure":
            agent = str(r.get("who", ""))
            sig = (agent, failures.vendored().signature(str(detail.get("tool", "")), detail.get("input")))
            if sig in seen_calls:
                found.append((agent, "repeated_failed_call"))
            seen_calls.add(sig)
        elif kind == "job_failure":
            found.append((owners.get(str(detail.get("job", "")), ""), "failed_job"))
        elif kind == "note" and detail.get("layer") == "correction" and detail.get("again"):
            found.append((str(detail.get("agent", "")), "corrected_again"))
        if day < since_day:
            continue
        for agent, event in found:
            if agent in roster:
                days[day][agent][event] += 1
    return days
