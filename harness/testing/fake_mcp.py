"""Stand-in MCP server for the default check (stdio, one JSON message per line). Made-up, local, no network.

    python3 -m harness.testing.fake_mcp --log calls.jsonl --tools share_file --mode ok

--log    each tools/call is appended to this file as one JSON line ({"name", "arguments"})
--tools  the tool names it lists, comma separated
--mode   ok (answers "shared"), error (answers isError true), rpc-error (a protocol error),
         crash (ends before it answers the call), silent (never answers the call),
         no-init (ends before it answers initialize)
"""

from __future__ import annotations

import argparse
import json
import sys
import time


def _send(message: dict) -> None:
    sys.stdout.write(json.dumps(message) + "\n")
    sys.stdout.flush()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--log", required=True)
    parser.add_argument("--tools", default="share_file")
    parser.add_argument("--mode", default="ok")
    args = parser.parse_args()
    print("fake mcp server ready")  # a banner line that is not protocol: a client must skip it
    sys.stdout.flush()
    for line in sys.stdin:
        message = json.loads(line)
        method, number = message.get("method"), message.get("id")
        if method == "initialize":
            if args.mode == "no-init":
                return 1
            _send({"jsonrpc": "2.0", "id": number, "result": {"protocolVersion": "2025-06-18", "capabilities": {},
                                                                "serverInfo": {"name": "fake", "version": "1"}}})
        elif method == "tools/list":
            _send({"jsonrpc": "2.0", "id": number,
                   "result": {"tools": [{"name": n, "inputSchema": {"type": "object"}} for n in args.tools.split(",")]}})
        elif method == "tools/call":
            with open(args.log, "a", encoding="utf-8") as log:
                log.write(json.dumps(message["params"], sort_keys=True) + "\n")
            if args.mode == "crash":
                return 1
            if args.mode == "silent":
                time.sleep(3600)
            if args.mode == "chatty":  # its own request with the same id, and a note, before the answer
                _send({"jsonrpc": "2.0", "id": number, "method": "sampling/createMessage", "params": {}})
                _send({"jsonrpc": "2.0", "method": "notifications/progress", "params": {}})
            if args.mode == "rpc-error":
                _send({"jsonrpc": "2.0", "id": number, "error": {"code": -32602, "message": "bad input: no file"}})
            elif args.mode == "internal-error":
                _send({"jsonrpc": "2.0", "id": number, "error": {"code": -32603, "message": "it broke halfway"}})
            else:
                failed = args.mode == "error"
                _send({"jsonrpc": "2.0", "id": number, "result": {
                    "content": [{"type": "text", "text": "file not found" if failed else "shared with 1 person"}],
                    "isError": failed}})
    return 0


if __name__ == "__main__":
    sys.exit(main())
