"""`ach facts extract <file> [--out <file>]`: outside text to plain facts, by a model call with no tools."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from harness.cli import add_company_arg, company_of
from harness.company.table import load
from harness.facts import extract
from harness.model import ModelError


def cmd_extract(args: argparse.Namespace) -> int:
    company = load(company_of(args))
    who = os.environ.get("ACH_AGENT", "") or "owner session"
    try:
        target, facts = extract.extract(company, Path(args.file), out=Path(args.out) if args.out else None, who=who)
    except (extract.FactsError, ModelError) as exc:
        print(f"ach facts: {exc}", file=sys.stderr)
        return 1
    print(f"{len(facts)} facts written to {target}")
    return 0


def register(subparsers: argparse._SubParsersAction) -> None:
    facts = subparsers.add_parser("facts", help="outside text to plain facts")
    sub = facts.add_subparsers(dest="facts_command", required=True)
    e = sub.add_parser("extract", help="read an outside text with a step that has no tools; write its facts")
    e.add_argument("file")
    e.add_argument("--out", default="", help="the facts file (default: <file>.facts.md)")
    add_company_arg(e)
    e.set_defaults(func=cmd_extract)
