"""Reading a run transcript (Claude Code `--output-format stream-json`, one JSON object per line).

Facts taken from it: which tools were used, which tool calls failed, which files were read, and which
skills were called by name (the Skill tool).
Lines that are not JSON are ignored: a transcript is evidence, not a contract.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from harness import cost


@dataclass
class TranscriptFacts:
    tools_used: list[str] = field(default_factory=list)
    failed_calls: list[dict] = field(default_factory=list)  # {tool, input, error}
    read_paths: list[str] = field(default_factory=list)
    skills_called: list[str] = field(default_factory=list)  # names given to the Skill tool
    usage: dict = field(default_factory=dict)  # harness.cost.usage_of: model, tokens, turns, reported cost
    helper_briefs: list[dict] = field(default_factory=list)  # {helper, prompt} of each Agent tool call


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
    events = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict):
            continue
        if event.get("type") in ("system", "result"):
            events.append(event)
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
                if name == "Skill" and isinstance(tool_input.get("skill"), str):
                    facts.skills_called.append(tool_input["skill"])
                if name == "Agent" and isinstance(tool_input.get("prompt"), str) and len(facts.helper_briefs) < 50:
                    facts.helper_briefs.append({"helper": str(tool_input.get("subagent_type", ""))[:80],
                                                "prompt": tool_input["prompt"][:20_000]})
            elif item.get("type") == "tool_result" and item.get("is_error"):
                call = calls.get(str(item.get("tool_use_id", "")), {"tool": "unknown", "input": {}})
                error = item.get("content")
                if isinstance(error, list):
                    error = " ".join(str(part.get("text", "")) for part in error if isinstance(part, dict))
                facts.failed_calls.append({**call, "error": str(error)[:300]})
                # A refused or failed Read of a skill file, or Skill call, is not a use of that skill.
                done_input = call.get("input") or {}
                if call["tool"] == "Read" and done_input.get("file_path") in facts.read_paths:
                    facts.read_paths.remove(done_input["file_path"])
                if call["tool"] == "Skill" and done_input.get("skill") in facts.skills_called:
                    facts.skills_called.remove(done_input["skill"])
    facts.usage = cost.usage_of(events)
    return facts
