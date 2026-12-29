"""`ach roles check [--final]`."""

from __future__ import annotations

import argparse
import sys

from harness.cli import add_company_arg, company_of
from harness.roles.check import check


def cmd_check(args: argparse.Namespace) -> int:
    problems = check(company_of(args), final=args.final)
    for line in problems:
        print(line, file=sys.stderr)
    if problems:
        print(f"ach: roles check found {len(problems)} problems", file=sys.stderr)
        return 1
    print("roles check: clean")
    return 0


def register(subparsers: argparse._SubParsersAction) -> None:
    roles = subparsers.add_parser("roles", help="role files")
    sub = roles.add_subparsers(dest="roles_command", required=True)
    chk = sub.add_parser("check", help="check role file format and review logs")
    chk.add_argument("--final", action="store_true", help="also need 3 rounds and a dry run of the current file")
    add_company_arg(chk)
    chk.set_defaults(func=cmd_check)
