"""`integrations.toml`: one block per optional tool, each off unless `enabled = true` (design section 10).

The file is optional. With no file, or with every block off, a run is exactly what it is without the file:
same environment, same run folder. A block that is on may add to each run it applies to:

| # | Key | What it adds | Where |
|---|---|---|---|
| 1 | `enabled` | Nothing by itself; a block with `enabled = false` (the default) adds nothing at all. | |
| 2 | `agents` | Which agents the block applies to; default every agent except the `checker` (`code_tools`: only `developer`). Name `checker` to include it. | |
| 3 | `env` | Environment entries (text values) set for the run. `${COMPANY}` is filled in. | the run's environment |
| 4 | `mcp` | MCP servers, each `{ type = "http" or "sse", url = "..." }`. No command servers: one process per run can freeze a machine. | the run's `mcp.json` |
| 5 | `tools` | Tool names added to the agent's `tools:` line, so the agent may call the servers above. Only `mcp__<server>__<tool>` of this block's own servers: no built-in tool, no wildcard, no send tool. | the run's copy of the agent file |
| 6 | `prompt` | Lines added at the end of the run's prompt (for example "search session memory first"); a line may not start with `#` or `---`. | the run's `prompt.md` |
| 7 | `base_url` | `router` only: the router's address, set as `ANTHROPIC_BASE_URL`. | the run's environment |
| 8 | `ledger` | `router` only: the router's ledger file (JSON lines, each with `ts` and `model`, maybe `saved_usd`), relative to the company folder. After each run its new lines become `routing` records. | records |

Everything a block adds is visible to the agent (its environment, its run folder). Keep secrets the agent
must not see out of this file. Agents cannot read `integrations.toml` itself (generated deny list).
"""

from __future__ import annotations

import json
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from harness.company.table import Company

FILE = "integrations.toml"
BLOCKS = ("router", "session_memory", "context_tools", "tracing", "code_tools")
DEFAULT_AGENTS = {"code_tools": ("developer",)}
KEYS = {"enabled", "agents", "env", "mcp", "tools", "prompt"}
ROUTER_KEYS = {"base_url", "ledger"}
NAME_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
SERVER_RE = re.compile(r"[a-z0-9][a-z0-9_-]*")
TOOL_RE = re.compile(r"mcp__([a-z0-9][a-z0-9_-]*)__[A-Za-z0-9_-]+")  # one tool of one server, no wildcard
PROTECTED_ENV = {"PATH", "HOME"}  # and every name that starts with ACH_ (the harness's own markers)


class IntegrationError(ValueError):
    """`integrations.toml` is not valid."""


@dataclass(frozen=True)
class Block:
    name: str
    agents: tuple[str, ...] | None
    env: dict[str, str] = field(default_factory=dict)
    mcp: dict[str, dict[str, str]] = field(default_factory=dict)
    tools: tuple[str, ...] = ()
    prompt: tuple[str, ...] = ()
    ledger: str = ""

    def applies_to(self, agent: str) -> bool:
        """With no `agents` key: every agent but the checker, which reviews and gets added tools only when
        the file names it."""
        return agent in self.agents if self.agents is not None else agent != "checker"


@dataclass(frozen=True)
class Applied:
    """What the blocks that are on add to one run."""
    env: dict[str, str] = field(default_factory=dict)
    mcp: dict[str, dict[str, str]] = field(default_factory=dict)
    tools: tuple[str, ...] = ()
    prompt: tuple[str, ...] = ()

    def empty(self) -> bool:
        return not (self.env or self.mcp or self.tools or self.prompt)


def _text_list(where: str, value: object, pattern: re.Pattern[str] | None = None) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(isinstance(v, str) and v.strip() for v in value):
        raise IntegrationError(f"{where} must be a list of text")
    bad = [v for v in value if pattern and not pattern.fullmatch(v)]
    if bad or any("\n" in v or "\r" in v for v in value):
        raise IntegrationError(f"{where}: {(bad or value)[0][:60]!r} is not allowed")
    return tuple(value)


