"""`ach cost [--days 7 | --from YYYY-MM-DD [--to YYYY-MM-DD]]`: cost per agent and per day for a period.

Each figure says whether it was reported by the model program, worked out from the price table, or is
unknown (tokens only). No model call.
"""

from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta

from harness import cost, records
from harness.cli import add_company_arg, company_of
from harness.company.table import load
from harness.memory.notes import clean_line


def _day(value: str) -> str:
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"not a date YYYY-MM-DD: {value}") from exc


def period_entries(company, first: str, last: str) -> list[dict]:
    found = records.read(company.root, since=first)
    return [e for e in cost.entries(found, cost.prices(company.root)) if first <= e["day"] <= last]


def cmd_cost(args: argparse.Namespace) -> int:
    company = load(company_of(args))
    today = datetime.now(UTC).date()
    last = args.to or str(today)
    first = args.since or str(date.fromisoformat(last) - timedelta(days=args.days - 1))
    try:
        items = period_entries(company, first, last)
    except cost.PriceError as exc:
        print(f"ach cost: {exc}")
        return 1
    print(f"Cost from {first} to {last} (reported: from the model program; worked out: from the price table; "
          "unknown: tokens only)")
    by_agent, by_day = defaultdict(list), defaultdict(list)
    for item in items:
        by_agent[item["who"]].append(item)
        by_day[(item["day"], item["who"])].append(item)
    print("\n## Per agent\n")
    for number, (who, group) in enumerate(sorted(by_agent.items()), start=1):
        print(f"{number}. {cost.line(clean_line(who, 80), group)}")
    print("\n## Per model\n")
    for number, text in enumerate(cost.per_model(items), start=1):
        print(f"{number}. {clean_line(text, 400)}")
    print("\n## Per day and agent\n")
    for number, ((day, who), group) in enumerate(sorted(by_day.items()), start=1):
        print(f"{number}. {cost.line(f'{day} {clean_line(who, 80)}', group)}")
    print(f"\n{cost.line('Total', items) if items else 'Total: nothing recorded in the period'}")
    return 0


def register(subparsers: argparse._SubParsersAction) -> None:
    c = subparsers.add_parser("cost", help="cost per agent and per day for a period")
    c.add_argument("--days", type=int, default=7, help="the last N days, today included (7)")
    c.add_argument("--from", dest="since", type=_day, default=None, help="first day YYYY-MM-DD")
    c.add_argument("--to", type=_day, default=None, help="last day YYYY-MM-DD (today)")
    add_company_arg(c)
    c.set_defaults(func=cmd_cost)
