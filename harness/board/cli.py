"""`ach task ...` commands: add, list, show."""

from __future__ import annotations

import argparse
import json

from harness import records
from harness.board import db
from harness.board import tasks as board
from harness.cli import add_company_arg, company_of
from harness.company.table import load


def needs_review_for(company, agent_name: str, kind: str, explicit: bool | None) -> bool:
    """docs/BUILD-PLAN.md section 5.2. A publishing kind always needs the checker, unless it is the
    company's auto-publish kind. Otherwise the agent's default applies, and an explicit choice wins."""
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


def check_task_fields(company, agent_name: str, kind: str, check: str) -> None:
    """A mistyped kind or check must not quietly skip the checker or swap in a weaker proof."""
    agent = company.agents.get(agent_name)
    if agent is None:
        if not agent_name.startswith("project:"):
            raise board.TaskError(f"no such agent: {agent_name}")
        return
    if agent.kinds and agent.kind(kind) is None:
        names = ", ".join(k.name for k in agent.kinds)
        raise board.TaskError(f"{agent_name} needs --kind, one of: {names}")
    if check and check not in agent.checks:
        raise board.TaskError(f"check {check} is not one of {agent_name}'s checks: {', '.join(agent.checks)}")


def cmd_add(args: argparse.Namespace) -> int:
    root = company_of(args)
    company = load(root)
    check_task_fields(company, args.agent, args.kind, args.check)
    explicit = True if args.review else (False if args.no_review else None)
    conn = db.connect(root)
    try:
        task = board.add(conn, root, title=args.title, agent=args.agent, source=args.source, created_by=args.as_,
                         body=args.body, kind=args.kind, priority=args.priority, due=args.due,
                         check_name=args.check, needs_review=needs_review_for(company, args.agent, args.kind, explicit))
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


def cmd_show(args: argparse.Namespace) -> int:
    root = company_of(args)
    conn = db.connect(root)
    try:
        task = board.get(conn, args.task_id)
    finally:
        conn.close()
    print(json.dumps(task, indent=2))
    for record in records.read(root, task_id=args.task_id, kind="message"):
        print(f"{record['ts']}  {record['who']}: {record['what']}")
    return 0


def register(subparsers: argparse._SubParsersAction) -> None:
    task = subparsers.add_parser("task", help="the task board")
    sub = task.add_subparsers(dest="task_command", required=True)

    add = sub.add_parser("add", help="add a task")
    add.add_argument("--agent", required=True)
    add.add_argument("--title", required=True)
    add.add_argument("--body", default="")
    add.add_argument("--kind", default="")
    add.add_argument("--priority", type=int, default=2, choices=(1, 2, 3))
    add.add_argument("--due", default=None)
    add.add_argument("--check", default="", help="proof check to use instead of the agent's default")
    review = add.add_mutually_exclusive_group()
    review.add_argument("--review", action="store_true", help="the checker must review this task")
    review.add_argument("--no-review", action="store_true", help="no checker review (refused for publishing kinds)")
    add.add_argument("--source", default="command", choices=board.SOURCES)
    add.add_argument("--as", dest="as_", default="owner:unknown", help="who adds it")
    add_company_arg(add)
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
