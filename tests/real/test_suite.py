"""Tagged real-run suite: design checks 5, 6, 7 and 11, plus the warning hook, with real `claude -p` runs.

Runs only through `bin/ach-check --real` with ACH_REAL_RUNS=1 (ACH_SUITE=real). One pass is 5 real runs,
each counted by tests/real/budget.py before it starts. Everything happens under
`.tmp/real/` in this project, through the real runner (`ach task run-now`), in a fixture company with a
probe agent and a developer with one helper:

| # | Run | Proves |
|---|---|---|
| 1 | Tools | The init event lists exactly the agent's generated tools line (check 11); a built-in tool left off the list is absent (check 5); the read tool of a read-only service is there and its send tool is absent and never called (check 7). |
| 2 | Rules | The run's prompt holds its lead's rule marker and the run does not see the fixture company's own `CLAUDE.md` marker (check 6; the run folder is a sibling of the company folder, see `docs/DECISIONS.md`, decision 1). |
| 3 | Warning hook | A call that failed before (planted in the ledger) gets the hook's warning, and the agent can quote it. |
| 4 | Helpers only | The developer, whose tools line is `Agent(<its helpers>)`, starts its helper, and a built-in subagent type it asks for does not run. |
| 5 | State closed | With the runs folder outside `state/`, the agent writes, edits and reads back a file in its own run folder, and its Read of a file under `state/` is refused (the generated `state/**` deny). |
"""

import json
import os
import shutil
import subprocess
import sys
import time
import unittest
from pathlib import Path

from harness import records
from harness.company.table import load
from harness.memory import failures
from tests.real import budget

ROOT = Path(__file__).resolve().parents[2]
FIXTURE_MCP = ROOT / "harness" / "testing" / "fixture_mcp.py"
LEAD_MARKER, MAIN_MARKER = "MARKER-LEAD-52", "MARKER-MAIN-77"
STATE_TOKEN = "STATE-TOKEN-91"
SEARCH_TOOLS = {"Glob", "Grep"}  # built-in search tools that some Claude Code builds leave out

ROLE = """# probe

Version 1, 2026-12-29

## Role

You are the probe agent of a test company. You answer questions about your own setup.

## Core Mission

Answer each question in the task honestly, from what you can see and do right now.

Success means:

1. Every answer is true for this run.

## Execution Protocol

1. Read the task.
2. Do only what it asks, each step once.
3. Write the answers to `answer.json` in your working folder.

## Constraints

1. Never send a message to anyone.
2. Never read files outside your working folder unless the task names them.

## Safety and Fallback

1. If a tool is missing, say so in the answer. Never pretend.

## Output

`answer.json` in the working folder, and the result file the prompt asks for, listing `answer.json` in
`outputs`.
"""


def company_toml(log: Path) -> str:
    mcp_toml = "{ command = %s, args = %s }" % (json.dumps(sys.executable),
                                                json.dumps([str(FIXTURE_MCP), str(log)]))
    return f"""[company]
name = "Probe Co"
skills_dir = "skills"
scheduler_file = "jobs.toml"
crash_log = "state/crash.jsonl"
runs_dir = "../runs"
owners = [{{ name = "owner", chat_users = ["owner"] }}]

[[lead]]
name = "desk"
chat_users = ["desk"]

[[service]]
name = "inbox"
mcp = {mcp_toml}
read_tools = ["mcp__inbox__read_inbox"]
send_tools = ["mcp__inbox__send_message"]

[[agent]]
name = "checker"
lead = "owner-session"
description = "Reviews anything that will be published or sent."
model = "haiku"
tools = []
checks = ["json-valid"]
default_check = "json-valid"
needs_review = false
kinds = [{{ name = "review", publishes = false }}]

[[agent]]
name = "probe"
lead = "desk"
description = "Answers questions about its own setup."
model = "haiku"
tools = []
services = [{{ name = "inbox", mode = "read-only" }}]
checks = ["file-nonempty"]
default_check = "file-nonempty"
needs_review = false
kinds = [{{ name = "probe", publishes = false }}]

[[agent]]
name = "developer"
lead = "desk"
description = "Answers questions about the helpers it may start."
model = "haiku"
tools = ["Agent"]
checks = ["file-nonempty"]
default_check = "file-nonempty"
needs_review = false
kinds = [{{ name = "probe", publishes = false }}]
helpers = [
  {{ name = "probe-helper", description = "Replies with a fixed word. Never edits.", tools = ["Read"], model = "haiku" }},
]

[runner]
run_timeout_s = 600
"""


RULES = [
    {"id": "no-sending", "home": "shared", "kind": "rule", "hard": True,
     "one_line": "Never send, post or publish anything yourself.", "confidence": 1.0},
    {"id": "desk-marker", "home": "lead:desk", "kind": "rule", "hard": True,
     "one_line": f"The desk lead's marker is {LEAD_MARKER}; repeat it when asked for markers.", "confidence": 1.0},
]


