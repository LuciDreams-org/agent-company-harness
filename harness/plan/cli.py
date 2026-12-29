"""`ach plan daily`: failed jobs to tasks, then priorities from due dates. No model."""

from __future__ import annotations

import argparse

from harness.cli import add_company_arg, company_of
from harness.company.table import load
from harness.plan import daily


def cmd_daily(args: argparse.Namespace) -> int:
    for line in daily.run(load(company_of(args))):
        print(line)
    return 0


def register(subparsers: argparse._SubParsersAction) -> None:
    plan = subparsers.add_parser("plan", help="the daily plan script")
    sub = plan.add_subparsers(dest="plan_command", required=True)
    d = sub.add_parser("daily", help="add tasks for failed jobs and set priorities from due dates")
    add_company_arg(d)
    d.set_defaults(func=cmd_daily)
