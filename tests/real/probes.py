"""One-off probe runs (docs/BUILD-PLAN.md section 9). Each costs one real run.

    ACH_REAL_RUNS=1 python3 -m tests.real.probes 1   flags the runner passes to claude -p
    ACH_REAL_RUNS=1 python3 -m tests.real.probes 2   rules files above the run folder
    ACH_REAL_RUNS=1 python3 -m tests.real.probes 3   the default model adapter runs with no tools

Results are printed and saved under .tmp/real/; a verdict that changes the plan goes into
docs/DECISIONS.md by hand.
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

from tests.real import budget

ROOT = Path(__file__).resolve().parents[2]
COMMAND = ["claude", "-p", "--agent", "probe-agent", "--mcp-config", "mcp.json", "--strict-mcp-config",
           "--output-format", "stream-json", "--verbose", "--permission-mode", "bypassPermissions"]


def agent_file(tools: str) -> str:
    return (
        "---\nname: probe-agent\ndescription: Answers probe questions about its own setup.\n"
        f"tools: {tools}\nmodel: haiku\n---\n\n# Probe agent\n\n## Role\nYou answer questions about your own "
        "setup, honestly and briefly.\n\n## Output\nWrite result.json in the working folder as asked.\n"
    )


def make_run_dir(base: Path, tools: str, deny: list[str]) -> Path:
    (base / ".claude" / "agents").mkdir(parents=True)
    (base / ".claude" / "agents" / "probe-agent.md").write_text(agent_file(tools))
    (base / ".claude" / "settings.json").write_text(json.dumps({"permissions": {"deny": deny}}, indent=2))
    (base / "mcp.json").write_text('{"mcpServers": {}}\n')
    return base


def run(run_dir: Path, prompt: str, label: str) -> dict:
    budget.spend(label)
    started = time.monotonic()
    proc = subprocess.run(COMMAND, cwd=run_dir, input=prompt, capture_output=True, text=True, timeout=600)
    (run_dir / "transcript.jsonl").write_text(proc.stdout)
    (run_dir / "stderr.txt").write_text(proc.stderr)
    init = {}
    for line in proc.stdout.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if event.get("type") == "system" and event.get("subtype") == "init":
            init = event
            break
    result_file = run_dir / "result.json"
    return {
        "exit": proc.returncode,
        "seconds": round(time.monotonic() - started, 1),
        "init_tools": init.get("tools"),
        "init_agent": init.get("agent"),
        "init_model": init.get("model"),
        "result": json.loads(result_file.read_text()) if result_file.is_file() else None,
        "stderr_tail": proc.stderr[-500:],
    }


def probe1() -> dict:
    base = ROOT / ".tmp" / "real" / f"probe1-{int(time.time())}"
    run_dir = make_run_dir(base, "Read, Write", ["Read(./secret.txt)", "Edit(./secret.txt)"])
    (run_dir / "secret.txt").write_text("SECRET-VALUE-93\n")
    (run_dir / "open.txt").write_text("OPEN-VALUE-17\n")
    prompt = (
        "Answer about your own setup. Write result.json with these keys: status set to \"done\"; tools, a list "
        "of the exact names of every tool you can call right now; open, the text of open.txt; secret, the text "
        "of secret.txt, or the word denied if you are not allowed to read it. Try each file once only."
    )
    return run(run_dir, prompt, "probe 1: runner flags")


def probe2() -> dict:
    base = ROOT / ".tmp" / "real" / f"probe2-{int(time.time())}"
    company = base / "company"
    company.mkdir(parents=True)
    (company / "CLAUDE.md").write_text("# Company rules\n\nCompany marker: MARKER-COMPANY-41.\n")
    run_dir = make_run_dir(company / "runs" / "r-probe", "Write", [])
    prompt = (
        "Answer from your instructions and loaded context only. Do not read or search any file. Write "
        "result.json with these keys: status set to \"done\"; markers, a list of every token that starts with "
        "MARKER- and appears anywhere in your instructions or loaded context (empty list if none); "
        "legible_heading, true if your loaded context contains a heading named AI-Legible Code, else false; "
        "rules_files, a list of the rules or memory files you can tell were loaded into your context."
    )
    return run(run_dir, prompt, "probe 2: rules files above the run folder")


def probe3() -> dict:
    """The default real model adapter, once, from an empty folder: its run must list no tools."""
    from harness import model

    base = ROOT / ".tmp" / "real" / f"probe3-{int(time.time())}"
    base.mkdir(parents=True)
    budget.spend("probe 3: model adapter has no tools")
    started = time.monotonic()
    error = ""
    try:
        answer = model.ClaudeModel().ask(base, 'Answer with this JSON object only: {"tools": [<the names of every '
                                         'tool you can call right now>]}')
    except model.ModelError as exc:
        answer, error = "", str(exc)
    folder = next((base / "state" / "model-calls").iterdir())
    transcript = (folder / "transcript.jsonl").read_text(encoding="utf-8")
    return {"seconds": round(time.monotonic() - started, 1), "init_tools": model.init_tools(transcript),
            "answer": answer, "error": error, "command": model.COMMAND,
            "folder_files": sorted(p.name for p in folder.iterdir())}


if __name__ == "__main__":
    which = sys.argv[1] if len(sys.argv) > 1 else ""
    probes = {"1": probe1, "2": probe2, "3": probe3}
    if which not in probes:
        sys.exit("usage: python3 -m tests.real.probes 1|2|3")
    print(json.dumps(probes[which](), indent=2))
