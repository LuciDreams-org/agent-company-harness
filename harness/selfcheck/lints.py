"""Text lints over the repository files: privacy, plain docs, portable SQL.

Each lint returns a list of Finding. An empty list means the lint passed.
"""

from __future__ import annotations

import ipaddress
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

ALLOWED_EMAIL_DOMAINS = ("example.com", "example.org", "example.net")
RESERVED_TLDS = ("invalid", "test", "example", "localhost")  # reserved names, never real
ALLOWED_NETWORKS = (
    ipaddress.ip_network("192.0.2.0/24"),
    ipaddress.ip_network("198.51.100.0/24"),
    ipaddress.ip_network("203.0.113.0/24"),
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("0.0.0.0/32"),
)
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,})")
IPV4_RE = re.compile(r"(?<![\d.])(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})(?![\d.])")
# Built from parts so this file does not match itself.
HOME_PATH_RE = re.compile("/" + "(?:" + "home|Users|root" + ")" + r"/[A-Za-z0-9._-]+")
KEY_PATTERNS = (
    ("api key", re.compile("sk-" + r"ant-[A-Za-z0-9_-]{8,}")),
    ("api key", re.compile("sk_" + r"live_[A-Za-z0-9]{8,}")),
    ("api key", re.compile("rk_" + r"live_[A-Za-z0-9]{8,}")),
    ("github token", re.compile("gh" + r"[pousr]_[A-Za-z0-9]{20,}")),
    ("chat token", re.compile("xox" + r"[abpr]-[A-Za-z0-9-]{10,}")),
    ("cloud key", re.compile("AK" + r"IA[0-9A-Z]{16}")),
    ("private key", re.compile("-----BEGIN " + r"[A-Z ]*PRIVATE KEY-----")),
    ("crm token", re.compile("pat-" + r"na1-[A-Za-z0-9-]{8,}")),
)
EM_DASH = chr(0x2014)
MIGRATION_STATEMENTS = ("CREATE TABLE ", "CREATE INDEX ", "CREATE UNIQUE INDEX ", "ALTER TABLE ")
SQL_FORBIDDEN = (
    "AUTOINCREMENT", "PRAGMA", "DATETIME(", "STRFTIME", "WITHOUT ROWID", "GLOB ",
    "INSERT OR ", "REPLACE INTO", "BEGIN IMMEDIATE",
)
UPDATE_LIMIT_RE = re.compile(r"\bUPDATE\b[^;\n]*\bLIMIT\b")
# Folders that must never be tracked: local steering, reference copy, runtime state.
LOCAL_ONLY = (
    "reference/", ".tmp/", ".sdd-loop/", "docs/REQUIREMENTS.md", "docs/ANSWERS.md",
    "docs/BUILD-STATUS.md", "docs/QUESTIONS.md", "CLAUDE.md", ".claude/",
)
OVERLAP_LINES = 8
BINARY_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".ico", ".pdf", ".sqlite", ".db"}


@dataclass(frozen=True)
class Finding:
    path: str
    line: int
    message: str

    def __str__(self) -> str:
        return f"{self.path}:{self.line}: {self.message}"


def repo_files(root: Path) -> list[Path]:
    """Tracked files plus untracked files that git does not ignore."""
    out = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
        cwd=root,
        check=True,
        capture_output=True,
    ).stdout.decode("utf-8")
    files = []
    for name in out.split("\0"):
        if name and (root / name).is_file():
            files.append(root / name)
    return sorted(set(files))


def _text_lines(path: Path) -> list[str] | None:
    if path.suffix.lower() in BINARY_SUFFIXES:
        return None
    # Bad bytes are replaced, not skipped: one stray byte must not hide a whole file from the lints.
    return path.read_text(encoding="utf-8", errors="replace").splitlines()


def _email_ok(domain: str) -> bool:
    domain = domain.lower()
    if domain.rsplit(".", 1)[-1] in RESERVED_TLDS:
        return True
    return any(domain == d or domain.endswith("." + d) for d in ALLOWED_EMAIL_DOMAINS)


def _ip_ok(parts: tuple[str, ...]) -> bool:
    if any(int(p) > 255 for p in parts):
        return True  # not an address
    address = ipaddress.ip_address(".".join(parts))
    return any(address in net for net in ALLOWED_NETWORKS)


