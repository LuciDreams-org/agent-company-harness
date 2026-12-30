"""`ach task ...` commands: add, list, show, message, move, stop, run-now."""

from __future__ import annotations

import argparse
import json
import os

from harness import records
from harness.board import actions, db, reach
from harness.board import tasks as board
from harness.cli import add_company_arg, company_of
from harness.company.table import load


def _review_choice(args: argparse.Namespace) -> bool | None:
    return True if args.review else (False if args.no_review else None)


def cmd_add(args: argparse.Namespace) -> int:
    if not (args.agent and args.title):
        raise board.TaskError("task add needs --agent and --title")
    company = load(company_of(args))
    conn = db.connect(company.root)
    try:
        task = actions.add(conn, company, who=actions.default_who(company, args.as_), agent=args.agent,
                           title=args.title, source=args.source, body=args.body, kind=args.kind,
                           priority=args.priority, due=args.due, check=args.check, review=_review_choice(args),
                           project=args.project)
    finally:
        conn.close()
    print(task["id"])
    return 0


def cmd_list(args: argparse.Namespace) -> int:
    conn = db.connect(company_of(args))
    try:
        rows = board.list_tasks(conn, states=tuple(args.state) if args.state else None, agent=args.agent)
    finally:
        conn.close()
    for row in rows:
        print(f"{row['id']}  {row['state']:<12} p{row['priority']}  {row['agent']:<16} {row['title']}")
    return 0


def show_text(root, task_id: str) -> str:
    conn = db.connect(root)
    try:
        task = board.get(conn, task_id)
    finally:
        conn.close()
    lines = [json.dumps(task, indent=2)]
    if task.get("brief_score") is not None:
        lines.append(f"brief score {task['brief_score']}/5 (worked out by rule, not judged; information only)")
    for record in records.read(root, task_id=task_id, kind="message"):
        lines.append(f"{record['ts']}  {record['who']}: {record['what']}")
    if not os.environ.get("ACH_RUN_ID"):  # the checker's verdicts with its summary, for owners; never in a run
        for record in records.read(root, task_id=task_id, kind="verdict"):
            lines.append(f"{record['ts']}  verdict {record['what']}")
    return "\n".join(lines)


def cmd_show(args: argparse.Namespace) -> int:
    print(show_text(company_of(args), args.task_id))
    return 0


def cmd_message(args: argparse.Namespace) -> int:
    company = load(company_of(args))
    conn = db.connect(company.root)
    try:
        task = actions.message(conn, company, args.task_id, who=actions.default_who(company, args.as_),
                               text=args.text)
    finally:
        conn.close()
    print(f"{task['id']}  {task['state']}")
    return 0


def cmd_move(args: argparse.Namespace) -> int:
    company = load(company_of(args))
    conn = db.connect(company.root)
    try:
        task = actions.move(conn, company, args.task_id, who=actions.default_who(company, args.as_),
                            agent=args.agent, kind=args.kind, priority=args.priority, due=args.due,
                            reopen=args.reopen, done=args.done)
    finally:
        conn.close()
    print(f"{task['id']}  {task['state']}  {task['agent']}  p{task['priority']}")
    return 0


def cmd_stop(args: argparse.Namespace) -> int:
    company = load(company_of(args))
    conn = db.connect(company.root)
    try:
        task = actions.stop(conn, company, args.task_id, who=actions.default_who(company, args.as_),
                            reason=args.reason)
    finally:
        conn.close()
    print(f"{task['id']}  {task['state']}")
    return 0


def cmd_run_now(args: argparse.Namespace) -> int:
    from harness.runner import run_now  # the runner drives the task; the board only names it

    company = load(company_of(args))
    who = actions.default_who(company, args.as_)
    if args.task:
        task_id = args.task
    else:
        if not (args.agent and args.title):
            raise board.TaskError("run-now needs --task, or --agent and --title")
        if args.agent not in company.agents:
            raise board.TaskError(f"run-now runs roster agents only, not {args.agent}")
        reach.require_direct(company, who, {"id": "(new)", "agent": args.agent}, "run")
        conn = db.connect(company.root)
        try:
            task_id = actions.add(conn, company, who=who, agent=args.agent, title=args.title, source="run-now",
                                  body=args.body, kind=args.kind, check=args.check,
                                  review=_review_choice(args))["id"]
        finally:
            conn.close()
    run_now.run_now(company.root, task_id, who=who)
    print(show_text(company.root, task_id))
    return 0


def _as(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--as", dest="as_", default=None,
                        help="who acts: owner:<name>, lead:<name>, an agent or job:<name> (default: first owner)")
    add_company_arg(parser)


def _task_fields(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--agent")
    parser.add_argument("--title")
    parser.add_argument("--body", default="")
    parser.add_argument("--kind", default="")
    parser.add_argument("--check", default="", help="proof check to use instead of the agent's default")
    review = parser.add_mutually_exclusive_group()
    review.add_argument("--review", action="store_true", help="the checker must review this task")
    review.add_argument("--no-review", action="store_true", help="no checker review (refused for publishing kinds)")


def register(subparsers: argparse._SubParsersAction) -> None:
    task = subparsers.add_parser("task", help="the task board")
    sub = task.add_subparsers(dest="task_command", required=True)

    add = sub.add_parser("add", help="add a task")
    _task_fields(add)
    add.add_argument("--priority", type=int, default=2, choices=(1, 2, 3))
    add.add_argument("--due", default=None)
    add.add_argument("--source", default="command", choices=board.SOURCES)
    add.add_argument("--project", default="", help="the work copy the run starts in (agents with work_copies)")
    _as(add)
    add.set_defaults(func=cmd_add)

    lst = sub.add_parser("list", help="list tasks")
    lst.add_argument("--state", action="append", choices=board.STATES)
    lst.add_argument("--agent")
    add_company_arg(lst)
    lst.set_defaults(func=cmd_list)

    show = sub.add_parser("show", help="show one task and its messages")
    show.add_argument("task_id")
    add_company_arg(show)
    show.set_defaults(func=cmd_show)

    msg = sub.add_parser("message", help="add a message; from the lead or an owner it reopens a waiting task")
    msg.add_argument("task_id")
    msg.add_argument("--text", required=True)
    _as(msg)
    msg.set_defaults(func=cmd_message)

    move = sub.add_parser("move", help="change agent, kind, priority or due, reopen, or confirm done")
    move.add_argument("task_id")
    move.add_argument("--agent")
    move.add_argument("--kind")
    move.add_argument("--priority", type=int, choices=(1, 2, 3))
    move.add_argument("--due", help="a date, or an empty value to clear it")
    what = move.add_mutually_exclusive_group()
    what.add_argument("--reopen", action="store_true", help="reopen a needs_person, set_aside or stopped task")
    what.add_argument("--done", action="store_true", help="an owner confirms a needs_person task as done")
    _as(move)
    move.set_defaults(func=cmd_move)

    stop = sub.add_parser("stop", help="stop a task")
    stop.add_argument("task_id")
    stop.add_argument("--reason", default="")
    _as(stop)
    stop.set_defaults(func=cmd_stop)

    now = sub.add_parser("run-now", help="run a task now, through its checks and checker rounds")
    now.add_argument("--task", help="an existing task id instead of a new task")
    _task_fields(now)
    _as(now)
    now.set_defaults(func=cmd_run_now)
