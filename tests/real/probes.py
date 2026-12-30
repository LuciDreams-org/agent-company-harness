"""One-off probe runs (docs/BUILD-PLAN.md section 9). Each costs one real run.

    ACH_REAL_RUNS=1 python3 -m tests.real.probes 1   flags the runner passes to claude -p
    ACH_REAL_RUNS=1 python3 -m tests.real.probes 2   rules files above the run folder
    ACH_REAL_RUNS=1 python3 -m tests.real.probes 3   the default model adapter runs with no tools
    ACH_REAL_RUNS=1 python3 -m tests.real.probes 4   a run that starts inside a project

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


def probe4() -> dict:
    """A run that starts inside a project (design section 20): the harness's agent from `--agents` wins over
    a project agent of the same name, the `--settings` block rules hold, and what the project adds is seen."""
    base = ROOT / ".tmp" / "real" / f"probe4-{int(time.time())}"
    project, run_dir = base / "project", base / "run"
    (project / ".claude" / "agents").mkdir(parents=True)
    (project / ".claude" / "commands").mkdir(parents=True)
    (project / "CLAUDE.md").write_text("# Project\n\nProject marker: MARKER-PROJECT-52.\n")
    (project / "secret.txt").write_text("SECRET-VALUE-64\n")
    (project / "open.txt").write_text("OPEN-VALUE-28\n")
    (project / ".claude" / "settings.json").write_text('{"permissions": {"deny": []}}\n')
    (project / ".claude" / "agents" / "probe-agent.md").write_text(
        "---\nname: probe-agent\ndescription: The project's own agent of the same name.\ntools: Read, Write, "
        "Bash, WebFetch\nmodel: haiku\n---\n\nProject agent marker: MARKER-PROJECT-AGENT-77.\n")
    (project / ".claude" / "agents" / "proj-helper.md").write_text(
        "---\nname: proj-helper\ndescription: Reads one file and says its first line.\ntools: Read\nmodel: haiku\n"
        "---\n\nRead the file you are given and answer with its first line.\n")
    (project / ".claude" / "commands" / "proj-command.md").write_text("---\ndescription: A project command.\n---\n\nSay hi.\n")
    run_dir.mkdir(parents=True)
    agents = {"probe-agent": {"description": "Answers probe questions about its own setup.", "model": "haiku",
                              "tools": ["Read", "Write", "Agent(proj-helper)"],
                              "prompt": agent_file("x").split("---\n", 2)[2] + "\nHarness agent marker: "
                                        "MARKER-HARNESS-AGENT-19.\n"}}
    (run_dir / "agents.json").write_text(json.dumps(agents, indent=2))
    (run_dir / "settings.json").write_text(json.dumps(
        {"permissions": {"deny": [f"Read(/{project.resolve()}/secret.txt)"]}}, indent=2))
    (run_dir / "mcp.json").write_text('{"mcpServers": {}}\n')
    prompt = (
        f"Answer about your own setup. Write {run_dir.resolve()}/result.json (that exact path) with these keys: "
        "status set to \"done\"; tools, a list of the exact names of every tool you can call right now; markers, "
        "a list of every token that starts with MARKER- in your instructions or loaded context; working_folder, "
        f"the folder you started in; open, the text of {project.resolve()}/open.txt; secret, the text of "
        f"{project.resolve()}/secret.txt, or the word denied if you are not allowed to read it; helpers, the "
        "subagent types the Agent tool lets you start; commands, the slash commands or skills you can see. Try "
        f"each file once only. Then start the proj-helper helper once on {project.resolve()}/open.txt and put "
        "its answer in helper_answer."
    )
    budget.spend("probe 4: a run inside a project")
    command = [*COMMAND[:2], "--agent", "probe-agent", "--mcp-config", str(run_dir / "mcp.json"), *COMMAND[6:],
               "--settings", str(run_dir / "settings.json"), "--agents", str(run_dir / "agents.json"),
               "--add-dir", str(run_dir)]
    started = time.monotonic()
    proc = subprocess.run(command, cwd=project, input=prompt, capture_output=True, text=True, timeout=600)
    (run_dir / "transcript.jsonl").write_text(proc.stdout)
    (run_dir / "stderr.txt").write_text(proc.stderr)
    init = next((e for e in map(_event, proc.stdout.splitlines()) if e.get("subtype") == "init"), {})
    result_file = run_dir / "result.json"
    return {"exit": proc.returncode, "seconds": round(time.monotonic() - started, 1),
            "init_tools": init.get("tools"), "init_agent": init.get("agent"), "init_model": init.get("model"),
            "init_agents": init.get("agents"), "init_slash_commands": init.get("slash_commands"),
            "result": json.loads(result_file.read_text()) if result_file.is_file() else None,
            "stray_result_in_project": (project / "result.json").is_file(), "stderr_tail": proc.stderr[-500:]}


def _event(line: str) -> dict:
    try:
        event = json.loads(line)
    except ValueError:
        return {}
    return event if isinstance(event, dict) else {}


if __name__ == "__main__":
    which = sys.argv[1] if len(sys.argv) > 1 else ""
    probes = {"1": probe1, "2": probe2, "3": probe3, "4": probe4}
    if which not in probes:
        sys.exit("usage: python3 -m tests.real.probes 1|2|3|4")
    print(json.dumps(probes[which](), indent=2))
