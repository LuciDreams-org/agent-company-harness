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
                               "harness.report.cli", "harness.facts.cli", "harness.cost.cli",
                               "harness.scores.cli", "harness.page.cli"]


class UsageError(ValueError):
    """A command line that cannot be run."""


# Inside an agent run (the runner's ACH_RUN_ID marker) only `facts extract` and `task show <its own task>`
# work; bin/run/ach, the one `ach` on a run's PATH, allows the same two. Everything else (approvals, the
# runner, the push gate, chat, reports, notes, skills, the board, generating) is for the owners and the
# scheduler. The commands that change things also refuse inside a run on their own. Like every limit, this
# stops mistakes and casual attempts, not an agent that drops the marker on purpose (docs/GO-LIVE.md
# section 5).
RUN_HELP = ("inside a run only these work: `ach facts extract <file> [--out <file>]`, `ach task show` (your own "
            "task) and `ach sitecheck <URL or file in your folder> --out <folder in your folder>`")


def _in_run_folder(value: str) -> bool:
    path = Path(value)
    return bool(value) and not value.startswith("-") and not path.is_absolute() and ".." not in path.parts


def run_command(argv: list[str], own_task: str) -> list[str] | None:
    """The command line an agent run may use, in its exact shape, or None. No other option can be slipped
    in (an argparse abbreviation such as `--comp` or `--a` included). Paths stay inside the run folder."""
    head, rest = argv[:2], argv[2:]
    if head == ["facts", "extract"]:
        if (len(rest) == 1 and _in_run_folder(rest[0])) or (
                len(rest) == 3 and rest[1] == "--out" and _in_run_folder(rest[0]) and _in_run_folder(rest[2])):
            return argv
        return None
    if head == ["task", "show"] and own_task and rest in ([], [own_task]):
        return ["task", "show", own_task]
    if argv[:1] == ["sitecheck"] and len(argv) == 4 and argv[2] == "--out" and _in_run_folder(argv[3]):
        page = argv[1]
        if page.startswith(("https://", "http://")) or _in_run_folder(page):
            return argv
    return None


def refused_in_run(argv: list[str]) -> str:
    if not os.environ.get("ACH_RUN_ID"):
        return ""
    if run_command(argv, os.environ.get("ACH_TASK_ID", "")) == argv:
        return ""
    return f"ach: `{' '.join(argv[:2])}` is refused inside an agent run; {RUN_HELP}"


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
    refusal = refused_in_run(argv)
    if refusal:
        print(refusal, file=sys.stderr)
        return 1
    args = parser.parse_args(argv)
    if not hasattr(args, "func"):
        parser.parse_args([argv[0], "--help"])
        return 2
    try:
        return int(args.func(args) or 0)
    except (ValueError, OverflowError) as exc:  # every harness error class is a ValueError subclass; OverflowError: a day count too big for a date
        print(f"ach: {exc}", file=sys.stderr)
        return 1
