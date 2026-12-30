"""The company table (`company.toml`) as typed data, validated on load.

The shape is frozen: later versions add fields, never rename them. See docs/COMPANY-TABLE.md.
"""

from __future__ import annotations

import json
import os
import re
import string
import tomllib
from dataclasses import dataclass, field, replace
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
    leads: tuple[str, ...] = ()  # a lead agent: the agents it hands parts to and reviews (design section 18)
    work_copies: str = ""  # the folder of code project copies its runs may start in (design section 20)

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


@dataclass(frozen=True)
class Approver:
    """One `[[approvals.approver]]` row: `agent` may answer requests of `kind` (from the agents in
    `requesters`, or from every agent when that is empty) before an owner does (design section 17)."""
    kind: str
    agent: str
    requesters: tuple[str, ...]
    daily_limit: int
    wait_minutes: int


LEAD_APPROVER = "lead"  # `agent = "lead"` in a row: the requesting agent's lead agent approves
MAX_APPROVER_DAILY_LIMIT = 100
MAX_APPROVER_WAIT_MINUTES = 1440
DEFAULT_APPROVER_WAIT_MINUTES = 10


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
    agent_approval: bool = False  # the one switch: false turns every approver row off at once
    approvers: tuple[Approver, ...] = ()
    # Approval kind -> the one service tool the runner side calls after approval (design section 19).
    service_tools: dict[str, str] = field(default_factory=dict)
    raw: dict = field(repr=False, default_factory=dict)

    def approver_for(self, kind: str, requester: str) -> Approver | None:
        """The row that hands this kind, from this agent, to an approver agent: a row naming the agent wins
        over a row for every agent. None when agent approval is off or no row matches."""
        if not self.agent_approval:
            return None
        rows = [a for a in self.approvers if a.kind == kind]
        row = (next((a for a in rows if requester in a.requesters), None)
               or next((a for a in rows if not a.requesters), None))
        if row is not None and row.agent == LEAD_APPROVER:  # the requesting agent's own lead agent
            lead = self.lead_of(requester)
            return replace(row, agent=lead) if lead else None
        return row

    def is_approver(self, agent: str) -> bool:
        if any(a.agent == LEAD_APPROVER for a in self.approvers) and self.agents.get(agent) \
                and self.agents[agent].leads:
            return True
        return any(a.agent == agent for a in self.approvers)

    def lead_of(self, agent: str) -> str:
        """The lead agent that leads this agent, or empty."""
        return next((a.name for a in self.agents.values() if agent in a.leads), "")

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
        helpers=tuple(helpers), blocked_paths=_blocked_paths(data, where), leads=_strs(data, "leads", where),
        work_copies=_work_copies(data, where),
    )


def _work_copies(data: dict, where: str) -> str:
    value = data.get("work_copies", "")
    if not isinstance(value, str):
        raise CompanyError(f"{where}: work_copies must be one folder (text)")
    if value and (value != value.strip() or value.startswith("~") or ".." in Path(value).parts
                  or not plain_path(value.removeprefix("/"))):
        raise CompanyError(f"{where}: work_copies {value!r} is not a plain folder path")
    return value.rstrip("/")


def _check_work_copies(root: Path, runs_dir: Path, agents: dict[str, Agent]) -> None:
    """The folder must not hold the company folder, and must not lie in its state or runs folders. Only a
    maker may have it: not the checker and not a lead agent (it does none of the work itself)."""
    for agent in agents.values():
        if not agent.work_copies:
            continue
        where = f"agent {agent.name}: work_copies"
        if agent.name == "checker" or agent.leads:
            raise CompanyError(f"{where}: only a maker agent runs in a project (not the checker or a lead agent)")
        folder = Path(agent.work_copies)
        folder = (folder if folder.is_absolute() else root / folder).resolve()
        real_root = root.resolve()
        if real_root.is_relative_to(folder):
            raise CompanyError(f"{where} holds the company folder")
        if folder.is_relative_to(real_root / "state") or folder.is_relative_to(runs_dir.resolve()):
            raise CompanyError(f"{where} lies in the company's state or runs folder")


def _check_leads(agents: dict[str, Agent]) -> None:
    """A lead agent leads roster agents other than the checker and itself; each agent has at most one lead
    agent; a lead agent is not led and starts no helpers (it does none of the parts itself)."""
    led_by: dict[str, str] = {}
    for agent in agents.values():
        for name in agent.leads:
            if name not in agents or name == "checker" or name == agent.name:
                raise CompanyError(f"agent {agent.name}: leads may name only other roster agents, not {name}")
            if name in led_by:
                raise CompanyError(f"agent {name} is led by both {led_by[name]} and {agent.name}")
            led_by[name] = agent.name
        if agent.leads and agent.helpers:
            raise CompanyError(f"agent {agent.name}: a lead agent delegates; it starts no helpers")
    for name, lead in led_by.items():
        if agents[name].leads:
            raise CompanyError(f"agent {name} is a lead agent and is led by {lead}: one level of leads only")


def service_tool_parts(tool: str) -> tuple[str, str]:
    """`mcp__<service>__<tool>` -> (service, tool name the server knows). Empty parts when it is not one."""
    match = re.fullmatch(r"mcp__([A-Za-z0-9_-]+?)__([A-Za-z0-9_-]+)", tool)
    return (match.group(1), match.group(2)) if match else ("", "")


