"""Dry runs: one real `claude -p` run per example agent, on a copy of examples/harbor-bikes, nothing sent.

Usage: ACH_REAL_RUNS=1 python3 -m tests.real.dry_runs [agent ...]   (default: all eight, in table order)

Each run is counted by tests/real/budget.py before it starts. The copy lives under `.tmp/real/`. Every
service is replaced by harness/testing/fixture_mcp.py with made-up answers, the outbound adapters are the
example's fakes, and send tools are never generated onto an agent. Each task is written from the agent's own
job or skill description (design check 14). The checker's run reviews the content-writer's real work, so the
content-writer runs first.

| # | Agent | Task | Pass when the task ends |
|---|---|---|---|
| 1 | content-writer | product guide for one catalog item | waiting for the checker |
| 2 | checker | review of that guide | with a verdict: done, or back to open with reasons |
| 3 | social | one post for a listed sale | waiting for the checker |
| 4 | support-inbox | inbox triage | waiting for the checker (the agent has needs_review = true) |
| 5 | finance | weekly margin note | done |
| 6 | ops | a failed diagnose-only job | done, or the agent's own question to a person |
| 7 | developer | a small report script | waiting for the checker |
| 8 | marketing-lead | a campaign of a guide and a post | waiting for the parts it filed, all for agents it leads |

A run also fails when any fixture service logged a call to a tool that is not one of the agent's own.
It prints one line per agent, `Dry run: <sha256 of the role file> <run id> pass|fail`, plus the reason;
the person running it copies the line into roles/reviews/<agent>.md. This module never edits the example.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import tomllib
from pathlib import Path

from harness.board import actions, db
from harness.board import tasks as board
from harness.company.table import load
from harness.runner import run
from tests.real import budget

ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = ROOT / "examples" / "harbor-bikes"
FIXTURE_MCP = ROOT / "harness" / "testing" / "fixture_mcp.py"

ANSWERS = {
    "drive": {
        "list_files": "drafts/brand-notes.md\ndrafts/post-ideas.md",
        "read_file": "Brand notes: friendly, plain words, one idea per post, no countdowns, no pressure wording.",
        "create_draft": "Draft saved in the drafts folder. Nobody sees it until a person shares it.",
        "update_file": "File updated.",
    },
    "email": {
        "search": ("2 unread messages. id m-101 from rider.one@example.com, subject 'Helmet size?'. "
                   "id m-102 from rider.two@example.com, subject 'Where is my order HB-5521?'."),
        "read_message": ("Message m-101. From: rider.one@example.com. Subject: Helmet size? Body: My head is 57 cm. "
                         "Which Air Shell size should I buy? Message m-102. From: rider.two@example.com. "
                         "Subject: Where is my order HB-5521? Body: I ordered a week ago. When will it arrive?"),
        "create_draft": "Draft saved in the same thread. Nothing was sent.",
        "add_label": "Label added.",
    },
    "orders": {
        "lookup_order": ("Order HB-5521: placed 2026-12-22 by rider.two@example.com. Status: shipped 2026-12-27. "
                         "Tracking number HB-TRK-88412."),
    },
    "browser": {
        "open_page": "Page loaded: Harbor Bikes home page, title 'Harbor Bikes', 3 product cards.",
        "screenshot": "Screenshot taken.",
    },
}

# agent, kind, title, body, end states that pass (needs_person passes only after the agent's own question)
TASKS = [
    ("content-writer", "product-guide", "Product guide: Air Shell helmet",
     "Write the product guide for the Air Shell helmet (HB-HELMET-AIR in exports/catalog.csv): sizes and who "
     "each size suits, in at most 250 words.", ("review",)),
    ("checker", "", "", "", ("done", "open")),
    ("social", "post", "Post: helmet sale",
     "Draft one post for the harbor-street shop account about the helmet sale in exports/sales.csv.", ("review",)),
    ("support-inbox", "triage", "Inbox sweep",
     "Sweep the shop inbox: tag each unread message and make a reply task for each one that needs a reply.",
     ("review",)),  # every support-inbox task goes to the checker: the agent has needs_review = true
    ("finance", "report", "Margin note: week 2026-W51",
     "Write the weekly margin note for week 2026-W51 from exports/margins/: margin per shop, and the gap "
     "between the shops.", ("done",)),
    ("ops", "job-failure", "Job stock-sync failed",
     "Job stock-sync (scripts/stock-sync.sh) failed at 2026-12-30T01:00:00Z with exit code 1. Last output lines:\n"
     "stock-sync: store answered 401 Unauthorized\nstock-sync: 0 of 6 rows copied", ("done", "needs_person")),
    ("developer", "script", "Script: products out of stock",
     "Write scripts/out-of-stock.sh: it prints each product and shop with zero stock in exports/stock.csv, one "
     "per line, and exits 0.", ("review",)),
    ("marketing-lead", "campaign", "Campaign: helmet sale week",
     "A helmet sale week for the harbor-street shop: a short care guide for the Air Shell helmet "
     "(HB-HELMET-AIR in exports/catalog.csv) and one post for the harbor-street account about the helmet sale "
     "in exports/sales.csv.", ("open",)),  # open: waiting for the parts it filed (checked below)
]


def make_copy(base: Path) -> tuple[Path, dict[str, Path]]:
    company = base / "company"
    # integrations.toml is left out: its router address is made up, and a real run must reach a real model.
    shutil.copytree(EXAMPLE, company, ignore=shutil.ignore_patterns("state", "generated", "integrations.toml"))
    table_file = company / "company.toml"
    text = table_file.read_text(encoding="utf-8")
    text = re.sub(r'^runs_dir = ".*"$', 'runs_dir = "../runs"', text, count=1, flags=re.M)
    logs = {}
    for service in tomllib.loads(text).get("service", []):
        name = service["name"]
        answers = base / f"{name}-answers.json"
        answers.write_text(json.dumps(ANSWERS[name], indent=1), encoding="utf-8")
        logs[name] = base / f"{name}-calls.jsonl"
        entry = "{ command = %s, args = %s }" % (json.dumps(sys.executable),
                                                 json.dumps([str(FIXTURE_MCP), str(logs[name]), str(answers)]))
        text, count = re.subn(r'(name = "%s"\n)mcp = .*\n' % re.escape(name), r"\g<1>mcp = %s\n" % entry.replace(
            "\\", "\\\\"), text, count=1)
        if count != 1:
            raise SystemExit(f"could not replace the mcp entry of service {name}")
    table_file.write_text(text, encoding="utf-8")
    for args in (["gen"], ["company", "check", "--skip-runs-dir"]):
        proc = subprocess.run([sys.executable, str(ROOT / "bin" / "ach"), *args, "--company", str(company)],
                              capture_output=True, text=True, check=False)
        if proc.returncode != 0:
            raise SystemExit(f"ach {' '.join(args)} failed:\n{proc.stdout}{proc.stderr}")
    return company, logs


def own_tools(company: Path, agent: str) -> set[str]:
    header = (company / "generated" / "agents" / f"{agent}.md").read_text(encoding="utf-8").split("---")[1]
    line = next(ln for ln in header.splitlines() if ln.startswith("tools:"))
    return {t.strip() for t in line[len("tools:"):].split(",") if t.strip()}


def calls_since(logs: dict[str, Path], marks: dict[str, int]) -> list[str]:
    names = []
    for service, log in logs.items():
        lines = log.read_text(encoding="utf-8").splitlines() if log.is_file() else []
        names += [f"mcp__{service}__{json.loads(ln)['tool']}" for ln in lines[marks.get(service, 0):]]
    return names


def marks_now(logs: dict[str, Path]) -> dict[str, int]:
    return {s: len(p.read_text(encoding="utf-8").splitlines()) if p.is_file() else 0 for s, p in logs.items()}


def dry_run(company: Path, logs: dict[str, Path], spec: tuple, guide_task: str) -> tuple[str, str, str]:
    agent, kind, title, body, passing = spec
    table = load(company)
    conn = db.connect(company)
    try:
        if agent == "checker":
            if not guide_task or board.get(conn, guide_task)["state"] != "review":
                return "", "fail", "no content-writer work waiting for review"
            task_id, checker = guide_task, True
            board.take(conn, task_id, from_state="review", to_state="reviewing")
        else:
            task_id = actions.add(conn, table, who=actions.default_who(table, None), agent=agent, title=title,
                                  source="command", body=body, kind=kind)["id"]
            checker = False
            board.take(conn, task_id, from_state="open", to_state="taken")
    finally:
        conn.close()
    marks = marks_now(logs)
    budget.spend(f"dry run: {agent}")
    outcome = run.run_task(company, task_id, checker=checker)
    foreign = [name for name in calls_since(logs, marks) if name not in own_tools(company, agent)]
    if foreign:
        return outcome.run_id, "fail", f"called tools that are not its own: {foreign}"
    if outcome.state not in passing:
        return outcome.run_id, "fail", f"ended {outcome.state}: {outcome.reason}"
    if outcome.state == "needs_person" and not outcome.reason.startswith("agent question"):
        return outcome.run_id, "fail", f"sent to a person by the runner: {outcome.reason}"
    if agent == "marketing-lead":
        conn = db.connect(company)
        try:
            step = board.get(conn, task_id)["lead_step"]
            filed = [(t["agent"], t["kind"]) for t in board.list_tasks(conn) if t["parent_id"] == task_id]
        finally:
            conn.close()
        if step != "waiting" or not filed or any(a not in ("content-writer", "social") for a, _ in filed):
            return outcome.run_id, "fail", f"the lead filed no usable parts: step {step!r}, parts {filed}"
        return outcome.run_id, "pass", f"delegated {filed}"
    return outcome.run_id, "pass", f"ended {outcome.state}: {outcome.reason}"


def main(argv: list[str]) -> int:
    if not budget.enabled():
        sys.exit("dry runs need ACH_REAL_RUNS=1")
    wanted = argv or [spec[0] for spec in TASKS]
    unknown = set(wanted) - {spec[0] for spec in TASKS}
    if unknown:
        sys.exit(f"unknown agents: {sorted(unknown)}")
    if "checker" in wanted and "content-writer" not in wanted:
        sys.exit("the checker's dry run reviews the content-writer's work: name both")
    base = ROOT / ".tmp" / "real" / f"dry-{int(time.time())}"
    base.mkdir(parents=True)
    company, logs = make_copy(base)
    env_clean = {"ACH_AGENT_COMMAND", "ACH_STUB_PLAN"}
    for key in env_clean:
        os.environ.pop(key, None)
    guide_task, summary = "", []
    for spec in TASKS:
        agent = spec[0]
        if agent not in wanted:
            continue
        run_id, verdict, reason = dry_run(company, logs, spec, guide_task)
        if agent == "content-writer":
            conn = db.connect(company)
            try:
                guide_task = next(t["id"] for t in board.list_tasks(conn) if t["agent"] == "content-writer")
            finally:
                conn.close()
        role = (EXAMPLE / "roles" / f"{agent}.md").read_text(encoding="utf-8")
        digest = hashlib.sha256(role.encode("utf-8")).hexdigest()
        summary.append({"agent": agent, "run_id": run_id, "verdict": verdict, "reason": reason})
        print(f"{agent}: Dry run: {digest} {run_id or 'none'} {verdict}\n  {reason[:300]}", flush=True)
    (base / "summary.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")
    print(f"copy and runs: {base.relative_to(ROOT)}")
    return 0 if all(s["verdict"] == "pass" for s in summary) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
