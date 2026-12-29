"""Failed tool calls (design section 8, table 9, row 5): the ledger and its warning hook.

The code is adapted from the SDD harness and lives in `vendor/sdd-harness/tool_failures.py`. This module
loads it by path (the folder name has a dash, so it is not an importable package), names the ledger file
and the hook command, and archives old entries.
"""

from __future__ import annotations

import importlib.util
from collections.abc import Callable
from datetime import UTC, datetime
from functools import cache
from pathlib import Path
from types import ModuleType

from harness.company.table import Company

HARNESS_ROOT = Path(__file__).resolve().parents[2]  # the checkout, or <folder>/harness when installed
VENDORED = HARNESS_ROOT / "vendor" / "sdd-harness" / "tool_failures.py"
HARNESS_PLACEHOLDER = "${HARNESS}"
LEDGER = "memory/tool-failures.jsonl"


@cache
def vendored() -> ModuleType:
    spec = importlib.util.spec_from_file_location("ach_vendor_tool_failures", VENDORED)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {VENDORED}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def ledger(company: Company) -> Path:
    return company.root / LEDGER


def record(company: Company, failed_calls: list[dict]) -> list[str]:
    return vendored().update(ledger(company), failed_calls)


def hook_settings(company_placeholder: str) -> dict:
    """The PreToolUse hook entry of every generated settings file. Paths are placeholders the runner fills."""
    command = (f'python3 "{HARNESS_PLACEHOLDER}/vendor/sdd-harness/tool_failures.py" '
               f'"{company_placeholder}/{LEDGER}"')
    return {"PreToolUse": [{"matcher": ".*", "hooks": [{"type": "command", "command": command}]}]}


def archive_old(company: Company, days: int, *, now: datetime | None = None,
                keep: Callable[[list[dict]], None] | None = None) -> list[dict]:
    """Take ledger entries not seen for more than `days` days out of the ledger. Returns them. `keep` saves
    them first (the notes archive): if it fails, the ledger is left as it was."""
    mod = vendored()
    path = ledger(company)
    stamp = now or datetime.now(UTC)
    with mod._Lock(path):
        entries = mod.read(path)
        old = {}
        for sig, entry in entries.items():
            try:
                seen = datetime.strptime(str(entry.get("last_seen", ""))[:19], "%Y-%m-%dT%H:%M:%S")
            except ValueError:
                continue
            if (stamp.replace(tzinfo=None) - seen).days > days:
                old[sig] = entry
        if old:
            if keep is not None:
                keep(list(old.values()))
            mod.write_all(path, {s: e for s, e in entries.items() if s not in old})
    return list(old.values())
