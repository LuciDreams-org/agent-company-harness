"""Feedback after go-live (design section 4): judge, diagnose, propose. An owner decides.

| # | Step | What it does |
|---|---|---|
| 1 | Count | Rejected reviews (the checker's reasons) and failed runs (exit code not 0) per agent over the last days. Saved as `state/reports/rejects-<day>.md`. No model. |
| 2 | Diagnose | For the agents with the most problems (at least 2, at most 2 agents), one model call with no tools reads the role file and the reasons and proposes exact line changes. |
| 3 | Check | The script keeps a change only when its old line is in the role file exactly once and is not the title, the version line or a heading, and its new line is one plain line of at most 300 characters. At most 5 changes an agent. |
| 4 | Decide | Proposals wait in `state/roles/proposals.json`. `ach roles accept <id>` (owner only) makes the change, gives the file the next version number and today's date, and writes the generated files again. `ach roles drop <id>` drops it. Nothing is applied automatically. |
"""

from __future__ import annotations

import fcntl
import json
import os
import secrets
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

from harness import model, records
from harness.board import reach
from harness.company.table import Company, load
from harness.generator import build
from harness.memory.notes import clean_line
from harness.roles.check import VERSION_RE, role_format

MIN_PROBLEMS = 2
MAX_AGENTS = 2
MAX_CHANGES = 5
LINE_CHARS = 300
MAX_REASONS = 30

PROMPT = """You improve one agent's role file from the reasons its work was rejected or failed. You have no
tools. Answer with one JSON object only.

Propose exact line changes: copy a line of the role file exactly as "old", and write its replacement as
"new" (one line). Change only lines that the reasons show are missing, wrong or unclear. Never change the
title, the version line or a heading. At most {limit} changes.

Answer: {{"changes": [{{"old": "<exact line>", "new": "<new line>", "why": "<which reasons, short>"}}]}}

Agent: {agent}
Rejected reviews: {rejects}. Failed runs: {fails}.

Reasons (one per line):
{reasons}

Role file:
{role}
"""


class RoleChangeError(ValueError):
    """A role change the rules refuse."""


@dataclass
class Tally:
    rejects: int = 0
    fails: int = 0
    reasons: list[str] = field(default_factory=list)

    @property
    def problems(self) -> int:
        return self.rejects + self.fails


def role_path(company: Company, agent: str) -> Path:
    company.agent(agent)  # raises CompanyError for an agent not on the roster
    path = company.root / "roles" / f"{agent}.md"
    if not path.is_file() or path.is_symlink():
        raise RoleChangeError(f"{agent} has no role file at roles/{agent}.md")
    return path


