"""Work copies: a run that starts inside a code project (design section 20).

1. An agent row may name `work_copies`, the folder its work copies live in. A task names one work copy by
   its folder name. The copy must be a folder right inside that folder, reached with no link.
2. Before every such run the whole copy is checked (only `.git` is skipped). The run is refused when
   anything in the project's own files could add a tool, a server, a permission or a hook the run would
   not have had:
   - a settings file (`settings.json`, `settings.local.json` in a `.claude` folder) with any key but a
     short list of harmless ones (`permissions` may hold only `deny`, which only takes away);
   - a helper agent, skill, command or output style whose front matter has any key but a short list,
     is not in the plain form this check can read, names a tool entry the run's agent does not have, or a
     tool that starts agents;
   - a helper agent with no tools line, with a name that is not a plain name, or named like the run's
     agent, one of its helpers, a company agent or a built-in agent of Claude Code;
   - a link that leads outside the copy, any link inside a `.claude` folder, or a file there that is not
     a plain file;
   - a memory file (`CLAUDE.md`, `CLAUDE.local.md`, `.claude/CLAUDE.md`, `.claude/rules/*.md`) that is a
     link or imports a file from outside the copy (memory imports are read without the Read rules).
   Names are compared without case, as a file system without case would.
3. The harness's own files win: its agent and helpers come in with `--agents`, its block rules with
   `--settings` (a higher level than the project's settings), its servers with `--mcp-config` and
   `--strict-mcp-config` (the project's `.mcp.json` is not read).
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import stat
from contextlib import contextmanager
from pathlib import Path

from harness.company.table import NAME_RE as AGENT_NAME_RE
from harness.company.table import Company

NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}")
SKIP_DIRS = frozenset({".git"})
MAX_ENTRIES = 200_000  # files and folders looked at in one copy
MAX_FILE_BYTES = 1_000_000  # a front matter or memory file larger than this is refused
AGENT_TOOLS = frozenset({"agent", "task"})
BUILT_IN_AGENTS = frozenset({"general-purpose", "explore", "plan", "statusline-setup", "claude-code-guide",
                             "output-style-setup"})
SETTINGS_FILES = ("settings.json", "settings.local.json")
SETTINGS_KEYS = frozenset({"$schema", "permissions", "includeCoAuthoredBy", "outputStyle", "language"})
AGENT_KEYS = frozenset({"name", "description", "tools", "model", "color"})
SKILL_KEYS = frozenset({"name", "description", "allowed-tools", "argument-hint", "model", "disable-model-invocation",
                        "user-invocable", "when_to_use", "version", "license"})
STYLE_KEYS = frozenset({"name", "description", "keep-coding-instructions"})
MEMORY_FILES = ("claude.md", "claude.local.md")
IMPORT_RE = re.compile(r"(?:^|\s)@([^\s`]+)")
PLAIN_KEY = re.compile(r"([A-Za-z_][A-Za-z0-9_-]*):(?:[ \t](.*))?$")
# Signs that make a YAML line mean more than `key: text`: quoted or complex keys, flow maps, anchors,
# aliases, merge keys, tags. A block with one of them at the start of a value or a line is refused.
YAML_SIGNS = ("{", "[", "&", "*", "!", "<<", "?", '"', "'", "|", ">", "%", "@", "`")

# Added to the agent command of a run in a copy: the harness's block rules at the `--settings` level, its own
# agent and helpers, and the run folder as a working folder (the result and outputs are written there).
PROJECT_ARGS = ("--settings", "{settings}", "--agents", "{agents}", "--add-dir", "{run_dir}")
AGENTS_FILE = "agents.json"


class ProjectError(ValueError):
    """A work copy that cannot be used for a run. The task goes to a person with this reason."""


def folder_of(company: Company, agent: str) -> Path | None:
    value = company.agents[agent].work_copies if agent in company.agents else ""
    if not value:
        return None
    path = Path(value)
    return path if path.is_absolute() else company.root / path


def check_name(company: Company, agent: str, name: str) -> None:
    """At `ach task add`: the agent may work in copies and the name is one plain folder name."""
    if folder_of(company, agent) is None:
        raise ProjectError(f"agent {agent} has no work_copies in the company table: it cannot run in a project")
    if not NAME_RE.fullmatch(name) or ".." in name:
        raise ProjectError(f"project {name!r} is not one plain folder name")


def resolve(company: Company, agent: str, name: str) -> Path:
    """The work copy's real folder. Refused: a name that is not one folder, a link, a missing folder, and
    anything that ends up outside the agent's work copies folder."""
    check_name(company, agent, name)
    folder = folder_of(company, agent)
    if not folder.is_dir():
        raise ProjectError(f"work copies folder {folder} is missing")
    base = folder.resolve()
    copy = folder / name
    if copy.is_symlink():
        raise ProjectError(f"project {name} is a link: refused")
    if not copy.is_dir():
        raise ProjectError(f"project {name} is not a folder in {folder}")
    real = copy.resolve()
    if real.parent != base:
        raise ProjectError(f"project {name} leads outside {folder}: refused")
    return real


