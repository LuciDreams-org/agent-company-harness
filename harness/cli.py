"""Entry point of `bin/ach`. Each part registers its own subcommands.

A part module exposes `register(subparsers)`; each subcommand sets `func(args) -> int`.
"""

from __future__ import annotations

import argparse
import importlib
import os
import sys
from pathlib import Path

# Part modules that provide commands. A module is added here when its part is built.
COMMAND_MODULES: list[str] = ["harness.board.cli", "harness.runner.cli", "harness.company.cli",
                               "harness.generator.cli", "harness.roles.cli", "harness.jobs.cli",
                               "harness.chat.cli", "harness.sitecheck.cli", "harness.approvals.cli",
                               "harness.memory.cli", "harness.skills.cli", "harness.plan.cli",
                               "harness.report.cli", "harness.facts.cli"]


class UsageError(ValueError):
    """A command line that cannot be run."""


def default_company() -> Path:
    """--company, else ACH_COMPANY_DIR, else the folder that holds an installed `harness/`."""
    if os.environ.get("ACH_COMPANY_DIR"):
        return Path(os.environ["ACH_COMPANY_DIR"])
    installed = Path(__file__).resolve().parents[1]  # <folder>/harness when installed by bin/ach-install
    if (installed.parent / "company.toml").is_file() and installed.name == "harness":
        return installed.parent
    raise UsageError("no company folder: pass --company or set ACH_COMPANY_DIR")


def add_company_arg(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--company", type=Path, default=None, help="company folder")


def company_of(args: argparse.Namespace) -> Path:
    return Path(args.company).resolve() if args.company else default_company().resolve()


def build_parser() -> tuple[argparse.ArgumentParser, set[str]]:
    parser = argparse.ArgumentParser(prog="ach", description="agent-company-harness command line")
    subparsers = parser.add_subparsers(dest="command")
    for name in COMMAND_MODULES:
        importlib.import_module(name).register(subparsers)
    return parser, set(subparsers.choices)


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    parser, known = build_parser()
    if argv and argv[0] in ("-h", "--help"):
        parser.print_help()
        return 0
    if not argv or argv[0] not in known:
        print(f"ach: unknown command: {argv[0] if argv else '(none)'}", file=sys.stderr)
        parser.print_usage(sys.stderr)
        return 2
    args = parser.parse_args(argv)
    if not hasattr(args, "func"):
        parser.parse_args([argv[0], "--help"])
        return 2
    try:
        return int(args.func(args) or 0)
    except (ValueError, OverflowError) as exc:  # every harness error class is a ValueError subclass; OverflowError: a day count too big for a date
        print(f"ach: {exc}", file=sys.stderr)
        return 1
