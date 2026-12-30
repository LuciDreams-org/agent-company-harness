"""Owner corrections: the most trusted signal of the nightly skill loop (design section 9, item 1).

`ach notes correct --text "..." [--skill <skill>]` appends one line to `memory/corrections.jsonl`. Only an
owner may write one, and never from inside an agent run. A correction that names a skill becomes that
skill's lesson word for word the same night, so it is at most 150 characters (the lesson limit).
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from harness import records
from harness.board import reach
from harness.company.table import Company
from harness.memory import notes

FILE = "memory/corrections.jsonl"
LESSON_CHARS = 150
MAX_CHARS = 300
RUN_MARKER = "ACH_RUN_ID"


def path(company: Company) -> Path:
    return company.root / FILE


ROLE = "role"


def _again(company: Company, agent: str, again: str, clean: str) -> str:
    """What the agent already held on this matter: the note id or `role` the owner names, or `same text` for
    an earlier correction of this agent with the same words. Empty when it is a first correction."""
    if again:
        if not agent:
            raise notes.NoteError("--again needs --agent: the agent that already held the note or rule")
        if again == ROLE:
            return ROLE
        target, _ = notes.find(company, again)  # raises NoteError for an unknown id
        held = (f"log:{agent}", f"short:{agent}", "shared")
        if target not in held and not target.startswith("skill:"):
            raise notes.NoteError(f"note {again} is in {target}, which {agent} does not read")
        return again
    if agent:
        earlier = path(company)
        for line in earlier.read_text(encoding="utf-8").splitlines() if earlier.is_file() else []:
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if isinstance(entry, dict) and entry.get("agent") == agent and \
                    str(entry.get("text", "")).casefold() == clean.casefold():
                return "same text"
    return ""


def add(company: Company, text: str, *, who: str, skill: str = "", agent: str = "", again: str = "") -> dict:
    """`agent`: the agent the correction is for. `again`: the id of a note it already held on the matter, or
    `role` for its role file. A correction for an agent on a matter it already held is the strongest drain
    of its trust score (harness/scores/trust.py)."""
    if os.environ.get(RUN_MARKER):
        raise notes.NoteError("corrections are refused inside an agent run")
    if not reach.is_owner(company, who):
        raise notes.NoteError(f"only an owner may write a correction, not {who}")
    clean = notes.clean_line(text, MAX_CHARS + 1)
    if not clean:
        raise notes.NoteError("a correction needs text")
    if agent:
        company.agent(agent)  # raises CompanyError for an agent not on the roster
    held = _again(company, agent, again, clean)
    if skill:
        if skill not in notes.skill_folders(company):
            raise notes.NoteError(f"no such skill in the skills folder: {skill}")
        if len(clean) > LESSON_CHARS:
            raise notes.NoteError(f"a correction for a skill is at most {LESSON_CHARS} characters (it becomes the "
                                  "lesson word for word)")
    elif len(clean) > MAX_CHARS:
        raise notes.NoteError(f"a correction is at most {MAX_CHARS} characters")
    entry = {"ts": records.now_iso(), "who": who, "text": clean, "skill": skill, "agent": agent, "again": held}
    target = path(company)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("a", encoding="utf-8") as out:
        out.write(json.dumps(entry) + "\n")
    records.write(company.root, "note", who=who, what=f"owner correction: {clean}",
                  detail={"layer": "correction", "skill": skill, "agent": agent, "again": held})
    return entry


def of_day(company: Company, day: str) -> list[dict]:
    """Corrections written on a UTC day (YYYY-MM-DD), in order."""
    target = path(company)
    if not target.is_file():
        return []
    found = []
    for line in target.read_text(encoding="utf-8").splitlines():
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if isinstance(entry, dict) and str(entry.get("ts", "")).startswith(day) and isinstance(entry.get("text"), str):
            found.append(entry)
    return found
