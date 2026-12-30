"""How a lead agent's task moves (design section 18). The runner calls this module; no model is called here.

| # | Step | What happens |
|---|---|---|
| 1 | Delegate | The lead's first run on its task names `parts` (agent, title, body, kind), only for agents it leads, 1 to MAX_PARTS. They are filed under its task; the task waits (`lead_step` `waiting`): the tick does not take it. |
| 2 | Parts work | Each part runs as usual: its maker, its check, the checker when the kind needs it. A part's question goes to the lead first (`lead_step` `question`), not to a person; after MAX_QUESTIONS the next one goes to a person. |
| 3 | Wake | When no part is still being worked on and at least one part is done and not reviewed, asks a question, or every part not stopped is accepted, the lead's task is taken again (`wake`, once: a guarded update). A part a person must look at keeps the lead waiting; every part stopped sends the task to a person. A task with no part left that is not stopped is delegated again. |
| 4 | Review | The lead's run answers each part: `accept`, or `send_back` with notes (back to its maker; the third send back goes to a person), and each question: `answer` (the part runs again with it) or `send_on` (to a person). |
| 5 | Report | When every part is accepted (stopped parts do not count; if all were stopped a person decides), the lead's task is done and its `summary` goes to the owners in chat, as one result. |

A lead does none of the parts: it may not name itself, and it starts no helpers (refused in the table).
An approval request of a part waits for the lead to accept that part (`waiting_for_lead`).
"""

from __future__ import annotations

import json
from pathlib import Path

from harness import records
from harness.board import actions
from harness.board import tasks as board
from harness.company.table import Company
from harness.memory.notes import clean_line
from harness.proofs import load_adapter

MAX_PARTS = 5
MAX_SEND_BACKS = 3  # the same cap as the checker's rounds; at the third a person decides
MAX_QUESTIONS = 3  # questions a part may put to its lead; the next one goes to a person
MAX_FILE_CHARS = 4000  # of one output file, in the lead's prompt
MAX_FILES = 3
BUSY = ("open", "taken", "review", "reviewing")
WAITS_FOR_PERSON = ("needs_person", "set_aside")


class LeadError(ValueError):
    """A lead result that cannot be used: the run counts as failed."""


def is_lead(company: Company, agent: str) -> bool:
    return bool(company.agents.get(agent) and company.agents[agent].leads)


def lead_of_part(conn, company: Company, task: dict) -> str:
    """The lead agent when this task is a part: filed under a task of the lead agent that leads its agent."""
    lead = company.lead_of(task["agent"])
    if not lead or not task.get("parent_id"):
        return ""
    parent = conn.execute("SELECT agent FROM tasks WHERE id = ?", (task["parent_id"],)).fetchone()
    return lead if parent is not None and parent["agent"] == lead else ""


def waiting_for_lead(conn, company: Company, task_id: str) -> str:
    """The lead's name while a part is not accepted yet; empty when the task is no part, or accepted."""
    row = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
    if row is None:
        return ""
    task = dict(row)
    lead = lead_of_part(conn, company, task)
    return lead if lead and task["lead_step"] != "accepted" else ""


def parts(conn, task_id: str) -> list[dict]:
    return [dict(r) for r in conn.execute("SELECT * FROM tasks WHERE parent_id = ? ORDER BY created_at, id",
                                          (task_id,)).fetchall()]


def _tell(company: Company, text: str) -> None:
    try:
        spec = company.adapters.get("chat", "")
        if spec:
            load_adapter(spec, company.root).post(company.root, text)
    except Exception as exc:  # noqa: BLE001 (a notice only; the state change already happened)
        records.write(company.root, "lead", who="runner", what=f"chat notice failed: {exc}"[:300])


def _record(company: Company, lead: str, what: str, task_id: str, step: str, run_id: str = "", **detail) -> None:
    records.write(company.root, "lead", who=lead, what=clean_line(what, 300), task_id=task_id, run_id=run_id,
                  ended=step, detail={"step": step, **detail})


def live_parts(conn, task_id: str) -> list[dict]:
    """The parts that were not stopped. A lead task with none (never delegated, its delegation refused, or
    every part stopped and the task reopened by a person) is delegated again."""
    return [p for p in parts(conn, task_id) if p["state"] != "stopped"]


