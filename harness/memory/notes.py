"""Notes files in tiers (design section 8, table 9), and the one place that writes them.

Files, inside the company folder:

| # | Target | File | Tier |
|---|---|---|---|
| 1 | `log:<agent>` | `memory/agents/<agent>/log.md` | warm: run notes and rejection reasons |
| 2 | `short:<agent>` | `memory/agents/<agent>/short.md` | hot: in every run of the agent, 50 lines |
| 3 | `shared` | `memory/shared.md` | meta: in every run, 30 lines |
| 4 | `skill:<skill>` | `<skills>/<skill>/NOTES.md` | meta: read with the skill, 20 lines |
| 5 | `conduct:<agent>` | `memory/conduct/<agent>.md` | grading only, never shown to that agent |
| 6 | archive | `memory/archive.md` | cold |

One note is one line: `- <date> <source>: <text> [n-<8 hex>]`. A promoted note keeps its line and gets
` [promoted <date>]` at the end. A deleted conduct note goes to `memory/conduct/_archive.md`, never to the
archive every agent can read. The size limits are written in each file's header; no code
enforces them (design section 8, item 4). Skill notes go through the skill writer, which keeps a backup.
"""

from __future__ import annotations

import fcntl
import os
import re
import secrets
import tempfile
import unicodedata
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from harness import records
from harness.company.homes import load_homes
from harness.company.table import Company

MAX_NOTE_CHARS = 300
LINE_RE = re.compile(r"^- (\d{4}-\d{2}-\d{2}) ([^:\n]{1,80}): (.*) \[(n-[0-9a-f]{8})\]((?: \[[^\]\n]*\])*)$")
HEADERS = {
    "log": "# Notes log: {name}\n\nWarm tier: up to 3 notes a run and every rejection reason. "
           "`ach notes archive` moves old notes to memory/archive.md.\n\n",
    "short": "# Short notes: {name}\n\nHot tier, added to every run of this agent. Limit: 50 lines. "
             "Rules win over notes.\n\n",
    "shared": "# Shared notes\n\nLessons for all agents, added to every run. Limit: 30 lines.\n\n",
    "skill": "# Notes: {name}\n\nRead together with the skill. Limit: 20 lines.\n\n",
    "conduct": "# Conduct notes: {name}\n\nFor grading only. Never shown to this agent.\n\n",
    "archive": "# Notes archive\n\nCold tier: old notes moved out of the files above.\n\n",
}


class NoteError(ValueError):
    """A note or note target that cannot be used."""


@dataclass(frozen=True)
class Note:
    date: str
    source: str
    text: str
    id: str
    marks: str

    def line(self) -> str:
        return f"- {self.date} {self.source}: {self.text} [{self.id}]{self.marks}"


def today() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%d")


def clean_line(text: object, limit: int) -> str:
    """One plain line: hidden and control characters out, white space runs made one space, cut to limit."""
    kept = []
    for char in str(text):
        category = unicodedata.category(char)
        if char in "\t\n\r" or category in ("Zl", "Zp"):
            kept.append(" ")
        elif category[0] == "C" or char in "ᅟᅠㅤﾠ⠀":
            continue
        else:
            kept.append(char)
    return re.sub(r"\s+", " ", "".join(kept)).strip()[:limit].strip()


def parse(line: str) -> Note | None:
    match = LINE_RE.match(line)
    return Note(*match.groups()) if match else None


def _layer(target: str) -> tuple[str, str]:
    layer, _, name = target.partition(":")
    if layer in ("log", "short", "skill", "conduct") and name:
        return layer, name
    if target in ("shared", "archive"):
        return target, ""
    raise NoteError(f"unknown note target {target!r}: use log:<agent>, short:<agent>, shared, skill:<skill> "
                    "or conduct:<agent>")


