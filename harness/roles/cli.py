"""`ach roles check [--final]`, `ach roles proposals [--days N] [--list]`, `ach roles accept <id>`,
`ach roles drop <id>`."""

from __future__ import annotations

import argparse
import sys

from harness.board import actions
from harness.cli import add_company_arg, company_of
from harness.company.table import CompanyError, load
from harness.model import ModelError
from harness.roles import feedback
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


def cmd_proposals(args: argparse.Namespace) -> int:
    company = load(company_of(args))
    try:
        if args.list:
            waiting = feedback.proposals(company)
            for p in waiting:
                print(f"{p['id']}  {p['agent']}: {p['old']!r} to {p['new']!r} ({p.get('why', '')})")
            if not waiting:
                print("no role changes waiting")
            return 0
        if args.days < 1:
            print("ach roles proposals needs --days of at least 1", file=sys.stderr)
            return 2
        for line in feedback.propose(company, days=args.days):
            print(line)
    except (feedback.RoleChangeError, ModelError, CompanyError) as exc:
        print(f"ach roles: {exc}", file=sys.stderr)
        return 1
    return 0


def cmd_decide(args: argparse.Namespace) -> int:
    company = load(company_of(args))
    who = actions.default_who(company, args.as_)
    try:
        if args.roles_command == "accept":
            version = feedback.accept(company, args.id, who=who)
            print(f"{args.id} accepted: {version}; generated files written again")
        else:
            feedback.drop(company, args.id, who=who)
            print(f"{args.id} dropped")
    except (feedback.RoleChangeError, CompanyError) as exc:
        print(f"ach roles: {exc}", file=sys.stderr)
        return 1
    return 0


def register(subparsers: argparse._SubParsersAction) -> None:
    roles = subparsers.add_parser("roles", help="role files")
    sub = roles.add_subparsers(dest="roles_command", required=True)
    chk = sub.add_parser("check", help="check role file format and review logs")
    chk.add_argument("--final", action="store_true", help="also need 3 rounds and a dry run of the current file")
    add_company_arg(chk)
    chk.set_defaults(func=cmd_check)
    prop = sub.add_parser("proposals", help="count rejected and failed work, then propose role file changes")
    prop.add_argument("--days", type=int, default=7)
    prop.add_argument("--list", action="store_true", help="list the changes waiting for an owner")
    add_company_arg(prop)
    prop.set_defaults(func=cmd_proposals)
    for name, text in (("accept", "make a proposed change (owner only)"), ("drop", "drop a proposed change")):
        p = sub.add_parser(name, help=text)
        p.add_argument("id")
        p.add_argument("--as", dest="as_", default=None)
        add_company_arg(p)
        p.set_defaults(func=cmd_decide)
