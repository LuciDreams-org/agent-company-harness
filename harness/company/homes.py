"""Homes of skills, rules and facts, joined to the skills index (docs/COMPANY-TABLE.md section 6).

Every skill, rule and fact has exactly one home: an agent, `lead:<lead>`, `shared`, `owner-session`
(the owners' own chat, reaching no agent) or `project:<folder>` (outside the roster).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

from harness.company.table import NAME_RE, Company, CompanyError, one_line, plain_path

ENTRY_KINDS = ("rule", "reference")
ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,99}")


@dataclass(frozen=True)
class Entry:
    id: str
    home: str
    kind: str
    hard: bool
    one_line: str
    note: str = ""


@dataclass(frozen=True)
class Skill:
    id: str
    home: str
    path: str  # relative to the company folder
    desc: str


@dataclass(frozen=True)
class Homes:
    skills: tuple[Skill, ...]
    rules: tuple[Entry, ...]  # kind "rule"
    facts: tuple[Entry, ...]  # kind "reference" in rules.json


def _load_list(path: Path) -> list:
    if not path.is_file():
        raise CompanyError(f"missing {path.name}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise CompanyError(f"{path.name}: not valid JSON: {exc}") from exc
    if not isinstance(data, list) or not all(isinstance(e, dict) for e in data):
        raise CompanyError(f"{path.name}: must be a list of objects")
    return data


def check_home(company: Company, home: str, where: str) -> None:
    if home in ("shared", "owner-session") or home in company.agents:
        return
    if home.startswith("lead:"):
        lead = home[5:]
        if lead == "owner-session":
            raise CompanyError(f"{where}: home lead:owner-session is not allowed; use owner-session")
        if lead not in company.leads:
            raise CompanyError(f"{where}: unknown lead in home {home}")
        return
    if home.startswith("project:") and NAME_RE.fullmatch(home[8:]):
        return
    raise CompanyError(f"{where}: unknown home {home!r}")


def _entry(company: Company, data: dict, where: str) -> Entry:
    entry_id = data.get("id")
    if not isinstance(entry_id, str) or not ID_RE.fullmatch(entry_id):
        raise CompanyError(f"{where}: every entry needs an id of letters, digits, dashes and underscores")
    where = f"{where} {entry_id}"
    home, kind = data.get("home"), data.get("kind")
    if not isinstance(home, str):
        raise CompanyError(f"{where}: home must be a string")
    check_home(company, home, where)
    if kind not in ENTRY_KINDS:
        raise CompanyError(f"{where}: kind must be one of {ENTRY_KINDS}")
    if not isinstance(data.get("hard"), bool):
        raise CompanyError(f"{where}: hard must be true or false")
    text = data.get("one_line")
    if not isinstance(text, str) or not text.strip() or not one_line(text):
        raise CompanyError(f"{where}: one_line must be one non-empty line")
    note = data.get("note", "")
    if not isinstance(note, str) or (note and not plain_path(note)):
        raise CompanyError(f"{where}: note must be a plain path, like facts/<name>.md")
    return Entry(entry_id, home, kind, data["hard"], text.strip(), note)


def load_homes(company: Company) -> Homes:
    root = company.root
    seen: set[str] = set()

    def once(entry_id: str, where: str) -> None:
        if entry_id in seen:
            raise CompanyError(f"{where}: id {entry_id} has more than one home")
        seen.add(entry_id)

    index = {}
    for row in _load_list(root / "skills-index.json"):
        if not isinstance(row, dict):
            raise CompanyError("skills-index.json: every row must be an object")
        name = row.get("skill")
        if not isinstance(name, str) or not ID_RE.fullmatch(name) or name in index:
            raise CompanyError(f"skills-index.json: missing, repeated or badly formed skill name {name!r}")
        for key in ("path", "desc"):
            if not isinstance(row.get(key), str) or not row[key].strip():
                raise CompanyError(f"skills-index.json {name}: {key} must be a non-empty string")
        # desc becomes one cell of the skill table in the agent file.
        if not one_line(row["desc"]) or any(c in row["desc"] for c in "|`"):
            raise CompanyError(f"skills-index.json {name}: desc must be one line with no | or backtick")
        if not plain_path(row["path"]):
            raise CompanyError(f"skills-index.json {name}: path must be plain, like skills/<name>/SKILL.md")
        index[name] = row
    if company.skills_dir.is_dir():
        links = [p for p in company.skills_dir.rglob("*") if p.is_symlink()]
        if links:
            raise CompanyError(f"{links[0].relative_to(root)}: links are not allowed in the skills folder")
    folders = sorted(Path(r["path"]).parent for r in index.values())
    for a, b in zip(folders, folders[1:]):
        if a == b or b.is_relative_to(a):
            raise CompanyError(f"skills-index.json: skill folder {b.as_posix()} is the same as or inside "
                               f"{a.as_posix()}")

    skills = []
    for data in _load_list(root / "homes" / "skills.json"):
        entry = _entry(company, data, "homes/skills.json")
        once(entry.id, "homes/skills.json")
        if entry.id not in index:
            raise CompanyError(f"homes/skills.json {entry.id}: not in skills-index.json")
        path = index[entry.id]["path"]
        target = (root / path).resolve()
        if not target.is_relative_to(company.skills_dir) or not target.is_file():
            raise CompanyError(f"skills-index.json {entry.id}: {path} is not a file in the skills folder")
        skills.append(Skill(entry.id, entry.home, Path(path).as_posix(), index[entry.id]["desc"].strip()))
    missing = sorted(set(index) - {s.id for s in skills})
    if missing:
        raise CompanyError(f"skills-index.json: skills with no home: {', '.join(missing)}")
    # A skill on disk with no index row would be readable by every agent: block rules only name listed skills.
    listed = {(root / s.path).resolve().parent for s in skills}
    for skill_file in sorted(company.skills_dir.rglob("SKILL.md")) if company.skills_dir.is_dir() else []:
        rel = skill_file.relative_to(company.skills_dir)
        if rel.parts[0] == "_drafts":
            continue
        if skill_file.resolve().parent not in listed:
            raise CompanyError(f"{skill_file.relative_to(root)} is not in skills-index.json")

    rules, facts = [], []
    for data in _load_list(root / "homes" / "rules.json"):
        entry = _entry(company, data, "homes/rules.json")
        once(entry.id, "homes/rules.json")
        reaches_agents = not entry.home.startswith(("project:", "owner-session"))
        if entry.kind == "reference" and reaches_agents and not entry.note:
            raise CompanyError(f"homes/rules.json {entry.id}: a fact needs a note file")
        if entry.kind == "reference" and entry.note:
            target = (root / entry.note).resolve()
            if not target.is_relative_to(root) or not target.is_file():
                raise CompanyError(f"homes/rules.json {entry.id}: note {entry.note} is not a file in the company")
        (rules if entry.kind == "rule" else facts).append(entry)
    return Homes(tuple(skills), tuple(rules), tuple(facts))


def layers_for(company: Company, agent: str) -> list[tuple[str, str]]:
    """The homes whose rules an agent gets, in order: shared, its lead (none for owner-session), itself."""
    lead = company.agent(agent).lead
    layers = [("shared", "Shared rules")]
    if lead != "owner-session":
        layers.append((f"lead:{lead}", f"Rules of the {lead} lead"))
    layers.append((agent, f"Rules for {agent}"))
    return layers