def _asks_lead(part: dict, lead: str) -> bool:
    """A question still waiting for the lead: the part is open and its reason is still the question (a person
    who reopened or moved the part replaced the reason)."""
    return (part["lead_step"] == "question" and part["state"] == "open"
            and part["state_reason"].startswith(f"question for lead {lead}: "))


def to_review(conn, task_id: str, lead: str = "") -> tuple[list[dict], list[dict]]:
    """(parts done and not reviewed, parts with a question for the lead)."""
    found = parts(conn, task_id)
    if not lead:
        row = conn.execute("SELECT agent FROM tasks WHERE id = ?", (task_id,)).fetchone()
        lead = row["agent"] if row is not None else ""
    return ([p for p in found if p["state"] == "done" and p["lead_step"] == ""],
            [p for p in found if _asks_lead(p, lead)])


def wake(conn, company: Company) -> list[str]:
    """Step 3: take each waiting lead task back to its lead when nothing of it is still being worked on."""
    lines = []
    for task in board.list_tasks(conn, states=("open",)):
        if task["lead_step"] != "waiting":
            continue
        lead = task["agent"]
        found = parts(conn, task["id"])
        busy = [p for p in found if p["state"] in BUSY and not _asks_lead(p, lead)]
        person = [p for p in found if p["state"] in WAITS_FOR_PERSON]
        if busy or person:
            continue
        done, questions = to_review(conn, task["id"], lead)
        live = [p for p in found if p["state"] != "stopped"]
        if not (done or questions or live):
            if found and _claim_wake(conn, task["id"]):  # every part was stopped
                board.set_state(conn, company.root, task["id"], "needs_person", "every part was stopped: a "
                                "person decides", who="runner", expected=("open",))
            continue
        # Parts to review, questions, or every live part accepted (a part stopped after the others were
        # accepted): the lead runs again, and reports when nothing is left to answer.
        if (done or questions or all(p["lead_step"] == "accepted" for p in live)) and _claim_wake(conn, task["id"]):
            lines.append(f"{task['id']}: back to lead {lead} ({len(done)} to review, {len(questions)} questions)")
    return lines


def _claim_wake(conn, task_id: str) -> bool:
    """Clear `waiting` once: a tick that read the task earlier must not clear a later `waiting`."""
    row = conn.execute("UPDATE tasks SET lead_step = '', updated_at = ? WHERE id = ? AND state = 'open' "
                       "AND lead_step = 'waiting' RETURNING id", (records.now_iso(), task_id)).fetchone()
    return row is not None


def _work_text(company: Company, part: dict) -> list[str]:
    """The part's output files (as its maker left them), quoted line by line for the lead."""
    path = company.state / "work" / f"{part['id']}.json"
    try:
        work = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ["(no saved output)"]
    lines = []
    folder = Path(str(work.get("run_dir") or "/nonexistent"))
    for name in (work.get("outputs") or [])[:MAX_FILES]:
        file = Path(str(name))
        if not file.resolve().is_relative_to(folder):  # a link out of the run folder is never shown
            lines += [f"file {file.name}:", "(outside the run folder: not shown)"]
            continue
        try:
            text = file.read_text(encoding="utf-8", errors="replace")[:MAX_FILE_CHARS] if file.is_file() \
                else "(missing)"
        except OSError:
            text = "(cannot be read)"
        lines += [f"file {file.name}:", *text.splitlines()]
    return lines or ["(no output files)"]


def review_view(conn, company: Company, task: dict) -> tuple[list[dict], list[dict]]:
    """What the lead's review run sees: each part to review with its output and the checker's verdict, and
    each question."""
    # Imported here: the runner imports this module.
    from harness.runner import review

    done, questions = to_review(conn, task["id"])
    shown = [{"id": p["id"], "agent": p["agent"], "title": p["title"], "goal": p["body"] or p["title"],
              "round": p["lead_round"] + 1, "output": _work_text(company, p),
              "verdict": review.verdict_lines(company, p["id"])} for p in done]
    asked = [{"id": p["id"], "agent": p["agent"], "title": p["title"],
              "question": p["state_reason"].removeprefix(f"question for lead {task['agent']}: ")} for p in questions]
    return shown, asked


