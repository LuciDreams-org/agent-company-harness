"""Board actions a person or the chat router takes: add, message, move, stop (plan section 6, rules 7 to 9)."""

from __future__ import annotations

import os

from harness import records
from harness.board import reach, running
from harness.board import tasks as board
from harness.company.check import JOB_FAILURE_KIND
from harness.company.table import NAME_RE, Company
from harness.projects import copies
from harness.scores import brief as scores_brief

HANDOFF_CHECK = "handoff-done"
RUNNING = ("taken", "reviewing")  # a run holds the task: only an owner may stop it
REOPENABLE = ("needs_person", "set_aside", "stopped")
COUNTERS_RESET = {"fail_count": 0, "same_output_count": 0, "last_output_hash": "", "review_round": 0}


def needs_review_for(company: Company, agent_name: str, kind: str, explicit: bool | None) -> bool:
    """Plan section 5.2. A publishing kind always needs the checker, unless it is the company's
    auto-publish kind. Otherwise the agent's default applies, and an explicit choice wins."""
    agent = company.agents.get(agent_name)
    if agent is None:
        return bool(explicit)
    if kind and kind == company.auto_publish_kind:
        return bool(explicit)
    found = agent.kind(kind) if kind else None
    if found and found.publishes:
        if explicit is False:
            raise board.TaskError(f"kind {kind} publishes: the checker must review it")
        return True
    return agent.needs_review if explicit is None else explicit


def check_task_fields(company: Company, agent_name: str, kind: str, check: str) -> None:
    """A mistyped kind or check must not quietly skip the checker or swap in a weaker proof."""
    agent = company.agents.get(agent_name)
    if agent is None:
        if not agent_name.startswith("project:") or not NAME_RE.fullmatch(agent_name[8:]):
            raise board.TaskError(f"no such agent: {agent_name}")
        if check not in ("", HANDOFF_CHECK) or kind:
            raise board.TaskError(f"a hand-off to {agent_name} takes no kind and only the {HANDOFF_CHECK} check")
        return
    if agent.kinds and agent.kind(kind) is None:
        names = ", ".join(k.name for k in agent.kinds)
        raise board.TaskError(f"{agent_name} needs --kind, one of: {names}")
    if check and check not in agent.checks:
        raise board.TaskError(f"check {check} is not one of {agent_name}'s checks: {', '.join(agent.checks)}")


def add(conn, company: Company, *, who: str, agent: str, title: str, source: str, body: str = "", kind: str = "",
        priority: int = 2, due: str | None = None, check: str = "", review: bool | None = None,
        job_name: str | None = None, parent_id: str | None = None, project: str = "") -> dict:
    """Anyone with a known identity may add a task for any agent (a lead included, design 6.7). `project`
    names one work copy of an agent with `work_copies` (design section 20); it is checked again at run start."""
    reach.check_identity(company, who)
    check_task_fields(company, agent, kind, check)
    if project:
        try:
            copies.check_name(company, agent, project)
        except copies.ProjectError as exc:
            raise board.TaskError(str(exc)) from exc
    if agent.startswith("project:"):
        check = HANDOFF_CHECK
    return board.add(conn, company.root, title=title, agent=agent, source=source, created_by=who, body=body,
                     kind=kind, priority=priority, due=due, check_name=check,
                     needs_review=needs_review_for(company, agent, kind, review), job_name=job_name,
                     parent_id=parent_id, project=project)


def message(conn, company: Company, task_id: str, *, who: str, text: str) -> dict:
    """Add a message to a task. From the agent's lead or an owner, it reopens a needs_person or set_aside
    task with fresh counters."""
    reach.check_identity(company, who)
    if not text.strip():
        raise board.TaskError("a message needs text")
    task = board.get(conn, task_id)
    if who.startswith("lead:"):  # a lead messages only its own agents' tasks (an owner any task)
        reach.require_direct(company, who, task, "message")
    records.write(company.root, "message", who=who, what=text.strip(), task_id=task_id)
    if reach.may_reopen_by_message(company, who, task):
        task = board.set_state(conn, company.root, task_id, "open", f"reopened by a message from {who}", who=who,
                               expected=(task["state"],))
        task = board.update(conn, task_id, **COUNTERS_RESET)
    return task


def move(conn, company: Company, task_id: str, *, who: str, agent: str | None = None, kind: str | None = None,
         priority: int | None = None, due: str | None = None, reopen: bool = False, done: bool = False) -> dict:
    task = board.get(conn, task_id)
    reach.require_direct(company, who, task, "move")
    if task["state"] in RUNNING:
        raise board.TaskError(f"task {task_id} is {task['state']}: wait for its run to end")
    if done:
        # Only an owner may set done, and only on a needs_person task (a person confirms it).
        if not reach.is_owner(company, who):
            raise reach.ReachError("only an owner may confirm a task as done")
        return board.set_state(conn, company.root, task_id, "done", f"confirmed done by {who}", who=who,
                               expected=("needs_person",))
    fields: dict[str, object] = {}
    if agent is not None or kind is not None:
        new_agent = agent if agent is not None else task["agent"]
        new_kind = kind if kind is not None else task["kind"]
        check_task_fields(company, new_agent, new_kind, task["check_name"])
        if not reach.is_owner(company, who) and not reach.may_direct(company, who, {**task, "agent": new_agent}):
            raise reach.ReachError(f"{who} may not give work to {new_agent}")
        fields.update(agent=new_agent, kind=new_kind,
                      needs_review=1 if needs_review_for(company, new_agent, new_kind, None) or task["needs_review"]
                      else 0)
    if priority is not None:
        if priority not in (1, 2, 3):
            raise board.TaskError("priority must be 1, 2 or 3")
        fields["priority"] = priority
    if due is not None:
        fields["due"] = due or None
    if fields:
        task = board.update(conn, task_id, **fields)
        records.write(company.root, "task", who=who, what=f"moved: {sorted(fields)}", task_id=task_id,
                      ended=task["state"], detail={k: v for k, v in fields.items()})
    if reopen:
        if task["state"] not in REOPENABLE:
            raise board.TaskError(f"task {task_id} is {task['state']}; only {', '.join(REOPENABLE)} reopen")
        task = board.set_state(conn, company.root, task_id, "open", f"reopened by {who}", who=who,
                               expected=(task["state"],))
        task = board.update(conn, task_id, **COUNTERS_RESET)
    return task


