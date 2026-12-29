"""`ach plan daily`: the daily plan script (design section 11). It calls no model.

| # | Step | What it does |
|---|---|---|
| 1 | Failed jobs | Reads the crash log and adds a task for each failed job, for the job's owner (`ach jobs failures`, the same code). |
| 2 | Due dates | Every task that is not closed and has a due date: overdue gets priority 1; due within 1 day gets at most 2 (plan section 6, rule 1). Other tasks keep their priority. |
| 3 | Bad due dates | A due value that is not a date is listed, never guessed. |

A due value is `YYYY-MM-DD` (the end of that day, UTC) or an ISO time such as `2026-05-04T09:00:00Z`. The plan
leaves one `plan` record with what it did. Running it twice in a day changes nothing the second time.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta

from harness import records
from harness.board import db
from harness.board import tasks as board
from harness.company.table import Company
from harness.jobs import failures

WHO = "job:daily-plan"
SOON = timedelta(days=1)


def due_time(value: str) -> datetime | None:
    """The moment a due value names, in UTC, or None when it is not a date."""
    text = value.strip()
    try:
        if len(text) == 10:
            day = datetime.strptime(text, "%Y-%m-%d").replace(tzinfo=UTC)
            return day + timedelta(days=1) - timedelta(seconds=1)  # due at the end of that day
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}T.+", text):  # only the two documented forms
            return None
        moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except (ValueError, OverflowError):  # 9999-12-31 has no end of day in range: not a usable date
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def wanted_priority(priority: int, due: datetime, now: datetime) -> int:
    if due < now:
        return 1
    if due - now <= SOON:
        return min(priority, 2)
    return priority


def run(company: Company, *, now: datetime | None = None) -> list[str]:
    """Run the plan. Returns one line per thing it did."""
    now = now or datetime.now(UTC)
    lines = [f"failed job: {line}" for line in failures.process(company)]
    changed: list[dict] = []
    conn = db.connect(company.root)
    try:
        open_states = tuple(s for s in board.STATES if s not in board.CLOSED_STATES)
        for task in board.list_tasks(conn, states=open_states):
            if not task["due"]:
                continue
            due = due_time(str(task["due"]))
            if due is None:
                lines.append(f"due not a date: {task['id']} has due {str(task['due'])[:40]!r}; left as it is")
                continue
            new = wanted_priority(task["priority"], due, now)
            if new != task["priority"]:
                board.update(conn, task["id"], priority=new, touch=False)  # a stuck run stays stuck
                why = "overdue" if due < now else "due within 1 day"
                records.write(company.root, "task", who=WHO, what=f"priority {task['priority']} to {new}: {why}",
                              task_id=task["id"], ended=task["state"], detail={"priority": new, "due": task["due"]})
                changed.append({"task": task["id"], "from": task["priority"], "to": new})
                lines.append(f"priority: {task['id']} {task['priority']} to {new} ({why})")
    finally:
        conn.close()
    records.write(company.root, "plan", who=WHO, what=f"daily plan: {len(lines)} lines",
                  detail={"lines": lines[:100], "priority_changes": changed[:100]})
    return lines or ["nothing to plan today"]
