"""`ach notes add|list|delete|promote|correct|archive`.

Who may do what:

| # | Command | Who |
|---|---|---|
| 1 | `add --to <target> --text` | an owner (any target), or a lead (the log or short notes of its own agents) |
| 2 | `list [target]` | anyone; conduct notes only for an owner |
| 3 | `delete <id>` | an owner |
| 4 | `correct --text [--skill] [--agent <a> [--again <note id or role>]]` | an owner |
| 5 | `promote [--days 7]`, `archive --days N` | the scheduler (`job:<name>`) or a person |

Every notes command is refused inside an agent run (the runner's `ACH_RUN_ID` marker). Like the approval
commands, this is a check, not a wall (plan section 4): a run that removes the marker and types an owner's
name gets past it.
"""

from __future__ import annotations

import argparse
import os
import sys

from harness.board import reach
from harness.cli import add_company_arg, company_of
from harness.company.table import CompanyError, load
from harness.memory import corrections, failures, notes, promote
from harness.model import ModelError


def _who(company, args) -> str:
    who = args.who or reach.default_identity(company)
    return reach.check_identity(company, who)


def _may_add(company, who: str, target: str) -> None:
    if reach.is_owner(company, who):
        return
    layer, _, agent = target.partition(":")
    lead = who[5:] if who.startswith("lead:") else ""
    if lead and layer in ("log", "short") and agent in company.agents and company.agents[agent].lead == lead:
        return
    raise notes.NoteError(f"{who} may not add a note to {target}: an owner may, or a lead for its own agents' "
                          "log and short notes")


def cmd_notes(args: argparse.Namespace) -> int:
    company = load(company_of(args))
    try:
        # Every notes command, list included: a list shows conduct notes, which no agent may see.
        if os.environ.get(corrections.RUN_MARKER):
            raise notes.NoteError("notes commands are refused inside an agent run")
        who = _who(company, args)
        if args.action == "list":
            shown = [args.target] if args.target else list(notes.targets(company))
            if not reach.is_owner(company, who) and any(t.startswith("conduct:") for t in shown):
                if args.target:
                    raise notes.NoteError("only an owner may list conduct notes")
                shown = [t for t in shown if not t.startswith("conduct:")]
            for target in shown:
                for note in notes.read(notes.path_of(company, target)):
                    print(f"{target}  {note.line()}")
            return 0
        if args.action == "add":
            if not args.to or not args.text:
                print("ach notes add needs --to <target> and --text", file=sys.stderr)
                return 2
            _may_add(company, who, args.to)
            note_id = notes.add(company, args.to, args.text, source=who.replace(":", " "), who=who)
            print(f"added {note_id} to {args.to}" if note_id else f"already in {args.to}")
        elif args.action == "delete":
            if not args.target:
                print("ach notes delete needs a note id", file=sys.stderr)
                return 2
            if not reach.is_owner(company, who):
                raise notes.NoteError(f"only an owner may delete a note, not {who}")
            print(f"deleted {args.target} from {notes.delete(company, args.target, who=who)}")
        elif args.action == "correct":
            if not args.text:
                print("ach notes correct needs --text", file=sys.stderr)
                return 2
            entry = corrections.add(company, args.text, who=who, skill=args.skill, agent=args.agent,
                                    again=args.again)
            print(f"correction saved for {entry['skill'] or 'the nightly skill run to place'}"
                  + (f"; agent {entry['agent']}" if entry["agent"] else "")
                  + (f"; said again (already held: {entry['again']})" if entry["again"] else ""))
        elif args.action == "promote":
            for line in promote.run(company, days=args.days or 7, who=who):
                print(line)
        elif args.action == "archive":
            if args.days is None or args.days < 1:
                print("ach notes archive needs --days N (at least 1)", file=sys.stderr)
                return 2
            moved = notes.archive_old(company, args.days)
            old = failures.archive_old(company, args.days, keep=lambda entries: notes.archive_lines(company, [
                f"- failed call {e.get('sig', '')}: {e.get('count', 0)} times, last {e.get('last_seen', '')}, "
                f"error: {e.get('last_error', '')}" for e in entries]))  # saved before the ledger drops them
            print(f"archived {moved} notes and {len(old)} failed-call entries")
        else:
            print(f"unknown notes action: {args.action}", file=sys.stderr)
            return 2
    except (notes.NoteError, reach.ReachError, CompanyError, ModelError) as exc:
        print(f"ach notes: {exc}", file=sys.stderr)
        return 1
    return 0


def register(subparsers: argparse._SubParsersAction) -> None:
    parser = subparsers.add_parser("notes", help="agent notes: add, list, delete, promote, correct, archive")
    parser.add_argument("action", choices=("add", "list", "delete", "promote", "correct", "archive"))
    parser.add_argument("target", nargs="?", default="", help="list: a note target; delete: a note id")
    parser.add_argument("--to", default="", help="add: log:<agent>, short:<agent>, shared, skill:<s>, conduct:<agent>")
    parser.add_argument("--text", default="")
    parser.add_argument("--skill", default="", help="correct: the skill the correction is about")
    parser.add_argument("--agent", default="", help="correct: the agent the correction is for")
    parser.add_argument("--again", default="", help="correct: the id of a note the agent already held on this, "
                                                    "or `role` for its role file")
    parser.add_argument("--days", type=int, default=None, help="promote: notes of the last N days (7); archive: age")
    parser.add_argument("--as", dest="who", default=None, help="owner:<name>, lead:<name> or job:<name>")
    add_company_arg(parser)
    parser.set_defaults(func=cmd_notes)
