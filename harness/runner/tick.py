"""The runner tick: a normal job in the company scheduler.

Each tick takes every waiting task (no run limit in the first build: later-phase item a lives here) and
starts each run as its own detached process, then exits. `wait=True` runs them one by one in this process.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from harness.board import db
from harness.board import tasks as board
from harness.company.table import load
from harness.runner import run

BIN_ACH = Path(__file__).resolve().parents[2] / "bin" / "ach"


def claim(company_root: Path) -> list[tuple[str, bool]]:
    """Take every open task for a roster agent and every task waiting for review. Returns (id, checker).

    Hand-off tasks (`project:<folder>`) are never taken: they are not run by an agent here.
    """
    company = load(company_root)
    conn = db.connect(company.root)
    claimed = []
    try:
        for task in board.list_tasks(conn, states=("open",)):
            if task["agent"] in company.agents and board.take(conn, task["id"], from_state="open", to_state="taken"):
                claimed.append((task["id"], False))
        for task in board.list_tasks(conn, states=("review",)):
            if board.take(conn, task["id"], from_state="review", to_state="reviewing"):
                claimed.append((task["id"], True))
    except Exception:
        _release(company_root, claimed, "claim stopped part way")
        raise
    finally:
        conn.close()
    return claimed


def _release(company_root: Path, claimed: list[tuple[str, bool]], reason: str) -> None:
    """Send taken tasks that will not run to a person, so none stays taken for good."""
    conn = db.connect(Path(company_root))
    try:
        for task_id, checker in claimed:
            try:
                board.set_state(conn, Path(company_root), task_id, "needs_person", f"runner error: {reason}",
                                who="runner", expected=("reviewing",) if checker else ("taken",))
            except board.StateConflict:
                pass  # already moved on
    finally:
        conn.close()


def _start(company_root: Path, task_id: str, checker: bool) -> None:
    args = [sys.executable, str(BIN_ACH), "runner", "run", task_id, "--company", str(company_root)]
    if checker:
        args.append("--checker")
    log = Path(company_root) / "state" / "runner.log"  # errors of detached runs land here
    with log.open("ab") as out:
        subprocess.Popen(args, start_new_session=True, stdin=subprocess.DEVNULL, stdout=out, stderr=out)


def tick(company_root: Path, *, wait: bool = False) -> list:
    claimed = claim(company_root)
    outcomes = []
    for task_id, checker in claimed:
        try:
            if wait:
                outcomes.append(run.run_task(company_root, task_id, checker=checker))
            else:
                _start(company_root, task_id, checker)
                outcomes.append(task_id)
        except Exception as exc:  # noqa: BLE001 (one bad start must not strand the other tasks)
            reason = f"{type(exc).__name__}: {exc}"
            _release(company_root, [(task_id, checker)], reason)
            outcomes.append(run.RunOutcome(task_id, "", -1, 0.0, "needs_person", f"runner error: {reason}"))
    return outcomes
