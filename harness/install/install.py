"""`bin/ach-install <folder> [--into]`: copy the harness into a company folder. Copy only.

It writes only inside the target folder: `<folder>/harness/harness/` (the code), `<folder>/harness/bin/`,
`<folder>/harness/vendor/` (files adapted from the SDD harness), `<folder>/harness/VERSION`, `<folder>/harness/MANIFEST.json`, each company file from `examples/blank/`
that is missing, and `state/.gitignore` (so the working state is never committed) if it is missing. The
repository's `docs/` folder is not copied: the docs stay in the harness checkout. It never overwrites a company file and never touches the machine (no shell profile, no
scheduler entry, no file in the home folder, no global setting).
"""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
CODE_DIRS = ("harness", "bin", "vendor")
SKIP_PARTS = {"__pycache__", ".pytest_cache"}
SKIP_SUFFIXES = (".pyc", ".pyo")
BLANK = REPO / "examples" / "blank"
MANIFEST = "MANIFEST.json"
STATE_IGNORE = "state/.gitignore"
STATE_IGNORE_TEXT = "# The harness keeps its working state here. It is never committed.\n*\n"


class InstallError(ValueError):
    """An install that would be unsafe or cannot be done."""


def source_files() -> list[Path]:
    """Harness files to copy, relative to the repository root."""
    files = []
    for top in CODE_DIRS:
        for path in sorted((REPO / top).rglob("*")):
            rel = path.relative_to(REPO)
            if path.is_file() and not SKIP_PARTS & set(rel.parts) and not path.name.endswith(SKIP_SUFFIXES):
                files.append(rel)
    return files


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def safe_target(folder: Path, rel: Path) -> Path:
    """Resolve a write target and refuse anything outside the folder, links included."""
    target = (folder / rel).resolve()
    if not target.is_relative_to(folder):
        raise InstallError(f"refused: {rel} would be written outside {folder}")
    probe = folder
    for part in rel.parts[:-1]:
        probe = probe / part
        if probe.is_symlink():
            raise InstallError(f"refused: {probe} is a link")
    return target


def copy_harness(folder: Path, into: Path) -> dict[str, str]:
    """Copy the harness code into `into` (inside folder) and return the manifest {path: sha256}."""
    manifest = {}
    for rel in source_files():
        target = safe_target(folder, into.relative_to(folder) / rel)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(REPO / rel, target)
        manifest[rel.as_posix()] = sha256(target)
    version = (REPO / "harness" / "VERSION").read_text(encoding="utf-8").strip()
    safe_target(folder, into.relative_to(folder) / "VERSION").write_text(version + "\n", encoding="utf-8")
    safe_target(folder, into.relative_to(folder) / MANIFEST).write_text(
        json.dumps({"version": version, "files": manifest}, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return manifest


def install(folder: Path, *, into: bool = False) -> list[str]:
    folder = folder.resolve()
    if folder.exists() and not folder.is_dir():
        raise InstallError(f"{folder} is not a folder")
    if folder.exists() and any(folder.iterdir()) and not into:
        raise InstallError(f"{folder} is not empty; use --into to install into an existing project")
    if (folder / "harness").exists():
        raise InstallError(f"{folder} already has harness/; use bin/ach-update")
    if REPO.is_relative_to(folder) or any(folder.is_relative_to(REPO / top) for top in (*CODE_DIRS, "examples")):
        raise InstallError("refused: the target overlaps the harness checkout itself")
    folder.mkdir(parents=True, exist_ok=True)
    # Check every target before writing anything, so a refusal leaves no half install behind.
    blank = [p.relative_to(BLANK) for p in sorted(BLANK.rglob("*")) if p.is_file()]
    targets = {rel: safe_target(folder, rel) for rel in blank}
    for rel in [*source_files(), Path("VERSION"), Path(MANIFEST)]:
        safe_target(folder, Path("harness") / rel)
    copy_harness(folder, folder / "harness")
    added = []
    for rel, target in targets.items():
        if target.exists():
            continue  # never overwrite a company file
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(BLANK / rel, target)
        added.append(rel.as_posix())
    ignore = safe_target(folder, Path(STATE_IGNORE))
    if not ignore.exists():  # the working state (board, records, runs, drafts, outbox) is never committed
        ignore.parent.mkdir(parents=True, exist_ok=True)
        ignore.write_text(STATE_IGNORE_TEXT, encoding="utf-8")
        added.append(STATE_IGNORE)
    return added
