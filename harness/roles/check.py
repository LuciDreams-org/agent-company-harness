"""`ach roles check`: every agent has a role file in the fixed format, with a review log.

Role file (`roles/<agent>.md`, design section 4): a `# <agent>` title, then six parts in this order:
Role, Core Mission, Execution Protocol, Constraints, Safety and Fallback, Output. No header block: the
generator writes the header. A version line `Version <n>, <YYYY-MM-DD>` follows the title.

Review log (`roles/reviews/<agent>.md`): one `## Round <n>` section per review round, each with the lines
`Reviewer:`, `Date:`, `Tasks walked:` and `Findings:`. Default level: at least one round. `--final` (wave 8
and the tagged suite): at least 3 rounds and a dry-run line `Dry run: <file sha256> <run id> <result>`
whose hash matches the role file as it is now. The latest such line decides: it must say `pass`.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

from harness.company.table import CompanyError, load

PARTS = ("Role", "Core Mission", "Execution Protocol", "Constraints", "Safety and Fallback", "Output")
ROUND_FIELDS = ("Reviewer:", "Date:", "Tasks walked:", "Findings:")
VERSION_RE = re.compile(r"^Version (\d+), (\d{4}-\d{2}-\d{2})$", re.M)
DRY_RUN_RE = re.compile(r"^Dry run: ([0-9a-f]{64}) (\S+) (pass|fail)$", re.M)
FINAL_ROUNDS = 3


def role_format(agent: str, text: str) -> list[str]:
    problems = []
    lines = text.splitlines()
    if lines and lines[0].strip() == "---":
        problems.append(f"roles/{agent}.md: no header block; the generator writes it")
    if not lines or lines[0].strip() != f"# {agent}":
        problems.append(f"roles/{agent}.md: first line must be '# {agent}'")
    if not VERSION_RE.search(text):
        problems.append(f"roles/{agent}.md: needs a line 'Version <n>, <YYYY-MM-DD>'")
    headings, bodies, fence = [], [], ""
    for line in lines:
        mark = re.match(r"^\s*(`{3,}|~{3,})", line)
        if mark and (not fence or (mark.group(1)[0] == fence[0] and len(mark.group(1)) >= len(fence))):
            fence = "" if fence else mark.group(1)
        elif not fence and line.startswith("## "):
            headings.append(line[3:].strip())
            bodies.append([])
            continue
        if bodies and line.strip():
            bodies[-1].append(line)
    if headings != list(PARTS):
        problems.append(f"roles/{agent}.md: parts must be exactly {', '.join(PARTS)} in order; found {headings}")
    problems += [f"roles/{agent}.md: part '{h}' is empty" for h, body in zip(headings, bodies) if not body]
    return problems


def review_log(agent: str, text: str, role_text: str, *, final: bool) -> list[str]:
    where = f"roles/reviews/{agent}.md"
    numbers = [int(n) for n in re.findall(r"^## Round (\d+)[ \t]*$", text, flags=re.M)]
    rounds = re.split(r"^## Round \d+[ \t]*$", text, flags=re.M)[1:]
    problems = []
    if not rounds:
        problems.append(f"{where}: no review round logged")
    if numbers != list(range(1, len(numbers) + 1)):
        problems.append(f"{where}: rounds must be numbered 1, 2, 3 and so on, in order; found {numbers}")
    for number, body in enumerate(rounds, start=1):
        for field in ROUND_FIELDS:
            match = re.search(rf"^{re.escape(field)}[ \t]*(\S.*)$", body, re.M)
            if not match:
                problems.append(f"{where}: round {number} needs a '{field}' line with content")
    if final:
        if len(rounds) < FINAL_ROUNDS:
            problems.append(f"{where}: final level needs {FINAL_ROUNDS} rounds, found {len(rounds)}")
        digest = hashlib.sha256(role_text.encode("utf-8")).hexdigest()
        # The latest dry-run line of the current role file decides: a later failed run is not hidden by an
        # earlier pass.
        current = [m.group(3) for m in DRY_RUN_RE.finditer(text) if m.group(1) == digest]
        if not current:
            problems.append(f"{where}: final level needs a passing dry run of the current role file")
        elif current[-1] != "pass":
            problems.append(f"{where}: the latest dry run of the current role file failed; a passing one must "
                            "come after it")
    return problems


def check(root: Path, *, final: bool = False) -> list[str]:
    try:
        company = load(root)
    except CompanyError as exc:
        return [str(exc)]
    problems = []
    for agent in sorted(company.agents):
        role = company.root / "roles" / f"{agent}.md"
        if not role.is_file():
            problems.append(f"missing role file roles/{agent}.md")
            continue
        text = role.read_text(encoding="utf-8")
        problems += role_format(agent, text)
        log = company.root / "roles" / "reviews" / f"{agent}.md"
        if not log.is_file():
            problems.append(f"missing review log roles/reviews/{agent}.md")
            continue
        problems += review_log(agent, log.read_text(encoding="utf-8"), text, final=final)
    return problems