@contextmanager
def held(company: Company, copy: Path):
    """One run at a time in one copy: a second run of the same copy waits until the first ends, so the
    copy checked is the copy the run starts in. The lock file is in the company's state folder."""
    folder = company.root / "state" / "locks"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"project-{hashlib.sha256(str(copy).encode()).hexdigest()[:16]}.lock"
    with path.open("a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def _read_small(path: Path, where: str) -> str:
    try:
        info = path.lstat()
    except OSError as exc:
        raise ProjectError(f"{where} cannot be read: {exc}") from exc
    if not stat.S_ISREG(info.st_mode):
        raise ProjectError(f"{where} is not a plain file: refused")
    if info.st_size > MAX_FILE_BYTES:
        raise ProjectError(f"{where} is larger than {MAX_FILE_BYTES} bytes: refused")
    return path.read_text(encoding="utf-8", errors="replace").removeprefix("﻿")


def _front_matter(text: str, where: str) -> tuple[dict[str, object], bool]:
    """Top-level keys of a `---` block, read only in a plain form: an unindented `key: text` line, `- item`
    lines under a key, and indented lines that carry on a value. Anything else a YAML reader could read as
    another key (a quoted key, a flow map, an anchor, a merge key, an indented first key) is refused, so no
    key can slip past the list of allowed keys. The second value is False when there is no front matter."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        if any(line.strip() == "---" for line in lines[:1]) or text.lstrip().startswith("---"):
            raise ProjectError(f"{where}: front matter that does not start on the first line: refused")
        return {}, False
    keys: dict[str, object] = {}
    current = ""
    for line in lines[1:]:
        stripped = line.strip()
        if stripped in ("---", "..."):
            return keys, True
        if not stripped or stripped.startswith("#"):
            continue
        if not line[:1].isspace():
            match = PLAIN_KEY.match(line)
            if not match:
                raise ProjectError(f"{where}: front matter line {line[:60]!r} is not a plain `key: text` line")
            current, value = match.group(1), (match.group(2) or "").strip()
            if value.startswith(YAML_SIGNS) and current not in ("tools", "allowed-tools"):
                raise ProjectError(f"{where}: front matter value of {current} is not plain text: refused")
            if current in keys:
                raise ProjectError(f"{where}: front matter key {current} is given twice")
            keys[current] = value
        elif not current or "\t" in line[: len(line) - len(line.lstrip())]:
            raise ProjectError(f"{where}: front matter starts with an indented line: refused")
        elif stripped.startswith("- "):
            previous = keys.get(current)
            keys[current] = [*(previous if isinstance(previous, list) else []), stripped[2:].strip()]
        else:
            previous = keys[current]
            keys[current] = [*(previous if isinstance(previous, list) else [previous]), stripped]
    raise ProjectError(f"{where}: a front matter block is not closed")


def _tool_entries(value: object) -> list[str]:
    if isinstance(value, list):
        items = [str(v) for v in value]
    else:
        text = str(value).strip().removeprefix("[").removesuffix("]")
        items, depth, part = [], 0, ""
        for char in text:  # split on commas outside brackets: `Bash(git diff:*), Read`
            depth += (char == "(") - (char == ")")
            if char == "," and depth == 0:
                items.append(part)
                part = ""
            else:
                part += char
        items.append(part)
    return [i.strip().strip("'\"") for i in items if i.strip().strip("'\"")]


def _check_tools(where: str, value: object, run_tools: list[str]) -> None:
    """Each entry must be one of the run's own entries as written, or a rule (`Bash(...)`) of a tool the run
    has with no rule. A bare entry for a tool the run has only with rules is wider: refused."""
    exact = {t.replace(" ", "") for t in run_tools}
    bare = {t.lower() for t in run_tools if "(" not in t}
    for entry in _tool_entries(value):
        base = entry.split("(")[0].strip()
        if base.lower() in AGENT_TOOLS:
            raise ProjectError(f"{where} names {base}: a project file may not start agents")
        if entry.replace(" ", "") not in exact and base.lower() not in bare:
            raise ProjectError(f"{where} names the tool entry {entry}, which this run's agent does not have")


def _check_settings(path: Path, where: str) -> None:
    try:
        data = json.loads(_read_small(path, where))
    except ValueError as exc:
        raise ProjectError(f"{where} cannot be read: {exc}") from exc
    if not isinstance(data, dict):
        raise ProjectError(f"{where} is not a settings object")
    for key, value in data.items():
        if key not in SETTINGS_KEYS:
            raise ProjectError(f"{where} sets {key}: a project's settings may not add or change what a run may do")
        if key == "permissions" and (not isinstance(value, dict) or set(value) - {"deny"}):
            raise ProjectError(f"{where}: permissions may hold only deny")


def _check_memory(path: Path, copy: Path, where: str) -> None:
    if path.is_symlink():
        raise ProjectError(f"{where} is a link: refused")
    text = _read_small(path, where)
    for target in IMPORT_RE.findall(text):
        try:
            inside = (path.parent / target).resolve().is_relative_to(copy)
        except (OSError, ValueError):
            inside = False
        if target.startswith(("~", "/")) or not inside:
            raise ProjectError(f"{where} imports {target}, outside the project: refused")


def _check_claude_dir(folder: Path, copy: Path, run_tools: list[str], taken: set[str]) -> list[str]:
    """One `.claude` folder. Returns the helper agents in it that the run may start."""
    helpers: list[str] = []
    for current, dirs, files in os.walk(folder, followlinks=False):
        here = Path(current)
        for name in [*dirs, *files]:
            if (here / name).is_symlink():
                raise ProjectError(f"{(here / name).relative_to(copy)} is a link inside a .claude folder: refused")
        for name in files:
            path = here / name
            where = path.relative_to(copy).as_posix()
            part = [p.lower() for p in path.relative_to(folder).parts]
            low = name.lower()
            if len(part) == 1 and low in SETTINGS_FILES:
                _check_settings(path, where)
                continue
            if not low.endswith(".md"):
                continue
            if (len(part) == 1 and low == "claude.md") or part[0] == "rules":  # memory, loaded as rules
                _check_memory(path, copy, where)
                continue
            if len(part) < 2:
                continue
            area = part[0]
            if area == "agents":
                keys, found = _front_matter(_read_small(path, where), where)
                if not found:
                    continue
                kind, wanted = "helper agent", AGENT_KEYS
            elif area == "commands" or (area == "skills" and low == "skill.md"):
                keys, _ = _front_matter(_read_small(path, where), where)
                kind, wanted = "skill or command", SKILL_KEYS
            elif area == "output-styles":
                keys, _ = _front_matter(_read_small(path, where), where)
                kind, wanted = "output style", STYLE_KEYS
            else:
                continue
            extra = sorted(set(keys) - wanted)
            if extra:
                raise ProjectError(f"{kind} {where} sets {extra[0]}: refused (only {', '.join(sorted(wanted))})")
            if kind == "helper agent":
                if "tools" not in keys or not _tool_entries(keys["tools"]):
                    raise ProjectError(f"helper agent {where} has no tools line: it would get every tool of the run")
                _check_tools(f"helper agent {where}", keys["tools"], run_tools)
                helper = str(keys.get("name") or path.stem).strip()
                if not AGENT_NAME_RE.match(helper):
                    raise ProjectError(f"helper agent {where} has a name that is not a plain lower-case name")
                if helper.casefold() in taken or helper.casefold() in BUILT_IN_AGENTS:
                    raise ProjectError(f"helper agent {where} is named {helper}, like an agent of the harness or "
                                       "of Claude Code")
                helpers.append(helper)
            elif "allowed-tools" in keys:
                _check_tools(f"{kind} {where}", keys["allowed-tools"], run_tools)
    return helpers


def scan(copy: Path, run_tools: list[str], taken: set[str]) -> list[str]:
    """Check a work copy before a run (point 2 of the module text). `run_tools` is the run agent's tools
    line; `taken` the names a project helper agent may not use. Returns the project's helper agents the run
    may start. Raises `ProjectError` on the first finding."""
    taken = {t.casefold() for t in taken}
    helpers: list[str] = []
    seen = 0
    for current, dirs, files in os.walk(copy, followlinks=False):
        here = Path(current)
        seen += len(dirs) + len(files)
        if seen > MAX_ENTRIES:
            raise ProjectError(f"project has more than {MAX_ENTRIES} files and folders to check: refused")
        for name in [*dirs, *files]:
            path = here / name
            if path.is_symlink():
                try:
                    inside = path.resolve().is_relative_to(copy)
                except (OSError, RuntimeError):
                    inside = False
                if not inside:
                    raise ProjectError(f"{path.relative_to(copy).as_posix()} is a link that leads outside the "
                                       "project: refused")
        for name in files:
            if name.lower() in MEMORY_FILES:
                _check_memory(here / name, copy, (here / name).relative_to(copy).as_posix())
        for name in dirs:
            if name.lower() == ".claude":
                folder = here / name
                if folder.is_symlink():
                    raise ProjectError(f"{folder.relative_to(copy).as_posix()} is a link: refused")
                helpers += _check_claude_dir(folder, copy, run_tools, taken)
        dirs[:] = [d for d in dirs if d.lower() not in SKIP_DIRS and d.lower() != ".claude"]
    return sorted(set(helpers))


def deny_rules(copy: Path) -> list[str]:
    """Extra block rules for a run in a copy: the run may not edit the project's .claude folders or memory
    files with its file tools (a change there is checked again before the next run)."""
    return [f"Edit(/{copy}/.claude/**)", f"Edit(/{copy}/**/.claude/**)",
            *(f"Edit(/{copy}/{glob}{name})" for name in ("CLAUDE.md", "CLAUDE.local.md") for glob in ("", "**/"))]


def _agent_entry(path: Path) -> tuple[str, dict]:
    text = path.read_text(encoding="utf-8")
    keys, found = _front_matter(text, path.name)
    lines = text.splitlines(keepends=True)
    end = next((i for i, line in enumerate(lines[1:], start=1) if line.strip() == "---"), None)
    if not found or end is None:
        raise ProjectError(f"generated agent file {path.name} has no front matter")
    entry = {"description": str(keys.get("description", "")), "prompt": "".join(lines[end + 1:]).lstrip("\n"),
             "tools": _tool_entries(keys.get("tools", ""))}
    if keys.get("model"):
        entry["model"] = str(keys["model"])
    return str(keys.get("name") or path.stem), entry


def agents_file(run_dir: Path, agent: str, project_helpers: list[str]) -> dict:
    """The run's own agents for `--agents`: the agent and its helpers, as the run folder holds them. The
    project's helper agents that passed the check are added to the agent's `Agent(...)` entry."""
    found = dict(_agent_entry(p) for p in sorted((run_dir / ".claude" / "agents").glob("*.md")))
    if agent not in found:
        raise ProjectError(f"no agent file for {agent} in the run folder")
    tools = found[agent]["tools"]
    if project_helpers:
        for number, tool in enumerate(tools):
            if tool.startswith("Agent(") and tool.endswith(")"):
                names = [n.strip() for n in tool[6:-1].split(",") if n.strip()]
                tools[number] = f"Agent({', '.join([*names, *project_helpers])})"
    return found


def tools_line(run_dir: Path, agent: str) -> list[str]:
    _, entry = _agent_entry(run_dir / ".claude" / "agents" / f"{agent}.md")
    return entry["tools"]
