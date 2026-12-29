"""`ach gen` writes the generated files; `ach gen --check` fails when the files on disk differ."""

from __future__ import annotations

import argparse
import sys

from harness.cli import add_company_arg, company_of
from harness.company.table import load
from harness.generator import build


def cmd_gen(args: argparse.Namespace) -> int:
    company = load(company_of(args))
    if args.check:
        problems = build.drift(company)
        for line in problems:
            print(line, file=sys.stderr)
        if problems:
            print("ach: generated files are out of date; run `ach gen`", file=sys.stderr)
            return 1
        print("generated files match the company table")
        return 0
    written = build.write(company)
    print(f"wrote {len(written)} generated files")
    return 0


def register(subparsers: argparse._SubParsersAction) -> None:
    gen = subparsers.add_parser("gen", help="generate agent files from the company table")
    gen.add_argument("--check", action="store_true", help="only compare; fail if the files on disk differ")
    add_company_arg(gen)
    gen.set_defaults(func=cmd_gen)
