"""`ach approve agents`: the approver pass, a job in the company scheduler (design section 17).

Each pass, in this order:

1. Takes back an approver agent's approve that is not carried out when agent approval is off or the
   table no longer names that approver, and sends a request whose approver run never ended to the owners.
2. For each request an owner could approve now that the table hands to an approver agent (oldest first,
   at most MAX_PER_PASS): sends it to the owners when a rule says so (`harness/approvals/agents.py`),
   otherwise starts one run of the approver agent for it, in its own empty folder, like any run.
3. Carries out each agent's approve whose wait has passed (`wait_minutes`; 0 carries it out in this pass).

A run that fails, times out, has a failed facts step or a result that cannot be read sends the request
to the owners. The approver's run is its own run: a `run_end` record with `approver_run` in its detail.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from harness import records
from harness.approvals import agents, requests
from harness.board import db
from harness.board import tasks as board
from harness.company.table import Approver, Company, load
from harness.integrations import config as integrations
from harness.runner import prompt as prompts
from harness.runner import run, transcript

MAX_PER_PASS = 5


def verdict_lines(company: Company, task_id: str) -> list[str]:
    """The checker's latest verdict on the task and its reasons, as the records hold them."""
    latest: dict | None = None
    reasons: dict[str, list[str]] = {}
    for r in records.read(company.root, task_id=task_id):
        if r.get("who") != "checker":
            continue
        if r.get("kind") == "verdict":
            latest = r
        elif r.get("kind") == "message" and str(r.get("what", "")).startswith("rejected: "):
            reasons.setdefault(str(r.get("run_id", "")), []).append(str(r["what"]))
    if latest is None:
        return []
    detail = latest.get("detail") if isinstance(latest.get("detail"), dict) else {}
    lines = [f"round {detail.get('round', '?')}: {latest.get('what', '')}"]
    return lines + reasons.get(str(latest.get("run_id", "")), [])


class NoAnswer(Exception):
    """The approver run gave no usable answer; the message is the harness's reason."""


def read_answer(run_dir: Path, exit_code: int) -> tuple[str, str]:
    """(decision, reason) from the run's result.json. Raises NoAnswer when it cannot be used."""
    if exit_code != 0:
        raise NoAnswer(f"the approver run ended with exit code {exit_code}")
    try:
        result = json.loads((run_dir / "result.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise NoAnswer("the approver run wrote no readable result.json") from exc
    if not isinstance(result, dict) or result.get("status") != "done":
        raise NoAnswer("the approver run did not finish with status done")
    decision, reason = result.get("decision"), result.get("reason")
    if decision not in agents.DECISIONS or not isinstance(reason, str) or not reason.strip():
        raise NoAnswer("the approver's result has no decision (approve, deny or owner) with a reason")
    return decision, reason


def answer(conn, company: Company, approval: dict, row: Approver) -> str:
    """One approver run for one claimed request, and its answer applied."""
    task = board.get(conn, approval["task_id"])
    copy = company.root / approval["draft_path"]
    data = copy.read_bytes() if copy.is_file() and not copy.is_symlink() else b""
    if hashlib.sha256(data).hexdigest() != approval["draft_hash"]:  # the agent sees only the filed bytes
        return agents.apply(conn, company, approval, row, "owner", "the draft copy changed after it was filed",
                            "", harness_reason=True)
    lines = requests.draft_lines(company, approval["kind"], data.decode("utf-8"))
    text = prompts.build_approver(company.root, row.agent, closed=board.last_closed(conn, row.agent), task=task,
                                  approval=approval, draft_lines=lines,
                                  verdict_lines=verdict_lines(company, task["id"]))
    run_id = board.new_id("r")
    extra = integrations.for_run(company, row.agent)
    run_dir = run.prepare_run_dir(company, row.agent, run_id, text, extra)
    exit_code, duration = run.execute(company, row.agent, run_dir, approval["id"], run_id, extra.env)
    run._copy_facts_log(company, row.agent, task["id"], run_id, run_dir)
    failed_facts = run._facts_failure(run_dir)
    facts = transcript.parse(run_dir / "transcript.jsonl")
    detail: dict = {"approver_run": True, "approval_id": approval["id"]}
    if facts.usage:
        detail["usage"] = facts.usage
    records.write(company.root, "run_end", who=row.agent, what=f"approver run for {approval['id']}",
                  task_id=task["id"], run_id=run_id, input_ref=run._rel(company, run_dir / "prompt.md"),
                  output_ref=run._rel(company, run_dir), tools_used=facts.tools_used, ended=exit_code,
                  duration_s=duration, detail=detail)
    try:
        if failed_facts is not None:
            raise NoAnswer(f"the facts step of the approver run failed ({failed_facts})")
        decision, reason = read_answer(run_dir, exit_code)
    except NoAnswer as exc:
        return agents.apply(conn, company, approval, row, "owner", str(exc), run_id, harness_reason=True)
    return agents.apply(conn, company, approval, row, decision, reason, run_id)


def run_pass(company_root: Path) -> list[str]:
    company = load(Path(company_root).resolve())
    conn = db.connect(company.root)
    try:
        lines = agents.take_back(conn, company)
        if company.agent_approval:
            requests.withdraw_stale(conn, company)
            for approval in agents.due_requests(conn, company)[:MAX_PER_PASS]:
                row = company.approver_for(approval["kind"], approval["agent"])
                if row is None:
                    continue
                why = agents.reason_for_owners(conn, company, approval, row, agents._now())
                if why:
                    if agents.to_owners(conn, company, approval, why):
                        lines.append(f"request {approval['id']} goes to an owner: {why}")
                    continue
                if not agents.claim(conn, approval, agents._now()):
                    continue
                try:
                    lines.append(answer(conn, company, approval, row))
                except Exception as exc:  # noqa: BLE001 (any failure sends the request to an owner, never leaves it held)
                    why = f"the approver run failed: {type(exc).__name__}: {exc}"[:300]
                    agents.to_owners(conn, company, approval, why, from_step="running")
                    lines.append(f"request {approval['id']} goes to an owner: {why}")
        else:
            lines.append("agent approval is off ([approvals] agent_approval): every request waits for an owner")
        lines += agents.carry_out_due(conn, company)
    finally:
        conn.close()
    return lines
