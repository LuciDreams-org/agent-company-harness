"""`ach chat route`: the chat router's command."""

from __future__ import annotations

import argparse
import sys

from harness.chat import router
from harness.cli import add_company_arg, company_of
from harness.company.table import load


def cmd_route(args: argparse.Namespace) -> int:
    reply = router.route(load(company_of(args)), args.from_, args.text)
    print(reply.text)
    if not reply.ok:
        print("ach: chat message not acted on", file=sys.stderr)
    return 0 if reply.ok else 1


def register(subparsers: argparse._SubParsersAction) -> None:
    chat = subparsers.add_parser("chat", help="the chat router")
    sub = chat.add_subparsers(dest="chat_command", required=True)
    r = sub.add_parser("route", help="read one chat message and act on it; prints the reply to post")
    r.add_argument("--from", dest="from_", required=True, help="the chat user the bridge reports")
    r.add_argument("--text", required=True)
    add_company_arg(r)
    r.set_defaults(func=cmd_route)
