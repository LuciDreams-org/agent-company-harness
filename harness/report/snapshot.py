"""File change snapshot (design section 4: "Changes are visible").

A snapshot is the sha256 of every agent file and skill file, saved as `state/snapshots/<UTC time>.json`.
The daily report compares a new snapshot with the newest earlier one and lists the files added, changed and
removed (file mode changes are not tracked). Agent files are the role files (`roles/`) and the generated agent files (`generated/agents/`). Skill
files are every file in the skills folder, drafts included. Links are listed by name, never followed.
"""

from __future__ import annotations

import hashlib
import json
import os
from datetime import UTC, datetime
from pathlib import Path

from harness.company.table import Company

SKIP_DIRS = frozenset({"__pycache__", ".git"})


def folder(company: Company) -> Path:
    return company.state / "snapshots"


def _walk(root: Path, base: Path) -> dict[str, str]:
    found: dict[str, str] = {}
    if not root.is_dir():
        return found
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(base).as_posix()
        if SKIP_DIRS.intersection(path.relative_to(root).parts):
            continue
        if path.is_symlink():
            found[rel] = f"link to {os.readlink(path)}"  # a link pointed elsewhere is a change
        elif path.is_file():
            found[rel] = hashlib.sha256(path.read_bytes()).hexdigest()
    return found


def take(company: Company) -> dict[str, str]:
    """{path relative to the company folder: sha256}, for every agent file and skill file."""
    files: dict[str, str] = {}
    for root in (company.root / "roles", company.root / "generated" / "agents", company.skills_dir):
        files.update(_walk(root, company.root))
    return files


def latest(company: Company) -> tuple[str, dict[str, str]] | None:
    """The newest saved snapshot as (name, files), or None."""
    saved = sorted(folder(company).glob("*.json")) if folder(company).is_dir() else []
    for path in reversed(saved):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and isinstance(data.get("files"), dict):
            return path.stem, {str(k): str(v) for k, v in data["files"].items()}
    return None


def save(company: Company, files: dict[str, str], now: datetime | None = None) -> str:
    stamp = (now or datetime.now(UTC)).strftime("%Y%m%dT%H%M%SZ")
    target = folder(company)
    target.mkdir(parents=True, exist_ok=True)
    path = target / f"{stamp}.json"
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"taken": stamp, "files": files}, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    tmp.replace(path)
    return stamp


def changes(before: dict[str, str], after: dict[str, str]) -> list[str]:
    """One line per file added, changed or removed, sorted by path."""
    lines = []
    for rel in sorted(set(before) | set(after)):
        if rel not in before:
            lines.append(f"added {rel}")
        elif rel not in after:
            lines.append(f"removed {rel}")
        elif before[rel] != after[rel]:
            lines.append(f"changed {rel}")
    return lines
