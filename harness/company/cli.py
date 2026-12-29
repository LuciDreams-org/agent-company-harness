"""`ach company check`."""

from __future__ import annotations

import argparse
import sys

from harness.cli import add_company_arg, company_of
from harness.company.check import check


def cmd_check(args: argparse.Namespace) -> int:
    problems = check(company_of(args), runs_dir=not args.skip_runs_dir)
    for line in problems:
        print(line, file=sys.stderr)
    if problems:
        print(f"ach: company check found {len(problems)} problems", file=sys.stderr)
        return 1
    print("company check: clean")
    return 0


def register(subparsers: argparse._SubParsersAction) -> None:
    company = subparsers.add_parser("company", help="the company table")
    sub = company.add_subparsers(dest="company_command", required=True)
    chk = sub.add_parser("check", help="check the table, homes, scheduler file and runs folder")
    chk.add_argument("--skip-runs-dir", action="store_true",
                     help="skip the runs folder check (the example inside this repository)")
    add_company_arg(chk)
    chk.set_defaults(func=cmd_check)
