"""Records: one plain JSON lines format for every step and handoff.

Format: docs/RECORDS.md. Files: <company>/state/records/<YYYY-MM-DD>.jsonl.
Each record is written with one append call, so parallel runs never mix lines.
"""

from __future__ import annotations

import json
import os
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

KINDS = frozenset({
    "task", "message", "run_end", "check", "verdict", "approval", "skill_use",
    "skill_update", "note", "chat_route", "routing", "tool_failure", "job_failure",
    "plan", "report", "role_change", "facts", "model_call", "score", "lead",
})
FIELDS = ("ts", "kind", "task_id", "run_id", "who", "what", "input_ref", "output_ref",
          "tools_used", "ended", "duration_s", "detail")


class RecordError(ValueError):
    """A record that does not fit the format."""


def now_iso() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def records_dir(company: Path) -> Path:
    return company / "state" / "records"


def write(company: Path, kind: str, *, who: str, what: str, task_id: str = "", run_id: str = "",
          input_ref: str = "", output_ref: str = "", tools_used: list[str] | None = None,
          ended: object = None, duration_s: float | None = None, detail: dict | None = None,
          ts: str | None = None) -> dict:
    if kind not in KINDS:
        raise RecordError(f"unknown record kind: {kind}")
    if not who or not what:
        raise RecordError("a record needs who and what")
    record = {
        "ts": ts or now_iso(), "kind": kind, "task_id": task_id, "run_id": run_id, "who": who,
        "what": what, "input_ref": input_ref, "output_ref": output_ref,
        "tools_used": list(tools_used or []), "ended": ended,
        "duration_s": None if duration_s is None else round(float(duration_s), 3),
        "detail": detail or {},
    }
    line = (json.dumps(record, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8")
    folder = records_dir(company)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{record['ts'][:10]}.jsonl"
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
    try:
        os.write(fd, line)
    finally:
        os.close(fd)
    return record


def lines_of(path: Path) -> list[str]:
    """The lines of a records file, split on "\\n" only. Records are written with `ensure_ascii=False`, so a
    text may hold U+2028 or U+0085; `str.splitlines` would split such a record in two and lose it."""
    return path.read_text(encoding="utf-8", errors="replace").split("\n")


def bad_lines(company: Path) -> int:
    """How many record lines cannot be read. The daily report shows this number."""
    folder = records_dir(company)
    count = 0
    for path in sorted(folder.glob("*.jsonl")) if folder.is_dir() else []:
        for line in lines_of(path):
            if not line.strip():
                continue
            try:
                ok = isinstance(json.loads(line), dict)
            except ValueError:
                ok = False
            count += 0 if ok else 1
    return count


def read(company: Path, *, task_id: str | None = None, kind: str | None = None,
         since: str | None = None) -> Iterator[dict]:
    """All records in time order, optionally filtered. `since` is an ISO date or time."""
    folder = records_dir(company)
    if not folder.is_dir():
        return
    for path in sorted(folder.glob("*.jsonl")):
        if since and path.stem < since[:10]:
            continue
        for line in lines_of(path):
            if not line.strip():
                continue
            try:
                record = json.loads(line)
            except ValueError:
                continue  # a torn line (crash, full disk) must not stop every later run; see bad_lines()
            if not isinstance(record, dict) or not isinstance(record.get("ts"), str):
                continue  # every record written here has a text time; one without it is not ours
            if task_id is not None and record.get("task_id") != task_id:
                continue
            if kind is not None and record.get("kind") != kind:
                continue
            if since and record.get("ts", "") < since:
                continue
            yield record
