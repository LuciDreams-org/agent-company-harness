"""The one skill writer (design section 9, item 4; plan section 6, rule 13).

Every write into the skills folder goes through `write` or `write_draft`. Each keeps a backup of the earlier
version under `state/skill-backups/`, listed in `state/skill-backups/index.jsonl`, so any change can be undone
with `restore`. Only these files are ever written:

| # | File | Rule |
|---|---|---|
| 1 | `<skills>/<skill>/SKILL.md` | additions only: the new text must start with the old text (the header and every earlier line stay) |
| 2 | `<skills>/<skill>/NOTES.md` | skill notes (promote may mark a line, an owner may delete one) |
| 3 | `<skills>/<skill>/EXAMPLES.md` | worked examples, additions only |
| 4 | `<skills>/_drafts/<name>/SKILL.md` | new skill drafts, made once, never on any agent's list |

A restore is the only write that may shorten a file. It also makes a backup first, so it can be undone too.
Pattern: the SDD harness `skill-write.sh` (one writer, a backup before each overwrite).
"""

from __future__ import annotations

import fcntl
import json
import os
import re
import secrets
import tempfile
from datetime import UTC, datetime
from pathlib import Path

from harness import records
from harness.company.table import Company

FILES = ("SKILL.md", "NOTES.md", "EXAMPLES.md")
APPEND_ONLY = ("SKILL.md", "EXAMPLES.md")
DRAFTS = "_drafts"
NAME_RE = re.compile(r"^[a-z][a-z0-9-]{1,62}$")
MAX_FILE_BYTES = 200_000


class SkillWriteError(ValueError):
    """A skill write the rules refuse."""


def backups_dir(company: Company) -> Path:
    return company.root / "state" / "skill-backups"


class _Lock:
    def __init__(self, company: Company) -> None:
        backups_dir(company).mkdir(parents=True, exist_ok=True)
        self.path = backups_dir(company) / ".lock"

    def __enter__(self) -> _Lock:
        self.handle = self.path.open("a")
        fcntl.flock(self.handle, fcntl.LOCK_EX)
        return self

    def __exit__(self, *exc: object) -> None:
        fcntl.flock(self.handle, fcntl.LOCK_UN)
        self.handle.close()


def _skill_folder(company: Company, skill: str) -> Path:
    # The index decides which folders are skills.
    from harness.memory.notes import skill_folders

    folders = skill_folders(company)
    if skill not in folders:
        raise SkillWriteError(f"no such skill in the skills folder: {skill}")
    return folders[skill]


def _checked_target(company: Company, folder: Path, rel: str) -> Path:
    target = folder / rel
    skills = company.skills_dir.resolve()
    for part in (folder, target):
        if part.is_symlink():
            raise SkillWriteError(f"{part.relative_to(company.root)} is a link: refused")
    if not target.resolve().is_relative_to(skills):
        raise SkillWriteError(f"{target} is outside the skills folder: refused")
    return target


def _save(company: Company, target: Path, text: str, *, why: str, who: str, skill: str, rel: str,
          restore: bool, new_only: bool = False, remove: bool = False) -> str:
    """Back up, then write (or, for `remove`, take away) one file, all under the writer's lock."""
    if len(text.encode("utf-8")) > MAX_FILE_BYTES:
        raise SkillWriteError(f"{rel} would be over {MAX_FILE_BYTES} bytes: refused")
    with _Lock(company):
        if new_only and target.exists():
            raise SkillWriteError(f"{skill} exists already")
        existed = target.is_file()
        old = target.read_text(encoding="utf-8") if existed else ""
        if not restore and rel in APPEND_ONLY and not text.startswith(old):
            raise SkillWriteError(f"{skill}/{rel} takes additions only: the new text must keep every earlier line")
        backup_id = f"b-{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}-{secrets.token_hex(3)}"
        folder = backups_dir(company)
        (folder / backup_id).write_text(old, encoding="utf-8")
        entry = {"id": backup_id, "skill": skill, "file": rel, "existed": existed, "ts": records.now_iso(),
                 "why": why, "who": who}
        with (folder / "index.jsonl").open("a", encoding="utf-8") as out:
            out.write(json.dumps(entry) + "\n")
        if remove:
            target.unlink(missing_ok=True)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=".skill-")
            with os.fdopen(fd, "w", encoding="utf-8") as out:
                out.write(text)
            os.replace(tmp, target)
    records.write(company.root, "skill_update", who=who, what=f"{skill}/{rel}: {why}"[:300],
                  output_ref=target.relative_to(company.root).as_posix(),
                  detail={"skill": skill, "file": rel, "backup": backup_id})
    return backup_id


def write(company: Company, skill: str, rel: str, text: str, *, why: str, who: str = "skill-loop") -> str:
    """Write one file of a skill. Returns the backup id of the earlier version."""
    if rel not in FILES:
        raise SkillWriteError(f"only {', '.join(FILES)} of a skill may be written, not {rel}")
    target = _checked_target(company, _skill_folder(company, skill), rel)
    return _save(company, target, text, why=why, who=who, skill=skill, rel=rel, restore=False)


def write_draft(company: Company, name: str, text: str, *, why: str, who: str = "skill-loop") -> str:
    """Make a new skill draft under `<skills>/_drafts/<name>/SKILL.md`. A draft that exists is never changed."""
    if not NAME_RE.fullmatch(name):
        raise SkillWriteError(f"bad draft name {name!r}: lower-case letters, digits and dashes")
    folder = company.skills_dir / DRAFTS / name
    target = _checked_target(company, folder, "SKILL.md")
    return _save(company, target, text, why=why, who=who, skill=f"{DRAFTS}/{name}", rel="SKILL.md", restore=False,
                 new_only=True)


def backups(company: Company, skill: str = "") -> list[dict]:
    index = backups_dir(company) / "index.jsonl"
    if not index.is_file():
        return []
    found = []
    for line in index.read_text(encoding="utf-8").splitlines():
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if isinstance(entry, dict) and (not skill or entry.get("skill") == skill):
            found.append(entry)
    return found


def restore(company: Company, backup_id: str, *, who: str) -> str:
    """Put a file back as it was before the write that made this backup. Returns the new backup id."""
    entry = next((e for e in backups(company) if e.get("id") == backup_id), None)
    if entry is None or not re.fullmatch(r"b-[0-9TZ]+-[0-9a-f]{6}", backup_id):
        raise SkillWriteError(f"no backup with id {backup_id}")
    skill, rel = str(entry["skill"]), str(entry["file"])
    if skill.startswith(f"{DRAFTS}/"):
        target = _checked_target(company, company.skills_dir / skill, rel)
    else:
        if rel not in FILES:
            raise SkillWriteError(f"backup {backup_id} names a file the writer never writes")
        target = _checked_target(company, _skill_folder(company, skill), rel)
    old = (backups_dir(company) / backup_id).read_text(encoding="utf-8")
    # NOTES.md is also changed by notes.add under this lock.
    from harness.memory.notes import memory_lock

    with memory_lock(company):
        # A file that did not exist before is taken away (its backup keeps the text).
        return _save(company, target, old, why=f"restore {backup_id}", who=who, skill=skill, rel=rel, restore=True,
                     remove=not entry.get("existed"))
