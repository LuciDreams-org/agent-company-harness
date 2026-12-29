"""Reading a run transcript (Claude Code `--output-format stream-json`, one JSON object per line).

Only two facts are taken from it: which tools were used, and which tool calls failed.
Lines that are not JSON are ignored: a transcript is evidence, not a contract.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class TranscriptFacts:
    tools_used: list[str] = field(default_factory=list)
    failed_calls: list[dict] = field(default_factory=list)  # {tool, input, error}
    read_paths: list[str] = field(default_factory=list)


def _content(event: dict) -> list:
    message = event.get("message")
    if isinstance(message, dict) and isinstance(message.get("content"), list):
        return message["content"]
    return []


def parse(path: Path) -> TranscriptFacts:
    facts = TranscriptFacts()
    if not path.is_file():
        return facts
    calls: dict[str, dict] = {}
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict):
            continue
        for item in _content(event):
            if not isinstance(item, dict):
                continue
            if item.get("type") == "tool_use":
                name = str(item.get("name", ""))
                tool_input = item.get("input") if isinstance(item.get("input"), dict) else {}
                calls[str(item.get("id", ""))] = {"tool": name, "input": tool_input}
                if name and name not in facts.tools_used:
                    facts.tools_used.append(name)
                if name == "Read" and isinstance(tool_input.get("file_path"), str):
                    facts.read_paths.append(tool_input["file_path"])
            elif item.get("type") == "tool_result" and item.get("is_error"):
                call = calls.get(str(item.get("tool_use_id", "")), {"tool": "unknown", "input": {}})
                error = item.get("content")
                if isinstance(error, list):
                    error = " ".join(str(part.get("text", "")) for part in error if isinstance(part, dict))
                facts.failed_calls.append({**call, "error": str(error)[:300]})
    return facts
