"""Checker loop: the checker passes or rejects; a reject goes back to the maker with the reasons.

After the third reject the task goes to a person (design section 3, item 6).
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from harness import records
from harness.board import tasks as board
from harness.company.table import Company

MAX_REVIEW_ROUNDS = 3


def tree_hash(repo: str) -> str:
    """Tree hash of HEAD in a git repository, computed by the runner, never by the model."""
    proc = subprocess.run(["git", "-C", repo, "rev-parse", "HEAD^{tree}"], capture_output=True, text=True)
    return proc.stdout.strip() if proc.returncode == 0 else ""


def work_file(company: Company, task_id: str) -> Path:
    """The maker's outputs kept for the checker (written before the task enters review)."""
    return company.state / "work" / f"{task_id}.json"


def _move(conn, company: Company, task: dict, state: str, reason: str, run_id: str) -> tuple[str, str]:
    board.set_state(conn, company.root, task["id"], state, reason, who="runner", expected=("reviewing",),
                    run_id=run_id)
    return state, reason


def finish_checker(conn, company: Company, task: dict, run_id: str, run_dir: Path,
                   exit_code: int) -> tuple[str, str]:
    from harness.runner.run import ResultError, read_result

    try:
        if exit_code != 0:
            raise ResultError(f"exit code {exit_code}")
        result = read_result(run_dir, checker=True)
    except ResultError as exc:
        return _move(conn, company, task, "needs_person", f"checker run failed: {exc}", run_id)
    if result["status"] != "done":
        detail = result.get("message") or result.get("summary") or "no detail"
        return _move(conn, company, task, "needs_person", f"checker {result['status']}: {detail}", run_id)

    path = work_file(company, task["id"])
    work = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    detail = {"round": task["review_round"] + 1}
    if isinstance(work.get("repo"), str) and work["repo"]:
        detail["repo"] = work["repo"]
        maker_tree, now = work.get("tree", ""), tree_hash(work["repo"])
        if maker_tree and maker_tree == now:  # the tree the checker was shown, unchanged during the review
            detail["tree"] = maker_tree
        else:  # no tree: the push gate then has nothing to match and refuses
            records.write(company.root, "message", who="runner", task_id=task["id"], run_id=run_id,
                          what="the repository changed during the review (or has no commit): the push gate will "
                               "refuse it")
    reasons = [str(r).strip() for r in result.get("reasons", []) if str(r).strip()]
    if result["verdict"] == "reject" and not reasons:
        return _move(conn, company, task, "needs_person", "checker rejected with no reason", run_id)
    records.write(company.root, "verdict", who="checker", what=f"{result['verdict']}: {'; '.join(reasons) or 'ok'}",
                  task_id=task["id"], run_id=run_id, ended=result["verdict"], detail=detail)

    if result["verdict"] == "pass":
        return _move(conn, company, task, "done", "checker passed", run_id)

    round_number = task["review_round"] + 1
    for reason in reasons:
        records.write(company.root, "message", who="checker", what=f"rejected: {reason}", task_id=task["id"],
                      run_id=run_id)
        records.write(company.root, "note", who="checker", what=reason[:300], task_id=task["id"], run_id=run_id,
                      detail={"agent": task["agent"], "layer": "rejection"})
    if round_number >= MAX_REVIEW_ROUNDS:
        moved = _move(conn, company, task, "needs_person", f"rejected {round_number} times: a person decides",
                      run_id)
    else:
        moved = _move(conn, company, task, "open", f"rejected in round {round_number}; back to the maker", run_id)
    board.update(conn, task["id"], review_round=round_number, same_output_count=0, last_output_hash="")
    return moved
