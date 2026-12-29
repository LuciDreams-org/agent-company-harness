"""Run-now (plan section 6, rule 10): run one task in this process, through its check and checker rounds,
until it leaves open, taken, review and reviewing. The board's own limits end the loop (2 fails, 2 runs
with the same output, 3 checker rounds); MAX_RUNS is only a guard against a loop the rules did not foresee.
"""

from __future__ import annotations

from pathlib import Path

from harness.board import db, reach
from harness.board import tasks as board
from harness.company.table import load
from harness.runner import run, tick

MAX_RUNS = 12
WAITING = ("open", "review")


def run_now(company_root: Path, task_id: str, *, who: str) -> dict:
    company = load(company_root)
    conn = db.connect(company.root)
    try:
        task = board.get(conn, task_id)
        reach.require_direct(company, who, task, "run")
        if task["agent"] not in company.agents:
            raise board.TaskError(f"task {task_id} is for {task['agent']}, which runs outside this company")
        for _ in range(MAX_RUNS):
            task = board.get(conn, task_id)
            if task["state"] == "open" and board.take(conn, task_id, from_state="open", to_state="taken"):
                checker = False
            elif task["state"] == "review" and board.take(conn, task_id, from_state="review", to_state="reviewing"):
                checker = True
            else:
                break
            try:
                run.run_task(company.root, task_id, checker=checker)
            except BaseException:  # an interrupt must not leave the task taken for good
                tick.release(company.root, [(task_id, checker)], "run-now stopped")
                raise
        task = board.get(conn, task_id)
        if task["state"] in ("taken", "reviewing"):
            raise board.TaskError(f"task {task_id} is {task['state']}: another run holds it")
        if task["state"] in WAITING:
            raise board.TaskError(f"task {task_id} still {task['state']} after {MAX_RUNS} runs")
        return task
    finally:
        conn.close()