def on_question(conn, company: Company, task: dict, run_id: str, detail: str) -> tuple[str, str] | None:
    """Step 2: a part's question goes to its lead first. None when the task is no part."""
    lead = lead_of_part(conn, company, task)
    if not lead:
        return None
    asked = sum(1 for r in records.read(company.root, kind="lead")
                if r.get("task_id") == task["id"] and (r.get("detail") or {}).get("step") == "asked")
    if asked >= MAX_QUESTIONS:  # the same cap as send backs: a part that keeps asking goes to a person
        return None
    reason = f"question for lead {lead}: {clean_line(detail, 400)}"
    board.set_state(conn, company.root, task["id"], "open", reason, who="runner", expected=("taken",), run_id=run_id)
    board.update(conn, task["id"], lead_step="question")
    _record(company, task["agent"], f"asked lead {lead}: {detail}", task["id"], "asked", run_id, to=lead)
    return "open", reason


def _list(result: dict, key: str) -> list[dict]:
    value = result.get(key, [])
    if not isinstance(value, list) or not all(isinstance(v, dict) for v in value):
        raise LeadError(f"{key} must be a list of objects")
    return value


def apply_result(conn, company: Company, task: dict, run_id: str, result: dict,
                 shown: frozenset[str] = frozenset()) -> tuple[str, str]:
    """Apply a lead run's result (status done) to its task: delegate when it has no live parts, else review.
    `shown`: the parts and questions the run's prompt listed (a part that finished during the run waits for
    the next review)."""
    lead = task["agent"]
    if not live_parts(conn, task["id"]):
        return _delegate(conn, company, task, run_id, result, lead)
    return _review(conn, company, task, run_id, result, lead, shown)


def _delegate(conn, company: Company, task: dict, run_id: str, result: dict, lead: str) -> tuple[str, str]:
    wanted = _list(result, "parts")
    if not 1 <= len(wanted) <= MAX_PARTS:
        raise LeadError(f"a lead's first run names 1 to {MAX_PARTS} parts in `parts`; it does none of them itself")
    led = company.agents[lead].leads
    for item in wanted:
        if item.get("agent") not in led:
            raise LeadError(f"a part may go only to an agent {lead} leads ({', '.join(led)}), "
                            f"not {item.get('agent') or '(none)'}")
    lines = actions.file_new_tasks(conn, company, task, lead, wanted)
    filed = [ln for ln in lines if ln.startswith("new task t-")]
    if len(filed) != len(wanted):
        # Nothing half done: the parts that were filed are stopped, and the round fails.
        for part in [p for p in live_parts(conn, task["id"]) if p["state"] == "open"]:
            board.set_state(conn, company.root, part["id"], "stopped", "its lead's delegation was refused",
                            who="runner", expected=("open",))
        raise LeadError(next(ln for ln in lines if not ln.startswith("new task t-")))
    reason = f"waiting for {len(filed)} parts"
    board.set_state(conn, company.root, task["id"], "open", reason, who="runner", expected=("taken",), run_id=run_id)
    board.update(conn, task["id"], lead_step="waiting")
    for line in filed:
        _record(company, lead, f"delegated: {line.removeprefix('new task ')}", task["id"], "delegated", run_id,
                part=line.split()[2].rstrip(":"))
    return "open", reason


