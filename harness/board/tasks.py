"""Task rows: add, read, take, change state. Every task change also leaves a record."""

from __future__ import annotations

import secrets
import sqlite3
from pathlib import Path

from harness import records

STATES = ("open", "taken", "review", "reviewing", "done", "needs_person", "set_aside", "stopped")
SOURCES = ("command", "chat", "plan", "job-failure", "checker", "agent", "run-now")
CLOSED_STATES = ("done", "stopped")
# Fields a caller may change with update(). State changes go through set_state().
UPDATABLE = frozenset({
    "title", "body", "agent", "kind", "priority", "due", "check_name", "needs_review", "review_round",
    "fail_count", "same_output_count", "last_output_hash", "brief_score", "lead_step", "lead_round",
})


class TaskError(ValueError):
    """A task request that cannot be done."""


class DuplicateJobTask(TaskError):
    """An open task for this failing job already exists."""


class StateConflict(TaskError):
    """The task is no longer in the state the caller expected: someone else moved it."""


def new_id(prefix: str) -> str:
    return f"{prefix}-{secrets.token_hex(5)}"


def add(conn: sqlite3.Connection, company: Path, *, title: str, agent: str, source: str, created_by: str,
        body: str = "", kind: str = "", priority: int = 2, due: str | None = None, check_name: str = "",
        needs_review: bool = False, job_name: str | None = None, parent_id: str | None = None,
        project: str = "") -> dict:
    if not title.strip():
        raise TaskError("a task needs a title")
    if not agent.strip():
        raise TaskError("a task needs an agent")
    if source not in SOURCES:
        raise TaskError(f"unknown source: {source}")
    if priority not in (1, 2, 3):
        raise TaskError("priority must be 1, 2 or 3")
    task_id = new_id("t")
    ts = records.now_iso()
    try:
        conn.execute(
            "INSERT INTO tasks (id, title, body, agent, kind, source, created_by, priority, due, check_name, "
            "needs_review, job_name, parent_id, created_at, updated_at, project) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (task_id, title.strip(), body, agent.strip(), kind, source, created_by, priority, due, check_name,
             1 if needs_review else 0, job_name, parent_id, ts, ts, project),
        )
    except sqlite3.IntegrityError as exc:
        if job_name and ("job_name" in str(exc) or "tasks_one_open_per_job" in str(exc)):
            raise DuplicateJobTask(f"open task already exists for job {job_name}") from exc
        raise
    records.write(company, "task", who=created_by, what=f"added: {title.strip()}", task_id=task_id,
                  ended="open", detail={"agent": agent, "source": source})
    return get(conn, task_id)


def get(conn: sqlite3.Connection, task_id: str) -> dict:
    row = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
    if row is None:
        raise TaskError(f"no such task: {task_id}")
    return dict(row)


def open_task_for_job(conn: sqlite3.Connection, job_name: str) -> dict | None:
    row = conn.execute(
        "SELECT * FROM tasks WHERE job_name = ? AND state NOT IN ('done', 'stopped')", (job_name,)
    ).fetchone()
    return dict(row) if row else None


def list_tasks(conn: sqlite3.Connection, *, states: tuple[str, ...] | None = None,
               agent: str | None = None) -> list[dict]:
    sql = "SELECT * FROM tasks"
    clauses, params = [], []
    if states:
        clauses.append("state IN (" + ", ".join("?" for _ in states) + ")")
        params.extend(states)
    if agent:
        clauses.append("agent = ?")
        params.append(agent)
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    sql += " ORDER BY priority, created_at, id"
    return [dict(r) for r in conn.execute(sql, params).fetchall()]


def take(conn: sqlite3.Connection, task_id: str, *, from_state: str, to_state: str) -> bool:
    """Move a task from one state to the next in one statement. True only for the one caller that won."""
    row = conn.execute(
        "UPDATE tasks SET state = ?, updated_at = ? WHERE id = ? AND state = ? RETURNING id",
        (to_state, records.now_iso(), task_id, from_state),
    ).fetchone()
    return row is not None


def set_state(conn: sqlite3.Connection, company: Path, task_id: str, state: str, reason: str, *, who: str,
              expected: tuple[str, ...], run_id: str = "") -> dict:
    """Move a task from one of the `expected` states. Fails if someone else moved it first.

    Only two callers may set done (plan section 6, rule 8): the runner after a passed check or checker,
    and an owner on a needs_person task.
    """
    if state not in STATES:
        raise TaskError(f"unknown state: {state}")
    if not expected or any(s not in STATES for s in expected):
        raise TaskError(f"bad expected states: {expected}")
    runner_done = who == "runner" and set(expected) <= {"taken", "reviewing"}
    if state == "done" and not (runner_done or (who.startswith("owner:") and expected == ("needs_person",))):
        raise TaskError("only a passed check, the checker or an owner on a needs_person task can set done")
    marks = ", ".join("?" for _ in expected)
    row = conn.execute(
        f"UPDATE tasks SET state = ?, state_reason = ?, updated_at = ? WHERE id = ? AND state IN ({marks}) "
        "RETURNING id",
        (state, reason, records.now_iso(), task_id, *expected),
    ).fetchone()
    if row is None:
        current = get(conn, task_id)["state"]  # raises TaskError for an unknown id
        raise StateConflict(f"task {task_id} is {current}, not {' or '.join(expected)}")
    records.write(company, "task", who=who, what=f"state {state}: {reason}", task_id=task_id, run_id=run_id,
                  ended=state)
    return get(conn, task_id)


def update(conn: sqlite3.Connection, task_id: str, *, touch: bool = True, **fields: object) -> dict:
    """Change fields. `touch=False` keeps `updated_at`: the daily plan's priority change must not reset the
    clock that tells the report a run is stuck."""
    bad = set(fields) - UPDATABLE
    if bad:
        raise TaskError(f"fields cannot be changed this way: {sorted(bad)}")
    if fields:
        names = sorted(fields)
        assignments = ", ".join(f"{name} = ?" for name in names)
        values = [fields[name] for name in names]
        if touch:
            assignments += ", updated_at = ?"
            values.append(records.now_iso())
        conn.execute(f"UPDATE tasks SET {assignments} WHERE id = ?", [*values, task_id])
    return get(conn, task_id)


def last_closed(conn: sqlite3.Connection, agent: str, limit: int = 3) -> list[dict]:
    rows = conn.execute(
        "SELECT * FROM tasks WHERE agent = ? AND state = 'done' ORDER BY updated_at DESC, id DESC",
        (agent,),
    ).fetchmany(limit)
    return [dict(r) for r in rows]
