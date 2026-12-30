"""`ach approve list|show <id>|<id>|perform <id>|resolve <id>|agents`, `ach deny <id>`, `ach gate push --repo <path>`.

`ach approve agents` is the approver pass (harness/runner/approver.py), run by the scheduler; it answers
nothing as an owner.

Approval commands take `--as owner:<name>` (default: the first owner). They are refused for anyone who is not
an owner, and inside an agent run. This is a check in code, not a wall: an agent has no send tools and its
deny list keeps it away from `state/`, but a process that can run any command as the owner's user could run
this one too (plan section 4).
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from harness.approvals import gate, requests
from harness.board import db, reach
from harness.cli import add_company_arg, company_of
from harness.company.table import load


def _who(company, args) -> str:
    who = args.who or reach.default_identity(company)
    reach.check_identity(company, who)
    return who


def _show(approval: dict) -> str:
    line = f"{approval['id']}  {requests.shown_state(approval):<24}{approval['kind']:<6} task {approval['task_id']} " \
           f"from {approval['agent']}"
    if approval["state"] == "performing":
        line += "  (outcome unknown: check the outside system, then `ach approve resolve`)"
    if approval["state"] == "performed" and approval.get("outcome"):
        line += f"  ({approval['outcome']})"
    return line + (f"  ({approval['refusal']})" if approval["refusal"] else "")


def cmd_approve(args: argparse.Namespace) -> int:
    company = load(company_of(args))
    conn = db.connect(company.root)
    try:
        if args.target == "list":
            for approval in requests.list_pending(conn, company):
                print(_show(approval))
            return 0
        if args.target == "agents":  # the approver pass (a scheduled job, not an owner's answer)
            from harness.runner import approver  # here: the runner imports this package

            if os.environ.get(requests.RUN_MARKER):
                print("ach approve agents: refused inside an agent run", file=sys.stderr)
                return 1
            for line in approver.run_pass(company.root):
                print(line)
            return 0
        who = _who(company, args)
        if args.target == "perform":
            if not args.id:
                print("ach approve perform needs a request id", file=sys.stderr)
                return 2
            done = requests.perform(conn, company, args.id, who=who)
        elif args.target == "resolve":
            if not args.id or args.outcome not in ("performed", "refused") or not args.reason.strip():
                print("ach approve resolve needs a request id and --outcome performed|refused --reason", file=sys.stderr)
                return 2
            print(_show(requests.resolve(conn, company, args.id, who=who, outcome=args.outcome,
                                         reason=args.reason)))
            return 0
        elif args.target == "show":
            if not args.id:
                print("ach approve show needs a request id", file=sys.stderr)
                return 2
            print(requests.get(conn, args.id)["summary"])
            return 0
        else:
            done = requests.decide(conn, company, args.target, who=who, approve=True)
    except (requests.ApprovalError, reach.ReachError) as exc:
        print(f"ach approve: {exc}", file=sys.stderr)
        return 1
    finally:
        conn.close()
    print(_show(done))
    return 0 if done["state"] == "performed" else 1


def cmd_deny(args: argparse.Namespace) -> int:
    company = load(company_of(args))
    conn = db.connect(company.root)
    try:
        done = requests.decide(conn, company, args.id, who=_who(company, args), approve=False)
    except (requests.ApprovalError, reach.ReachError) as exc:
        print(f"ach deny: {exc}", file=sys.stderr)
        return 1
    finally:
        conn.close()
    print(_show(done))
    return 0


def cmd_gate(args: argparse.Namespace) -> int:
    try:
        if args.hook:
            ids = gate.check_hook(company_of(args), Path(args.repo), sys.stdin.read())
        else:
            ids = [gate.check_push(company_of(args), Path(args.repo))]
    except gate.GateError as exc:
        print(f"push refused: {exc}", file=sys.stderr)
        return 1
    if not ids:
        print("push allowed: nothing to push")
        return 0
    print(f"push allowed: the checker passed {'these trees' if len(ids) > 1 else 'this tree'} "
          f"(task {', '.join(ids)})")
    return 0


def register(subparsers: argparse._SubParsersAction) -> None:
    approve = subparsers.add_parser("approve", help="list, show, approve or perform approval requests")
    approve.add_argument("target", help="list, show, perform, resolve, agents (the approver pass), or a request "
                                        "id to approve")
    approve.add_argument("id", nargs="?", default="", help="request id (for show, perform and resolve)")
    approve.add_argument("--outcome", default="", help="resolve: performed or refused")
    approve.add_argument("--reason", default="", help="resolve: what the outside system shows")
    approve.add_argument("--as", dest="who", default=None, help="owner:<name> (default: the first owner)")
    add_company_arg(approve)
    approve.set_defaults(func=cmd_approve)

    deny = subparsers.add_parser("deny", help="deny an approval request")
    deny.add_argument("id")
    deny.add_argument("--as", dest="who", default=None, help="owner:<name> (default: the first owner)")
    add_company_arg(deny)
    deny.set_defaults(func=cmd_deny)

    gate_parser = subparsers.add_parser("gate", help="gates for outside actions")
    sub = gate_parser.add_subparsers(dest="gate_command", required=True)
    push = sub.add_parser("push", help="refuse a push unless the checker passed this exact tree")
    push.add_argument("--repo", required=True)
    push.add_argument("--hook", action="store_true",
                      help="git pre-push hook: judge the commits named on standard input, not HEAD")
    add_company_arg(push)
    push.set_defaults(func=cmd_gate)
