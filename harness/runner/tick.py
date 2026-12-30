"""The runner tick: a normal job in the company scheduler.

Each tick takes every waiting task (no run limit in the first build: later-phase item a lives here) and
starts each run as its own detached process, then exits. `wait=True` runs them one by one in this process.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from harness import proofs, records
from harness.board import db
from harness.board import tasks as board
from harness.company.table import load
from harness.leads import flow as leads
from harness.runner import run

BIN_ACH = Path(__file__).resolve().parents[2] / "bin" / "ach"


def claim(company_root: Path) -> list[tuple[str, bool]]:
    """Take every open task for a roster agent and every task waiting for review. Returns (id, checker).
    A lead agent's task waiting for its parts, and a part waiting for its lead's answer, are not taken.

    Hand-off tasks (`project:<folder>`) are never taken: they are not run by an agent here.
    """
    company = load(company_root)
    conn = db.connect(company.root)
    claimed = []
    try:
        leads.wake(conn, company)  # a lead task whose parts are ready goes back to its lead
        for task in board.list_tasks(conn, states=("open",)):
            if task["lead_step"] in ("waiting", "question"):  # waits for its parts, or for its lead's answer
                continue
            if task["agent"] in company.agents and board.take(conn, task["id"], from_state="open", to_state="taken"):
                claimed.append((task["id"], False))
        for task in board.list_tasks(conn, states=("review",)):
            if board.take(conn, task["id"], from_state="review", to_state="reviewing"):
                claimed.append((task["id"], True))
    except Exception:
        release(company_root, claimed, "claim stopped part way")
        raise
    finally:
        conn.close()
    return claimed


def release(company_root: Path, claimed: list[tuple[str, bool]], reason: str) -> None:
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


def check_handoffs(company_root: Path) -> list[tuple[str, str]]:
    """Hand-off tasks (plan section 6, rule 5): no run, only the `handoff-done` check. A pass closes the task;
    otherwise it goes back to open untouched."""
    company = load(company_root)
    conn = db.connect(company.root)
    results = []
    try:
        for task in board.list_tasks(conn, states=("open",)):
            if not task["agent"].startswith("project:"):
                continue
            if not board.take(conn, task["id"], from_state="open", to_state="taken"):
                continue
            check = task["check_name"] or "handoff-done"
            try:
                ctx = proofs.CheckContext(company=company.root, task=task, run_dir=company.state, result={})
                verdict = proofs.run_check(check, ctx)
                if verdict == proofs.PASS:
                    records.write(company.root, "check", who="runner", what=f"check {check}", task_id=task["id"],
                                  ended=verdict)
                    board.set_state(conn, company.root, task["id"], "done", f"check {check} passed", who="runner",
                                    expected=("taken",))
            except Exception as exc:  # noqa: BLE001 (a broken check must not leave the task taken)
                verdict = f"error: {type(exc).__name__}: {exc}"
                board.set_state(conn, company.root, task["id"], "needs_person", f"runner error: {verdict}"[:500],
                                who="runner", expected=("taken",))
            finally:
                # Not passed: back to open with no record (a hand-off waits many ticks; each would add a line).
                board.take(conn, task["id"], from_state="taken", to_state="open")
            results.append((task["id"], verdict))
    finally:
        conn.close()
    return results


def tick(company_root: Path, *, wait: bool = False) -> list:
    try:
        check_handoffs(company_root)
    except Exception as exc:  # noqa: BLE001 (a broken hand-off must not stop every run)
        records.write(Path(company_root), "note", who="runner", what=f"hand-off checks stopped: {exc}"[:300],
                      detail={"layer": "runner"})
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
            release(company_root, [(task_id, checker)], reason)
            outcomes.append(run.RunOutcome(task_id, "", -1, 0.0, "needs_person", f"runner error: {reason}"))
    return outcomes