def scan_text_for_private_data(rel: str, lines: list[str]) -> list[Finding]:
    findings = []
    for number, line in enumerate(lines, start=1):
        for match in EMAIL_RE.finditer(line):
            if not _email_ok(match.group(1)):
                findings.append(Finding(rel, number, f"email outside example domains: {match.group(0)}"))
        for match in IPV4_RE.finditer(line):
            if not _ip_ok(match.groups()):
                findings.append(Finding(rel, number, f"address outside documentation ranges: {match.group(0)}"))
        for match in HOME_PATH_RE.finditer(line):
            findings.append(Finding(rel, number, f"home folder path: {match.group(0)}"))
        for label, pattern in KEY_PATTERNS:
            if pattern.search(line):
                findings.append(Finding(rel, number, f"{label} pattern"))
    return findings


def privacy_lint(root: Path) -> list[Finding]:
    findings = []
    for path in repo_files(root):
        rel = path.relative_to(root).as_posix()
        for name_finding in scan_text_for_private_data(rel, [rel]):
            findings.append(Finding(rel, 0, f"file name: {name_finding.message}"))
        lines = _text_lines(path)
        if lines is not None:
            findings.extend(scan_text_for_private_data(rel, lines))
    return findings


# A clone does not have the build loop's local files, so no tracked file may point at them or at their
# numbered questions, answer rounds or requirement sections. The facts a reader needs are in
# docs/DECISIONS.md. `docs/BUILD-STATUS.md` is not listed: it is also the name of a hand-off project's own
# status file, which the harness reads.
MISSING_IN_CLONE = (
    (re.compile(r"QUESTIONS\.md|ANSWERS\.md|REQUIREMENTS\.md|ERRORS\.md|\.sdd-loop|reference/sdd-harness"),
     "points at a file a clone does not have"),
    (re.compile(r"\b[Qq]uestions? \d+"), "names a numbered question a clone does not have"),
    (re.compile(r"\b[Rr]equirements(?: section)? \d"), "names a requirements section a clone does not have"),
    (re.compile(r"\b[Rr]ound \d+,? items?\b|\b[Oo]wner decision, round \d"),
     "names an answer round a clone does not have"),
    (re.compile(r"\bthe (?:project's )?questions file\b"), "points at a file a clone does not have"),
)
REFERENCE_LINT_SKIPS = ("harness/selfcheck/lints.py", "tests/test_selfcheck.py", ".gitignore")


def reference_lint(root: Path) -> list[Finding]:
    findings = []
    for path in repo_files(root):
        rel = path.relative_to(root).as_posix()
        lines = _text_lines(path)
        if lines is None or rel in REFERENCE_LINT_SKIPS:
            continue
        for number, line in enumerate(lines, start=1):
            for pattern, message in MISSING_IN_CLONE:
                if pattern.search(line):
                    findings.append(Finding(rel, number, f"{message}: use docs/DECISIONS.md"))
    return findings


def em_dash_lint(root: Path) -> list[Finding]:
    findings = []
    for path in repo_files(root):
        lines = _text_lines(path)
        if lines is None:
            continue
        rel = path.relative_to(root).as_posix()
        for number, line in enumerate(lines, start=1):
            if EM_DASH in line:
                findings.append(Finding(rel, number, "em dash"))
    return findings


def scan_sql(rel: str, text: str) -> list[Finding]:
    """Block-list scan: refuses words that only one of SQLite and Postgres accepts."""
    findings = []
    for number, line in enumerate(text.splitlines(), start=1):
        if "# sqlite-only connection setting" in line:
            continue  # connection code, not SQL sent as data (docs/BUILD-PLAN.md section 5.1)
        code = line.split("--", 1)[0].split("#", 1)[0].upper()
        for word in SQL_FORBIDDEN:
            if word in code:
                findings.append(Finding(rel, number, f"non-portable SQL: {word.strip()}"))
    if UPDATE_LIMIT_RE.search(text.upper()):
        findings.append(Finding(rel, 0, "non-portable SQL: LIMIT inside UPDATE"))
    return findings


