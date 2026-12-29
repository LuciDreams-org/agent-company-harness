"""`ach runner ...` commands: tick and run."""

from __future__ import annotations

import argparse

from harness.cli import add_company_arg, company_of
from harness.runner import run, tick


def cmd_tick(args: argparse.Namespace) -> int:
    outcomes = tick.tick(company_of(args), wait=args.wait)
    for outcome in outcomes:
        if isinstance(outcome, run.RunOutcome):
            print(f"{outcome.task_id}  {outcome.state}  {outcome.reason}")
        else:
            print(f"{outcome}  started")
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    outcome = run.run_task(company_of(args), args.task_id, checker=args.checker)
    print(f"{outcome.task_id}  {outcome.state}  {outcome.reason}")
    return 0


def register(subparsers: argparse._SubParsersAction) -> None:
    runner = subparsers.add_parser("runner", help="the task runner")
    sub = runner.add_subparsers(dest="runner_command", required=True)

    t = sub.add_parser("tick", help="take waiting tasks and start their runs")
    t.add_argument("--wait", action="store_true", help="run them one by one in this process")
    add_company_arg(t)
    t.set_defaults(func=cmd_tick)

    r = sub.add_parser("run", help="run one taken task")
    r.add_argument("task_id")
    r.add_argument("--checker", action="store_true", help="run the checker on a task taken for review")
    add_company_arg(r)
    r.set_defaults(func=cmd_run)
