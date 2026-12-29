"""Proof per task type: a task closes only when its check passes.

A check gets a CheckContext and returns "pass", "fail" or "empty" (nothing to look at).
Company command checks (`command:<path>` in an agent's checks) use exit codes 0, 1 and 3.
"""

from __future__ import annotations

import http.client
import json
import subprocess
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


BUILT_IN: dict[str, Callable[[CheckContext], str]] = {
    "file-nonempty": file_nonempty,
    "json-valid": json_valid,
    "page-live": page_live,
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
