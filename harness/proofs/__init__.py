"""Proof per task type: a task closes only when its check passes.

A check gets a CheckContext and returns "pass", "fail" or "empty" (nothing to look at).
Company command checks (`command:<path>` in an agent's checks) use exit codes 0, 1 and 3.
"""

from __future__ import annotations

import hashlib
import http.client
import importlib
import importlib.util
import json
import re
import subprocess
import sys
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

PASS, FAIL, EMPTY = "pass", "fail", "empty"
RESULTS = (PASS, FAIL, EMPTY)
COMMAND_TIMEOUT_S = 600


class ProofError(ValueError):
    """A check that cannot be found or run."""


@dataclass
class CheckContext:
    company: Path
    task: dict
    run_dir: Path
    result: dict
    adapters: dict = field(default_factory=dict)
    test_command: list[str] = field(default_factory=list)
    checker_passed: bool = False
    detail: list[str] = field(default_factory=list)  # lines a check wants kept on the check record

    def outputs(self) -> list[Path]:
        """Output paths, resolved. Each must stay inside the run folder (run_check refuses others)."""
        return [(self.run_dir / name).resolve() for name in self.result.get("outputs", [])]

    def inside(self, path: Path) -> bool:
        return path.resolve().is_relative_to(self.run_dir.resolve())


def file_nonempty(ctx: CheckContext) -> str:
    outputs = ctx.outputs()
    if not outputs:
        return EMPTY
    return PASS if all(p.is_file() and p.stat().st_size > 0 for p in outputs) else FAIL


def json_valid(ctx: CheckContext) -> str:
    outputs = ctx.outputs()
    if not outputs:
        return EMPTY
    for path in outputs:
        try:
            json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return FAIL
    return PASS


def page_live(ctx: CheckContext) -> str:
    """A URL in result["page"] answers 200, or a local page file exists, is not empty and holds <html."""
    page = ctx.result.get("page", "")
    if not page:
        return EMPTY
    if not isinstance(page, str):
        return FAIL
    if page.startswith(("http://", "https://")):
        try:
            with urllib.request.urlopen(page, timeout=10) as response:  # noqa: S310 (http only)
                return PASS if response.status == 200 else FAIL
        except (OSError, http.client.HTTPException, ValueError):  # URLError and timeouts are OSError
            return FAIL
    path = (ctx.run_dir / page).resolve()
    if not ctx.inside(path) or not path.is_file() or path.stat().st_size == 0:
        return FAIL
    return PASS if "<html" in path.read_text(encoding="utf-8", errors="replace").lower() else FAIL