def stop(conn, company: Company, task_id: str, *, who: str, reason: str = "") -> dict:
    task = board.get(conn, task_id)
    reach.require_direct(company, who, task, "stop")
    if task["state"] in RUNNING:
        return stop_running(conn, company, task, who=who, reason=reason)
    if task["state"] in board.CLOSED_STATES:
        raise board.TaskError(f"task {task_id} is already {task['state']}")
    return board.set_state(conn, company.root, task_id, "stopped", reason or f"stopped by {who}", who=who,
                           expected=(task["state"],))


def stop_running(conn, company: Company, task: dict, *, who: str, reason: str = "") -> dict:
    """An owner stops a task a run holds (docs/DECISIONS.md, decision 11): the task is set aside for a person first, so the
    run's own end changes nothing; then the run's process group is ended, and an end record says who stopped
    it. Leads and agents are refused, and so is any command inside an agent run."""
    if os.environ.get("ACH_RUN_ID"):
        raise reach.ReachError("stopping a running task is refused inside an agent run")
    if not reach.is_owner(company, who):
        raise reach.ReachError(f"only an owner may stop a task while a run holds it, not {who}")
    holder = running.read(company.root, task["id"])
    why = reason or f"stopped by {who} while running: a person decides what next"
    task = board.set_state(conn, company.root, task["id"], "set_aside", why, who=who, expected=(task["state"],))
    how = running.end_group(holder["pid"]) if holder else "no process found"
    records.write(company.root, "run_end", who=who, what=f"run stopped by {who}: {how}", task_id=task["id"],
                  run_id=str(holder.get("run_id", "")), ended="stopped by owner",
                  detail={"stopped_by": who, "how": how, "agent": holder.get("agent", "")})
    return task


MAX_CHAIN = 3  # a task filed by a run, filed by a run, ... stops here


def _depth(conn, task: dict) -> int:
    """How many tasks in this chain, this one included, were filed by runs (0 for a task a person or job added)."""
    depth, current = 0, task
    while current is not None and current.get("source") in ("agent", "checker") and depth < MAX_CHAIN:
        depth += 1
        current = board.get(conn, current["parent_id"]) if current.get("parent_id") else None
    return depth


def file_new_tasks(conn, company: Company, parent: dict, who: str, new_tasks: list) -> list[str]:
    """New tasks named in a run result. Each bad one is refused with a message on the parent task."""
    source = "checker" if who == "checker" else "agent"
    lines = []
    for item in new_tasks:
        try:
            if not isinstance(item, dict):
                raise board.TaskError("each new task must be an object")
            fields = {k: item.get(k, "") for k in ("agent", "title", "body", "kind")}
            if not all(isinstance(v, str) for v in fields.values()):
                raise board.TaskError("agent, title, body and kind must be text")
            if fields["agent"] not in company.agents or fields["agent"] == "checker":
                raise board.TaskError(f"a run may file tasks only for roster agents other than the checker, "
                                      f"not {fields['agent'] or '(none)'}")
            if fields["kind"] == JOB_FAILURE_KIND:
                raise board.TaskError(f"kind {JOB_FAILURE_KIND} is made only by the failed-jobs script")
            if _depth(conn, parent) >= MAX_CHAIN:
                raise board.TaskError(f"tasks filed by runs may go only {MAX_CHAIN} deep")
            twin = conn.execute(
                "SELECT id FROM tasks WHERE parent_id = ? AND agent = ? AND title = ?",
                (parent["id"], fields["agent"], fields["title"].strip()),
            ).fetchone()
            if twin:
                raise board.TaskError(f"already filed as {twin['id']}")
            task = add(conn, company, who=who, source=source, parent_id=parent["id"], **fields)
            found = scores_brief.record(company.root, f"{fields['title']}\n{fields['body']}", who="runner",
                                        task_id=task["id"], kind="task", by=who, to=task["agent"])
            board.update(conn, task["id"], touch=False, brief_score=found["score"])
            lines.append(f"new task {task['id']} for {task['agent']}: {task['title']}")
        except board.TaskError as exc:
            lines.append(f"new task refused: {exc}")
    for line in lines:
        records.write(company.root, "message", who="runner", what=line, task_id=parent["id"])
    return lines


def default_who(company: Company, who: str | None) -> str:
    return reach.check_identity(company, who) if who else reach.default_identity(company)