def _review(conn, company: Company, task: dict, run_id: str, result: dict, lead: str,
            shown: frozenset[str] = frozenset()) -> tuple[str, str]:
    done, questions = to_review(conn, task["id"], lead)
    reviews, answers = _list(result, "reviews"), _list(result, "answers")
    # Only what the prompt listed needs an answer: a part that finished during the run waits for the next one.
    by_id = {p["id"]: p for p in done if not shown or p["id"] in shown}
    asked = {p["id"]: p for p in questions if not shown or p["id"] in shown}
    later = len(done) + len(questions) - len(by_id) - len(asked)
    for item in reviews:
        part = by_id.pop(str(item.get("task", "")), None)
        if part is None:
            continue  # not a part waiting for review: ignored (the record of the run shows it)
        notes = [clean_line(n, 300) for n in item.get("notes") or [] if isinstance(n, str) and clean_line(n, 300)]
        if item.get("decision") == "accept":
            board.update(conn, part["id"], lead_step="accepted")
            _record(company, lead, f"accepted {part['id']} ({part['agent']}): {part['title']}", task["id"],
                    "accepted", run_id, part=part["id"])
            _tell_accepted(conn, company, part, lead)
        elif item.get("decision") == "send_back" and notes:
            _send_back(conn, company, task, part, lead, notes, run_id)
        else:
            by_id[part["id"]] = part  # no usable decision: it stays for the next review
    for item in answers:
        part = asked.pop(str(item.get("task", "")), None)
        if part is None:
            continue
        answer, send_on = item.get("answer"), item.get("send_on")
        if isinstance(answer, str) and clean_line(answer, 1000):
            records.write(company.root, "message", who=lead, what=f"lead {lead} answered: {clean_line(answer, 1000)}",
                          task_id=part["id"], run_id=run_id)
            board.update(conn, part["id"], lead_step="")
            _record(company, lead, f"answered the question of {part['id']}", task["id"], "answered", run_id,
                    part=part["id"])
        elif isinstance(send_on, str) and clean_line(send_on, 300):
            try:
                board.set_state(conn, company.root, part["id"], "needs_person",
                                f"question sent on by lead {lead} ({clean_line(send_on, 200)}): "
                                f"{part['state_reason']}"[:500], who=lead, expected=("open",))
            except board.StateConflict:
                continue  # a person moved the part during the run: theirs now

            board.update(conn, part["id"], lead_step="")
            _record(company, lead, f"sent the question of {part['id']} on to a person", task["id"], "sent_on",
                    run_id, part=part["id"])
        else:
            asked[part["id"]] = part
    left = len(by_id) + len(asked)
    found = parts(conn, task["id"])
    live = [p for p in found if p["state"] != "stopped"]
    if not left and live and all(p["lead_step"] == "accepted" for p in live):
        summary = clean_line(result.get("summary") or "", 1000) or "(no summary)"
        board.set_state(conn, company.root, task["id"], "done", f"every part accepted by lead {lead}", who="runner",
                        expected=("taken",), run_id=run_id)
        _record(company, lead, f"reported: {summary}", task["id"], "reported", run_id)
        _tell(company, f"Lead {lead} finished task {task['id']} ({clean_line(task['title'], 80)}): {summary}")
        return "done", f"every part accepted by lead {lead}"
    if left:
        # A part with no usable answer stays: the lead is asked again on the next wake, at most as often as
        # it fails (a failed round counts like any run).
        raise LeadError(f"the review left {left} parts or questions without a usable answer")
    reason = "waiting for parts sent back or answered" + (f" ({later} finished during the review)" if later else "")
    board.set_state(conn, company.root, task["id"], "open", reason, who="runner", expected=("taken",), run_id=run_id)
    board.update(conn, task["id"], lead_step="waiting")
    return "open", reason


def _send_back(conn, company: Company, task: dict, part: dict, lead: str, notes: list[str], run_id: str) -> None:
    rounds = part["lead_round"] + 1
    for note in notes[:5]:
        records.write(company.root, "message", who=lead, what=f"sent back by lead {lead}: {note}",
                      task_id=part["id"], run_id=run_id)
    if rounds >= MAX_SEND_BACKS:
        board.set_state(conn, company.root, part["id"], "needs_person",
                        f"sent back {rounds} times by lead {lead}: a person decides", who=lead, expected=("done",))
    else:
        board.set_state(conn, company.root, part["id"], "open", f"sent back by lead {lead} (round {rounds})",
                        who=lead, expected=("done",))
    board.update(conn, part["id"], lead_round=rounds, review_round=0, same_output_count=0, last_output_hash="")
    # Its requests were for work the lead sent back: withdrawn, so none of it can be approved.
    # Imported here: requests loads this module lazily too.
    from harness.approvals import requests

    pending = [r["id"] for r in conn.execute("SELECT id FROM approvals WHERE task_id = ? AND state = 'pending'",
                                             (part["id"],)).fetchall()]
    requests.withdraw_filed(conn, company, part, pending, f"lead {lead} sent the part back")
    _record(company, lead, f"sent back {part['id']} ({part['agent']}): {'; '.join(notes)}", task["id"], "sent_back",
            run_id, part=part["id"], round=rounds)


def _tell_accepted(conn, company: Company, part: dict, lead: str) -> None:
    """Requests of the part waited for this accept: say they may now be answered."""
    rows = conn.execute("SELECT id FROM approvals WHERE task_id = ? AND state = 'pending'", (part["id"],)).fetchall()
    for row in rows:
        _tell(company, f"approval request {row['id']}: lead {lead} accepted its part; it may now be answered")
