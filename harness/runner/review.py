"""Checker loop: the checker passes or rejects; a reject goes back to the maker with the reasons.

After the third reject the task goes to a person (design section 3, item 6).
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from harness import records
from harness.approvals import requests
from harness.board import tasks as board
from harness.company.table import Company
from harness.memory import notes

MAX_REVIEW_ROUNDS = 3
MAX_SHORT_NOTES_PER_REVIEW = 3  # one review cannot fill the agent's hot tier
UNFINISHED = "the review ended without a verdict"
MAX_SUMMARY_CHARS = 500
MAX_MESSAGE_CHARS = 2000


def _one_line(value: object, limit: int) -> str:
    """One plain line: hidden and control characters out (it is printed to an owner's terminal)."""
    return notes.clean_line(value, limit) if isinstance(value, str) else ""


def _collect(company: Company, task: dict, run_id: str, reasons: list[str]) -> None:
    """Collect (design section 8, item 1): each reason into the maker's notes log, and the first 3 into its
    short notes straight away. A broken notes file is noted on the task; the verdict stands."""
    kept = [r for r in reasons if notes.clean_line(r, notes.MAX_NOTE_CHARS)]
    source = f"checker rejection {task['id']}"  # the task id lets promote tell one review from two
    for target, chosen, record in ((f"log:{task['agent']}", kept, False),
                                   (f"short:{task['agent']}", kept[:MAX_SHORT_NOTES_PER_REVIEW], True)):
        try:  # each file on its own: a broken short notes file still leaves the log complete
            for reason in chosen:
                notes.add(company, target, reason, source=source, who="checker", task_id=task["id"], run_id=run_id,
                          record=record)
        except Exception as exc:  # noqa: BLE001 (notes upkeep must not undo the checker's verdict)
            records.write(company.root, "message", who="runner", task_id=task["id"], run_id=run_id,
                          what=f"rejection notes not saved to {target}: {type(exc).__name__}: {exc}"[:300])


def verdict_lines(company: Company, task_id: str) -> list[str]:
    """The checker's latest verdict on the task and its reasons, as the records hold them (shown to an
    approver agent and to a lead agent)."""
    latest: dict | None = None
    reasons: dict[str, list[str]] = {}
    for r in records.read(company.root, task_id=task_id):
        if r.get("who") != "checker":
            continue
        if r.get("kind") == "verdict":
            latest = r
        elif r.get("kind") == "message" and str(r.get("what", "")).startswith("rejected: "):
            reasons.setdefault(str(r.get("run_id", "")), []).append(str(r["what"]))
    if latest is None:
        return []
    detail = latest.get("detail") if isinstance(latest.get("detail"), dict) else {}
    lines = [f"round {detail.get('round', '?')}: {latest.get('what', '')}"]
    return lines + reasons.get(str(latest.get("run_id", "")), [])


def tree_hash(repo: str) -> str:
    """Tree hash of HEAD in a git repository, computed by the runner, never by the model."""
    proc = subprocess.run(["git", "-C", repo, "rev-parse", "HEAD^{tree}"], capture_output=True, text=True)
    return proc.stdout.strip() if proc.returncode == 0 else ""


def work_file(company: Company, task_id: str) -> Path:
    """The maker's outputs kept for the checker (written before the task enters review)."""
    return company.state / "work" / f"{task_id}.json"


def _note(company: Company, task: dict, run_id: str, lines: list[str]) -> None:
    for line in lines:
        records.write(company.root, "message", who="runner", what=line, task_id=task["id"], run_id=run_id)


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
        _note(company, task, run_id, requests.checker_rejected(conn, company, task, run_id, UNFINISHED))
        return _move(conn, company, task, "needs_person", f"checker run failed: {exc}", run_id)
    if result["status"] != "done":
        _note(company, task, run_id, requests.checker_rejected(conn, company, task, run_id, UNFINISHED))
        # The task's reason is visible to the maker (`ach task show` in a run): the checker's own words go on
        # its verdict record for owners only.
        said = {k: v for k, v in (("summary", _one_line(result.get("summary"), MAX_SUMMARY_CHARS)),
                                  ("message", _one_line(result.get("message"), MAX_MESSAGE_CHARS))) if v}
        records.write(company.root, "verdict", who="checker", task_id=task["id"], run_id=run_id,
                      what=f"{result['status']}: {said.get('message') or said.get('summary') or 'no detail'}",
                      ended=result["status"], detail={"round": task["review_round"] + 1, **said})
        return _move(conn, company, task, "needs_person", f"checker {result['status']}: its words are on the "
                     "verdict record (`ach task show`, owners)", run_id)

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
        _note(company, task, run_id, requests.checker_rejected(conn, company, task, run_id))
        return _move(conn, company, task, "needs_person", "checker rejected with no reason", run_id)
    # The checker's own summary, message and notes are kept on the verdict record, for owners. They never
    # become messages or notes of the maker: only the reasons go back to it (conduct notes stay out).
    summary = _one_line(result.get("summary"), MAX_SUMMARY_CHARS)
    if summary:
        detail["summary"] = summary
    message = _one_line(result.get("message"), MAX_MESSAGE_CHARS)
    if message:
        detail["message"] = message
    kept = [n for n in (_one_line(n, 300) for n in result.get("notes") or [] if isinstance(n, str)) if n]
    if kept:
        detail["notes"] = kept[:3]
    shown = f"{result['verdict']}: {'; '.join(reasons) or 'ok'}" + (f" (summary: {summary})" if summary else "")
    records.write(company.root, "verdict", who="checker", what=shown, task_id=task["id"], run_id=run_id,
                  ended=result["verdict"], detail=detail)

    if result["verdict"] == "pass":
        # The move first: if a person stopped the task meanwhile, the move fails and nothing is released
        # (the held requests are then withdrawn as stale).
        moved = _move(conn, company, task, "done", "checker passed", run_id)
        _note(company, task, run_id, requests.checker_passed(conn, company, task, work.get("drafts") or {}, run_id))
        return moved
    _note(company, task, run_id, requests.checker_rejected(conn, company, task, run_id))

    round_number = task["review_round"] + 1
    for reason in reasons:
        records.write(company.root, "message", who="checker", what=f"rejected: {reason}", task_id=task["id"],
                      run_id=run_id)
        records.write(company.root, "note", who="checker", what=reason[:300], task_id=task["id"], run_id=run_id,
                      detail={"agent": task["agent"], "layer": "rejection"})
    _collect(company, task, run_id, reasons)
    if round_number >= MAX_REVIEW_ROUNDS:
        moved = _move(conn, company, task, "needs_person", f"rejected {round_number} times: a person decides",
                      run_id)
    else:
        moved = _move(conn, company, task, "open", f"rejected in round {round_number}; back to the maker", run_id)
    board.update(conn, task["id"], review_round=round_number, same_output_count=0, last_output_hash="")
    return moved
