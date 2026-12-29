"""`ach skills nightly|verify|curate|drafts|backups|restore`.

`nightly` adds the night's lessons and then runs the same-night check (the scheduler's nightly job).
`verify` runs the check alone. `restore <backup id>` puts a skill file back as it was; only an owner may.
Every command that writes is refused inside an agent run (the runner's `ACH_RUN_ID` marker).
"""

from __future__ import annotations

import argparse
import os
import sys

from harness.board import reach
from harness.cli import add_company_arg, company_of
from harness.company.table import CompanyError, load
from harness.memory.corrections import RUN_MARKER
from harness.model import ModelError
from harness.skills import curate, drafts, nightly, verify, writer


def cmd_skills(args: argparse.Namespace) -> int:
    company = load(company_of(args))
    try:
        if os.environ.get(RUN_MARKER):
            print("ach skills: refused inside an agent run", file=sys.stderr)
            return 1
        if args.action == "backups":
            for entry in writer.backups(company, args.target):
                print(f"{entry['id']}  {entry['skill']}/{entry['file']}  {entry['ts']}  {entry['why']}")
            return 0
        who = reach.check_identity(company, args.who or reach.default_identity(company))
        if args.action == "nightly":
            lines = nightly.run(company, args.date or None)
            lines += verify.run(company, args.date or None) if company.skill_loop else []
        elif args.action == "verify":
            lines = verify.run(company, args.date or None)
        elif args.action == "curate":
            lines = curate.run(company, days=args.days or 30)
        elif args.action == "drafts":
            lines = drafts.run(company, days=args.days or 30)
        elif args.action == "restore":
            if not args.target:
                print("ach skills restore needs a backup id (see `ach skills backups`)", file=sys.stderr)
                return 2
            if not reach.is_owner(company, who):
                print(f"ach skills: only an owner may restore a skill file, not {who}", file=sys.stderr)
                return 1
            lines = [f"restored {args.target} (undo with {writer.restore(company, args.target, who=who)})"]
        else:
            print(f"unknown skills action: {args.action}", file=sys.stderr)
            return 2
    except (writer.SkillWriteError, reach.ReachError, CompanyError, ModelError, OSError, ValueError) as exc:
        print(f"ach skills: {exc}", file=sys.stderr)
        return 1
    for line in lines:
        print(line)
    return 0


def register(subparsers: argparse._SubParsersAction) -> None:
    parser = subparsers.add_parser("skills", help="skill loop: nightly, verify, curate, drafts, backups, restore")
    parser.add_argument("action", choices=("nightly", "verify", "curate", "drafts", "backups", "restore"))
    parser.add_argument("target", nargs="?", default="", help="backups: a skill; restore: a backup id")
    parser.add_argument("--date", default="", help="nightly and verify: the UTC day, YYYY-MM-DD (default today)")
    parser.add_argument("--days", type=int, default=None, help="curate and drafts: look back N days (30)")
    parser.add_argument("--as", dest="who", default=None, help="owner:<name> or job:<name>")
    add_company_arg(parser)
    parser.set_defaults(func=cmd_skills)