def run_command_check(command: list[str], ctx: CheckContext) -> str:
    outputs = [str(p) for p in ctx.outputs()]
    try:
        proc = subprocess.run([*command, *outputs], cwd=ctx.run_dir, capture_output=True, text=True,
                              errors="replace", timeout=COMMAND_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        ctx.detail.append(f"timed out after {COMMAND_TIMEOUT_S} s")
        return FAIL
    except OSError as exc:
        raise ProofError(f"check command cannot start: {exc}") from exc
    tail = (proc.stdout + proc.stderr).strip().splitlines()[-5:]
    ctx.detail.extend(tail)
    return {0: PASS, 3: EMPTY}.get(proc.returncode, FAIL)


COMPANY_PREFIX = "adapters."  # `adapters.<name>` is the company's own file `<company>/adapters/<name>.py`
COMPANY_PACKAGE = "ach_company_adapters"  # where a company module is registered: a name nothing else uses
_company_root: Path | None = None


def use_company(root: Path) -> None:
    """Called when the company table is loaded: `adapters.<name>` modules come from this folder from now on."""
    global _company_root
    _company_root = Path(root).resolve()


def import_adapter_module(module_name: str, company_root: Path | None = None) -> object:
    """Import the module of an adapter spec.

    `adapters.<name>` is the company's own adapter: the file `<company>/adapters/<name>.py`, loaded by its
    path and registered as `ach_company_adapters.<name>`. The company folder is never put on the import
    path, so a company file can never replace a harness module or a standard library module of the same
    name, and one company's module never meets another's. Any other name is a normal import (the harness,
    the standard library, installed packages)."""
    if not module_name.startswith(COMPANY_PREFIX):
        return importlib.import_module(module_name)
    name = module_name[len(COMPANY_PREFIX):]
    root = Path(company_root).resolve() if company_root else _company_root
    if root is None:
        raise ImportError(f"{module_name}: no company folder is known yet")
    if not re.fullmatch(r"[a-z_][a-z0-9_]*", name):
        raise ImportError(f"{module_name}: a company adapter is one file, adapters/<lower_case_name>.py")
    folder = (root / "adapters").resolve()
    path = folder / f"{name}.py"
    if folder.is_symlink() or path.is_symlink() or not path.is_file() or not path.resolve().is_relative_to(root):
        raise ImportError(f"{module_name}: no file adapters/{name}.py in {root} (links are refused)")
    key = f"{COMPANY_PACKAGE}.{hashlib.sha256(str(root).encode()).hexdigest()[:12]}.{name}"
    if key in sys.modules:
        return sys.modules[key]
    spec = importlib.util.spec_from_file_location(key, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"{module_name}: {path} cannot be loaded")
    module = importlib.util.module_from_spec(spec)
    sys.modules[key] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        del sys.modules[key]
        raise
    return module


def load_adapter(spec: str, company_root: Path | None = None) -> object:
    """`module:attribute` from the company table's [adapters]. A class is made into an object."""
    module_name, _, attribute = spec.partition(":")
    if not module_name or not attribute:
        raise ProofError(f"adapter must be module:attribute, not {spec!r}")
    try:
        found = getattr(import_adapter_module(module_name, company_root), attribute)
    except (ImportError, AttributeError) as exc:
        raise ProofError(f"adapter {spec} cannot be loaded: {exc}") from exc
    return found() if isinstance(found, type) else found


def post_live(ctx: CheckContext) -> str:
    """The result names a post id and the poster adapter says that post's page loads."""
    post_id = ctx.result.get("post_id", "")
    if not post_id:
        return EMPTY
    if not isinstance(post_id, str):
        return FAIL
    spec = ctx.adapters.get("poster")
    if not spec:
        raise ProofError("post-live needs a poster adapter in [adapters]")
    return PASS if load_adapter(spec).post_loads(post_id) else FAIL


PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def _png_inside(ctx: CheckContext, name: object) -> Path | None:
    """A PNG file inside the run folder, or None."""
    if not isinstance(name, str) or not name:
        return None
    path = (ctx.run_dir / name).resolve()
    if not ctx.inside(path) or not path.is_file():
        return None
    with path.open("rb") as f:
        head = f.read(24)
    # PNG signature, then the IHDR chunk with a width and height above zero.
    if head[:8] != PNG_MAGIC or head[12:16] != b"IHDR":
        return None
    width, height = int.from_bytes(head[16:20], "big"), int.from_bytes(head[20:24], "big")
    return path if width > 0 and height > 0 else None


def png_header(width: int, height: int) -> bytes:
    """The first 24 bytes of a PNG of this size (for tests and fakes)."""
    return PNG_MAGIC + b"\x00\x00\x00\x0dIHDR" + width.to_bytes(4, "big") + height.to_bytes(4, "big")


def dev_task(ctx: CheckContext) -> str:
    """The test command exits 0 in the result's repo, and a desktop and a phone screenshot exist and are not
    empty. The checker's pass covers the diff review (plan section 6, rule 6)."""
    repo, shots = ctx.result.get("repo", ""), ctx.result.get("screenshots")
    if not repo and not shots:
        return EMPTY
    if not ctx.test_command:
        raise ProofError("dev-task needs [runner] test_command in the company table")
    # The repo must be a git repository outside the run folder: tests the agent wrote in its own folder prove
    # nothing about the store.
    if (not isinstance(repo, str) or not Path(repo).is_absolute() or not (Path(repo) / ".git").exists()
            or ctx.inside(Path(repo))):
        ctx.detail.append(f"repo must be a git repository outside the run folder: {repo!r}")
        return FAIL
    pair = [_png_inside(ctx, shots.get(k)) if isinstance(shots, dict) else None for k in ("desktop", "phone")]
    if None in pair or pair[0] == pair[1] or pair[0].read_bytes() == pair[1].read_bytes():
        ctx.detail.append("needs two different PNG screenshots, desktop and phone, in the run folder")
        return FAIL
    try:
        proc = subprocess.run(ctx.test_command, cwd=repo, capture_output=True, text=True, errors="replace",
                              timeout=COMMAND_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        ctx.detail.append(f"tests timed out after {COMMAND_TIMEOUT_S} s")
        return FAIL
    except OSError as exc:
        raise ProofError(f"test command cannot start: {exc}") from exc
    ctx.detail.extend((proc.stdout + proc.stderr).strip().splitlines()[-5:])
    return PASS if proc.returncode == 0 else FAIL


HANDOFF_STATUS_FILE = "docs/BUILD-STATUS.md"
HANDOFF_PROJECTS_DIR = "projects"


def handoff_status_file(company: Path, agent: str) -> Path:
    """`project:<folder>` lives in `<company>/projects/<folder>` (a link there may point anywhere)."""
    return company / HANDOFF_PROJECTS_DIR / agent.split(":", 1)[1] / HANDOFF_STATUS_FILE


def handoff_done(ctx: CheckContext) -> str:
    """The project's build status file starts with `STATUS: DONE` and has a line naming the task id with
    tests passed."""
    path = handoff_status_file(ctx.company, ctx.task["agent"])
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return EMPTY
    if not lines or lines[0].strip() != "STATUS: DONE":
        return FAIL
    # A line `- <task id>: tests passed` or `- <task id>: <what was built>, tests passed`, with no negation.
    task_id = re.escape(ctx.task["id"])
    good = re.compile(rf"^\W*{task_id}\W+([^,;]*,\s*)?tests passed\W*$", re.IGNORECASE)
    bad = re.compile(r"\b(no|not|0|zero|failed|failing|unable|never|broken|skipped|untested|didn't|cannot)\b",
                     re.IGNORECASE)
    named = any(good.match(line.strip()) and not bad.search(line) for line in lines[1:])
    return PASS if named else FAIL


BUILT_IN: dict[str, Callable[[CheckContext], str]] = {
    "file-nonempty": file_nonempty,
    "json-valid": json_valid,
    "page-live": page_live,
    "post-live": post_live,
    "dev-task": dev_task,
    "handoff-done": handoff_done,
}


def register(name: str, fn: Callable[[CheckContext], str]) -> None:
    BUILT_IN[name] = fn


def run_check(name: str, ctx: CheckContext) -> str:
    """Run one named check. `command:<path>` runs a company script inside the company folder.

    An output path that leaves the run folder (absolute, `..` or a link out) fails every check.
    """
    escaped = [str(p) for p in ctx.outputs() if not ctx.inside(p)]
    if escaped:
        ctx.detail.append(f"outputs outside the run folder: {escaped}")
        return FAIL
    if name.startswith("command:"):
        script = (ctx.company / name.split(":", 1)[1]).resolve()
        if not script.is_relative_to(ctx.company.resolve()) or not script.is_file():
            raise ProofError(f"check script not found inside the company folder: {name}")
        return run_command_check([str(script)], ctx)
    if name not in BUILT_IN:
        raise ProofError(f"unknown check: {name}")
    result = BUILT_IN[name](ctx)
    if result not in RESULTS:
        raise ProofError(f"check {name} returned {result!r}")
    return result