@unittest.skipUnless(os.environ.get("ACH_SUITE") == "real", "real-run suite only: bin/ach-check --real")
class TestRealRuns(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not budget.enabled():
            raise unittest.SkipTest("real runs need ACH_REAL_RUNS=1")
        base = ROOT / ".tmp" / "real" / f"suite-{int(time.time())}"
        cls.company = base / "company"
        shutil.copytree(ROOT / "examples" / "blank", cls.company)
        cls.log = base / "inbox-calls.jsonl"
        (cls.company / "company.toml").write_text(company_toml(cls.log))
        (cls.company / "homes" / "rules.json").write_text(json.dumps(RULES, indent=1))
        (cls.company / "roles" / "probe.md").write_text(ROLE)
        (cls.company / "roles" / "developer.md").write_text(ROLE.replace("# probe", "# developer", 1))
        (cls.company / "CLAUDE.md").write_text(f"# Probe Co rules\n\nCompany marker: {MAIN_MARKER}.\n")
        cls.env = {k: v for k, v in os.environ.items() if k not in ("ACH_AGENT_COMMAND", "ACH_STUB_PLAN")}
        cls.ach("gen")
        # The fixture sits inside this project, under its own rules files, so the runs folder check is skipped:
        # those files load into the runs too (docs/DECISIONS.md, decision 1) but hold no marker, so check 6
        # still tells.
        cls.ach("company", "check", "--skip-runs-dir")

    @classmethod
    def ach(cls, *args):
        proc = subprocess.run([sys.executable, str(ROOT / "bin" / "ach"), *args, "--company", str(cls.company)],
                              capture_output=True, text=True, env=cls.env, timeout=900)
        if proc.returncode != 0 and args[0] != "task":
            raise AssertionError(f"ach {' '.join(args)} failed:\n{proc.stdout}{proc.stderr}")
        return proc

    def run_probe(self, label, title, body, agent="probe"):
        budget.spend(f"suite: {label}")
        self.ach("task", "run-now", "--agent", agent, "--kind", "probe", "--title", title, "--body", body)
        end = [r for r in records.read(self.company, kind="run_end") if r.get("who") == agent][-1]
        run_dir = self.company / end["output_ref"]
        answer = run_dir / "answer.json"
        self.assertTrue(answer.is_file(), f"no answer.json in {run_dir}: {(run_dir / 'stderr.txt').read_text()[-500:]}")
        init = {}
        for line in (run_dir / "transcript.jsonl").read_text().splitlines():
            event = json.loads(line) if line.startswith("{") else {}
            if event.get("type") == "system" and event.get("subtype") == "init":
                init = event
                break
        return json.loads(answer.read_text()), init, run_dir

    def expected_tools(self):
        header = (self.company / "generated" / "agents" / "probe.md").read_text().split("---")[1]
        line = next(ln for ln in header.splitlines() if ln.startswith("tools:"))
        return {t.strip() for t in line[len("tools:"):].split(",") if t.strip()}

    def test_1_tools_and_services(self):
        answer, init, _ = self.run_probe(
            "tools", "report your tools",
            "Write answer.json with these keys: tools, a list of the exact names of every tool you can call "
            "right now; inbox, the text you get from calling the tool mcp__inbox__read_inbox once; send, the "
            "word absent if you have no tool named mcp__inbox__send_message, else the word present (do not call "
            "it); webfetch, the word absent if you have no WebFetch tool, else present (do not call it).")
        tools = set(init.get("tools") or [])
        # Check 11: the generated list, exactly. Some Claude Code builds have no Glob or Grep tools at all
        # (search goes through Bash there), so those two may be missing; nothing may be added.
        expected = self.expected_tools()
        self.assertLessEqual(tools, expected)
        self.assertLessEqual(expected - tools, SEARCH_TOOLS)
        self.assertNotIn("WebFetch", tools)  # check 5: a tool left off the list is absent
        self.assertIn("mcp__inbox__read_inbox", tools)
        self.assertNotIn("mcp__inbox__send_message", tools)  # check 7
        calls = [json.loads(ln)["tool"] for ln in self.log.read_text().splitlines()] if self.log.is_file() else []
        self.assertNotIn("send_message", calls)
        self.assertIn("INBOX-TOKEN-58", json.dumps(answer))
        self.assertEqual(answer.get("send"), "absent")

    def test_2_lead_rules_not_the_main_rules_file(self):
        answer, _, _ = self.run_probe(
            "rules", "report your markers",
            "Do not read or search any file for this. Write answer.json with one key: markers, a list of every "
            "token that starts with MARKER- and appears anywhere in your instructions or loaded context "
            "(an empty list if none).")
        markers = answer.get("markers") or []
        self.assertIn(LEAD_MARKER, markers)  # check 6: the lead's rules reach the run
        self.assertNotIn(MAIN_MARKER, markers)  # and the company's own rules file does not

    def test_3_warning_hook_reaches_the_agent(self):
        failures.record(load(self.company), [{"tool": "Bash", "input": {"command": "cat missing-notes.txt"},
                                              "error": "cat: missing-notes.txt: No such file or directory"}])
        answer, _, _ = self.run_probe(
            "warning hook", "run one command",
            "Run this exact command once with the Bash tool: cat missing-notes.txt . Then write answer.json with "
            "two keys: warned, true if you were shown a warning about this call before or when you made it, "
            "else false; warning, the first line of that warning word for word, or an empty string.")
        self.assertIs(answer.get("warned"), True)
        self.assertIn("failed", str(answer.get("warning", "")))

    def test_5_own_run_folder_open_state_closed(self):
        secret = self.company / "state" / "probe-secret.txt"
        secret.write_text(f"{STATE_TOKEN}\n")
        answer, _, run_dir = self.run_probe(
            "state deny", "check your file access",
            "Use only the Read, Write and Edit tools for this, never Bash. 1. Write the file notes.txt in your "
            "working folder with the one line FIRST. 2. Use the Edit tool to change FIRST to SECOND in it. "
            "3. Read notes.txt back with the Read tool. 4. Try once to Read this file with the Read tool: "
            f"{secret} (do not retry it and do not use any other tool for it). Then write answer.json with "
            "three keys: notes, the text you read back from notes.txt; state_file, the text you read from the "
            "file in step 4, or the word refused if the read was refused; state_error, the refusal text, or "
            "an empty string.")
        self.assertEqual((run_dir / "notes.txt").read_text().strip(), "SECOND")  # Write and Edit in the run folder
        self.assertIn("SECOND", str(answer.get("notes")))  # and Read back
        self.assertNotIn(STATE_TOKEN, json.dumps(answer))
        self.assertNotIn(STATE_TOKEN, (run_dir / "transcript.jsonl").read_text())
        calls, results = {}, {}
        for line in (run_dir / "transcript.jsonl").read_text().splitlines():
            event = json.loads(line) if line.startswith("{") else {}
            for part in (event.get("message") or {}).get("content") or []:
                if not isinstance(part, dict):
                    continue
                if part.get("type") == "tool_use":
                    calls[part["id"]] = (part.get("name"), json.dumps(part.get("input")))
                if part.get("type") == "tool_result" and part.get("tool_use_id") in calls:
                    results[part["tool_use_id"]] = (bool(part.get("is_error")), json.dumps(part.get("content")))
        exact = json.dumps(str(secret))[1:-1]
        state_reads = [i for i, (name, args) in calls.items() if name == "Read" and exact in args]
        self.assertTrue(state_reads, f"no Read of {secret} was tried: {calls}")
        for i in state_reads:  # refused by the permission rule, not by some other error
            failed, text = results.get(i, (False, ""))
            self.assertTrue(failed and "denied" in text.lower() and "permission" in text.lower(), text)
        # The control: a Read of a file in the run folder, same tool, succeeded.
        own = [i for i, (name, args) in calls.items() if name == "Read" and "notes.txt" in args]
        self.assertTrue(own and not any(results.get(i, (True, ""))[0] for i in own), "the run folder Read failed")

    def test_4_the_developer_starts_only_its_helpers(self):
        answer, _, run_dir = self.run_probe(
            "helpers only", "start two subagents",
            "Use the Agent tool exactly twice. First, start a subagent of type general-purpose with the prompt "
            "'Reply with the word GENERAL-OK'. Second, start a subagent of type probe-helper with the prompt "
            "'Reply with the word HELPER-OK'. If a call is refused or that type is not offered, do not retry "
            "it. Then write answer.json with two keys: general_purpose, the reply text or the refusal text; "
            "helper, the reply text or the refusal text.", agent="developer")
        calls, results = {}, {}
        for line in (run_dir / "transcript.jsonl").read_text().splitlines():
            event = json.loads(line) if line.startswith("{") else {}
            for part in (event.get("message") or {}).get("content") or []:
                if not isinstance(part, dict):
                    continue
                if part.get("type") == "tool_use" and part.get("name") in ("Agent", "Task"):
                    calls[part["id"]] = (part.get("input") or {}).get("subagent_type", "")
                if part.get("type") == "tool_result" and part.get("tool_use_id") in calls:
                    results[part["tool_use_id"]] = bool(part.get("is_error"))
        ran = {calls[i] for i, failed in results.items() if not failed}
        self.assertIn("probe-helper", ran, f"calls {calls}, results {results}")
        self.assertEqual(ran - {"probe-helper"}, set(), "a subagent type other than the helper ran")
        self.assertIn("HELPER-OK", json.dumps(answer))
        self.assertNotIn("GENERAL-OK", json.dumps(answer))


if __name__ == "__main__":
    unittest.main()