def count(company: Company, days: int, now: datetime | None = None) -> dict[str, Tally]:
    since = ((now or datetime.now(UTC)) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    tallies: dict[str, Tally] = defaultdict(Tally)
    reviews: set[tuple[str, str, str]] = set()
    for r in records.read(company.root, kind="note", since=since):
        detail = r.get("detail") or {}
        agent = str(detail.get("agent", ""))
        if detail.get("layer") == "rejection" and agent in company.agents:
            reviews.add((agent, str(r.get("task_id", "")), str(r.get("run_id", ""))))
            tallies[agent].reasons.append(f"rejected: {clean_line(r['what'], 300)}")
    for agent, _task, _run in reviews:
        tallies[agent].rejects += 1
    ends = list(records.read(company.root, kind="run_end", since=since))
    stopped = {r.get("run_id") for r in ends if r.get("ended") == "stopped by owner"}  # not the agent's failure
    for r in ends:
        agent = str(r.get("who", ""))
        if agent in company.agents and r.get("ended") not in (0, "0") and r.get("run_id") not in stopped:
            tallies[agent].fails += 1
            tallies[agent].reasons.append(f"run failed: exit {r.get('ended')} on task {r.get('task_id', '')}")
    return dict(tallies)


def count_report(company: Company, tallies: dict[str, Tally], days: int, now: datetime) -> Path:
    lines = [f"# Rejected and failed work, last {days} days ({now.strftime('%Y-%m-%d')})", "",
             "| # | Agent | Rejected reviews | Failed runs |", "|---|---|---|---|"]
    ranked = sorted(tallies.items(), key=lambda kv: (-kv[1].problems, kv[0]))
    lines += [f"| {i} | {agent} | {t.rejects} | {t.fails} |" for i, (agent, t) in enumerate(ranked, start=1)]
    if not ranked:
        lines.append("| 1 | (none) | 0 | 0 |")
    for agent, t in ranked:
        lines += ["", f"## {agent}", ""] + [f"{i}. {r}" for i, r in enumerate(t.reasons[:MAX_REASONS], start=1)]
    path = company.state / "reports" / f"rejects-{now.strftime('%Y-%m-%d')}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def protected(line: str) -> bool:
    text = line.strip()
    return not text or text.startswith("#") or bool(VERSION_RE.match(text))


def refusal(role: str, change: object) -> str:
    if not isinstance(change, dict):
        return "a change that is not an object"
    old, new = change.get("old"), change.get("new")
    if not isinstance(old, str) or not isinstance(new, str):
        return "old and new must be text"
    matches = [ln for ln in role.split("\n") if ln == old]  # "\n" only: other line breaks stay inside a line
    if len(matches) != 1:
        return f"the old line is in the role file {len(matches)} times, not once"
    if protected(old):
        return "the title, the version line, a heading or an empty line is never changed"
    if "\n" in new.strip() or len(new) > LINE_CHARS or clean_line(new, LINE_CHARS + 1) != new.strip():
        return f"the new line must be one plain line of at most {LINE_CHARS} characters"
    if protected(new) or new.strip() == old.strip():
        return "the new line is empty, a heading, a version line or the same as the old one"
    return ""


class _Store:
    """`state/roles/proposals.json`, read and written under one lock."""

    def __init__(self, company: Company) -> None:
        self.path = company.state / "roles" / "proposals.json"
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def __enter__(self) -> _Store:
        self.handle = (self.path.parent / ".lock").open("a")
        fcntl.flock(self.handle, fcntl.LOCK_EX)
        try:
            data = json.loads(self.path.read_text(encoding="utf-8")) if self.path.is_file() else []
            fields = ("id", "agent", "old", "new", "status")
            if not isinstance(data, list) or not all(
                    isinstance(p, dict) and all(isinstance(p.get(f), str) for f in fields) for p in data):
                raise ValueError(f"not a list of proposals, each with {', '.join(fields)}")
        except ValueError as exc:  # never read as empty: the next save would wipe every proposal
            self.__exit__()
            raise RoleChangeError(f"{self.path.name} is not readable: {exc}") from None
        self.items: list[dict] = data
        return self

    def save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.items, indent=2) + "\n", encoding="utf-8")
        tmp.replace(self.path)

    def __exit__(self, *exc: object) -> None:
        fcntl.flock(self.handle, fcntl.LOCK_UN)
        self.handle.close()


def proposals(company: Company, status: str = "proposed") -> list[dict]:
    with _Store(company) as store:
        return [p for p in store.items if not status or p.get("status") == status]


def propose(company: Company, *, days: int = 7, now: datetime | None = None) -> list[str]:
    """Count, then diagnose the agents with the most problems. Returns one line per step."""
    now = now or datetime.now(UTC)
    tallies = count(company, days, now)
    path = count_report(company, tallies, days, now)
    out = [f"counts saved: {path.relative_to(company.root).as_posix()}"]
    ranked = sorted((kv for kv in tallies.items() if kv[1].problems >= MIN_PROBLEMS),
                    key=lambda kv: (-kv[1].problems, kv[0]))[:MAX_AGENTS]
    if not ranked:
        return [*out, f"no agent has {MIN_PROBLEMS} or more rejected or failed tasks: nothing to diagnose"]
    for agent, tally in ranked:
        role = role_path(company, agent).read_text(encoding="utf-8")
        prompt = PROMPT.format(limit=MAX_CHANGES, agent=agent, rejects=tally.rejects, fails=tally.fails,
                               reasons="\n".join(tally.reasons[:MAX_REASONS]), role=role)
        answer = model.ask_json(company.root, dict(company.adapters), prompt, who="job:weekly-feedback")
        changes = answer.get("changes", [])
        if not isinstance(changes, list):
            out.append(f"{agent}: refused the answer: changes must be a list")
            continue
        kept = 0
        with _Store(company) as store:
            mine = [p for p in store.items if p.get("agent") == agent]
            waiting = {p["old"] for p in mine if p.get("status") == "proposed"}
            dropped = {(p["old"], p["new"]) for p in mine if p.get("status") == "dropped"}
            for change in changes:
                why_not = refusal(role, change)
                if not why_not and change["old"] in waiting:
                    why_not = "a change of that line is already waiting for an owner"
                if not why_not and (change["old"], change["new"].strip()) in dropped:
                    why_not = "an owner dropped this same change before"
                if not why_not and kept >= MAX_CHANGES:
                    why_not = f"at most {MAX_CHANGES} changes an agent"
                if why_not:
                    out.append(f"{agent}: refused a change: {why_not}")
                    continue
                kept += 1
                waiting.add(change["old"])
                item = {"id": f"p-{secrets.token_hex(4)}", "agent": agent, "old": change["old"],
                        "new": change["new"].strip(), "why": clean_line(change.get("why", ""), LINE_CHARS),
                        "status": "proposed", "made": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
                        "counts": {"rejects": tally.rejects, "fails": tally.fails}}
                store.items.append(item)
                records.write(company.root, "role_change", who="job:weekly-feedback",
                              what=f"proposed {item['id']} for {agent}: {item['new']}"[:300], ended="proposed",
                              detail={"id": item["id"], "agent": agent})
                out.append(f"{agent}: proposed {item['id']}: {item['old'][:60]!r} to {item['new'][:60]!r}")
            store.save()
    return out