def scan_migration(rel: str, text: str) -> list[Finding]:
    """Allow-list scan of one migration file, plus the block-list."""
    findings = scan_sql(rel, text)
    lines = text.splitlines()
    if not lines or not lines[0].startswith("-- probe: SELECT ") or " FROM " not in lines[0].upper():
        findings.append(Finding(rel, 1, "first line must be '-- probe: SELECT <column> FROM <table> ...'"))
    code = "\n".join(line.split("--", 1)[0] for line in lines)
    for statement in code.split(";"):
        statement = " ".join(statement.split()).upper()
        if not statement:
            continue
        if not statement.startswith(MIGRATION_STATEMENTS):
            findings.append(Finding(rel, 0, f"statement not allowed in a migration: {statement[:40]}"))
        elif statement.startswith("ALTER TABLE ") and " ADD COLUMN " not in statement:
            findings.append(Finding(rel, 0, "ALTER TABLE may only ADD COLUMN"))
    return findings


def sql_lint(root: Path) -> list[Finding]:
    findings = []
    for path in sorted(root.glob("harness/**/migrations/*.sql")):
        findings.extend(scan_migration(path.relative_to(root).as_posix(), path.read_text(encoding="utf-8")))
    for path in sorted(root.glob("harness/board/*.py")):
        findings.extend(scan_sql(path.relative_to(root).as_posix(), path.read_text(encoding="utf-8")))
    return findings


def _git(root: Path, *args: str) -> str:
    out = subprocess.run(["git", *args], cwd=root, check=True, capture_output=True).stdout
    return out.decode("utf-8", errors="replace")


def git_history_lint(root: Path) -> list[Finding]:
    """Commit messages, author fields and every line ever committed must hold no private data."""
    findings = []
    try:
        log = _git(root, "log", "--format=%H%x00%an <%ae>%x00%cn <%ce>%x00%B%x01")
    except subprocess.CalledProcessError:
        return findings
    for entry in log.split("\x01"):
        entry = entry.strip("\n")
        if not entry:
            continue
        commit, author, committer, message = (entry.split("\x00") + ["", "", ""])[:4]
        label = f"commit {commit[:10]}"
        for who in (author, committer):
            for finding in scan_text_for_private_data(label, [who]):
                findings.append(Finding(label, 0, f"author field: {finding.message}"))
        findings.extend(scan_text_for_private_data(label, message.splitlines()))
    findings.extend(_history_content_lint(root))
    return findings


def _history_content_lint(root: Path) -> list[Finding]:
    """Every line ever added in a commit: data deleted later still sits in history."""
    try:
        patch = _git(root, "log", "-p", "--all", "--no-color", "--format=commit %H", "--unified=0")
    except subprocess.CalledProcessError:
        return []
    findings, commit, name = [], "", ""
    for line in patch.splitlines():
        if line.startswith("commit "):
            commit = line[7:17]
        elif line.startswith("+++ "):
            name = line[6:] if line.startswith("+++ b/") else line[4:]
        elif line.startswith("+"):
            findings.extend(scan_text_for_private_data(f"commit {commit} {name}", [line[1:]]))
    return findings


def tracked_local_lint(root: Path) -> list[Finding]:
    """Local-only files and runtime state must never be tracked."""
    findings = []
    for name in _git(root, "ls-files").splitlines():
        if name.startswith(LOCAL_ONLY) or "state" in Path(name).parts[:-1]:
            findings.append(Finding(name, 0, "local-only file is tracked"))
    return findings


def _normal_lines(path: Path) -> list[str]:
    lines = _text_lines(path) or []
    return [" ".join(line.split()) for line in lines if len(line.strip()) > 3]


def overlap_lint(root: Path, reference: Path | None = None) -> list[Finding]:
    """No run of OVERLAP_LINES identical non-trivial lines may be shared with the reference copy."""
    reference = reference or root / "reference"
    if not reference.is_dir():
        return []
    windows: set[tuple[str, ...]] = set()
    for ref_file in reference.rglob("*"):
        if ref_file.is_file():
            lines = _normal_lines(ref_file)
            for i in range(len(lines) - OVERLAP_LINES + 1):
                windows.add(tuple(lines[i:i + OVERLAP_LINES]))
    findings = []
    for path in repo_files(root):
        if path.relative_to(root).parts[:1] == ("vendor",):
            continue  # adapted with permission, listed in docs/SOURCES.md (docs/DECISIONS.md, decision 10)
        lines = _normal_lines(path)
        for i in range(len(lines) - OVERLAP_LINES + 1):
            if tuple(lines[i:i + OVERLAP_LINES]) in windows:
                findings.append(Finding(path.relative_to(root).as_posix(), 0, "shares 8 lines with the reference copy"))
                break
    return findings
