"""`ach jobs failures`: failed scheduled jobs to tasks."""

from __future__ import annotations

import argparse

from harness.cli import add_company_arg, company_of
from harness.company.table import load
from harness.jobs import failures


def cmd_failures(args: argparse.Namespace) -> int:
    for line in failures.process(load(company_of(args))):
        print(line)
    return 0


def register(subparsers: argparse._SubParsersAction) -> None:
    jobs = subparsers.add_parser("jobs", help="scheduled jobs")
    sub = jobs.add_subparsers(dest="jobs_command", required=True)
    f = sub.add_parser("failures", help="read the crash log and give each failure to the job's owner")
    add_company_arg(f)
    f.set_defaults(func=cmd_failures)
