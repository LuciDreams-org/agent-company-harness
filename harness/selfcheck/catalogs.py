"""Checks on the bug catalog and the sources list."""

from __future__ import annotations

import re
from pathlib import Path

from harness.selfcheck.lints import Finding

ROW_RE = re.compile(r"^\|\s*(\d+)\s*\|.*\|\s*`?(tests/[^`|\s]+\.py)::([A-Za-z0-9_]+)\.([A-Za-z0-9_]+)`?\s*\|\s*$")


def bug_catalog_check(root: Path) -> list[Finding]:
    """Every catalog row must name a test class and method that exist."""
    catalog = root / "docs" / "BUG-CATALOG.md"
    if not catalog.is_file():
        return [Finding("docs/BUG-CATALOG.md", 0, "missing")]
    findings = []
    in_table = False
    for number, line in enumerate(catalog.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.startswith("|"):
            in_table = False
            continue
        if line.startswith("| #") or set(line.replace("|", "").strip()) <= {"-", " "}:
            in_table = True
            continue
        if not in_table:
            continue
        match = ROW_RE.match(line)
        if not match:
            findings.append(Finding("docs/BUG-CATALOG.md", number, "row does not end with tests/<file>.py::Class.test"))
            continue
        _, test_file, cls, method = match.groups()
        path = root / test_file
        if not path.is_file():
            findings.append(Finding("docs/BUG-CATALOG.md", number, f"test file missing: {test_file}"))
            continue
        text = path.read_text(encoding="utf-8")
        if not re.search(rf"^class {cls}\b", text, re.M) or not re.search(rf"^\s+def {method}\(", text, re.M):
            findings.append(Finding("docs/BUG-CATALOG.md", number, f"test missing: {cls}.{method}"))
    return findings


def sources_check(root: Path) -> list[Finding]:
    """docs/SOURCES.md must name every part folder under harness/."""
    sources = root / "docs" / "SOURCES.md"
    if not sources.is_file():
        return [Finding("docs/SOURCES.md", 0, "missing")]
    text = sources.read_text(encoding="utf-8")
    findings = []
    for part in sorted(p for p in (root / "harness").iterdir() if p.is_dir() and not p.name.startswith("__")):
        if f"harness/{part.name}" not in text:
            findings.append(Finding("docs/SOURCES.md", 0, f"part not listed: harness/{part.name}"))
    vendor = root / "vendor" / "sdd-harness"
    for path in sorted(vendor.rglob("*")) if vendor.is_dir() else []:
        if not path.is_file() or "__pycache__" in path.parts or path.suffix in (".pyc", ".pyo"):
            continue  # bytecode Python writes when it loads a vendored file is not a vendored file
        rel = path.relative_to(root).as_posix()
        if f"`{rel}`" not in text:
            findings.append(Finding("docs/SOURCES.md", 0, f"vendored file not listed: {rel}"))
        first = path.read_text(encoding="utf-8", errors="replace").splitlines()[:1]
        if not first or "sdd-harness" not in first[0]:
            findings.append(Finding(rel, 1, "first line must be a comment naming the SDD harness file it came from"))
    if vendor.is_dir() and not (root / "NOTICE").is_file():
        findings.append(Finding("NOTICE", 0, "missing: vendored code needs the NOTICE file"))
    return findings