def _service_tools(approvals: dict, services: dict[str, Service], adapters: object) -> dict[str, str]:
    """`[approvals.service_tools]`: kind = "mcp__<service>__<tool>". The tool must be one of a listed service's
    send tools (never on an agent's list), and a kind has either a program in [adapters] or a service tool, never both."""
    rows = _table(approvals.get("service_tools", {}), "[approvals.service_tools]")
    found: dict[str, str] = {}
    for kind, tool in rows.items():
        where = f"[approvals.service_tools] {kind}"
        if not re.fullmatch(r"[a-z][a-z0-9-]*", kind):
            raise CompanyError(f"{where}: {kind!r} is not a plain lower-case kind name")
        if not isinstance(tool, str):
            raise CompanyError(f"{where}: must be one tool name (text)")
        service, _ = service_tool_parts(tool)
        if not service or service not in services:
            raise CompanyError(f"{where}: {tool!r} is not mcp__<service>__<tool> for a listed [[service]]")
        if tool not in services[service].send_tools:  # a send tool is on no agent's list: no agent calls it
            raise CompanyError(f"{where}: {tool} is not one of service {service}'s send_tools")
        if isinstance(adapters, dict) and kind in adapters:
            raise CompanyError(f"{where}: kind {kind} also has a program in [adapters]; name one way to carry it out")
        found[kind] = tool
    return found


def _approvers(approvals: dict, agents: dict[str, Agent]) -> tuple[bool, tuple[Approver, ...]]:
    """`agent_approval` and the `[[approvals.approver]]` rows, checked against the roster (design section 17).
    Refused: an unknown or checker approver, an approver in its own `for` list, a second row for the same
    kind and requester, and a limit out of range."""
    switch = approvals.get("agent_approval", False)
    if not isinstance(switch, bool):
        raise CompanyError("[approvals] agent_approval must be true or false")
    rows = approvals.get("approver", [])
    if not isinstance(rows, list):
        raise CompanyError("[approvals] approver must be a list of [[approvals.approver]] rows")
    found: list[Approver] = []
    seen: set[tuple[str, str]] = set()
    for number, row in enumerate(rows, start=1):
        where = f"[[approvals.approver]] row {number}"
        row = _table(row, where)
        unknown = sorted(set(row) - {"kind", "agent", "for", "daily_limit", "wait_minutes"})
        if unknown:
            raise CompanyError(f"{where}: unknown field {unknown[0]!r}")
        kind, agent = _str(row, "kind", where), _str(row, "agent", where)
        if not re.fullmatch(r"[a-z][a-z0-9-]*", kind):
            raise CompanyError(f"{where}: kind {kind!r} is not a plain lower-case kind name")
        if agent == LEAD_APPROVER:
            if not any(a.leads for a in agents.values()):
                raise CompanyError(f'{where}: agent = "lead" needs at least one lead agent (an agent with leads)')
        elif agent not in agents:
            raise CompanyError(f"{where}: unknown agent {agent}")
        if agent == "checker":
            raise CompanyError(f"{where}: the checker reviews the work it would approve, so it cannot approve")
        requesters = _strs(row, "for", where)
        for name in requesters:
            if name not in agents:
                raise CompanyError(f"{where}: unknown agent {name} in for")
        if agent in requesters:
            raise CompanyError(f"{where}: {agent} would approve its own requests")
        if "daily_limit" not in row:
            raise CompanyError(f"{where}: daily_limit is needed (a number of answers a day)")
        limit = _int(row["daily_limit"], f"{where} daily_limit")
        if not 1 <= limit <= MAX_APPROVER_DAILY_LIMIT:
            raise CompanyError(f"{where}: daily_limit must be 1 to {MAX_APPROVER_DAILY_LIMIT}")
        wait = _int(row.get("wait_minutes", DEFAULT_APPROVER_WAIT_MINUTES), f"{where} wait_minutes")
        if not 0 <= wait <= MAX_APPROVER_WAIT_MINUTES:
            raise CompanyError(f"{where}: wait_minutes must be 0 to {MAX_APPROVER_WAIT_MINUTES}")
        for name in requesters or ("*",):
            if (kind, name) in seen:
                raise CompanyError(f"{where}: a second approver for kind {kind}"
                                   + (f" and agent {name}" if name != "*" else ""))
            seen.add((kind, name))
        found.append(Approver(kind, agent, requesters, limit, wait))
    return switch, tuple(found)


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

    _check_leads(agents)
    approvals = _table(raw.get("approvals", {}), "[approvals]")
    tiers = approvals.get("tiers", {})
    if not isinstance(tiers, dict) or not all(
            isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 3 for v in tiers.values()):
        raise CompanyError("[approvals] tiers must map action kinds to 0, 1, 2 or 3")
    agent_approval, approvers = _approvers(approvals, agents)
    runner =_table(raw.get("runner", {}), "[runner]")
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
        agent_approval=agent_approval,
        approvers=approvers,
        service_tools=_service_tools(approvals, services, raw.get("adapters", {})),
        raw=raw,
    )
    # Imported here, not at the top: tiers reads this module's Company.
    from harness.approvals import tiers
    for row in approvers:
        if tiers.tier(company, row.kind) == tiers.BLOCKED:
            raise CompanyError(f"[[approvals.approver]]: kind {row.kind} is blocked (tier 3); no agent approves it")
        if row.kind not in company.approvals_enabled:
            raise CompanyError(f"[[approvals.approver]]: kind {row.kind} is not on the enabled list")
    _check_work_copies(root, company.runs_dir, agents)
    return company