def _decide(company: Company, proposal_id: str, who: str) -> None:
    if os.environ.get("ACH_RUN_ID"):
        raise RoleChangeError("role changes are refused inside an agent run")
    if not reach.is_owner(company, who):
        raise RoleChangeError(f"only an owner decides role changes, not {who}")


def accept(company: Company, proposal_id: str, *, who: str, today: str | None = None) -> str:
    """Make one proposed change, with the next version number and today's date. Returns the new version line."""
    _decide(company, proposal_id, who)
    day = today or datetime.now(UTC).strftime("%Y-%m-%d")
    with _Store(company) as store:
        item = next((p for p in store.items if p.get("id") == proposal_id), None)
        if item is None or item.get("status") != "proposed":
            state = item.get("status") if item else "unknown"
            raise RoleChangeError(f"proposal {proposal_id} is {state}: only a proposed change is accepted")
        path = role_path(company, item["agent"])
        old_text = path.read_text(encoding="utf-8")
        why_not = refusal(old_text, item)
        if why_not:
            raise RoleChangeError(f"the role file changed since the proposal: {why_not}")
        version = VERSION_RE.search(old_text)
        if version is None:
            raise RoleChangeError(f"{path.name} has no version line")
        new_version = f"Version {int(version.group(1)) + 1}, {day}"
        # Split and join on "\n" only, so every other line of the file stays byte for byte as it was.
        new_text = "\n".join(item["new"] if ln == item["old"] else ln for ln in old_text.split("\n"))
        version = VERSION_RE.search(new_text)  # found again: the changed line may sit before it
        new_text = new_text[:version.start()] + new_version + new_text[version.end():]
        problems = role_format(item["agent"], new_text)
        if problems:
            raise RoleChangeError(f"the changed file would fail the role check: {problems[0]}")
        path.write_text(new_text, encoding="utf-8")
        try:
            build.write(load(company.root))  # the generated agent file holds the role file
        except Exception as exc:
            path.write_text(old_text, encoding="utf-8")  # all or nothing: the proposal stays open
            try:
                build.write(load(company.root))
            except Exception as again:  # say both; the role file is already back
                raise RoleChangeError(f"the generated files could not be written ({exc}); the role file is back "
                                      f"as it was, but `ach gen` failed too ({again}): run it by hand") from again
            raise RoleChangeError(f"the generated files could not be written, nothing changed: {exc}") from exc
        item.update(status="accepted", decided_by=who, version=new_version)
        store.save()
    records.write(company.root, "role_change", who=who, what=f"accepted {proposal_id} for {item['agent']}: "
                  f"{new_version}"[:300], ended="accepted", output_ref=f"roles/{item['agent']}.md",
                  detail={"id": proposal_id, "agent": item["agent"], "version": new_version})
    return new_version


def drop(company: Company, proposal_id: str, *, who: str) -> None:
    _decide(company, proposal_id, who)
    with _Store(company) as store:
        item = next((p for p in store.items if p.get("id") == proposal_id), None)
        if item is None or item.get("status") != "proposed":
            raise RoleChangeError(f"proposal {proposal_id} is not waiting for a decision")
        item.update(status="dropped", decided_by=who)
        store.save()
    records.write(company.root, "role_change", who=who, what=f"dropped {proposal_id} for {item['agent']}",
                  ended="dropped", detail={"id": proposal_id, "agent": item["agent"]})