def _block(company: Company, name: str, raw: object) -> Block | None:
    where = f"{FILE} [{name}]"
    if not isinstance(raw, dict):
        raise IntegrationError(f"{where} must be a table")
    allowed = KEYS | (ROUTER_KEYS if name == "router" else set())
    unknown = sorted(set(raw) - allowed)
    if unknown:
        raise IntegrationError(f"{where}: unknown key {unknown[0]!r}")
    enabled = raw.get("enabled", False)
    if not isinstance(enabled, bool):
        raise IntegrationError(f"{where}: enabled must be true or false")
    agents = None
    if "agents" in raw:
        agents = _text_list(f"{where} agents", raw["agents"])
        if not agents:
            raise IntegrationError(f"{where}: agents is empty; leave it out to mean every agent")
        for agent in agents:  # only names written in the file; a default may name an agent a company lacks
            if agent not in company.agents:
                raise IntegrationError(f"{where}: agent {agent!r} is not on the roster")
    elif name in DEFAULT_AGENTS:
        agents = DEFAULT_AGENTS[name]
    env = raw.get("env", {})
    if not isinstance(env, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in env.items()):
        raise IntegrationError(f"{where} env must be a table of text values")
    for key in env:
        if not NAME_RE.fullmatch(key) or key in PROTECTED_ENV or key.startswith("ACH_"):
            raise IntegrationError(f"{where} env: {key!r} cannot be set")
    if name == "router" and "base_url" in raw and "ANTHROPIC_BASE_URL" in env:
        raise IntegrationError(f"{where}: base_url and env ANTHROPIC_BASE_URL both set the router address")
    if name == "router" and "base_url" in raw:
        if not isinstance(raw["base_url"], str) or not re.fullmatch(r"https?://\S+", raw["base_url"]):
            raise IntegrationError(f"{where}: base_url must be an http or https address")
        env = {**env, "ANTHROPIC_BASE_URL": raw["base_url"]}
    mcp = raw.get("mcp", {})
    if not isinstance(mcp, dict):
        raise IntegrationError(f"{where} mcp must be a table of servers")
    for server, entry in mcp.items():
        ok = (isinstance(entry, dict) and set(entry) == {"type", "url"} and entry.get("type") in ("http", "sse")
              and isinstance(entry.get("url"), str) and re.fullmatch(r"https?://\S+", entry["url"]))
        if not SERVER_RE.fullmatch(server) or not ok:
            raise IntegrationError(f"{where} mcp.{server}: needs exactly type (http or sse) and an http url")
    ledger = raw.get("ledger", "")
    if not isinstance(ledger, str) or (ledger and (Path(ledger).is_absolute() or ".." in Path(ledger).parts)):
        raise IntegrationError(f"{where}: ledger must be a path inside the company folder")
    tools = _text_list(f"{where} tools", raw["tools"], TOOL_RE) if "tools" in raw else ()
    for tool in tools:  # only tools of this block's own servers: no built-in tool, no wildcard
        server = TOOL_RE.fullmatch(tool).group(1)
        if server not in mcp:
            raise IntegrationError(f"{where} tools: {tool} is not a tool of a server this block adds")
        if tool in {t for s in company.services.values() for t in s.send_tools}:
            raise IntegrationError(f"{where} tools: send tool {tool} may not be on any agent's list")
    prompt = _text_list(f"{where} prompt", raw["prompt"]) if "prompt" in raw else ()
    if any(line.lstrip().startswith(("#", "---")) for line in prompt):
        raise IntegrationError(f"{where} prompt: a line may not start with # or --- (it would look like a section)")
    clash = sorted(set(mcp) & set(company.services))
    if clash:
        raise IntegrationError(f"{where} mcp.{clash[0]}: the company table already names a service {clash[0]}")
    if not enabled:
        return None
    return Block(name, agents, dict(env), {k: dict(v) for k, v in mcp.items()}, tools, prompt, ledger)


def load(company: Company) -> list[Block]:
    """The blocks that are on. A missing file means none. Every block is checked, on or off."""
    path = company.root / FILE
    if not path.exists():
        return []
    if path.is_symlink() or not path.is_file():
        raise IntegrationError(f"{FILE} is not a plain file")
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as exc:
        raise IntegrationError(f"{FILE}: {exc}") from None
    unknown = sorted(set(raw) - set(BLOCKS))
    if unknown:
        raise IntegrationError(f"{FILE}: unknown block [{unknown[0]}]; the blocks are {', '.join(BLOCKS)}")
    blocks = [_block(company, name, raw[name]) for name in BLOCKS if name in raw]
    return [b for b in blocks if b is not None]


def for_run(company: Company, agent: str) -> Applied:
    env: dict[str, str] = {}
    mcp: dict[str, dict[str, str]] = {}
    tools: list[str] = []
    prompt: list[str] = []
    for block in load(company):
        if not block.applies_to(agent):
            continue
        for key, value in block.env.items():
            if key in env:  # even the same value: one block owns each entry
                raise IntegrationError(f"{FILE}: env {key} is set by two blocks")
            env[key] = value.replace("${COMPANY}", str(company.root))
        for server, entry in block.mcp.items():
            if server in mcp:
                raise IntegrationError(f"{FILE}: mcp server {server} is named by two blocks")
            mcp[server] = entry
        tools += [t for t in block.tools if t not in tools]
        prompt += list(block.prompt)
    return Applied(env, mcp, tuple(tools), tuple(prompt))


def add_tools(agent_text: str, tools: tuple[str, ...]) -> str:
    """The agent file with tool names added to its `tools:` header line."""
    if not tools:
        return agent_text
    lines = agent_text.split("\n")
    for i, line in enumerate(lines[1:], start=1):
        if line == "---":
            break
        if line.startswith("tools:"):
            # Commas inside parentheses belong to one entry: `Agent(code-explorer, test-runner)`.
            have = [t.strip() for t in re.findall(r"[^,(]+(?:\([^)]*\))?", line[len("tools:"):]) if t.strip()]
            lines[i] = "tools: " + ", ".join(have + [t for t in tools if t not in have])
            return "\n".join(lines)
    raise IntegrationError("the agent file has no tools line to add to")


def add_servers(mcp_text: str, servers: dict[str, dict[str, str]]) -> str:
    if not servers:
        return mcp_text
    data = json.loads(mcp_text)
    have = data.setdefault("mcpServers", {})
    clash = sorted(set(have) & set(servers))
    if clash:
        raise IntegrationError(f"mcp server {clash[0]} is in the company table and in {FILE}")
    have.update(servers)
    return json.dumps(data, indent=2) + "\n"


def add_prompt(prompt_text: str, lines: tuple[str, ...]) -> str:
    if not lines:
        return prompt_text
    return prompt_text.rstrip("\n") + "\n\n## Integrations\n\n" + "\n".join(f"- {line}" for line in lines) + "\n"
