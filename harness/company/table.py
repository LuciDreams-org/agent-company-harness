"""The company table (`company.toml`) as typed data, validated on load.

The shape is frozen: later versions add fields, never rename them. See docs/COMPANY-TABLE.md.
"""

from __future__ import annotations

import json
import os
import re
import string
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

BASE_TOOLS = ("Bash", "Read", "Write", "Edit", "Glob", "Grep")
SERVICE_MODES = ("read-only", "full")
DEFAULT_AGENT_COMMAND = [
    "claude", "-p", "--agent", "{agent}", "--mcp-config", "{mcp_config}", "--strict-mcp-config",
    "--output-format", "stream-json", "--verbose", "--permission-mode", "bypassPermissions",
]


class CompanyError(ValueError):
    """The company folder or table is malformed."""


@dataclass(frozen=True)
class Kind:
    name: str
    publishes: bool
    check: str = ""  # the proof check for this kind; empty means the agent's default_check


@dataclass(frozen=True)
class ServiceUse:
    name: str
    mode: str


@dataclass(frozen=True)
class Service:
    name: str
    mcp: dict
    read_tools: tuple[str, ...] = ()
    draft_tools: tuple[str, ...] = ()
    write_tools: tuple[str, ...] = ()
    send_tools: tuple[str, ...] = ()


@dataclass(frozen=True)
class Helper:
    name: str
    description: str
    tools: tuple[str, ...]
    model: str


@dataclass(frozen=True)
class Agent:
    name: str
    lead: str
    description: str
    model: str
    tools: tuple[str, ...]
    services: tuple[ServiceUse, ...]
    checks: tuple[str, ...]
    default_check: str
    needs_review: bool
    kinds: tuple[Kind, ...]
    helpers: tuple[Helper, ...] = ()
    blocked_paths: tuple[str, ...] = ()  # more paths this agent may not open with Read or Edit

    def kind(self, name: str) -> Kind | None:
        return next((k for k in self.kinds if k.name == name), None)


@dataclass(frozen=True)
class Lead:
    name: str
    chat_users: tuple[str, ...]


@dataclass(frozen=True)
class Owner:
    name: str
    chat_users: tuple[str, ...]


@dataclass
class Company:
    root: Path
    name: str
    skills_dir: Path
    scheduler_file: Path
    crash_log: Path
    runs_dir: Path
    auto_publish_kind: str
    owners: dict[str, Owner]
    skill_loop: bool
    stuck_after_hours: int
    leads: dict[str, Lead]
    services: dict[str, Service]
    agents: dict[str, Agent]
    approvals_enabled: tuple[str, ...]
    tier_overrides: dict[str, int]
    adapters: dict[str, str]
    agent_command: list[str]
    test_command: list[str]
    run_timeout_s: int | None
    desktop_width: int
    phone_width: int
    pass_env: tuple[str, ...] = ()  # extra environment names a run may see (for example a model login)
    blocked_paths: tuple[str, ...] = ()  # more paths no agent may open with Read or Edit
    raw: dict = field(repr=False, default_factory=dict)

    @property
    def state(self) -> Path:
        return self.root / "state"

    def agent(self, name: str) -> Agent:
        if name not in self.agents:
            raise CompanyError(f"no such agent: {name}")
        return self.agents[name]


NAME_RE = re.compile(r"^[a-z][a-z0-9-]{0,62}$")
RESERVED_HOMES = frozenset({"shared", "owner-session"})
PLACEHOLDERS = frozenset({"agent", "mcp_config", "run_dir", "prompt_file", "company", "python", "harness"})


def _table(value: object, where: str) -> dict:
    if not isinstance(value, dict):
        raise CompanyError(f"{where}: must be a table")
    return value


def _name(data: object, where: str) -> str:
    """Names become folder names, so they are kept to lower-case letters, digits and dashes."""
    value = _str(_table(data, where), "name", where)
    if not NAME_RE.fullmatch(value):
        raise CompanyError(f"{where}: name {value!r} must be lower-case letters, digits and dashes")
    return value