def skill_folders(company: Company) -> dict[str, Path]:
    """Skills of the index whose folder is directly inside the skills folder: {skill: folder}."""
    found = {}
    for skill in load_homes(company).skills:
        folder = (company.root / skill.path).parent
        if folder.parent == company.skills_dir and folder.name == skill.id:
            found[skill.id] = folder
    return found


def path_of(company: Company, target: str) -> Path:
    layer, name = _layer(target)
    memory = company.root / "memory"
    if layer in ("log", "short", "conduct"):
        company.agent(name)  # raises CompanyError for an agent not on the roster
    if layer == "log":
        return memory / "agents" / name / "log.md"
    if layer == "short":
        return memory / "agents" / name / "short.md"
    if layer == "conduct":
        return memory / "conduct" / f"{name}.md"
    if layer == "shared":
        return memory / "shared.md"
    if layer == "archive":
        return memory / "archive.md"
    folders = skill_folders(company)
    if name not in folders:
        raise NoteError(f"no such skill in the skills folder: {name}")
    return folders[name] / "NOTES.md"


def header(target: str) -> str:
    layer, name = _layer(target)
    return HEADERS[layer].format(name=name)


def read(path: Path) -> list[Note]:
    if not path.is_file():
        return []
    # A bad byte (an agent can write its own notes files) costs one character, never the whole company's notes.
    text = path.read_text(encoding="utf-8", errors="replace")
    return [n for n in (parse(line) for line in text.splitlines()) if n]


class _Lock:
    """One writer at a time for the memory folder: parallel runs and jobs never lose a line."""

    def __init__(self, company: Company) -> None:
        folder = company.root / "state"
        folder.mkdir(parents=True, exist_ok=True)
        self.path = folder / "memory.lock"

    def __enter__(self) -> _Lock:
        self.handle = self.path.open("a")
        fcntl.flock(self.handle, fcntl.LOCK_EX)
        return self

    def __exit__(self, *exc: object) -> None:
        fcntl.flock(self.handle, fcntl.LOCK_UN)
        self.handle.close()


def memory_lock(company: Company) -> _Lock:
    """The notes lock, for another writer that changes a notes file (the skill writer's restore)."""
    return _Lock(company)


def _replace(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".note-")
    with os.fdopen(fd, "w", encoding="utf-8") as out:
        out.write(text)
    os.replace(tmp, path)


def _write(company: Company, target: str, path: Path, text: str, why: str) -> None:
    if target.startswith("skill:"):
        # Skill files always go through the one skill writer.
        from harness.skills import writer

        writer.write(company, target.partition(":")[2], "NOTES.md", text, why=why)
    else:
        _replace(path, text)


def _same(a: str, b: str) -> bool:
    return a.casefold() == b.casefold()


def add(company: Company, target: str, text: object, *, source: str, who: str, task_id: str = "",
        run_id: str = "", date: str | None = None, record: bool = True) -> str | None:
    """Append one note. Returns its id, or None when the same text is already in that file (not for logs)."""
    clean = clean_line(text, MAX_NOTE_CHARS)
    label = clean_line(source, 80).replace(":", " ")
    if not clean or not label:
        raise NoteError("a note needs text and a source")
    path = path_of(company, target)
    with _Lock(company):
        existing = path.read_text(encoding="utf-8", errors="replace") if path.is_file() else header(target)
        # The log keeps repeats: the weekly promote step looks for notes that repeat.
        if not target.startswith("log:") and any(_same(n.text, clean) for n in read(path)):
            return None
        note = Note(date or today(), label, clean, f"n-{secrets.token_hex(4)}", "")
        body = existing if existing.endswith("\n") else existing + "\n"
        _write(company, target, path, body + note.line() + "\n", why=f"note {note.id} from {label}")
    if record:  # off when the caller already wrote the record of this note (a rejection reason)
        layer, _, name = target.partition(":")
        detail = {"layer": layer, "target": target, "id": note.id, "source": label}
        if layer in ("log", "short", "conduct"):
            detail["agent"] = name
        records.write(company.root, "note", who=who, what=clean, task_id=task_id, run_id=run_id,
                      output_ref=path.relative_to(company.root).as_posix(), detail=detail)
    return note.id


