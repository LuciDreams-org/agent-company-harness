"""`ach page`: write the owner page, `state/page/index.html`. No model; it changes nothing on the board."""

from __future__ import annotations

import argparse

from harness.cli import add_company_arg, company_of
from harness.company.table import load
from harness.page import build


def cmd_page(args: argparse.Namespace) -> int:
    company = load(company_of(args))
    path = build.write(company)
    print(f"owner page written: {path.relative_to(company.root).as_posix()} (open it in a browser; it loads nothing "
          "from outside)")
    return 0


def register(subparsers: argparse._SubParsersAction) -> None:
    p = subparsers.add_parser("page", help="write the owner page under state/page/ from the board and the records")
    add_company_arg(p)
    p.set_defaults(func=cmd_page)
