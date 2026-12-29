"""`ach jobs failures`: read the scheduler's crash log and give each failure to the job's owner.

Crash log (`[company].crash_log`, default `state/crash.jsonl`): one JSON object per line, written by the
scheduler when a job fails: `{"job": "<name>", "ts": "<ISO time>", "exit": <code>, "output": "<last lines>"}`.

Each run reads only the lines added since the last run (the byte offset is kept in
`state/job-failures.json`; a log that got shorter was rotated and is read from the start).

1. A job with `monitor_only = true`: no task, one `job_failure` record (the daily report lists it).
2. An agent owner: a task of kind `job-failure`. At most one open task per job: a job that fails again
   while its task is open adds a message to that task instead.
3. A `project:<folder>` owner: a hand-off task for that project, closed by the `handoff-done` check.
A line that is not valid, or names a job not in the scheduler file, is kept as a `job_failure` record so
nothing is lost silently.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from harness import records
from harness.board import actions, db
from harness.board import tasks as board
from harness.company.check import JOB_FAILURE_KIND, load_jobs
from harness.company.table import Company

OFFSET_FILE = "job-failures.json"
OUTPUT_CHARS = 2000


def _offset_path(company: Company) -> Path:
    return company.state / OFFSET_FILE


def _read_new_lines(company: Company) -> tuple[list[str], int]:
    """New whole lines and the offset after them. The offset is saved only after they are handled."""
    log = company.crash_log
    if not log.is_file():
        return [], 0
    state = _offset_path(company)
    offset, head = 0, ""
    if state.is_file():
        try:
            saved = json.loads(state.read_text(encoding="utf-8"))
            offset, head = int(saved.get("offset", 0)), str(saved.get("head", ""))
        except (ValueError, AttributeError, TypeError):
            offset = 0
    data = log.read_bytes()
    if offset > len(data) or (head and _head(data) != head):
        offset = 0  # rotated: shorter, or a different first line
    end = data.rfind(b"\n", offset) + 1  # a line still being written waits for the next run
    if end <= offset:
        return [], offset
    return data[offset:end].decode("utf-8", errors="replace").splitlines(), end


def _head(data: bytes) -> str:
    """A fingerprint of the log's first line, to notice a rotated log that already grew past the offset."""
    return hashlib.sha256(data[: data.find(b"\n") + 1]).hexdigest()


def _save_offset(company: Company, end: int) -> None:
    state = _offset_path(company)
    state.parent.mkdir(parents=True, exist_ok=True)
    tmp = state.with_suffix(".tmp")
    head = _head(company.crash_log.read_bytes()) if company.crash_log.is_file() else ""
    tmp.write_text(json.dumps({"offset": end, "head": head}) + "\n", encoding="utf-8")
    tmp.replace(state)


def _body(job: dict, failure: dict) -> str:
    output = str(failure.get("output", ""))[-OUTPUT_CHARS:]
    return "\n".join([
        f"Job `{job['name']}` failed at {failure.get('ts', '?')} with exit code {failure.get('exit', '?')}.",
        f"What it does: {job.get('desc', '?')}",
        f"Command: {job.get('cmd', '?')}",
        f"autofix: {job.get('autofix', 'off')}",
        "Last output lines:",
        "```",
        output,
        "```",
    ])


def process(company: Company) -> list[str]:
    jobs = {j.get("name"): j for j in load_jobs(company) if isinstance(j, dict)}
    lines, end = _read_new_lines(company)
    outcome: list[str] = []
    if not lines:
        if end:
            _save_offset(company, end)
        return outcome
    conn = db.connect(company.root)
    try:
        for raw in lines:
            if not raw.strip():
                continue
            try:
                outcome.append(_one(conn, company, jobs, raw))
            except Exception as exc:  # noqa: BLE001 (one bad line must not stop the others or replay them)
                records.write(company.root, "job_failure", who="job:unknown",
                              what=f"crash log line not handled: {type(exc).__name__}: {exc}"[:300],
                              detail={"line": raw[:500]})
                outcome.append("line not handled, kept as a record")
        # Every line was handled (or kept as a record), so none is read twice.
        _save_offset(company, end)
    finally:
        conn.close()
    return outcome


def _one(conn, company: Company, jobs: dict, raw: str) -> str:
    try:
        failure = json.loads(raw)
    except ValueError:
        failure = None
    name = failure.get("job") if isinstance(failure, dict) else None
    if not isinstance(name, str) or not name:
        records.write(company.root, "job_failure", who="job:unknown", what="crash log line not readable",
                      detail={"line": raw[:500]})
        return "unreadable line kept as a record"
    job = jobs.get(name)
    who = f"job:{name}"
    if job is None:
        records.write(company.root, "job_failure", who=who, what=f"{name} failed; not in the scheduler file",
                      detail={"failure": {**failure, "output": str(failure.get("output", ""))[-OUTPUT_CHARS:]}})
        return f"{name}: unknown job, record only"
    detail = {"job": name, "exit": failure.get("exit"), "at": failure.get("ts"),
              "monitor_only": bool(job.get("monitor_only", False))}
    if detail["monitor_only"]:
        records.write(company.root, "job_failure", who=who, what=f"{name} failed (monitor only)", detail=detail)
        return f"{name}: monitor only, no task"
    existing = board.open_task_for_job(conn, name)
    if existing:
        records.write(company.root, "message", who=who, task_id=existing["id"],
                      what=f"failed again at {failure.get('ts', '?')} (exit {failure.get('exit', '?')})")
        records.write(company.root, "job_failure", who=who, what=f"{name} failed again",
                      task_id=existing["id"], detail=detail)
        return f"{name}: failed again, message on {existing['id']}"
    owner = job["owner"]
    kind = "" if owner.startswith("project:") else JOB_FAILURE_KIND
    try:
        task = actions.add(conn, company, who=who, agent=owner, title=f"Job {name} failed",
                           source="job-failure", body=_body(job, failure), kind=kind, priority=1, job_name=name)
    except board.DuplicateJobTask:  # another run added it a moment ago
        return f"{name}: task already open"
    records.write(company.root, "job_failure", who=who, what=f"{name} failed", task_id=task["id"], detail=detail)
    return f"{name}: task {task['id']} for {owner}"