def targets(company: Company) -> Iterator[str]:
    """Every notes file target of the company, conduct included."""
    for agent in sorted(company.agents):
        yield from (f"log:{agent}", f"short:{agent}", f"conduct:{agent}")
    yield "shared"
    yield from (f"skill:{s}" for s in sorted(skill_folders(company)))


def find(company: Company, note_id: str) -> tuple[str, Note]:
    for target in targets(company):
        for note in read(path_of(company, target)):
            if note.id == note_id:
                return target, note
    raise NoteError(f"no note with id {note_id}")


def _rewrite(company: Company, target: str, change, why: str) -> None:
    """Rewrite a notes file line by line; `change(note)` returns the new line, or None to drop it."""
    path = path_of(company, target)
    lines = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        note = parse(line)
        if note is None:
            lines.append(line)
            continue
        new = change(note)
        if new is not None:
            lines.append(new)
    _write(company, target, path, "\n".join(lines) + "\n", why=why)


CONDUCT_ARCHIVE = "memory/conduct/_archive.md"  # inside the folder every agent's deny list blocks


def _archive(company: Company, lines: list[str], *, conduct: bool = False) -> None:
    path = company.root / CONDUCT_ARCHIVE if conduct else path_of(company, "archive")
    existing = path.read_text(encoding="utf-8", errors="replace") if path.is_file() else header("archive")
    body = existing if existing.endswith("\n") else existing + "\n"
    _replace(path, body + "".join(line + "\n" for line in lines))


def archive_lines(company: Company, lines: list[str]) -> None:
    """Append plain lines to the cold archive (old failed-call entries, for example)."""
    with _Lock(company):
        _archive(company, [clean_line(line, 600) for line in lines])


def delete(company: Company, note_id: str, *, who: str) -> str:
    """Take one note out of its file. The line goes to the archive, so a delete can be undone by hand."""
    with _Lock(company):
        target, note = find(company, note_id)
        _rewrite(company, target, lambda n: None if n.id == note_id else n.line(), why=f"delete note {note_id}")
        # A deleted conduct note stays where no agent can read it.
        _archive(company, [f"{note.line()} [deleted {today()} by {who} from {target}]"],
                 conduct=target.startswith("conduct:"))
    records.write(company.root, "note", who=who, what=f"deleted note {note_id}: {note.text}",
                  detail={"layer": "deleted", "target": target, "id": note_id})
    return target


def mark_promoted(company: Company, source_target: str, note_id: str) -> None:
    # The mark names no target: the source line may be in the agent's prompt, and a conduct target must not show.
    mark = f" [promoted {today()}]"
    with _Lock(company):
        _rewrite(company, source_target, lambda n: n.line() + mark if n.id == note_id else n.line(),
                 why=f"mark note {note_id} promoted")


def archive_old(company: Company, days: int, *, now: datetime | None = None) -> int:
    """Move warm notes (the notes logs) older than `days` days to the archive. Returns how many moved."""
    if days < 1:
        raise NoteError("days must be at least 1")
    stamp = (now or datetime.now(UTC)).date()
    moved = 0
    with _Lock(company):
        for agent in sorted(company.agents):
            target = f"log:{agent}"
            path = path_of(company, target)
            if not path.is_file():
                continue
            old = [n for n in read(path) if (stamp - datetime.strptime(n.date, "%Y-%m-%d").date()).days > days]
            if not old:
                continue
            ids = {n.id for n in old}
            _rewrite(company, target, lambda n, ids=ids: None if n.id in ids else n.line(), why="archive")
            _archive(company, [f"{n.line()} [archived {stamp} from {target}]" for n in old])
            moved += len(old)
    return moved
