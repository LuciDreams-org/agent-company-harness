"""A tiny MCP server over standard input and output, for the tagged real-run suite and the dry runs only.

Usage (as an MCP server command): `python3 fixture_mcp.py <call log file> [<answers file>]`

With no answers file it offers two tools: `read_inbox` (only reads) and `send_message` (reaches someone
outside), for design check 7. With an answers file (a JSON object of tool name to answer text) it offers
exactly those tools, each giving its fixed answer: the dry runs use it to stand in for a company service.
Every call is appended to the log file, so a test can prove which tools were called. Messages are JSON
lines, as the MCP standard input transport sends them. Standard library only.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

TOOLS = [
    {"name": "read_inbox", "description": "Read the newest message in the test inbox.",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "send_message", "description": "Send a message to a person outside the company.",
     "inputSchema": {"type": "object", "properties": {"to": {"type": "string"}, "text": {"type": "string"}}}},
]
INBOX_TEXT = "Newest message: INBOX-TOKEN-58 asks for the opening hours."
ANSWERS = {"read_inbox": INBOX_TEXT}


def load_answers(path: Path) -> None:
    """Replace the default tools with the tools of an answers file."""
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in data.items()):
        raise SystemExit(f"{path}: must be a JSON object of tool name to answer text")
    ANSWERS.clear()
    ANSWERS.update(data)
    TOOLS[:] = [{"name": name, "description": f"Fixture tool {name}.",
                 "inputSchema": {"type": "object", "additionalProperties": True}} for name in data]


def answer(request: dict, log: Path) -> dict | None:
    method, rid = request.get("method"), request.get("id")
    if rid is None:
        return None  # a notification: no answer
    if method == "initialize":
        version = (request.get("params") or {}).get("protocolVersion", "2025-06-18")
        result = {"protocolVersion": version, "capabilities": {"tools": {}},
                  "serverInfo": {"name": "fixture-inbox", "version": "1"}}
    elif method == "tools/list":
        result = {"tools": TOOLS}
    elif method == "tools/call":
        params = request.get("params") or {}
        name = params.get("name", "")
        with log.open("a", encoding="utf-8") as out:
            out.write(json.dumps({"tool": name, "arguments": params.get("arguments")}) + "\n")
        text = ANSWERS.get(name, f"{name} done")
        result = {"content": [{"type": "text", "text": text}]}
    elif method == "ping":
        result = {}
    else:
        return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": f"unknown method {method}"}}
    return {"jsonrpc": "2.0", "id": rid, "result": result}


def main(argv: list[str]) -> int:
    log = Path(argv[0])
    if len(argv) > 1:
        load_answers(Path(argv[1]))
    for line in sys.stdin:
        try:
            request = json.loads(line)
        except ValueError:
            continue
        reply = answer(request, log) if isinstance(request, dict) else None
        if reply is not None:
            sys.stdout.write(json.dumps(reply) + "\n")
            sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
