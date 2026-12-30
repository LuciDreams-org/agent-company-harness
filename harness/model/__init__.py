"""Model calls with no tools (docs/BUILD-PLAN.md section 7, rule 15).

Promote, nightly skill additions, the same-night check, the curator and skill drafts each send one prompt
and get text back. They go through the `model` adapter of the company table. The adapter is an object with
`ask(company_root, prompt) -> str`.

The default real adapter, `ClaudeModel`, runs `claude -p` with an empty tool list (`--tools ""`), no MCP
servers and no saved session, from a fresh empty folder under `state/model-calls/`. Probe 3 proves once,
from the transcript, that such a call has no tools. The prompt and the transcript stay in that folder.

Callers ask for JSON and read it with `json_answer`, which takes the first JSON object in the text. The
script, never the model, writes any file.
"""

from __future__ import annotations

import json
import os
import secrets
import subprocess
import sys
from pathlib import Path

from harness import cost, records
from harness.proofs import load_adapter

DEFAULT_SPEC = "harness.model:ClaudeModel"
TIMEOUT_S = 600
COMMAND = ["claude", "-p", "--tools", "", "--strict-mcp-config", "--mcp-config", "mcp.json",
           "--no-session-persistence", "--output-format", "stream-json", "--verbose", "--model", "sonnet"]


class ModelError(RuntimeError):
    """A model call that failed or gave no usable answer."""


def call_dir(company_root: Path, call_root: Path | None = None) -> Path:
    """A fresh folder for one call: under `state/model-calls/`, or under `call_root` when given (the facts
    step inside an agent run, whose login may not write `state/`)."""
    base = Path(call_root) if call_root is not None else Path(company_root) / "state" / "model-calls"
    folder = base / f"m-{secrets.token_hex(5)}"
    folder.mkdir(parents=True, exist_ok=False)
    return folder


def final_text(transcript: str) -> str:
    """The answer text of a stream-json transcript: the last `result` event."""
    answer = ""
    for line in transcript.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict) and event.get("type") == "result" and isinstance(event.get("result"), str):
            answer = event["result"]
    return answer


def init_tools(transcript: str) -> list | None:
    """The tool list of the run's init event, or None when there is no init event."""
    for line in transcript.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict) and event.get("type") == "system" and event.get("subtype") == "init":
            tools = event.get("tools")
            return tools if isinstance(tools, list) else []
    return None


class ClaudeModel:
    """The default real adapter: one `claude -p` call with no tools, from an empty folder."""

    command = COMMAND

    def ask(self, company_root: Path, prompt: str, call_root: Path | None = None) -> str:
        folder = call_dir(company_root, call_root)
        (folder / "mcp.json").write_text('{"mcpServers": {}}\n', encoding="utf-8")
        (folder / "prompt.md").write_text(prompt, encoding="utf-8")
        env = {k: v for k, v in os.environ.items() if not k.startswith("ACH_")}
        try:
            proc = subprocess.run(self.command, cwd=folder, input=prompt, capture_output=True, text=True,
                                  timeout=TIMEOUT_S, env=env, check=False)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise ModelError(f"model call failed: {exc}") from exc
        (folder / "transcript.jsonl").write_text(proc.stdout, encoding="utf-8")
        (folder / "stderr.txt").write_text(proc.stderr, encoding="utf-8")
        self.last_usage = cost.usage_of_text(proc.stdout)  # kept even when the answer is refused below
        if proc.returncode != 0:
            raise ModelError(f"model call exited {proc.returncode}: {proc.stderr.strip()[:200]}")
        tools = init_tools(proc.stdout)
        if tools is None:
            raise ModelError("model call shows no init event, so no-tools is unproven: refused")
        if tools:
            raise ModelError(f"model call had tools, refused: {tools[:5]}")
        return final_text(proc.stdout)


def adapter(adapters: dict[str, str], company_root: Path) -> object:
    return load_adapter(adapters.get("model") or DEFAULT_SPEC, company_root)


def ask(company_root: Path, adapters: dict[str, str], prompt: str, call_root: Path | None = None, *,
        who: str = "harness", usage: dict | None = None) -> str:
    """`call_root` reaches the default adapter only; a company's own model adapter keeps its own files (behind
    the wall of docs/GO-LIVE.md section 5 it must not write `state/` for the facts step).

    Cost: an adapter that sets `last_usage` (a dict as `harness.cost.usage_of` makes; the default one does)
    has it kept. With `call_root` (inside a run, where `state/` may be closed) it is only put in `usage`
    for the caller to carry; else a `model_call` record is written under `who`, failed calls included."""
    model = adapter(adapters, company_root)
    try:
        model.last_usage = {}  # an old figure must not count twice
    except (AttributeError, TypeError):
        pass  # an adapter that cannot hold one reports no usage
    try:
        if call_root is not None and isinstance(model, ClaudeModel):
            answer = model.ask(Path(company_root), prompt, call_root=call_root)
        else:
            answer = model.ask(Path(company_root), prompt)
    finally:
        spent = cost.clean(getattr(model, "last_usage", None))
        if usage is not None:
            usage.update(spent)
        if spent and call_root is None:
            try:  # the cost line must never hide the call's own result or error
                records.write(Path(company_root), "model_call", who=who,
                              what=f"model call ({spent.get('model', '?')})", detail={"usage": spent})
            except (OSError, ValueError) as exc:
                print(f"model call cost not recorded: {exc}", file=sys.stderr)
    if not isinstance(answer, str):
        raise ModelError("the model adapter must return text")
    return answer


def json_answer(text: str) -> dict:
    """The first JSON object in the model's text. A missing or broken object raises ModelError."""
    decoder = json.JSONDecoder()
    start = text.find("{")
    while start != -1:
        try:
            value, _ = decoder.raw_decode(text, start)
        except ValueError:
            start = text.find("{", start + 1)
            continue
        if isinstance(value, dict):
            return value
        start = text.find("{", start + 1)
    raise ModelError("the model gave no JSON object")


def ask_json(company_root: Path, adapters: dict[str, str], prompt: str, call_root: Path | None = None, *,
             who: str = "harness", usage: dict | None = None) -> dict:
    return json_answer(ask(company_root, adapters, prompt, call_root, who=who, usage=usage))
