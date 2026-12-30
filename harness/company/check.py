"""`ach company check`: the table, the homes, the scheduler file and where runs happen.

Each problem is one line. The check never changes a file.
"""

from __future__ import annotations

import shlex
import tempfile
import tomllib
from pathlib import Path

from harness.company.homes import check_home, load_homes
from harness.company.table import NAME_RE, Company, CompanyError, load
from harness.generator import build
from harness.integrations import config as integrations

RULES_FILES = ("CLAUDE.md", "CLAUDE.local.md", ".claude/CLAUDE.md", ".claude/rules")
JOB_FIELDS = {"name": str, "owner": str, "desc": str, "cron": str, "cmd": str, "managed": bool,
              "criticality": str, "timeout": int, "catchup": bool, "autofix": str}
CRITICALITY = ("low", "medium", "high")
AUTOFIX = ("off", "diagnose-only", "on")
HARNESS_COMMAND = "harness/bin/ach"
JOB_FAILURE_KIND = "job-failure"


def cmd_words(cmd: str) -> list[str]:
    try:
        return shlex.split(cmd)
    except ValueError as exc:
        raise CompanyError(f"cmd {cmd!r} cannot be split into words: {exc}") from exc


def load_jobs(company: Company) -> list[dict]:
    path = company.scheduler_file
    if not path.is_file():
        raise CompanyError(f"missing scheduler file {path.name}")
    try:
        jobs = tomllib.loads(path.read_text(encoding="utf-8")).get("job", [])
    except tomllib.TOMLDecodeError as exc:
        raise CompanyError(f"{path.name}: {exc}") from exc
    if not isinstance(jobs, list):
        raise CompanyError(f"{path.name}: jobs must be [[job]] tables")
    return jobs


def check_jobs(company: Company) -> list[str]:
    problems, names = [], set()
    for number, job in enumerate(load_jobs(company), start=1):
        if not isinstance(job, dict):
            problems.append(f"job {number}: must be a table")
            continue
        where = f"job {job.get('name', number)}"
        before = len(problems)
        for key, kind in JOB_FIELDS.items():
            value = job.get(key)
            if not isinstance(value, kind) or (kind is int and isinstance(value, bool)):
                problems.append(f"{where}: `{key}` is missing or not a {kind.__name__}")
        if len(problems) > before:
            continue
        try:
            words = cmd_words(job["cmd"])
        except CompanyError as exc:
            problems.append(f"{where}: {exc}")
            continue
        if not NAME_RE.fullmatch(job["name"]) or job["name"] in names:
            problems.append(f"{where}: name must be unique, lower-case letters, digits and dashes")
        names.add(job["name"])
        owner = job["owner"]
        if not (owner in company.agents or (owner.startswith("project:") and NAME_RE.fullmatch(owner[8:]))):
            problems.append(f"{where}: owner must be an agent or project:<folder>, not {owner!r}")
        elif owner in company.agents and words and words[0] != HARNESS_COMMAND and \
                company.agents[owner].kind(JOB_FAILURE_KIND) is None:
            problems.append(f"{where}: owner {owner} gets a task when it fails, so it needs a kind "
                            f"{JOB_FAILURE_KIND}")
        if job["criticality"] not in CRITICALITY:
            problems.append(f"{where}: criticality must be one of {CRITICALITY}")
        if job["autofix"] not in AUTOFIX:
            problems.append(f"{where}: autofix must be one of {AUTOFIX}")
        if len(job["cron"].split()) != 5:
            problems.append(f"{where}: cron must have 5 fields")
        if "monitor_only" in job and not isinstance(job["monitor_only"], bool):
            problems.append(f"{where}: monitor_only must be true or false")
        if not words:
            problems.append(f"{where}: empty cmd")
        elif words[0] != HARNESS_COMMAND:
            script = (company.root / words[0]).resolve()
            if not script.is_relative_to(company.root) or not script.is_file():
                problems.append(f"{where}: command {words[0]} is not a file in the company folder")
    return problems


def check_runs_dir(company: Company) -> list[str]:
    """A run folder must not sit under a Claude Code rules file: it would load the owners' rules (probe 2
    showed that every folder above the working folder counts)."""
    problems = [f"runs_dir: {found} would load into every run; move runs_dir" for found in rules_above(company.runs_dir)]
    if problems:
        problems.append(f'runs_dir: fix it with this line under [company] in company.toml: runs_dir = '
                        f'"{suggest_runs_dir(company)}" (a folder outside the company folder with no rules file '
                        f'above it; the check names any it finds)')
    return problems


def check_work_copies(company: Company) -> list[str]:
    """The same for a work copies folder (design section 20): a run in a copy loads every rules file in the
    folders above the copy, and the copy's own files are checked before each run."""
    problems = []
    for agent in company.agents.values():
        if agent.work_copies:
            folder = Path(agent.work_copies)
            folder = (folder if folder.is_absolute() else company.root / folder).resolve()  # the path Claude Code walks
            problems += [f"agent {agent.name}: work_copies: {found} would load into every project run; move the "
                         "folder to one with no rules file above it" for found in rules_above(folder)]
    return problems


def rules_above(folder: Path) -> list[Path]:
    return [f / name for f in (folder, *folder.parents) for name in RULES_FILES if (f / name).exists()]


def suggest_runs_dir(company: Company) -> Path:
    """A runs folder outside the company folder that has no rules file above it: the system temp folder
    first, then the parent of the home folder. The last resort is a fixed name the owner creates."""
    name = company.root.name
    for base in (Path(tempfile.gettempdir()), Path.home().parent, Path("/srv")):
        candidate = base / "ach-runs" / name
        if not candidate.is_relative_to(company.root) and not rules_above(candidate):
            return candidate
    return Path("/srv/ach-runs") / name


def check(root: Path, *, runs_dir: bool = True) -> list[str]:
    try:
        company = load(root)
        homes = load_homes(company)
    except CompanyError as exc:
        return [str(exc)]
    problems = []
    for agent in company.agents.values():
        if agent.lead.startswith("lead:"):
            problems.append(f"agent {agent.name}: lead is a lead name, without lead:")
    if "checker" not in company.agents:
        problems.append("the roster needs a checker agent")
    for entry in (*homes.rules, *homes.facts):
        try:
            check_home(company, entry.home, entry.id)
        except CompanyError as exc:
            problems.append(str(exc))
    problems += check_jobs(company)
    if company.agent_approval and company.approvers:
        try:
            cmds = [str(j.get("cmd", "")) for j in load_jobs(company) if isinstance(j, dict)]
        except CompanyError:
            cmds = []  # check_jobs above already names the broken jobs file
        if not any("ach approve agents" in c for c in cmds):
            problems.append("agent approval is on but no job runs `ach approve agents` (the agent-approvals job): "
                            "no approver agent answers anything")
    problems += build.blocked_path_problems(company, homes)
    try:
        for agent in company.agents:  # every block, on or off, and every clash between blocks
            integrations.for_run(company, agent)
    except integrations.IntegrationError as exc:
        problems.append(str(exc))
    if runs_dir:  # where runs happen on this machine: skipped with --skip-runs-dir, like the runs folder
        problems += check_runs_dir(company) + check_work_copies(company)
    return problems
