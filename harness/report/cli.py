"""`ach report daily`: build, save and post the daily owner report. No model."""

from __future__ import annotations

import argparse

from harness.cli import add_company_arg, company_of
from harness.company.table import load
from harness.report import daily


def cmd_daily(args: argparse.Namespace) -> int:
    lines, code = daily.run(load(company_of(args)), post=not args.no_post)
    for line in lines:
        print(line)
    return code


def register(subparsers: argparse._SubParsersAction) -> None:
    report = subparsers.add_parser("report", help="the daily owner report")
    sub = report.add_subparsers(dest="report_command", required=True)
    d = sub.add_parser("daily", help="build the report, save it under state/reports and post it")
    d.add_argument("--no-post", action="store_true", help="save the report only")
    add_company_arg(d)
    d.set_defaults(func=cmd_daily)
