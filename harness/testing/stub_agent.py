"""Stub agent program: stands in for `claude -p` in every default check.

It reads the prompt on stdin, finds the task title, and plays the next step of a scripted plan.
The plan is a JSON file named by the environment variable ACH_STUB_PLAN:

    {"<task title>": [step, step, ...], "checker:<task title>": [step, ...]}

An approver agent's run (its prompt has the line "# Request to answer") uses the key "approver:<task title>".

A step may hold:
    exit      exit code (default 0)
    files     {relative path: text} written into the run folder
    result    the object written as result.json (omit to write none)
    raw_result  text written as result.json as is (for broken results)
    tools     tool names to report as used in the transcript
    fail_tool a tool name to report as a failed call
    reads     file paths relative to the company folder, reported as Read calls (skill usage)
    links     {relative path: target} symbolic links made in the run folder
    sleep     seconds to wait before writing the result (for the run time limit)
    board_state  a state the task is moved to during the run, as if by a person
    env       true: write the run's environment to env-seen.json in the run folder
    append    {path relative to the company folder: text} appended during the run (a router ledger);
              `{now}` in the text becomes the current UTC time
    background  {"seconds": s, "file": path relative to the company folder}: start a child that writes
              the file after s seconds (it must die with the run)
    commands  argument lists run one after the other in the run folder with the run's environment, as the
              agent's Bash would (`ach` is then the run's own `ach`); after the files, before the sleep
    helpers   [{"helper": name, "prompt": brief}] reported as Agent tool calls (helper briefs)
    where     true: write the working folder and the command's arguments to where-seen.json in the run folder
    project_files  {relative path: text} written in the folder the run started in (a work copy's code)
    usage     figures for the init and result events (default: fixed made-up ones, FIXED_USAGE); false for none

The step counter per key lives in <company>/state/stub-steps.json. The last step repeats.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import subprocess
import sys
import time
from pathlib import Path


def _transcript_line(event: dict) -> None:
    sys.stdout.write(json.dumps(event) + "\n")


FIXED_USAGE = {"model": "stub-model", "input_tokens": 1200, "output_tokens": 300, "cache_read_input_tokens": 5000,
               "cache_creation_input_tokens": 0, "num_turns": 3, "total_cost_usd": 0.0125}  # made-up figures


def _usage_events(override: object) -> None:
    """The init and result events a model program reports, with fixed made-up figures. `usage` in a step
    replaces some of them (`"total_cost_usd": null` drops the reported cost); `"usage": false` sends none."""
    if override is False:
        return
    figures = {**FIXED_USAGE, **(override if isinstance(override, dict) else {})}
    _transcript_line({"type": "system", "subtype": "init", "model": figures["model"], "tools": []})
    result = {"type": "result", "subtype": "success", "num_turns": figures["num_turns"],
              "usage": {k: figures[k] for k in ("input_tokens", "output_tokens", "cache_read_input_tokens",
                                                "cache_creation_input_tokens")}}
    if figures["total_cost_usd"] is not None:
        result["total_cost_usd"] = figures["total_cost_usd"]
    _transcript_line(result)


def main() -> int:
    prompt = sys.stdin.read()
    plan_file = os.environ.get("ACH_STUB_PLAN", "")
    company = Path(os.environ["ACH_COMPANY"])
    agent = os.environ.get("ACH_AGENT", "")
    match = re.search(r"^Task t-[0-9a-f]+: (.+)$", prompt, re.M)
    title = match.group(1).strip() if match else ""
    key = f"checker:{title}" if agent == "checker" else title
    if re.search(r"^# Request to answer$", prompt, re.M):  # an approver agent's run (design section 17)
        key = f"approver:{title}"
    plan = json.loads(Path(plan_file).read_text(encoding="utf-8")) if plan_file else {}
    steps = plan.get(key) or plan.get("*checker" if agent == "checker" else "*") or [
        {"files": {"out.md": f"work for {title}\n"}, "result": {"status": "done", "summary": "ok",
                                                               "outputs": ["out.md"]}}]

    counter_file = company / "state" / "stub-steps.json"
    counters = json.loads(counter_file.read_text(encoding="utf-8")) if counter_file.is_file() else {}
    index = counters.get(key, 0)
    counters[key] = index + 1
    counter_file.parent.mkdir(parents=True, exist_ok=True)
    counter_file.write_text(json.dumps(counters), encoding="utf-8")
    step = steps[min(index, len(steps) - 1)]

    # A run in a work copy starts in the project; its run folder is then named by ACH_RUN_DIR.
    run_dir = Path(os.environ.get("ACH_RUN_DIR") or Path.cwd())
    (run_dir / "prompt-seen.md").write_text(prompt, encoding="utf-8")
    if step.get("where"):
        (run_dir / "where-seen.json").write_text(json.dumps({"cwd": str(Path.cwd()), "argv": sys.argv[1:]}),
                                                  encoding="utf-8")
    for number, tool in enumerate(step.get("tools", []), start=1):
        _transcript_line({"type": "assistant", "message": {"content": [
            {"type": "tool_use", "id": f"u{number}", "name": tool, "input": {}}]}})
    for number, helper in enumerate(step.get("helpers", []), start=1):  # Agent tool calls with a brief
        _transcript_line({"type": "assistant", "message": {"content": [
            {"type": "tool_use", "id": f"h{number}", "name": "Agent",
             "input": {"subagent_type": helper.get("helper", ""), "prompt": helper.get("prompt", "")}}]}})
    for number, rel in enumerate(step.get("reads", []), start=1):
        _transcript_line({"type": "assistant", "message": {"content": [
            {"type": "tool_use", "id": f"r{number}", "name": "Read", "input": {"file_path": str(company / rel)}}]}})
    if step.get("fail_tool"):
        _transcript_line({"type": "assistant", "message": {"content": [
            {"type": "tool_use", "id": "uf", "name": step["fail_tool"], "input": {"command": "false"}}]}})
        _transcript_line({"type": "user", "message": {"content": [
            {"type": "tool_result", "tool_use_id": "uf", "is_error": True, "content": "exit 1"}]}})
    for name, text in step.get("files", {}).items():
        path = run_dir / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    for name, target in step.get("links", {}).items():
        (run_dir / name).symlink_to(target)
    for name, text in step.get("project_files", {}).items():  # a code change in the folder the run started in
        path = Path.cwd() / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    if step.get("env"):
        (run_dir / "env-seen.json").write_text(json.dumps(dict(os.environ), sort_keys=True), encoding="utf-8")
    for rel, text in step.get("append", {}).items():  # as if another program (a router) wrote during the run
        now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        with (company / rel).open("a", encoding="utf-8") as handle:
            handle.write(text.replace("{now}", now))
    if step.get("background"):  # a child that tries to write after the run ended
        seconds, rel = float(step["background"]["seconds"]), str(step["background"]["file"])
        target = company / rel
        subprocess.Popen([sys.executable, "-c", f"import pathlib, time; time.sleep({seconds}); "
                          f"pathlib.Path({str(target)!r}).write_text('late')"],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for command in step.get("commands", []):  # as the agent's Bash would: in the run folder, the run's PATH
        subprocess.run(command, cwd=run_dir, check=False, stdin=subprocess.DEVNULL)
    _usage_events(step.get("usage", {}))
    if step.get("sleep"):
        time.sleep(float(step["sleep"]))
    if step.get("board_state"):  # a person moves the task while the run is going
        conn = sqlite3.connect(company / "state" / "board.sqlite")
        with conn:
            conn.execute("UPDATE tasks SET state = ? WHERE id = ?", (step["board_state"], os.environ["ACH_TASK_ID"]))
        conn.close()
    if "raw_result" in step:
        (run_dir / "result.json").write_text(step["raw_result"], encoding="utf-8")
    elif "result" in step:
        (run_dir / "result.json").write_text(json.dumps(step["result"]), encoding="utf-8")
    return int(step.get("exit", 0))


if __name__ == "__main__":
    sys.exit(main())
