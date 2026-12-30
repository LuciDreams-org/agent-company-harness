"""`bin/ach-update <folder>`: replace the installed harness with the checkout this command runs from.

| # | Step |
|---|---|
| 1 | Recover: a `harness.old/` left by an update that stopped between its two renames is put back first. |
| 2 | Check: every file in the installed `MANIFEST.json` must still have its recorded hash. A harness file edited locally (or removed, or added inside the code folders) stops the update with a list. |
| 3 | Write the new copy into `harness.new/` and check every file against the new manifest. |
| 4 | Rename `harness/` to `harness.old/`, rename `harness.new/` to `harness/`, remove `harness.old/` last. |

| 5 | Say what changed for the company: the "Must do" lines of `CHANGELOG.md` for every version after the installed one, and the company files a new install would add that this folder lacks. |

The two renames are not one atomic step; step 1 is how a stopped update is undone. Company files are never
touched, and nothing is written outside the folder (every target is resolved; links are refused). After an
update, do what step 5 printed, then run `harness/bin/ach gen` and `harness/bin/ach-check`.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from harness.install.install import (
    BLANK,
    CODE_DIRS,
    IGNORE_FILES,
    MANIFEST,
    REPO,
    SKIP_PARTS,
    SKIP_SUFFIXES,
    InstallError,
    copy_harness,
    safe_target,
    sha256,
)

NEW, OLD = "harness.new", "harness.old"
CHANGELOG = REPO / "CHANGELOG.md"


def _manifest(folder: Path) -> dict:
    path = folder / MANIFEST
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise InstallError(f"{path} cannot be read: {exc}") from None
    if not isinstance(data, dict) or not isinstance(data.get("files"), dict):
        raise InstallError(f"{path} has no file list")
    return data


def local_changes(installed: Path) -> list[str]:
    """Harness files that differ from the manifest: edited, removed, or added inside the code folders."""
    files = _manifest(installed)["files"]
    problems = []
    for rel in files:  # a manifest path is relative and stays inside the installed copy
        parts = Path(rel).parts
        if Path(rel).is_absolute() or ".." in parts or not parts or parts[0] not in CODE_DIRS:
            raise InstallError(f"{installed / MANIFEST} names {rel[:80]!r}, which is not a harness file")
    for rel, digest in sorted(files.items()):
        path = installed / rel
        if path.is_symlink() or not path.is_file():
            problems.append(f"removed or replaced: {rel}")
        elif sha256(path) != digest:
            problems.append(f"edited: {rel}")
    for path in sorted(installed.iterdir()):  # anything else at the top would be lost in the swap
        if path.name not in (*CODE_DIRS, "VERSION", MANIFEST, *SKIP_PARTS):
            problems.append(f"added: {path.name}{'/' if path.is_dir() else ''}")
    for top in CODE_DIRS:
        for path in sorted((installed / top).rglob("*")) if (installed / top).is_dir() else []:
            rel = path.relative_to(installed).as_posix()
            if SKIP_PARTS & set(path.parts) or path.name.endswith(SKIP_SUFFIXES):  # as install skips them
                continue
            if (path.is_file() or path.is_symlink()) and rel not in files:
                problems.append(f"added: {rel}")
    return problems


def recover(folder: Path) -> list[str]:
    """Undo an update that stopped between its renames. Returns what it did."""
    old, live, new = folder / OLD, folder / "harness", folder / NEW
    done = []
    if old.is_dir() and not old.is_symlink():
        if live.exists():
            if (old / MANIFEST).is_file() and (live / MANIFEST).is_file() and not local_changes(live):
                shutil.rmtree(old)  # the new copy was in place and whole: only the cleanup was left
                done.append(f"removed {OLD}/ left by a finished update")
                return done
            raise InstallError(f"both harness/ and {OLD}/ exist and harness/ is not a whole copy: look by hand")
        old.rename(live)
        done.append(f"put {OLD}/ back as harness/ (an update had stopped between its renames)")
    if new.exists():
        shutil.rmtree(new)
        done.append(f"removed the unfinished {NEW}/")
    return done


def update(folder: Path) -> list[str]:
    folder = folder.resolve()
    for name in ("harness", NEW, OLD):
        if (folder / name).is_symlink():
            raise InstallError(f"refused: {folder / name} is a link")
        if (folder / name).exists() and not (folder / name).is_dir():
            raise InstallError(f"refused: {folder / name} is a file, not a folder; move it away first")
    if Path(__file__).resolve().is_relative_to(folder):
        raise InstallError("run ach-update from the new checkout, not from the installed copy")
    said = recover(folder)
    live = folder / "harness"
    if not (live / MANIFEST).is_file():
        raise InstallError(f"{folder} has no installed harness (no harness/{MANIFEST}); use bin/ach-install")
    changes = local_changes(live)
    if changes:
        raise InstallError("harness files were changed in place; move the changes out first:\n  " + "\n  ".join(changes))
    old_version = str(_manifest(live).get("version", "?"))
    new_version = (REPO / "harness" / "VERSION").read_text(encoding="utf-8").strip()
    notes = company_notes(old_version, new_version)  # before the swap: a bad changelog cannot cut the update short
    missing = missing_install_files(folder)
    new = folder / NEW
    manifest = copy_harness(folder, new)
    for rel, digest in manifest.items():
        if sha256(safe_target(folder, Path(NEW) / rel)) != digest:
            raise InstallError(f"the new copy of {rel} does not match its manifest; {NEW}/ left for a look")
    live.rename(folder / OLD)
    new.rename(live)
    shutil.rmtree(folder / OLD)
    lines = [*said, f"updated the harness from {old_version} to {new_version}", *notes]
    if missing:
        lines.append("a new install would add these files, which this company lacks (copy them by hand if "
                     "you want them, or ignore one you removed or moved on purpose; the update never writes a "
                     "company file):")
        lines += [f"  {rel}" for rel in missing]
    return [*lines, "next: run harness/bin/ach gen, then harness/bin/ach-check"]


def company_notes(old: str, new: str) -> list[str]:
    """The lines that say what the company must do between `old` and `new`. A version that is not x.y.z, or
    a changelog that cannot be read, gives a line saying so instead of silence."""
    if _version(new) is None or _version(old) is None:
        return [f"the installed version {old!r} or the new version {new!r} is not x.y.z: read CHANGELOG.md in "
                "this checkout for what the company must do"]
    try:
        must = must_do(old, new)
    except (OSError, ValueError) as exc:
        return [f"CHANGELOG.md could not be read ({exc}): read it by hand for what the company must do"]
    if not must:
        return []
    return [f"what this company must do (CHANGELOG.md, {old} to {new}):", *(f"  {line}" for line in must)]


def _version(text: str) -> tuple[int, int, int] | None:
    """`x.y.z` (missing parts are 0: "0.2" is 0.2.0) as numbers, or None."""
    parts = text.split(".")
    if not 1 <= len(parts) <= 3:
        return None
    try:
        major, minor, patch = (*(int(part) for part in parts), 0, 0)[:3]
        return major, minor, patch
    except ValueError:
        return None


def changelog(path: Path = CHANGELOG) -> dict[str, list[str]]:
    """{version: its "Must do" lines} from CHANGELOG.md (`## <version> (<date>)` sections, `Must do:` bullets)."""
    found: dict[str, list[str]] = {}
    version, in_must = "", False
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("## "):
            version, in_must = line[3:].split(" ")[0], False
            found[version] = []
        elif version and line in ("Changed:", "Must do:"):  # the two block names, unindented
            in_must = line == "Must do:"
        elif version and in_must and line.startswith("- "):
            found[version].append(line)
        elif version and in_must and line.startswith("  ") and found[version]:  # a wrapped bullet
            found[version][-1] += " " + line.strip()
    return found


def must_do(old: str, new: str, path: Path = CHANGELOG) -> list[str]:
    """The "Must do" lines of every version after `old`, up to `new`, oldest first (both x.y.z)."""
    low, high = _version(old), _version(new)
    if low is None or high is None:
        raise ValueError(f"not x.y.z: {old!r} or {new!r}")
    picked = sorted((v, lines) for text, lines in changelog(path).items()
                    if (v := _version(text)) is not None and low < v <= high)
    return [line for _, lines in picked for line in lines]


def missing_install_files(folder: Path) -> list[str]:
    """Company files a new install would add (from examples/blank/, plus the .gitignore files) that this
    company folder lacks."""
    blank = [p.relative_to(BLANK).as_posix() for p in sorted(BLANK.rglob("*")) if p.is_file()]
    return [rel for rel in [*blank, *IGNORE_FILES] if not (folder / rel).exists()]
