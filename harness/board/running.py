"""Which process holds a task, so an owner can stop a running task (docs/DECISIONS.md, decision 11).

The runner writes `state/work/running/<task id>.json` (`pid`, `run_id`, `agent`) as soon as the agent process
starts, and removes it when the process ends. The agent process leads its own process group, so stopping
the group also ends what the agent started (tools, servers). Agents cannot read or edit `state/work/`.

There is no time limit and no automatic stop here: those stay in the later phase.
"""

from __future__ import annotations

import json
import os
import signal
import time
from pathlib import Path

GRACE_S = 5.0


def path(company_root: Path, task_id: str) -> Path:
    return Path(company_root) / "state" / "work" / "running" / f"{task_id}.json"


def mark(company_root: Path, task_id: str, *, pid: int, run_id: str, agent: str) -> None:
    target = path(company_root, task_id)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps({"pid": pid, "run_id": run_id, "agent": agent}), encoding="utf-8")


def clear(company_root: Path, task_id: str, run_id: str) -> None:
    target = path(company_root, task_id)
    if read(company_root, task_id).get("run_id") == run_id:
        target.unlink(missing_ok=True)


def read(company_root: Path, task_id: str) -> dict:
    target = path(company_root, task_id)
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) and isinstance(data.get("pid"), int) and data["pid"] > 1 else {}


def _alive(pgid: int) -> bool:
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def end_group(pgid: int, *, grace_s: float = GRACE_S) -> str:
    """Ask the process group to end, then force it. Returns how it ended: gone, ended or killed."""
    try:
        os.killpg(pgid, signal.SIGTERM)
    except ProcessLookupError:
        return "gone"
    deadline = time.monotonic() + grace_s
    while time.monotonic() < deadline:
        if not _alive(pgid):
            return "ended"
        time.sleep(0.1)
    try:
        os.killpg(pgid, signal.SIGKILL)
    except ProcessLookupError:
        return "ended"
    return "killed"
