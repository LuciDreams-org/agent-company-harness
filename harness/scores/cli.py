"""`ach scores trust|show|quality|briefs`: scores worked out by rule from the records. No model.

| # | Command | What it does |
|---|---|---|
| 1 | `trust` | The daily job: scores every whole day not scored yet (at most the last 7) |
| 2 | `show` | Each agent's trust score, its change over 7 days, and the reasons |
| 3 | `quality [--days 7]` | Run quality (1 to 5) per agent per day |
| 4 | `briefs [--lowest 10]` | The lowest brief scores of tasks filed by agents and of helpers they started |

Scores are information only: no score changes what an agent may do, which tier it has, or what needs approval.
"""

from __future__ import annotations

import argparse
from datetime import UTC, datetime, timedelta

from harness import records
from harness.cli import add_company_arg, company_of
from harness.company.table import CompanyError, load
from harness.memory.notes import clean_line
from harness.scores import brief, quality, trust

NOTICE = "Scores are worked out by rule, not judged. Information only: they change nothing an agent may do."


def lowest_briefs(company, limit: int) -> list[dict]:
    found = [r for r in records.read(company.root, kind="score")
             if (r.get("detail") or {}).get("type") == "brief" and isinstance(r.get("ended"), (int, float))]
    return sorted(found, key=lambda r: (r["ended"], r.get("ts", "")))[:limit]


def cmd_scores(args: argparse.Namespace) -> int:
    try:
        company = load(company_of(args))
        if args.action == "trust":
            for line in trust.run(company):
                print(line)
            return 0
        print(NOTICE)
        if args.action == "show":
            for number, row in enumerate(trust.standing(company), start=1):
                shown = f"{row['score']:.1f}" if row["scored"] else f"{row['score']:.1f} (start, not scored yet)"
                print(f"{number}. {row['agent']}: {shown}, 7 days {row['change_7d']:+.2f}")
                for reason in row["reasons"]:
                    print(f"   - {clean_line(reason, 300)}")
        elif args.action == "quality":
            since = str(datetime.now(UTC).date() - timedelta(days=args.days))
            number = 0
            for day, agents in quality.by_day(company, since_day=since).items():
                for agent, found in sorted(agents.items()):
                    number += 1
                    print(f"{number}. {day} {agent}: {found['score']}/5 ({found['runs']} runs; {quality.MARK})")
            if not number:
                print("no runs in the period")
        else:
            rows = lowest_briefs(company, args.lowest)
            for number, r in enumerate(rows, start=1):
                d = r["detail"]
                dims = ", ".join(f"{k} {v}" for k, v in (d.get("dims") or {}).items())
                print(f"{number}. {r['ended']}/5 {clean_line(d.get('brief_of', ''), 20)} {r.get('task_id', '')} from "
                      f"{clean_line(d.get('by', ''), 80)} to {clean_line(d.get('to', ''), 80)} ({dims}; {brief.MARK})")
            if not rows:
                print("no briefs scored yet")
    except CompanyError as exc:
        print(f"ach scores: {exc}")
        return 1
    return 0


def register(subparsers: argparse._SubParsersAction) -> None:
    s = subparsers.add_parser("scores", help="trust, run quality and brief scores (worked out by rule)")
    s.add_argument("action", choices=("trust", "show", "quality", "briefs"))
    s.add_argument("--days", type=int, default=7, help="quality: the last N days")
    s.add_argument("--lowest", type=int, default=10, help="briefs: how many of the lowest to show")
    add_company_arg(s)
    s.set_defaults(func=cmd_scores)