def _int(value: object, where: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise CompanyError(f"{where} must be a whole number")
    return value


def _str(data: dict, key: str, where: str, default: str | None = None) -> str:
    """One line of text: values go into generated file headers, where a line break would add a field."""
    value = data.get(key, default)
    if not isinstance(value, str) or (default is None and not value):
        raise CompanyError(f"{where}: `{key}` must be a non-empty string")
    if not one_line(value):
        raise CompanyError(f"{where}: `{key}` must be one line")
    return value


def one_line(value: str) -> bool:
    """No line break or other control character: the value goes into a generated file as one line."""
    return not any(ord(c) < 32 or ord(c) == 127 or c in "  \u0085" for c in value)


def plain_path(value: str) -> bool:
    """A relative path with no empty, `.` or `..` part: block rules match paths as written."""
    parts = value.split("/")
    return (bool(value) and not value.startswith("/") and "\\" not in value and one_line(value)
            and not any(p in ("", ".", "..") for p in parts))


# A tool name, with an optional rule in brackets: `Read`, `mcp__email__search`, `Bash(git *)`.
TOOL_RE = re.compile(r"[A-Za-z][A-Za-z0-9_.-]*(\([^,()\n]*\))?")


def _strs(data: dict, key: str, where: str) -> tuple[str, ...]:
    value = data.get(key, [])
    if not isinstance(value, list) or not all(isinstance(v, str) and v and one_line(v) for v in value):
        raise CompanyError(f"{where}: `{key}` must be a list of one-line strings")
    return tuple(value)


def _tools(data: dict, key: str, where: str) -> tuple[str, ...]:
    tools = _strs(data, key, where)
    bad = [t for t in tools if not TOOL_RE.fullmatch(t)]
    if bad:
        raise CompanyError(f"{where}: `{key}` has a value that is not one tool name: {bad[0]!r}")
    return tools


def blocked_path_ok(value: str) -> bool:
    """A path for the Read and Edit block list: absolute (`/srv/keys/**`) or relative to the company folder
    (`secrets/**`). Only `*`, `**` and `?` are glob signs. `~`, round, square and curly brackets, `!` or `#`
    at the start, a backslash, a placeholder, spaces at either end, a trailing `/` and empty, `.` or `..`
    parts are not allowed: the path is written into a rule as is, in the one absolute form a real run
    proved, and the company check reads it with the same three glob signs Claude Code gives it."""
    rest = value.removeprefix("/")
    return (plain_path(rest) and not any(c in value for c in "()[]{}$~") and not value.startswith(("!", "#"))
            and value == value.strip() and rest.strip("/*?") != "")


def _blocked_paths(data: dict, where: str) -> tuple[str, ...]:
    paths = _strs(data, "blocked_paths", where)
    bad = [p for p in paths if not blocked_path_ok(p)]
    if bad:
        raise CompanyError(f"{where}: blocked_paths has a path that cannot be a block rule: {bad[0]!r} (use an "
                           "absolute path or a path relative to the company folder; only *, ** and ? as glob "
                           "signs; no ~, brackets, $, ! or # at the start, spaces at the ends, trailing /, "
                           "empty, . or .. parts, and not the whole drive)")
    return tuple(dict.fromkeys(paths))


def _inside(root: Path, relative: str, where: str) -> Path:
    path = (root / relative).resolve()
    if not path.is_relative_to(root.resolve()):
        raise CompanyError(f"{where}: path must stay inside the company folder: {relative}")
    return path


def _runs_dir(root: Path, value: object) -> Path:
    """The runs folder may lie anywhere except under `state/`: agents are denied Read and Edit on all of
    `state/`, and a deny rule cannot leave a hole for the runs folder (a deny always wins)."""
    if not isinstance(value, str) or not value:
        raise CompanyError("[company] runs_dir must be a path")
    path = (root / value).resolve()
    if path.is_relative_to((root / "state").resolve()):
        raise CompanyError(f"[company] runs_dir {value} is under state/, which agents may not read; use for "
                           "example runs_dir = \"runs\"")
    return path


def _agent(data: dict) -> Agent:
    name = _name(data, "agent")
    if name in RESERVED_HOMES:
        raise CompanyError(f"agent {name}: that name is a home for rules, not an agent name")
    where = f"agent {name}"
    services = []
    for use in data.get("services", []):
        if not isinstance(use, dict):
            raise CompanyError(f"{where}: each service must be a table with name and mode")
        mode = _str(use, "mode", where)
        if mode not in SERVICE_MODES:
            raise CompanyError(f"{where}: service mode must be one of {SERVICE_MODES}")
        services.append(ServiceUse(_str(use, "name", where), mode))
    kinds = []
    for kind in data.get("kinds", []):
        if not isinstance(kind, dict) or not isinstance(kind.get("publishes"), bool):
            raise CompanyError(f"{where}: each kind needs a name and publishes = true or false")
        kinds.append(Kind(_name(kind, f"{where} kind"), kind["publishes"], kind.get("check", "")))
    helpers = []
    for helper in data.get("helpers", []):
        hname = _name(helper, f"{where} helper")
        helpers.append(Helper(hname, _str(helper, "description", f"{where} helper {hname}"),
                              _tools(helper, "tools", f"{where} helper {hname}"),
                              _str(helper, "model", f"{where} helper {hname}")))
    checks = _strs(data, "checks", where)
    default_check = data.get("default_check", "")
    if default_check and default_check not in checks:
        raise CompanyError(f"{where}: default_check must be one of its checks")
    for kind in kinds:
        if not isinstance(kind.check, str) or (kind.check and kind.check not in checks):
            raise CompanyError(f"{where}: kind {kind.name} check must be one of its checks")
    needs_review = data.get("needs_review", False)
    if not isinstance(needs_review, bool):
        raise CompanyError(f"{where}: needs_review must be true or false")
    return Agent(
        name=name, lead=_str(data, "lead", where), description=_str(data, "description", where),
        model=_str(data, "model", where), tools=_tools(data, "tools", where), services=tuple(services),
        checks=checks, default_check=default_check, needs_review=needs_review, kinds=tuple(kinds),
        helpers=tuple(helpers), blocked_paths=_blocked_paths(data, where),
    )


def load(root: Path) -> Company:
    root = Path(root).resolve()
    table_file = root / "company.toml"
    if not table_file.is_file():
        raise CompanyError(f"no company.toml in {root}")
    try:
        raw = tomllib.loads(table_file.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        raise CompanyError(f"company.toml: {exc}") from exc

    info = raw.get("company")
    if not isinstance(info, dict):
        raise CompanyError("company.toml: missing [company]")
    owners = {}
    for owner in info.get("owners", []):
        oname = _name(owner, "owner")
        owners[oname] = Owner(oname, _strs(owner, "chat_users", f"owner {oname}"))
    if not owners:
        raise CompanyError("[company]: at least one owner is needed")

    leads = {}
    for lead in raw.get("lead", []):
        lname = _name(lead, "lead")
        if lname in leads:
            raise CompanyError(f"lead {lname} is listed twice")
        leads[lname] = Lead(lname, _strs(lead, "chat_users", f"lead {lname}"))

    services = {}
    for svc in raw.get("service", []):
        sname = _name(svc, "service")
        mcp = svc.get("mcp", {})
        if not isinstance(mcp, dict):
            raise CompanyError(f"service {sname}: mcp must be a table")
        services[sname] = Service(sname, mcp, _tools(svc, "read_tools", sname), _tools(svc, "draft_tools", sname),
                                  _tools(svc, "write_tools", sname), _tools(svc, "send_tools", sname))

    agents = {}
    for data in raw.get("agent", []):
        agent = _agent(data)
        if agent.name in agents:
            raise CompanyError(f"agent {agent.name} is listed twice")
        if agent.lead != "owner-session" and agent.lead not in leads:
            raise CompanyError(f"agent {agent.name}: unknown lead {agent.lead}")
        for use in agent.services:
            if use.name not in services:
                raise CompanyError(f"agent {agent.name}: unknown service {use.name}")
        agents[agent.name] = agent

    approvals = _table(raw.get("approvals", {}), "[approvals]")
    tiers = approvals.get("tiers", {})
    if not isinstance(tiers, dict) or not all(
            isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 3 for v in tiers.values()):
        raise CompanyError("[approvals] tiers must map action kinds to 0, 1, 2 or 3")
    runner = _table(raw.get("runner", {}), "[runner]")
    agent_command = runner.get("agent_command", DEFAULT_AGENT_COMMAND)
    if os.environ.get("ACH_AGENT_COMMAND"):  # for tests and dry runs: a JSON list that replaces the command
        try:
            agent_command = json.loads(os.environ["ACH_AGENT_COMMAND"])
        except ValueError as exc:
            raise CompanyError(f"ACH_AGENT_COMMAND is not a JSON list: {exc}") from exc
    if not isinstance(agent_command, list) or not agent_command or not all(isinstance(p, str) for p in agent_command):
        raise CompanyError("[runner] agent_command must be a non-empty list of strings")
    for part in agent_command:
        unknown = {f for _, f, _, _ in string.Formatter().parse(part) if f is not None} - PLACEHOLDERS
        if unknown:
            raise CompanyError(f"[runner] agent_command: unknown placeholder {sorted(unknown)}")
    site = _table(raw.get("site_check", {}), "[site_check]")
    stuck = _int(info.get("stuck_after_hours", 6), "[company] stuck_after_hours")
    # No time limit unless the table sets one (the first build has none; the option stays for a company
    # that wants it). The daily report still lists runs that look stuck.
    run_timeout = None
    if "run_timeout_s" in runner:
        run_timeout = _int(runner["run_timeout_s"], "[runner] run_timeout_s")
        if run_timeout <= 0:
            raise CompanyError("[runner] run_timeout_s must be above 0 (leave it out for no time limit)")
    test_command = runner.get("test_command", [])
    if not isinstance(test_command, list) or not all(isinstance(p, str) for p in test_command):
        raise CompanyError("[runner] test_command must be a list of strings")
    pass_env = _strs(runner, "pass_env", "[runner]")
    bad_env = [n for n in pass_env if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", n) or n.startswith("ACH_")]
    if bad_env:
        raise CompanyError(f"[runner] pass_env: not a plain environment name, or an ACH_ name: {bad_env}")
    skill_loop = info.get("skill_loop", True)
    if not isinstance(skill_loop, bool):
        raise CompanyError("[company]: skill_loop must be true or false")

    company = Company(
        root=root,
        name=_str(info, "name", "[company]"),
        skills_dir=_inside(root, info.get("skills_dir", "skills"), "skills_dir"),
        scheduler_file=_inside(root, info.get("scheduler_file", "jobs.toml"), "scheduler_file"),
        crash_log=_inside(root, info.get("crash_log", "state/crash.jsonl"), "crash_log"),
        runs_dir=_runs_dir(root, info.get("runs_dir", "runs")),
        auto_publish_kind=info.get("auto_publish_kind", ""),
        owners=owners,
        skill_loop=skill_loop,
        stuck_after_hours=stuck,
        leads=leads,
        services=services,
        agents=agents,
        approvals_enabled=_strs(approvals, "enabled", "[approvals]"),
        tier_overrides=dict(tiers),
        adapters={k: v for k, v in raw.get("adapters", {}).items() if isinstance(v, str)},
        agent_command=list(agent_command),
        test_command=list(test_command),
        run_timeout_s=run_timeout,
        desktop_width=_int(site.get("desktop_width", 1280), "[site_check] desktop_width"),
        phone_width=_int(site.get("phone_width", 390), "[site_check] phone_width"),
        pass_env=pass_env,
        blocked_paths=_blocked_paths(info, "[company]"),
        raw=raw,
    )
    return company
